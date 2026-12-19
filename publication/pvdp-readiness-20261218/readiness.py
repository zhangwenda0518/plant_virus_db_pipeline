"""Read-only metadata checks from the project root. No computation service, user input or job APIs.

Use --public for a small, fixed list of publicly documented page and manifest URLs.
Only aggregate counts from the existing study coordinators are copied to the report.
"""
from pathlib import Path
from collections import Counter
from datetime import datetime, timezone
from urllib.parse import urlsplit
import argparse, hashlib, json, re, subprocess, sys
from verify import verify
from literature import save

HERE=Path(__file__).resolve().parent
PUB=HERE.parent
ROOT=PUB.parent
D=ROOT/'src/web/site'
SITE='https://39.106.101.94'
REPO='zhangwenda0518/plant_virus_db_pipeline'
ED='2026-12-17-rc2'
TARGETS=('data/Plant_Virus_Ref.nonplant.tsv','data/Plant_Virus_proteins_rep.faa','downloads/auto_full_list_docs.zip')
PAGES=('/','/help/','/help/api.html','/help/implementation.html','/help/output-formats.html',
       '/help/parameter-wiki.html','/help/literature.html','/help/agent-privacy.html','/help/mcp.html',
       '/help/saved-result.html','/help/qa-study.html','/examples/','/analyze/','/privacy.html',
       '/terms.html','/tools/evolution/','/ncbisub/','/download.html','/help/releases.html')


def utc():return datetime.now(timezone.utc).isoformat(timespec='seconds')

def sha(b):return hashlib.sha256(b).hexdigest()

def digest(path):
    h=hashlib.sha256()
    with path.open('rb') as f:
        for b in iter(lambda:f.read(1024*1024),b''):h.update(b)
    return h.hexdigest()


def artifact(parent, key, info):
    path=(parent/key).resolve()
    if parent.resolve() not in path.parents or not path.is_file():return False
    return info['bytes']==path.stat().st_size and info['sha256']==digest(path)


def load(path):return json.loads(path.read_bytes())


def read_catalogue(catalogue):
    items=[v for card in catalogue['resources'] for v in card['files']]
    by_url={r['href'].lstrip('/'):r for r in items}
    return {'cards':len(catalogue['resources']), 'file_links':len(items), 'unique_links':len(by_url),
            'by_status':dict(Counter(v.get('status','not_recorded') for v in items)),
            'verified_at':catalogue.get('verified_at'),'generated':catalogue.get('generated')},by_url


def study_counts():
    ds=PUB/'webserver-study';ev=PUB/'webserver-evaluation';p2=PUB/'nar-pvdp-20261218'
    def run(app, *args):
        res=subprocess.run([sys.executable,'-B',str(app),*map(str,args)],cwd=ROOT,capture_output=True,timeout=120)
        if res.returncode:raise RuntimeError('Coordinator check failed; consult the protected workspace.')
        return json.loads(res.stdout)
    out={}
    for folder in ('private-pilot','private-pilot-v2'):
        data=run(ds/'study.py','status',ds/folder)
        out[data['version']]={k:data[k] for k in ('participant_allocations','participant_returns',
             'primary_expert_returns','primary_experts_expected','adjudication_file_present')}
    a=run(ev/'reader_score.py',ev/'private-reader-returns')
    out['A1']={k:a[k] for k in ('blocks','paired_blocks','incomplete')}
    a=run(p2/'collect.py','status');out['A2']={k:a[k] for k in ('complete_pairs','unmatched')}
    out['note']='Versions are separate. Counts are validated files only, not recruited people or quality scores.'
    return out


def local():
    rc=D/'release'/ED;man=load(rc/'manifest.json')
    if man['edition']!=ED:raise ValueError('Unexpected candidate edition')
    receipts={}
    for x in (rc/'SHA256SUMS.txt').read_text(encoding='utf-8-sig').splitlines():
        h,k=x.split()
        if k not in ('manifest.json','counts.tsv'):raise ValueError('Unexpected release receipt')
        receipts[k]=h==digest(rc/k)
    drift=[k for k,v in man['files'].items() if not artifact(D/'data',k,v)]
    approved=bool(set(receipts)=={'manifest.json','counts.tsv'} and all(receipts.values()))
    candidate=dict(edition=ED,manifest_sha256=digest(rc/'manifest.json'),receipts_ok=approved,
        frozen_source_files=len(man['files']),missing_or_changed=drift,
        recorded_exceptions=man['exclusions'],saved_table_counts={k:{f:v[f] for f in ('headers','rows','ordered_unique_id_match')} for k,v in man['tables'].items()},
        decision='HOLD' if drift or not approved or man['exclusions'] else 'REVIEW_REQUIRED',
        scope='Receipt and byte comparison only. Identifier matching is reported from the frozen record, not recalculated.')
    sample=D/'examples';assets=load(sample/'manifest.json')
    mismatches=sum(not artifact(sample,k,v) for k,v in assets['files'].items())
    example=dict(data_version=assets['data_version'],engine_version=assets['engine_version'],
                 fixed_timestamp=assets['generated_at'],manifest_sha256=digest(sample/'manifest.json'),
                 archived_files=len(assets['files']),content_mismatches=mismatches,
                 scope='Saved public example files only; not a performance or scientific validation.')
    summary,entries=read_catalogue(load(D/'data/download_manifest.json'))
    exceptions=[]
    for k in TARGETS:
        v=entries.get(k,{})
        p=D/k
        exceptions.append(dict(path=k,present=p.is_file(),local_catalogue_match=p.is_file() and artifact(D,k,{'bytes':v.get('size_bytes'),'sha256':v.get('sha256')}),
            part_of_rc2=p.name in man['files'],redistribution_clearance='not established'))
    sys.path.insert(0,str(ROOT/'scripts'))
    import public_clients
    inputs={name:(D/name).read_bytes() for name in public_clients.PATHS}
    packages=public_clients.analyse(inputs)
    import zipfile,io
    with zipfile.ZipFile(io.BytesIO(inputs[public_clients.PATHS[2]])) as z:
        skills=['skills/'+k+'/SKILL.md' for k in packages['skills']]
        different=sum(not (ROOT/k).is_file() or z.read(k)!=(ROOT/k).read_bytes() for k in skills)
    clients=dict(public_manifest_matches=packages==load(D/public_clients.RECEIPT),
                 local_download_declarations=packages['tool_count'],
                 packaged_skill_count=len(skills),skill_documents_different_from_worktree=different,
                 scope='Printed package declarations and checksums only; not hosted or authenticated use.')
    rec,_,_=verify(catalogue=ROOT/'src/knowledge/literature_tracker/data/papers.json')
    return dict(candidate=candidate,example=example,local_catalogue=summary,download_review=exceptions,
                clients=clients,study_returns=study_counts(),bibliography=dict(n=rec['n'],source_digest_and_selection_match=True))


def public():
    import requests
    from bs4 import BeautifulSoup as Soup
    observed=[]
    def get(url):
        # No credentials, account state or job links. Only controlled public metadata addresses.
        site=url.startswith('/')
        dest=SITE+url if site else url
        ref={'url':url,'utc':utc()};observed.append(ref)
        try:
            with requests.get(dest,allow_redirects=False,timeout=(6,15),stream=True,headers={'User-Agent':'PVDP-document-review/1.0'}) as res:
                ref['http']=res.status_code
                if res.status_code!=200:return None
                b=b''
                for chunk in res.iter_content(65536):
                    b+=chunk
                    if len(b)>2_000_000:raise ValueError('Public document exceeds expected size')
                if site and url!='/ncbisub/':
                    p=D/(url.strip('/')+('/index.html' if url.endswith('/') and url!='/' else 'index.html' if url=='/' else ''))
                    ref['sha256']=sha(b)
                    ref['matches_local_ignoring_line_endings']=p.is_file() and b.replace(b'\r\n',b'\n')==p.read_bytes().replace(b'\r\n',b'\n')
                return b
        except (requests.RequestException, ValueError) as exc:ref['error']=type(exc).__name__
    report={'origin':SITE,'requests':observed,'scope':'Known public documents only. No job API, login, task submission, directory enumeration or deployment.'}
    for url in PAGES:
        b=get(url)
        if not b:continue
        s=Soup(b.decode('utf-8-sig'),'html.parser')
        if url=='/ncbisub/':report['required_submitter_email_fields']=len(s.select('input[type=email][required]'))
        if url=='/tools/evolution/':report['guest_public_statements']=b.count(b'Guest jobs are public')
        if url=='/help/':
            report['help_example_links']=[a['href'] for a in s.select('#examples a[href]') if (a['href'].startswith('/help/') or a['href']=='/examples/') and not urlsplit(a['href']).query]
        if url=='/help/api.html':
            report['old_directory_links']=sum(bool(s.select('a[href="'+link+'"]')) for link in ('/data/','/reference/data/'))
            doc=b.decode().split('id="mcp"',1)[-1].split('id="skills"',1)[0]
            report['mcp_counts_mentioned_in_section']=sorted(set(re.findall(r'\b(\d+) tools\b',doc)))
    for url in ('/examples/manifest.json','/help/client-manifest.json','/release/'+ED+'/manifest.json','/data/download_manifest.json'):
        b=get(url)
        if not b:continue
        try:obj=json.loads(b)
        except ValueError:observed[-1]['json']='invalid';continue
        if url=='/examples/manifest.json':report['example_manifest_files']=len(obj['files'])
        if url=='/help/client-manifest.json':report['local_connector_tool_count']=obj.get('tool_count')
        if url=='/data/download_manifest.json':
            summary,entries=read_catalogue(obj);report['catalogue']=summary
            report['download_review']={k:entries.get(k,{}).get('status','unlisted') for k in TARGETS}
    b=get('https://api.github.com/repos/'+REPO+'/releases?per_page=10')
    if b:
        releases=json.loads(b)
        if isinstance(releases,list):report['most_recent_public_release_tags']=[r['tag_name'] for r in releases if not r['draft']][:10]
    return report


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--public',action='store_true');p.add_argument('--output',required=True,type=Path)
    a=p.parse_args()
    if a.output.exists():raise FileExistsError('Use a new dated path')
    result={'started_utc':utc(),'local':local()}
    if a.public:result['live']=public()
    result['finished_utc']=utc()
    save(a.output,result)
    print('Snapshot:',result['local']['candidate']['decision'], 'Archived files:',result['local']['example']['archived_files'])
    if a.public:print('Public documents:',dict(Counter(str(r.get('http','error')) for r in result['live']['requests'])))
