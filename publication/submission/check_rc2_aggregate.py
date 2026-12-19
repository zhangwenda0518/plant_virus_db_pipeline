"""Read-only RC2 publication audit. Output counts only, never individual identifiers."""
from collections import Counter
from pathlib import Path
from datetime import datetime, timezone
import json,runpy

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
DATA=ROOT/'data/site'
RC=ROOT/'src/web/site/release/2026-12-17-rc2'

def compare(left,right):
    a,b=Counter(left),Counter(right)
    shared=sum((a&b).values())
    return dict(left=len(left),right=len(right),distinct=[len(a),len(b)],
        blanks=[a[''],b['']],duplicate_excess=[len(left)-len(a),len(right)-len(b)],
        shared_occurrences=shared,unmatched_occurrences=[len(left)-shared,len(right)-shared],
        exclusive_keys=[len(a.keys()-b.keys()),len(b.keys()-a.keys())],
        shared_keys_with_different_frequency=sum(a[k]!=b[k] for k in a.keys()&b.keys()),
        equal_positions=sum(x==y for x,y in zip(left,right)),same_multiset=a==b,
        exact_unique=bool(left) and left==right and len(a)==len(left) and '' not in a)

def read_cols(p,fields):
    with p.open(encoding='utf-8-sig') as fp:
        names=next(fp).rstrip('\n').split('\t');idx=[names.index(k) for k in fields]
        for row in fp:
            cells=row.rstrip('\n').split('\t')
            if len(cells)!=len(names):raise ValueError(p.name+' inconsistent columns')
            yield tuple(cells[i] for i in idx)

def main():
    check=runpy.run_path(str(HERE.parent/'pvdp-acceptance-20261218/snapshot_review.py'))['examine']
    before=check();m=json.loads((RC/'manifest.json').read_bytes());tables={};parent=None
    for key in ('Ref','Full','Ref.nr','Ref.species_rep'):
        stem='Plant_Virus_'+key
        with (DATA/(stem+'.fasta')).open('rb') as stream:
            left=[line[1:].split(maxsplit=1)[0].decode('utf8') for line in stream if line.startswith(b'>')]
        right=[x for x, in read_cols(DATA/(stem+'.Info.tsv'),['Accession'])]
        tables[key]=compare(left,right)
        if key=='Ref':parent=left,right
    pairs=list(read_cols(DATA/'Plant_Virus_Ref.accession_map.tsv',['fasta_header','metadata_accession']))
    mapping=dict(rows=len(pairs),duplicate_pairs=len(pairs)-len(set(pairs)),
        header_vs_ref=compare([x[0] for x in pairs],parent[0]),
        accession_vs_ref=compare([x[1] for x in pairs],parent[1]))
    old=json.loads((DATA/'Plant_Virus_Ref.nr.audit.json').read_bytes())
    audit={'generated':old['generated'],'stored_vs_candidate':{k:[old[k],tables[layer]['left']] for k,layer in [('records_in','Ref'),('records_out','Ref.nr'),('species_rep_records','Ref.species_rep')]}}
    after=check()
    if before['receipt_sha256']!=after['receipt_sha256']:raise ValueError('receipt changed')
    holds=[k for k,t in tables.items() if not t['exact_unique']]
    if len(pairs)!=len(parent[0]) or not all(mapping[k]['same_multiset'] for k in ('header_vs_ref','accession_vs_ref')):holds.append('mapping')
    if any(x!=y for x,y in audit['stored_vs_candidate'].values()):holds.append('previous_audit')
    result=dict(edition=m['edition'],utc=datetime.now(timezone.utc).isoformat(),receipt=after['receipt_sha256'],
        integrity={k:after[k] for k in ('frozen_files_rechecked','numeric_fields_matched','stamp_fields_matched')},
        scope='Exact text IDs, left=header token, right=metadata Accession. Mapping: left=map column, right=RC2 column. No sequence content comparison, repair, or row-level exports.',
        tables=tables,mapping=mapping,audit=audit,recomputed_holds=holds,recorded_holds=after['open_issues'],
        decision='HOLD' if holds or after['open_issues'] else 'REVIEW')
    out=HERE/('RC2-aggregate-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'.json')
    with out.open('x',encoding='utf8') as fp:json.dump(result,fp,ensure_ascii=False,indent=2)
    print(out.name);print(json.dumps([tables['Ref'],tables['Full'],mapping,audit,holds]))

if __name__=='__main__':main()
