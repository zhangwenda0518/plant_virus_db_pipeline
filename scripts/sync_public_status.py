"""Refresh the published catalogue and *separate* editorial receipt, never data.

Run on the web host after a release, with an independently pinned inventory JSON.
Only paths already approved in the live catalogue are eligible for checks.
"""
import argparse
import gzip
import hashlib
import json
import os
import re
import subprocess
import tempfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, Request, build_opener

from build_download_manifest import parse_cards, _sha256_file, SHA256_MAX_BYTES
from publication_channels import fragment


def require(ok, message):
    if not ok:
        raise ValueError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def encode(obj):
    return (json.dumps(obj, ensure_ascii=False, indent=2) + '\n').encode()


class Direct(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def head(url):
    req = Request(url, method='HEAD', headers={'Accept-Encoding': 'identity'})
    try:
        with build_opener(Direct).open(req, timeout=12) as resp:
            require(resp.status == 200 and not resp.headers.get('Content-Encoding'), url)
            return int(resp.headers['Content-Length'])
    except HTTPError as exc:
        if exc.code == 404:
            return None
        raise


def stamp(path):
    try:
        s = path.stat()
        return s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns
    except FileNotFoundError:
        return None


def atomic(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        name = Path(tmp.name)
        try:
            tmp.write(data)
            tmp.flush()
            os.fsync(tmp.fileno())
            tmp.close()
            os.chmod(name, 0o644)
            os.replace(name, path)
        finally:
            tmp.close()
            name.unlink(missing_ok=True)


def publish(changes, watched):
    # Stage all representations and validate before replacing anything.
    for path, data in list(changes.items()):
        for suffix in ('.gz', '.br'):
            side = Path(str(path) + suffix)
            require(not side.is_symlink(), 'Unexpected symlink')
            if side.exists():
                changes[side] = (gzip.compress(data, mtime=0) if suffix == '.gz' else
                                 subprocess.check_output(['/usr/bin/brotli', '-q', '6', '-c'], input=data))
    before = {p: p.read_bytes() for p in changes}
    require(all(stamp(p) == v for p, v in watched.items()), 'Concurrent change; retry later')
    done = []
    try:
        for path, data in changes.items():
            require(path.read_bytes() == before[path], 'Concurrent writer')
            atomic(path, data)
            done.append(path)
            require(path.read_bytes() == data, 'Readback error')
    except Exception:
        for path in reversed(done):
            if path.read_bytes() == changes[path]:
                atomic(path, before[path])
        raise


def refresh(docs, inventory, origin, write=False, probe=head):
    docs = docs.resolve()
    require(re.fullmatch(r'https://[A-Za-z0-9.-]+', origin), 'Expected HTTPS origin')
    edition = inventory['edition']
    require(re.fullmatch(r'\d{4}-\d{2}-\d{2}-rc\d+', edition), 'Unexpected edition')
    watched = {}

    def watch(name):
        p = docs / name
        require(p.is_relative_to(docs) and p.resolve() == p and '..' not in p.parts, 'Unexpected path')
        watched[p] = stamp(p)
        return p

    receipt = watch('release/' + edition + '/manifest.json').read_bytes()
    require(sha(receipt) == inventory['manifest_sha256'] and json.loads(receipt)['edition'] == edition,
            'Receipt mismatch')
    require(fragment(inventory) in watch('numbers.html').read_text(encoding='utf8'), 'Page mismatch')
    stats_path = watch('data/platform_stats.json')
    catalog_path = watch('data/download_manifest.json')
    stats = json.loads(stats_path.read_bytes())
    require(isinstance(stats['stats'], dict) and stats['generated'], 'Missing live statistics')
    require(stats.get('inventory', inventory) == inventory, 'Inventory changed; review required')
    catalog = json.loads(catalog_path.read_bytes())
    cards = parse_cards(watch('download.html').read_text(encoding='utf8'))
    require(catalog['schema'] == 'pvdb-download-manifest/1.0' and
            len(cards) == len(catalog['resources']) == catalog['count'] > 0, 'Catalogue drift')
    paths = {}
    for card, resource in zip(cards, catalog['resources']):
        links = [a['href'] for a in card['anchors'] if a.get('download')]
        require(card['title'] == resource['title'] and links == [f['href'] for f in resource['files']],
                'Reconcile new or changed download links before sync')
        for link in links:
            require(re.fullmatch(r'/?[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)+', link) and
                    not {'.', '..'}.intersection(link.split('/')), 'Invalid local link')
            paths[link] = watch(link.lstrip('/'))

    def inspect(link):
        p = paths[link]
        length = probe(origin + '/' + link.lstrip('/'))
        if length is None:
            return dict(status='unavailable', sha256=None, size_bytes=None)
        require(length > 0, 'Empty public file: ' + link)
        digest = None
        if watched[p] is not None:
            require(length == watched[p][2], 'Size mismatch: ' + link)
            digest = _sha256_file(p)
            require(length > SHA256_MAX_BYTES or digest, 'Could not verify: ' + link)
        return dict(status='verified' if digest else 'size-only', sha256=digest, size_bytes=length)

    with ThreadPoolExecutor(max_workers=4) as pool:
        checked = dict(zip(paths, pool.map(inspect, paths)))
    counts = Counter()
    for resource in catalog['resources']:
        for f in resource['files']:
            current = checked[f['href']]
            require(f.get('status') != 'unavailable' or current['status'] == 'unavailable',
                    'Restored resource requires provenance review: ' + f['href'])
            f.update(current)
            counts[f['status']] += 1
        if resource['files']:
            resource.update(checked[resource['files'][0]['href']])
    require(counts['verified'] + counts['size-only'] > 0, 'No live files')
    now = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    catalog.update(verified_at=now, generated=now[:10])
    raw = encode(catalog)
    # 'generated' and 'stats' belong to the independent live build, not the receipt.
    stats['inventory'] = inventory
    stats['downloads'] = dict(checked_at=now, cards=len(cards), links=sum(counts.values()),
                              verified=counts['verified'], size_only=counts['size-only'],
                              unavailable=counts['unavailable'], sha256=sha(raw),
                              path='/data/download_manifest.json')
    if write:
        publish({catalog_path: raw, stats_path: encode(stats)}, watched)
    return stats['downloads']


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--docs', type=Path, required=True)
    ap.add_argument('--inventory', type=Path, required=True)
    ap.add_argument('--origin', required=True)
    ap.add_argument('--write', action='store_true')
    args = ap.parse_args()
    print(json.dumps(refresh(args.docs, json.loads(args.inventory.read_bytes()), args.origin, args.write)))
