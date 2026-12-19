"""Coordinator preflight. No invitations, scoring decisions, new assignments or study writes.

Reads the existing local issued templates, key-defined order and approved return
folders, without printing filenames or responses. The aggregate receipt is not
ethics approval, consent, delivery, enrollment or evidence of scientific merit.
"""
import argparse,csv,hashlib,io,json,os,re,sys,subprocess,zipfile
from pathlib import Path
from datetime import datetime,timezone
from collections import Counter

HERE=Path(__file__).resolve().parent
PUB=HERE.parent
ROOT=PUB.parent
STUDY=PUB/'webserver-study'
PAIRS=PUB/'nar-pvdp-20261218'
READY=PUB/'pvdp-readiness-20261218'
PRIVATE=HERE/'private-coordinator'
sys.path[:0]=[str(STUDY),str(READY)]
import study
from readiness import study_counts
from literature import save


def require(ok,why):
    if not ok:raise ValueError(why)


def sha(data):return hashlib.sha256(data).hexdigest()

def utc():return datetime.now(timezone.utc).isoformat(timespec='seconds')

def guarded(p):
    require(not p.is_symlink() and p.is_file() and p.resolve().is_relative_to(ROOT),'File outside study')
    return p.read_bytes()


def ignore(p):
    return subprocess.run(['git','--no-optional-locks','check-ignore','--quiet','--',p.relative_to(ROOT).as_posix()],
                          cwd=ROOT,capture_output=True).returncode==0


def payload(blob,anchor,study_id):
    text=blob.decode('utf-8-sig')
    require(text.count(anchor)==1 and study_id in text,'Wrong study or missing data')
    i=text.index(anchor)+len(anchor)
    obj,n=json.JSONDecoder(object_pairs_hook=study.unique_object).raw_decode(text[i:])
    script=text[:i]+text[i+n:]
    require(not re.search(r'<script\s[^>]*\bsrc=|\b(fetch|XMLHttpRequest|sendBeacon|WebSocket)\s*\(|<form\b[^>]*action=',script,re.I),
            'Unexpected transport in packet shell')
    return obj,sha(script.replace(study_id,'STUDY').encode())


def balance(seq):
    expected=set(study.DESIGNS)
    return len(seq)==28 and all(set(tuple(d) for d in seq[i:i+4])==expected for i in range(0,len(seq),4))


def one_pilot(folder,edition):
    keyfile=folder/'private/key.json'
    require(ignore(keyfile),'Protected key is not ignored')
    key=json.loads(guarded(keyfile),object_pairs_hook=study.unique_object)
    require(key['version']==edition and re.fullmatch('[0-9a-f]{12}',key['study']),'Unexpected edition')
    order=key['codes'];require(all(re.fullmatch('[0-9A-F]{8}',k) for k in order),'Unexpected assignment format')
    require(balance(list(order.values())),'Allocation design drift')
    allocated=guarded(folder/'private/allocation.tsv').decode('utf-8-sig')
    table=list(csv.reader(io.StringIO(allocated),delimiter='\t'))
    require(table==[['slot','code','first_view','first_bank']]+[[str(i),code,*design] for i,(code,design) in enumerate(order.items(),1)],'Allocation mismatch')
    require({x.name for x in (folder/'participants').iterdir()}=={code+'.html' for code in order},'Participant file mismatch')
    collected=[];users=set();experts=set();banks=study.taskset()
    for slot,(code,design) in enumerate(order.items(),1):
        p=folder/'participants'/(code+'.html');raw=guarded(p)
        obj,template=payload(raw,'const config=',key['study']);users.add(template)
        require(obj=={'codes':{code:design},'banks':banks},'Participant packet does not match intended trial')
        require(ignore(p),'Unexpected tracked packet')
        collected.append((edition,'user',slot,sha(raw)))
    require(len(users)==1,'Inconsistent participant shells')
    runs=study.archives(key);source_sets=[];sides=[]
    require(set(key['reviews'])=={'R1','R2'},'Unexpected expert count')
    for slot,person in enumerate(('R1','R2'),1):
        p=folder/('Expert-'+person+'.html');raw=guarded(p)
        obj,template=payload(raw,'const pack=',key['study']);experts.add(template)
        spec=key['reviews'][person]
        require(set(obj)=={'rater','cases'} and obj['rater']==person and len(spec)==len(obj['cases'])==150,'Expert packet mismatch')
        source_sets.append({k for k,side in spec.values()});sides.append(Counter(side for k,side in spec.values()))
        require(sides[-1]=={0:75,1:75} and len(source_sets[-1])==150,'Expert block design drift')
        for case,(case_id,(item,side)) in zip(obj['cases'],spec.items(),strict=True):
            # Equality only; no inference or answer evaluation. Do not print raw texts.
            records=[run[item] for run in runs]
            require(records[0]['question']==records[1]['question'],'Archive IDs not aligned')
            expected=[{'text':records[i]['answer'],'titles':records[i]['cited_titles']} for i in (side,1-side)]
            require(case=={'case':case_id,'question':records[0]['question'],'outputs':expected},'Expert item mismatch')
        require(ignore(p),'Unexpected tracked expert packet')
        collected.append((edition,'expert',slot,sha(raw)))
    require(source_sets[0]==source_sets[1] and len(experts)==1,'Inconsistent expert shells or sets')
    returns=folder/'returns';unknown=sum(1 for p in returns.iterdir() if not p.is_file() or p.is_symlink() or p.suffix!='.json')
    require(not unknown,'Inspect unexpected item in returns folder privately')
    return {'edition':edition,'users':len(order),'balanced_blocks':7,'participant_shells':len(users),
        'primary_experts':2,'expert_shells':len(experts),'shared_cases':len(source_sets[0]),'per_side_per_reviewer':75,
        'archive_hashes_verified':len(runs),'payload_matches':len(collected),'distinct_questions_per_reviewer':150},collected


def a2_check(blob,receipt,book):
    require(sha(blob)==receipt.strip(),'A2 digest mismatch')
    with zipfile.ZipFile(io.BytesIO(blob)) as arc:
        require(sorted(arc.namelist())==['A2.md','response.tsv'] and all(0<i.file_size<=500000 for i in arc.infolist()),'Wrong A2 contents')
        require(arc.testzip() is None and arc.read('A2.md')==book,'A2 book version mismatch')
        rows=list(csv.reader(io.StringIO(arc.read('response.tsv').decode('utf-8-sig')),delimiter='\t'))
        require(rows==[['edition','pair','role','item','choice','source']]+[['A2','','',str(i),'',''] for i in range(1,9)],'A2 response template is not blank')
    return {'edition':'A2','entries':2,'reader_source_match':True,'checksum_verified':True,'blank_items':8}


def legacy_reading():
    old=PUB/'submission';source=PUB/'webserver-evaluation'
    book=guarded(source/'Reader_tasks.md');form=guarded(source/'Reader_blank.tsv')
    packet=guarded(old/'A1-reader-only.zip')
    record=json.loads(guarded(old/'study_status.json'))
    require(sha(book)==record['reader_task_sha256'],'Wrong historical reading task')
    with zipfile.ZipFile(io.BytesIO(packet)) as z:
        require(sorted(z.namelist())==['Reader_blank.tsv','Reader_tasks.md'] and all(m.file_size<500000 for m in z.infolist()),'A1 scope')
        require(z.testzip() is None and z.read('Reader_tasks.md')==book and z.read('Reader_blank.tsv')==form,'A1 contents')
    raw=list(csv.reader(io.StringIO(form.decode('utf-8-sig')),delimiter='\t'))
    require(raw==[['form','block','role','question','choice','source']]+[['A1','','',str(i),'',''] for i in range(1,9)],'A1 response not blank')
    recorded={}
    for title in ('distribution','reader_sessions'):
        f=old/'private-study'/(title+'.tsv')
        require(ignore(f),'Old log not ignored')
        rows=csv.reader(io.StringIO(guarded(f).decode('utf-8-sig')),delimiter='\t')
        next(rows);recorded[title]=sum(1 for row in rows if any(row))
    return {'edition':'A1','entries':2,'source_task_hash_match':True,'blank_items':8,
            'historical_log_nonblank_rows':recorded,'note':'Log file counts alone are not proof of past distribution or non-distribution.'}


def inspect():
    started=utc();report=[];table=[]
    for folder,edition in [('private-pilot','pilot-1'),('private-pilot-v2','pilot-2')]:
        status,files=one_pilot(STUDY/folder,edition);report.append(status);table.extend(files)
    data=guarded(PAIRS/'A2-reader-only.zip');digest=PAIRS/'private-A2/packet.sha256'
    require(ignore(digest),'A2 private folder is not ignored')
    a2=a2_check(data,guarded(digest).decode('utf8'),guarded(PAIRS/'A2.md'))
    table.append(('A2','reading-packet','common',sha(data)))
    counts=study_counts()
    require(set(counts)=={'pilot-1','pilot-2','A1','A2','note'},'Study edition drift')
    for row in report:
        ret=counts[row['edition']]
        require(ret['participant_allocations']==row['users'] and ret['primary_experts_expected']==row['primary_experts'],'Return system counts changed')
    return {'started_utc':started,'finished_utc':utc(),
        'scope':'Separate versions. Content equality, structural checks, Git exclusions, and aggregate counts only. No materials sent, tests answered, participant identified or scores disclosed. Version choice, regulatory status, independence and invitations require coordinator confirmation.',
        'pilot_checks':report,'a1':legacy_reading(),'a2':a2,'return_counts':counts,'go_live':'HUMAN CONFIRMATION REQUIRED'},table


def record_files(table,initialize=False):
    require(not PRIVATE.is_symlink() and PRIVATE.resolve().is_relative_to(HERE),'Unsafe coordinator path')
    index=PRIVATE/'frozen-packet-fingerprints.tsv'
    require(ignore(index),'First exclude research material from Git')
    inventory=study.table([['edition','role','slot','packet_sha256'],*table]).encode()
    if index.exists():require(guarded(index)==inventory,'Packet fingerprints changed; consult coordinator')
    if not initialize:return 'MATCH' if index.exists() else 'NOT YET FROZEN'
    require(not PRIVATE.exists(),'Do not reinitialize the coordinator folder')
    files={'frozen-packet-fingerprints.tsv':inventory,
       'user-log.tsv':study.table([['edition','slot','invited_utc','consent_confirmed_utc','issued_utc','returned_utc','outcome','deviation_class']]).encode(),
       'expert-log.tsv':study.table([['edition','role','independence_confirmed_utc','prior_access_declared','consent_confirmed_utc','issued_utc','returned_utc','outcome','deviation_class']]).encode(),
       'paired-log.tsv':study.table([['edition','pair','role','independence_confirmed_utc','consent_if_human_utc','issued_utc','returned_utc','run_spec_revision','outcome','deviation_class']]).encode(),
       'gate.tsv':study.table([['confirmation','decision','record_reference','confirmed_utc']]+[[k,'pending','',''] for k in ('institutional_review','coordinator','approved_information','retention_and_withdrawal','issuance_history','locked_edition','stopping_rule','expert_independence','user_eligibility','paired_reading_independence','agent_version_and_settings','reader_evidence_review')]).encode()}
    for name in files:require(ignore(PRIVATE/name),'Coordinator artifact not ignored')
    PRIVATE.mkdir(exist_ok=False)
    for name,raw in files.items():save(PRIVATE/name,raw)
    return 'BASELINE CREATED'


if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--out',type=Path,required=True)
    ap.add_argument('--init-private-log',action='store_true',help='One-time empty logs only. Fail if the destination already exists.')
    opt=ap.parse_args()
    if opt.out.exists():raise FileExistsError('Keep existing receipt')
    if opt.out.resolve().parent!=HERE:raise ValueError('Write aggregate reports inside this audit folder only')
    try:
        doc,files=inspect();doc['coordinator_inventory']=record_files(files,opt.init_private_log)
    except Exception as e:
        print('HOLD: private inspection required. No file names, identifiers or raw answers logged.',type(e).__name__)
        raise SystemExit(1) from None
    save(opt.out,doc)
    print('PASS: two separate sets of 28 user packets and two expert packets; A2: blank 8-item form. No dispatch.')
    for key,block in doc['return_counts'].items():
        if isinstance(block,dict):print(key,{k:v for k,v in block.items() if k in ('participant_returns','primary_expert_returns','complete_pairs','paired_blocks','unmatched')})
