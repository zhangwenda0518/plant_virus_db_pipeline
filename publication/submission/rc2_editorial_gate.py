"""RC2 editorial gate. Recheck bytes, not biological records. Never authorizes release."""
import hashlib
import json
import os
from pathlib import Path
import runpy
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
ED = '2026-12-17-rc2'
DATA = ROOT / 'data/site'
ARCHIVE = HERE.parent / 'pvdp-acceptance-20261218'
AGG = HERE / 'RC2-aggregate-20261219T085603Z.json'
PINS = {
    AGG: 'ca0cfd93fb7aa0c030604357f1435bb4cf62bb186a3c4500ebd518be573dad9a',
    HERE/'receipts.json': 'e81210e89f0912b2e80fed08c8ae8085c84ea8c50ed46cebfbc7c555a0c50e16',
    ARCHIVE/'snapshot-preflight.json': '8832898f1cbc0c8af3a7be00a7cf27af06d5db10978f2d6161c2c016fd14b9a9',
    ROOT/'src/web/site/release'/ED/'SHA256SUMS.txt': '0ab2f762be4c8e00c7842ebd325af91a57f8ba70d5e4893043c8c6d51f835f77',
}

def require(ok, why):
    if not ok:
        raise ValueError(why)

def pin():
    for path, digest in PINS.items():
        require(not path.is_symlink() and hashlib.sha256(path.read_bytes()).hexdigest()==digest,
                'receipt changed: '+path.name)

def audit_fields(audit, totals):
    names = {'records_in':'Ref','records_out':'Ref.nr','species_rep_records':'Ref.species_rep'}
    require(all(type(audit[k]) is int and audit[k]>=0 for k in names), 'invalid historical totals')
    return {k:[audit[k],totals[v]['left']] for k,v in names.items()}

def validate_pair(t):
    sizes = [t['left'], t['right']]
    common = t['shared_occurrences']
    for key in ['distinct','duplicate_excess','unmatched_occurrences','exclusive_keys','blanks']:
        require(len(t[key])==2, 'not a two-sided summary')
    for v in sizes+[common,t['equal_positions'],t['shared_keys_with_different_frequency']]+sum(
            [t[k] for k in ['distinct','duplicate_excess','unmatched_occurrences','exclusive_keys','blanks']],[]):
        require(type(v) is int and v>=0,'bad count')
    require(t['equal_positions']<=common, 'position count exceeds overlap')
    for i,n in enumerate(sizes):
        require(t['distinct'][i]+t['duplicate_excess'][i]==n and common+t['unmatched_occurrences'][i]==n,
                'count balance failed')
        require(t['exclusive_keys'][i]<=t['unmatched_occurrences'][i] and t['blanks'][i]<=n,'invalid subset')
    shared=[a-b for a,b in zip(t['distinct'],t['exclusive_keys'])]
    require(shared[0]==shared[1] and t['shared_keys_with_different_frequency']<=shared[0]<=common,'key balance failed')
    same=sizes==[common,common]
    require(t['same_multiset'] is same,'frequency status conflict')
    exact=same and common>0 and t['equal_positions']==common and not any(t['duplicate_excess']+t['blanks'])
    require(t['exact_unique'] is exact,'order status conflict')

def reconcile(r,a,old):
    require(r['edition']==a['edition']==ED and r['receipt_sha256']==a['receipt'],'edition or digest mismatch')
    expected_scope = {'frozen_files_rechecked': 15, 'numeric_fields_matched': 29,
                      'stamp_fields_matched': 4}
    require(a['integrity'] == expected_scope and all(
        type(a['integrity'][k]) is int and type(r.get(k)) is int and r[k] == v
        for k, v in expected_scope.items()), 'verification scope changed')
    expected_receipts = {'manifest.json', 'counts.tsv'}
    require(set(a['receipt']) == expected_receipts and all(
        isinstance(d, str) and len(d) == 64 and set(d) <= set('0123456789abcdef')
        for d in a['receipt'].values()), 'invalid receipt set')
    tables=a['tables']; issues=[]
    require(set(tables) == {'Full', 'Ref', 'Ref.nr', 'Ref.species_rep'}, 'unexpected layer set')
    require(set(tables)=={row['layer'] for row in r['aggregates']} and len(r['aggregates'])==4,'layer mismatch')
    for row in r['aggregates']:
        key=row['layer'];t=tables[key];validate_pair(t)
        require([t['left'],t['right']]==[row['headers'],row['metadata_rows']] and
                t['unmatched_occurrences']==[row['excess_headers'],row['excess_rows']] and
                t['duplicate_excess']==[row['repeated_headers'],row['repeated_rows']] and
                t['exact_unique'] is row['recorded_order_unique_match'],'receipt conflict: '+key)
        if not t['exact_unique']:issues.append('inventory:'+key)
    m=a['mapping'];require(m['rows']==r['comparisons']['previous_mapping'],'map row mismatch')
    mismatch=False
    for k,side in [('header_vs_ref','left'),('accession_vs_ref','right')]:
        t=m[k];validate_pair(t)
        require(t['left']==m['rows'] and t['right']==tables['Ref'][side],'map scope mismatch')
        mismatch |= not t['same_multiset']
    if mismatch:issues.append('mapping')
    fields=audit_fields(old,tables)
    require(old['generated']==a['audit']['generated'] and fields==a['audit']['stored_vs_candidate'],'audit disagreement')
    if any(x!=y for x,y in fields.values()):issues.append('previous_audit')
    for labels in [r['open_issues'],a['recorded_holds'],['inventory:'+x if x in tables else x for x in a['recomputed_holds']]]:
        require(sorted(labels)==sorted(issues),'hold list disagreement')
    require(issues and a['decision']==r['status']=='HOLD','unexpected RC2 release claim')
    return issues

def run():
    pin()
    checker=runpy.run_path(str(ARCHIVE/'snapshot_review.py'))
    r=checker['examine'](); load=checker['load'];a=load(AGG)
    x=runpy.run_path(str(HERE/'snapshot_review.py'))['crosswalk'](ROOT,ED)
    require(not x['issues'] and x['expected_stamp_cells']==x['matching_stamp_cells']==19,'candidate fields changed')
    require(x['manifest_sha256']==r['receipt_sha256']['manifest.json'] and x['counts_sha256']==r['receipt_sha256']['counts.tsv'],'crosswalk changed')
    issues=reconcile(r,a,load(DATA/'Plant_Virus_Ref.nr.audit.json'))
    pin()
    return dict(status='HOLD',edition=ED,byte_check_utc=r['finished'],aggregate_utc=a['utc'],
                scope='Current file digests and historical aggregate receipts only. No row re-pairing or release.',
                integrity=a['integrity'],candidate_fields=x['matching_stamp_cells'],issues=issues,
                previous_audit=a['audit'],receipts=r['receipt_sha256'])

def main():
    try:
        report=run();code=1
    except Exception as exc:
        report=dict(status='ERROR',edition=ED,error=str(exc));code=2
    text=json.dumps(report,indent=2,ensure_ascii=False)+'\n'
    with tempfile.NamedTemporaryFile(dir=HERE,mode='w',encoding='utf8',delete=False) as f:
        f.write(text)
    os.replace(f.name,HERE/'RC2-editorial-status.json')
    print(text);return code

if __name__=='__main__':sys.exit(main())
