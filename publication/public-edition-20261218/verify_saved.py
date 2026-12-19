"""Offline verification of the dated PVDP documentation package (Python 3.10+)."""
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path


def verify(root):
    sums = (root / 'SHA256SUMS.txt').read_text(encoding='utf-8').splitlines()
    if not sums:
        raise ValueError('Empty checksums')
    for line in sums:
        digest, name = line.split('  ', 1)
        path = (root / name).resolve()
        if root not in path.parents or sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError('Unexpected package member: ' + name)
    folder = root / 'src/web/site' / 'help'
    raw = (folder / 'catalogue-source-20261218.json').read_bytes()
    preview = json.loads((folder / 'catalogue-check-20261218.json').read_bytes())
    actual = json.loads(raw)
    links = [f for r in actual['resources'] for f in r['files']]
    checks = {
        'digest': sha256(raw).hexdigest() == preview['manifest_sha256'],
        'timestamp': actual['verified_at'] == preview['checked_at'],
        'cards': actual['count'] == len(actual['resources']) == preview['resource_cards'],
        'links': len(links) == len({f['href'] for f in links}) == preview['file_links'],
        'categories': dict(Counter(f['status'] for f in links)) == preview['by_status'],
    }
    if not all(checks.values()):
        raise ValueError('Inconsistent saved report: ' + str(checks))
    print('PASS:', len(sums), 'checksums;', actual['count'], 'cards;', len(links), 'links;', preview['by_status'])


if __name__ == '__main__':
    verify(Path(__file__).resolve().parent)
