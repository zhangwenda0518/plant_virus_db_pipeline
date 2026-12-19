#!/usr/bin/env python3
"""PDB ID → Uniprot 展示名(从 15 目录 structures_index.tsv 查询)."""
import csv
from pathlib import Path

INDEX = Path(__file__).resolve().parent.parent.parent.parent / 'src/tools/uniprot_structures' / 'structures_index.tsv'

def lookup(pdb_id: str) -> str:
    pdb = pdb_id.strip().upper()
    with open(INDEX, encoding='utf-8') as f:
        for r in csv.DictReader(f, delimiter='\t'):
            if pdb in [x.strip().upper() for x in (r.get('pdb_ids') or '').split(',')]:
                return '%s %s (%s)' % (pdb, r.get('organism', ''), r.get('entry', ''))
    return pdb

if __name__ == '__main__':
    import sys
    print(lookup(sys.argv[1] if len(sys.argv) > 1 else '7XCD'))
