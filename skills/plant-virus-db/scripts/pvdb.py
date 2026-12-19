#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""PVDP command-line client (Python 3.8+, standard library only).

Examples::

    python pvdb.py catalog --module primers
    python pvdb.py query reference.refseqs --filter vmr_family=Potyviridae --page-size 5
    python pvdb.py aggregate reference.refseqs --group-by VMR_Family --limit 10
    python pvdb.py record reference.refseqs MW080369.1
    python pvdb.py search tylcv --type virus --limit 5
    python pvdb.py resolve "Tomato yellow leaf curl"
    python pvdb.py profile TYLCV
    python pvdb.py sequence MW365399.1 MW080369.1 --format fasta
    python pvdb.py doc stats/platform
    python pvdb.py openapi --yaml

Base URL: ``--base`` or ``$PVDB_API_URL``; default https://plantvirusdb.top/api/v1
Timeout: ``--timeout`` or ``$PVDB_TIMEOUT`` (default 120 s; large virus profiles can take ~50 s).
"""
import argparse
import csv
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

DEFAULT_BASE = os.environ.get('PVDB_API_URL', 'https://plantvirusdb.top/api/v1')
TIMEOUT = float(os.environ.get('PVDB_TIMEOUT', '120'))


def fetch(base, path, params=None, accept='application/json'):
    """GET with bounded retries on 429/5xx/network errors; errors go to stderr."""
    url = '%s/%s' % (base.rstrip('/'), str(path).lstrip('/'))
    clean = {k: v for k, v in (params or {}).items() if v not in (None, '')}
    if clean:
        url += '?' + urllib.parse.urlencode(clean, doseq=True)
    req = urllib.request.Request(url, headers={'Accept': accept,
                                               'User-Agent': 'pvdp-cli/1.1'})
    max_attempts = 5
    for attempt in range(max_attempts):
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
                return resp.read().decode('utf-8')
        except urllib.error.HTTPError as exc:
            retryable = exc.code in (429, 500, 502, 503, 504)
            if retryable and attempt < max_attempts - 1:
                try:
                    raw = exc.headers.get('Retry-After') if exc.headers else None
                    wait = float(raw) if raw else min(10.0, 2 ** attempt)
                except (TypeError, ValueError):
                    wait = min(10.0, 2 ** attempt)
                wait = max(0.5, min(30.0, wait))
                sys.stderr.write('HTTP %s; retrying in %gs (attempt %d/%d)\n'
                                 % (exc.code, wait, attempt + 1, max_attempts))
                time.sleep(wait)
                continue
            body = exc.read().decode('utf-8', 'replace')
            try:
                err = json.loads(body).get('error', {})
                msg = err.get('message') if isinstance(err, dict) else str(err)
            except ValueError:
                msg = None
            sys.stderr.write('HTTP %s: %s\n' % (exc.code, msg or body[:300]))
            raise SystemExit(1)
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            if attempt < min(3, max_attempts - 1):
                wait = min(8.0, 0.5 * (2 ** attempt))
                sys.stderr.write('network error (%s); retrying in %gs\n'
                                 % (getattr(exc, 'reason', exc), wait))
                time.sleep(wait)
                continue
            sys.stderr.write('network error: %s\n' % getattr(exc, 'reason', exc))
            raise SystemExit(1)


def emit(text, raw=False, compact=False):
    if raw:
        try:
            sys.stdout.write(text)
            if not text.endswith('\n'):
                sys.stdout.write('\n')
            sys.stdout.flush()
        except BrokenPipeError:
            raise SystemExit(0)
        return
    try:
        data = json.loads(text)
    except ValueError as exc:
        sys.stderr.write('invalid JSON response from API: %s\n' % exc)
        raise SystemExit(1)
    print(json.dumps(data, ensure_ascii=False, indent=None if compact else 2,
                     separators=(',', ':') if compact else None))


def _cell(value, max_cell=200):
    if value is None:
        return ''
    text = str(value)
    if len(text) > max_cell:
        return text[:max_cell] + '…[+%d chars]' % (len(text) - max_cell)
    return text


def table(text):
    """Render the `data` array of a paginated/aggregate response as TSV."""
    try:
        data = json.loads(text)
    except ValueError as exc:
        sys.stderr.write('invalid JSON response from API: %s\n' % exc)
        raise SystemExit(1)
    rows = data.get('data') or []
    if isinstance(rows, dict):
        rows = [rows]
    if not rows:
        print('(no rows)')
        return
    cols = list(rows[0].keys())
    print('\t'.join(cols))
    truncated = 0
    for row in rows:
        cells = [_cell(row.get(c)) for c in cols]
        if any('…[+' in x for x in cells):
            truncated += 1
        print('\t'.join(cells))
    meta = data.get('meta') or {}
    if meta.get('total') is not None:
        sys.stderr.write('total=%s page=%s/%s\n'
                         % (meta.get('total'), meta.get('page'), meta.get('pages')))
    if meta.get('total_groups') is not None:
        sys.stderr.write('total_groups=%s returned=%s\n'
                         % (meta.get('total_groups'), meta.get('returned')))
    if truncated:
        sys.stderr.write('note: %d cell(s) marked …[+N chars]; use JSON output for full values\n'
                         % truncated)


def main(argv=None):
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument('--base', default=argparse.SUPPRESS,
                        help='API base URL (default: $PVDB_API_URL or the public instance)')
    common.add_argument('--compact', action='store_true', default=argparse.SUPPRESS,
                        help='compact JSON output')
    common.add_argument('--timeout', type=float, default=argparse.SUPPRESS,
                        help='HTTP timeout seconds (default 120 or $PVDB_TIMEOUT)')

    ap = argparse.ArgumentParser(prog='pvdb', description='PVDP REST API client',
                                 parents=[common])
    sub = ap.add_subparsers(dest='cmd', required=True)

    p = sub.add_parser('catalog', help='list datasets', parents=[common])
    p.add_argument('--module')

    p = sub.add_parser('query', help='query a dataset', parents=[common])
    p.add_argument('dataset')
    p.add_argument('--filter', action='append', default=[], metavar='KEY=VALUE',
                   help='exact filter; repeatable')
    p.add_argument('--q')
    p.add_argument('--page', type=int, default=1)
    p.add_argument('--page-size', type=int, default=50)
    p.add_argument('--sort')
    p.add_argument('--order', choices=['asc', 'desc'])
    p.add_argument('--fields')
    p.add_argument('--table', action='store_true', help='TSV instead of JSON')

    p = sub.add_parser('aggregate', help='grouped counts for a dataset', parents=[common])
    p.add_argument('dataset')
    p.add_argument('--group-by', required=True, help='1-3 comma-separated column names')
    p.add_argument('--filter', action='append', default=[], metavar='KEY=VALUE')
    p.add_argument('--q')
    p.add_argument('--limit', type=int, default=50)
    p.add_argument('--table', action='store_true', help='TSV instead of JSON')

    p = sub.add_parser('export', help='walk all pages, write CSV/TSV/JSONL', parents=[common])
    p.add_argument('dataset')
    p.add_argument('--filter', action='append', default=[], metavar='KEY=VALUE')
    p.add_argument('--q')
    p.add_argument('--fields')
    p.add_argument('--sort')
    p.add_argument('--order', choices=['asc', 'desc'])
    p.add_argument('--page-size', type=int, default=1000)
    p.add_argument('--format', choices=['csv', 'tsv', 'jsonl'], default='csv')
    p.add_argument('--out', required=True, help='output file path')

    p = sub.add_parser('record', help='one record by primary key', parents=[common])
    p.add_argument('dataset')
    p.add_argument('key')

    p = sub.add_parser('doc', help='raw JSON document / custom endpoint', parents=[common])
    p.add_argument('path')
    p.add_argument('--pretty', action='store_true')

    p = sub.add_parser('search', help='global search', parents=[common])
    p.add_argument('q')
    p.add_argument('--type')
    p.add_argument('--limit', type=int, default=20)

    p = sub.add_parser('suggest', help='name suggestions', parents=[common])
    p.add_argument('q')
    p.add_argument('--type')
    p.add_argument('--limit', type=int, default=10)

    p = sub.add_parser('resolve', help='resolve a name to the ICTV species', parents=[common])
    p.add_argument('query')

    p = sub.add_parser('profile', help='cross-module virus profile (virus360)', parents=[common])
    p.add_argument('name')

    p = sub.add_parser('sequence', help='FASTA/JSON residues', parents=[common])
    p.add_argument('accessions', nargs='+')
    p.add_argument('--format', choices=['fasta', 'json'], default='fasta')
    p.add_argument('--source', choices=['auto', 'ref', 'full'], default='auto')

    sub.add_parser('stats', help='platform headline stats', parents=[common])

    p = sub.add_parser('openapi', help='OpenAPI spec', parents=[common])
    p.add_argument('--yaml', action='store_true')

    args = ap.parse_args(argv)
    base = getattr(args, 'base', DEFAULT_BASE)
    compact = getattr(args, 'compact', False)
    if getattr(args, 'timeout', None):
        globals()['TIMEOUT'] = max(1.0, float(args.timeout))

    if args.cmd == 'catalog':
        emit(fetch(base, '', {'module': args.module}), compact=compact)
    elif args.cmd == 'query':
        module, _, name = args.dataset.partition('.')
        if not name:
            ap.error('dataset must be "module.name", e.g. reference.refseqs')
        params = {'page': args.page, 'page_size': args.page_size, 'q': args.q,
                  'sort': args.sort, 'order': args.order, 'fields': args.fields}
        for item in args.filter:
            if '=' not in item:
                ap.error('--filter expects KEY=VALUE, got %r' % item)
            k, v = item.split('=', 1)
            params.setdefault(k, [])
            if isinstance(params[k], list):
                params[k].append(v)
            else:
                params[k] = [params[k], v]
        text = fetch(base, '%s/%s' % (module, name), params)
        table(text) if args.table else emit(text, compact=compact)
    elif args.cmd == 'aggregate':
        module, _, name = args.dataset.partition('.')
        if not name:
            ap.error('dataset must be "module.name", e.g. reference.refseqs')
        dims = [d.strip() for d in str(args.group_by).split(',') if d.strip()]
        if not 1 <= len(dims) <= 3:
            ap.error('--group-by needs 1-3 comma-separated column names')
        if not 1 <= int(args.limit) <= 200:
            ap.error('--limit must be between 1 and 200')
        params = {'group_by': ','.join(dims), 'limit': int(args.limit), 'q': args.q}
        for item in args.filter:
            if '=' not in item:
                ap.error('--filter expects KEY=VALUE, got %r' % item)
            k, v = item.split('=', 1)
            params.setdefault(k, [])
            if isinstance(params[k], list):
                params[k].append(v)
            else:
                params[k] = [params[k], v]
        text = fetch(base, '%s/%s/aggregate' % (module, name), params)
        table(text) if args.table else emit(text, compact=compact)
    elif args.cmd == 'export':
        module, _, name = args.dataset.partition('.')
        if not name:
            ap.error('dataset must be "module.name", e.g. reference.refseqs')
        base_params = {'q': args.q, 'sort': args.sort, 'order': args.order,
                       'fields': args.fields}
        for item in args.filter:
            if '=' not in item:
                ap.error('--filter expects KEY=VALUE, got %r' % item)
            k, v = item.split('=', 1)
            base_params.setdefault(k, [])
            if isinstance(base_params[k], list):
                base_params[k].append(v)
            else:
                base_params[k] = [base_params[k], v]
        size = max(1, min(1000, args.page_size))
        page, total = 1, 0
        delim = '\t' if args.format == 'tsv' else ','
        with open(args.out, 'w', encoding='utf-8', newline='') as fh:
            writer = None
            while True:
                params = dict(base_params, page=page, page_size=size)
                doc = json.loads(fetch(base, '%s/%s' % (module, name), params))
                rows = doc.get('data') or []
                meta = doc.get('meta') or {}
                if writer is None and args.format != 'jsonl' and rows:
                    writer = csv.DictWriter(fh, fieldnames=list(rows[0].keys()),
                                            delimiter=delim)
                    writer.writeheader()
                for row in rows:
                    if args.format == 'jsonl':
                        fh.write(json.dumps(row, ensure_ascii=False) + '\n')
                    else:
                        writer.writerow(row)
                total += len(rows)
                if page >= int(meta.get('pages') or 1):
                    break
                page += 1
                time.sleep(0.55)         # stay under the 120 req/min budget
        sys.stderr.write('exported %d row(s) to %s\n' % (total, args.out))
    elif args.cmd == 'record':
        module, _, name = args.dataset.partition('.')
        if not name:
            ap.error('dataset must be "module.name"')
        key = urllib.parse.quote(str(args.key), safe='')
        emit(fetch(base, '%s/%s/%s' % (module, name, key)), compact=compact)
    elif args.cmd == 'doc':
        emit(fetch(base, args.path, {'pretty': '1'} if args.pretty else None),
             compact=compact)
    elif args.cmd == 'search':
        emit(fetch(base, 'search', {'q': args.q, 'type': args.type, 'limit': args.limit}),
             compact=compact)
    elif args.cmd == 'suggest':
        emit(fetch(base, 'suggest', {'q': args.q, 'type': args.type, 'limit': args.limit}),
             compact=compact)
    elif args.cmd == 'resolve':
        emit(fetch(base, 'reference/names', {
            'q': args.query, 'page_size': 20,
            'fields': 'Lookup_Key,ICTV_Name,Common_Name,Abbreviation'}),
            compact=compact)
    elif args.cmd == 'profile':
        emit(fetch(base, 'virus360/' + urllib.parse.quote(str(args.name), safe='')),
             compact=compact)
    elif args.cmd == 'sequence':
        params = {'accessions': ','.join(args.accessions),
                  'format': args.format, 'source': args.source}
        text = fetch(base, 'reference/sequence', params,
                     accept='text/x-fasta' if args.format == 'fasta' else 'application/json')
        emit(text, raw=(args.format == 'fasta'), compact=compact)
    elif args.cmd == 'stats':
        emit(fetch(base, 'stats/platform'), compact=compact)
    elif args.cmd == 'openapi':
        text = fetch(base, 'openapi.yaml' if args.yaml else 'openapi.json',
                     accept='application/yaml' if args.yaml else 'application/json')
        emit(text, raw=args.yaml, compact=compact)
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except BrokenPipeError:
        try:
            sys.stdout.close()
        finally:
            sys.exit(0)
