"""Independent file and aggregate receipt reconciliation. No raw record parsing or rewrites.

Use a fresh --out path below the audit folder. Returns 1 for known holds and 2
for a validation error. An unchanged frozen file can still be unfit to release.
"""
from pathlib import Path
import argparse,csv,hashlib,io,json,re,sys
from datetime import datetime,timezone

HERE=Path(__file__).resolve().parent
PUB=HERE.parent
ROOT=PUB.parent
ED='2026-12-17-rc2'
DATA=ROOT/'data/site'
RC=ROOT/'src/web/site/release'/ED
sys.path.insert(0,str(PUB/'pvdp-readiness-20261218'))
from literature import save


def check(condition,message):
    if not condition:raise ValueError(message)


def object_unique(pairs):
    obj=dict(pairs);check(len(pairs)==len(obj),'Duplicate JSON fields');return obj


def load(path):return json.loads(path.read_bytes(),object_pairs_hook=object_unique)

def utc():return datetime.now(timezone.utc).isoformat(timespec='seconds')

def fingerprint(p):
    st=p.stat()
    with p.open('rb') as f:digest=hashlib.file_digest(f,'sha256').hexdigest()
    st2=p.stat();check((st.st_size,st.st_mtime_ns)==(st2.st_size,st2.st_mtime_ns),'File changed during digest')
    return dict(bytes=st.st_size,sha256=digest)


def summaries(raw,manifest):
    items=csv.reader(io.StringIO(raw.decode('utf-8-sig')),delimiter='\t')
    check(next(items)==['edition','layer','unit','value'],'Counts schema mismatch')
    recorded={}
    for ed,layer,unit,value in items:
        k=layer,unit
        check(ed==ED and k not in recorded and re.fullmatch('[0-9]+',value),'Ambiguous count field')
        recorded[k]=int(value)
    selected={(name,k):v for name,vals in manifest['tables'].items() for k,v in vals.items() if type(v) is int}
    selected.update({('coverage',k):v for k,v in manifest['coverage'].items() if type(v) is int})
    selected.update({('evidence',k):v for k,v in manifest['evidence'].items() if type(v) is int})
    selected.update({('evidence.status',k):v for k,v in manifest['evidence']['by_status'].items()})
    check(recorded==selected,'Counts rows differ from manifest')
    return len(recorded)


def account(man,history,old):
    layers=man['tables'];out=[];holds=[]
    check(set(layers)==set(history)=={'Full','Ref','Ref.nr','Ref.species_rep'},'Layer mismatch')
    for k,v in layers.items():
        stats=history[k];h,m=v['headers'],v['rows'];a,b=stats['header_excess'],stats['metadata_excess']
        check(all(type(x) is int and x>=0 for x in (h,m,a,b,stats['repeat_headers'],stats['repeat_rows'],stats['blanks'])), 'Invalid saved totals')
        check(h-a==m-b and 0<=h-a<=min(h,m),'Unexplained aggregate difference')
        agreed=v['ordered_unique_id_match']
        check(type(agreed) is bool and (not agreed or not any([a,b,stats['repeat_headers'],stats['repeat_rows'],stats['blanks']])), 'Contradictory aggregate receipt')
        out.append({'layer':k,'headers':h,'metadata_rows':m,'net_difference':h-m,'excess_headers':a,
                    'excess_rows':b,'repeated_headers':stats['repeat_headers'],'repeated_rows':stats['repeat_rows'],
                    'recorded_order_unique_match':agreed,'shared_occurrences_by_subtraction':h-a})
        if not agreed:holds.append('inventory:'+k)
    comparison={'previous_mapping':man['map_rows'],'parent_count':layers['Ref']['headers'],
                'previous_audit_input':old['records_in'],'previous_audit_output':old['records_out'],
                'candidate_output':layers['Ref.nr']['headers']}
    if comparison['previous_mapping']!=comparison['parent_count']:holds.append('mapping')
    if (comparison['previous_audit_input'],comparison['previous_audit_output'])!=(comparison['parent_count'],comparison['candidate_output']):holds.append('previous_audit')
    return out,comparison,holds


def examine():
    started=utc();sums={}
    for row in (RC/'SHA256SUMS.txt').read_text(encoding='utf-8-sig').splitlines():
        digest,name=row.split();check(name not in sums and name in {'manifest.json','counts.tsv'},'Unexpected release receipt')
        check(digest==fingerprint(RC/name)['sha256'],'Release receipt mismatch');sums[name]=digest
    check(set(sums)=={'manifest.json','counts.tsv'},'Missing receipt')
    man=load(RC/'manifest.json');prior=load(PUB/'submission/receipts.json')['inventory']
    earlier=load(HERE/'snapshot-preflight.json')['local']['candidate']
    check(ED==man['edition']==prior['edition']==earlier['edition'] and sums['manifest.json']==earlier['manifest_sha256'],'Edition mismatch')
    check(earlier['recorded_exceptions']==prior['reported_exceptions']==man['exclusions'],'Exception receipt mismatch')
    check(earlier['frozen_source_files']==len(man['files'])==prior['source_files']==15,'Inventory count drift')
    start_meta=[];total=0
    for name,receipt in man['files'].items():
        p=DATA/name
        check(not p.is_symlink() and p.resolve().parent==DATA.resolve() and p.name==name,'Unexpected source path')
        meta=p.stat();start_meta.append((p,meta.st_size,meta.st_mtime_ns))
        check(fingerprint(p)==receipt,'Frozen source changed')
        total+=receipt['bytes']
    n=summaries((RC/'counts.tsv').read_bytes(),man)
    old=load(DATA/'Plant_Virus_Ref.nr.audit.json')
    rows,comparison,holds=account(man,prior['current_correspondence'],old)
    expected={'inventory:Full':'Full: exact ordered identifier check failed',
              'inventory:Ref':'Ref: exact ordered identifier check failed',
              'mapping':'Prior accession map: different number of rows from parent',
              'previous_audit':'Prior duplicate audit: different input/output counts'}
    check(sorted(expected[k] for k in holds)==sorted(man['exclusions']),'Hold summaries changed')
    meta=(DATA/'DATA_VERSION').read_text(encoding='utf-8-sig')
    check(prior['current_stamp_sha256']==man['files']['DATA_VERSION']['sha256'],'Version file receipt changed')
    fields={'CLUSTER_COUNT':('Ref','headers'),'RECORDS_PLANT':('Full','rows'),'REF_NR_RECORDS':('Ref.nr','headers'),
            'REF_SPECIES_REP_RECORDS':('Ref.species_rep','headers')}
    for key,(layer,unit) in fields.items():
        check(re.findall('^'+key+r'=([0-9]+)$',meta,re.M)==[str(man['tables'][layer][unit])],'Stamp mismatch')
    check(all((p.stat().st_size,p.stat().st_mtime_ns)==(size,date) for p,size,date in start_meta),'Concurrent change')
    check(all(fingerprint(RC/path)['sha256']==digest for path,digest in sums.items()),'Receipt changed during audit')
    return {'started':started,'finished':utc(),'scope':'Aggregate editorial audit only. SHA-256 of 15 source files, exact TSV vs manifest, four stamp fields and arithmetic consistency of existing saved accounting. No new identifier pairing, analysis, source repair or release. Repeated records are not additional excesses. Shared occurrences are not unique records.',
            'edition':ED,'receipt_sha256':sums,'previous_record_sha256':fingerprint(PUB/'submission/receipts.json')['sha256'],
            'frozen_files_rechecked':len(start_meta),'byte_total':total,'numeric_fields_matched':n,'stamp_fields_matched':len(fields),
            'prior_stamp':man['previous_pipeline_stamp'],'aggregates':rows,'comparisons':comparison,
            'open_issues':holds,'status':'HOLD' if holds else 'HUMAN REVIEW REQUIRED'}


if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--out',type=Path,required=True);args=ap.parse_args()
    if args.out.exists() or args.out.resolve().parent!=HERE:raise ValueError('Use a new report path in the acceptance folder')
    try:result=examine()
    except (OSError,ValueError,KeyError) as e:
        print('Validation failed:',type(e).__name__,str(e)[:120]);raise SystemExit(2) from None
    save(args.out,result)
    print('Matched',result['frozen_files_rechecked'],'frozen files,',result['numeric_fields_matched'],'numeric fields and',result['stamp_fields_matched'],'version fields.')
    print(result['status'],len(result['open_issues']),'unresolved release issues.')
    if result['open_issues']:raise SystemExit(1)
