#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Generate ``references/datasets.md`` from the PVDP catalog.

    python gen_reference.py --base http://127.0.0.1:5011/api/v1

The reference is a snapshot: regenerate after registry changes. Standard library
only; writes atomically (tmp + replace).
"""
import argparse
import datetime
import json
import os
import sys
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE.parent / 'references' / 'datasets.md'


def fetch(base):
    url = base.rstrip('/') + '/'
    req = urllib.request.Request(url, headers={'Accept': 'application/json',
                                               'User-Agent': 'pvdp-genref/1.0'})
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return json.loads(resp.read().decode('utf-8'))
    except Exception as exc:                                   # noqa: BLE001
        sys.stderr.write('catalog fetch failed: %s\n' % exc)
        raise SystemExit(1)


def ds_id(endpoint):
    parts = [p for p in endpoint.replace('/api/v1/', '').split('/') if p]
    return '.'.join(parts[:2]) if len(parts) >= 2 else endpoint


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--base', default='https://plantvirusdb.top/api/v1')
    ap.add_argument('--out', default=str(OUT))
    args = ap.parse_args(argv)
    cat = fetch(args.base)

    lines = [
        '# PVDP dataset reference',
        '',
        'Generated from the PVDP catalog (version %s) on %s. Regenerate with '
        '`python scripts/gen_reference.py --base <url>` after registry changes.'
        % (cat.get('version', '?'), datetime.date.today().isoformat()),
        '',
        'Conventions:',
        '',
    ]
    for key, value in (cat.get('conventions') or {}).items():
        lines.append('- **%s**: %s' % (key, value))
    lines += ['', 'Dataset ids are `module.name`; use them with `dataset_query()` '
                  'or `GET /api/v1/<module>/<name>`.', '']

    for module, block in (cat.get('modules') or {}).items():
        entries = block.get('datasets') or []
        datasets = [d for d in entries if d.get('type') != 'document']
        documents = [d for d in entries if d.get('type') == 'document']
        lines += ['## %s — %s' % (module, block.get('label', '')), '',
                  '%d dataset(s), %d document endpoint(s).'
                  % (len(datasets), len(documents)), '']
        for ds in datasets:
            endpoint = ds.get('endpoint', '')
            lines.append('### `%s`' % ds_id(endpoint))
            lines.append('')
            lines.append('- endpoint: `%s`' % endpoint)
            if ds.get('detail'):
                lines.append('- detail: `%s`' % ds['detail'])
            if ds.get('description'):
                lines.append('- description: %s' % ' '.join(str(ds['description']).split()))
            if ds.get('count') not in (None, ''):
                lines.append('- rows: %s' % ds['count'])
            if ds.get('pk'):
                lines.append('- primary key: `%s`' % ds['pk'])
            if ds.get('filter'):
                lines.append('- filters (`?column=value`): %s'
                             % ', '.join('`%s`' % c for c in ds['filter']))
            if ds.get('search'):
                lines.append('- search (`?q=`): %s'
                             % ', '.join('`%s`' % c for c in ds['search']))
            if ds.get('columns'):
                cols = [c for c in ds['columns'] if c]
                if cols:
                    lines.append('- columns: %s' % ', '.join('`%s`' % c for c in cols))
            lines.append('')
        for doc in documents:
            lines.append('### `%s` (document)' % ds_id(doc.get('endpoint', '')))
            lines.append('')
            lines.append('- endpoint: `%s` (raw JSON, not paginated)'
                         % doc.get('endpoint', ''))
            if doc.get('description'):
                lines.append('- description: %s' % ' '.join(str(doc['description']).split()))
            lines.append('')

    custom = cat.get('custom_endpoints') or []
    lines += ['## Handwritten endpoints', '',
              'Not paginated datasets; call them directly (or via `fetch_document`).', '']
    for item in custom:
        desc = ' '.join(str(item.get('description', '')).split())
        lines.append('- `%s %s` — %s' % (item.get('method', 'GET'),
                                        item.get('endpoint', ''),
                                        desc[:400]))
    lines.append('')

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(out.suffix + '.tmp')
    tmp.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    os.replace(tmp, out)
    print('wrote %s (%d lines, %d modules)'
          % (out, len(lines), len(cat.get('modules') or {})))


if __name__ == '__main__':
    main()
