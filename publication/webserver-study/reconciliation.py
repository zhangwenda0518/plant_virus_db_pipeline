"""Aggregate record accounting. Never export source keys or rewrite the edition."""
from collections import Counter
import json


def differences(left,right):
    a,b=Counter(left),Counter(right)
    extra=(a-b).total();missing=(b-a).total()
    copies=[len(x)-len(c) for x,c in ((left,a),(right,b))]
    blanks=a['']+b['']
    if extra or missing:status='Unequal inventories'
    elif blanks or any(copies) or not left:status='Invalid keys'
    elif left!=right:status='Order only'
    else:status='Aligned'
    return dict(header_excess=extra,metadata_excess=missing,repeat_headers=copies[0],
                repeat_rows=copies[1],blanks=blanks,classification=status)


def aggregate(data,layer):
    stem='Plant_Virus_'+layer
    with (data/(stem+'.fasta')).open('rb') as f:
        left=[line[1:].split(maxsplit=1)[0].decode('utf8') for line in f if line.startswith(b'>')]
    with (data/(stem+'.Info.tsv')).open(encoding='utf-8-sig') as f:
        idx=next(f).rstrip('\n').split('\t').index('Accession')
        right=[line.rstrip('\n').split('\t')[idx] for line in f]
    return differences(left,right)


def exceptions(m,data):
    numbers=(data.parent/'numbers.html').read_text(encoding='utf8')
    download=(data.parent/'download.html').read_text(encoding='utf8')
    if 'id="unpaired"' not in numbers or download.count('href="/numbers.html#unpaired"')<2:
        raise ValueError('Missing correspondence notices')
    s='\n## Record accounting · aggregate only\n\n'
    s+='| Layer | Excess headers | Excess rows | Repeated headers | Repeated rows | Blank keys | Classification |\n'
    s+='|---|---:|---:|---:|---:|---:|---|\n'
    for layer,t in m['tables'].items():
        d=aggregate(data,layer)
        if d['header_excess']-d['metadata_excess']!=t['headers']-t['rows'] or (
                (d['classification']=='Aligned')!=t['ordered_unique_id_match']):
            raise ValueError('Inventory changed: '+layer)
        h=d['header_excess'];r=d['metadata_excess']
        if layer in ('Ref','Full'):
            label='Parent' if layer=='Ref' else 'Full archive'
            expected=f'{label}: {h:,} unmatched headers and {r:,} unmatched metadata rows.'
            card=f'each file has {h:,} unmatched entries.' if layer=='Ref' else expected
            if expected not in numbers or card not in download or (layer=='Ref' and h!=r):
                raise ValueError('Unmatched totals on public pages: '+layer)
            if layer=='Full' and d['repeat_rows']!=1:
                raise ValueError('Repeated metadata notice has changed')
        s+='| '+layer+' | '+' | '.join(str(v) for v in d.values())+' |\n'
    s+='\nExcess counts use exact identifiers with multiplicity, independent of order. Repeated counts are occurrences beyond the first, not additional discrepancies. No identifiers are published.\n'
    prior=json.loads((data/'Plant_Virus_Ref.nr.audit.json').read_text(encoding='utf8'))
    stamp=dict(line.split('=',1) for line in (data/'DATA_VERSION').read_text(encoding='utf8').splitlines()
               if '=' in line and not line.startswith('#'))
    ref=m['tables']['Ref']['headers'];nr=m['tables']['Ref.nr']['headers']
    rows=[('Map rows vs parent headers',m['map_rows'],ref),
          ('Audit input vs parent headers',prior['records_in'],ref),
          ('Audit output vs nr headers',prior['records_out'],nr),
          ('Stamp: CLUSTER_COUNT',int(stamp['CLUSTER_COUNT']),ref),
          ('Stamp: REF_NR_RECORDS',int(stamp['REF_NR_RECORDS']),nr),
          ('Stamp: REF_SPECIES_REP_RECORDS',int(stamp['REF_SPECIES_REP_RECORDS']),m['tables']['Ref.species_rep']['headers']),
          ('Stamp: RECORDS_PLANT vs metadata rows',int(stamp['RECORDS_PLANT']),m['tables']['Full']['rows'])]
    s+='\n## Artifact and stamp comparisons · '+m['edition']+'\n\n| Measure | Artifact or stamp | Candidate | Difference |\n|---|---:|---:|---:|\n'
    for label,old,new in rows:s+=f'| {label} | {old:,} | {new:,} | {new-old:+,} |\n'
    s+="""
## Evidence required for closure

- Ref and Full (data steward, separately): signed same-edition inventory, equal ordered unique identifiers and matching file digests. A net count difference does not identify a cause.
- Map (curator): confirm edition and one-to-one coverage against the accepted parent. A matching row count alone does not establish coverage.
- Duplicate audit (curator): document input and output identities, totals and provenance for the same edition.
- Version stamp (release lead): confirm all dependencies first. Archive the new edition separately, verify public downloads against that edition, then sign off. Never relabel a frozen edition to make totals agree.

Only aggregate inventory facts and their limitations are supported here. A passing pair is not a finding of biological validity or production availability.
"""
    return s
