"""Read public release metadata through gh and compare to the local repository.
No upload, push, tag, write to an existing report or query of stored credentials.
Selected evidence anchors only. No biological analysis or scanning of user files.
"""
from pathlib import Path
from datetime import datetime,timezone
import json, subprocess, argparse, hashlib, re, sys

HERE=Path(__file__).resolve().parent
PUB=HERE.parent
ROOT=PUB.parent
sys.path.insert(0,str(PUB/'pvdp-readiness-20261218'))
from literature import save
REPO='zhangwenda0518/plant_virus_db_pipeline'
BRANCH='fix/web-ai-db-connectivity'
COMP='pvdp-reporting-2026.12.18'
ANCHORS=['LICENSE','src/web/site/index.html','src/web/site/help/index.html','src/web/site/help/literature-check.html',
         'src/web/site/privacy.html','src/web/site/terms.html','src/web/site/examples/index.html','src/web/site/analyze/index.html',
         'src/web/site/release/2026-12-17-rc2/manifest.json','src/web/tools/vgv_jobs/job_privacy.py','tests/test_publication_privacy.py']


def utc():return datetime.now(timezone.utc).isoformat(timespec='seconds')

def sha(data):return hashlib.sha256(data).hexdigest()

def cmd(*args):
    p=subprocess.run(args,cwd=ROOT,capture_output=True,timeout=40)
    if p.returncode:raise RuntimeError('Metadata check failed: '+args[0]+' '+args[1])
    return p.stdout

def git(*args):return cmd('git','--no-optional-locks',*args).decode('utf-8').strip()

def api(suffix):return json.loads(cmd('gh','api','repos/'+REPO+suffix))

def refs():
    rows=api('/branches?per_page=100')
    return {v['name']:v['commit']['sha'] for v in rows if v['name'] in {'main',BRANCH}}


def revision(value):
    if not re.fullmatch('[a-f0-9]{40}',value):raise ValueError('Expected a full Git commit')
    a,b=map(int,git('rev-list','--left-right','--count',value+'...HEAD').split())
    return dict(commit=value,date=git('show','--no-patch','-s','--format=%cI',value),
                exclusive_to_ref=a,exclusive_to_local_head=b)


def asset_summary(release):
    allowed={COMP+'.zip','SHA256SUMS.txt'};result=[]
    for item in release['assets']:
        name=item['name']
        if name not in allowed:continue
        raw=(PUB/'nar-pvdp-20261218'/name).read_bytes()
        result.append(dict(name=name,bytes=item['size'],digest=item.get('digest'),
            same_local_file=(item.get('digest')=='sha256:'+sha(raw) and item['size']==len(raw))))
    return {'tag':release['tag_name'],'target':release['target_commitish'],'draft':release['draft'],
            'prerelease':release['prerelease'],'published_at':release['published_at'],
            'assets':result,'other_assets':len(release['assets'])-len(result)}


def seen(rev):
    group=git('ls-tree','-r','--name-only',rev,'--',*ANCHORS).splitlines()
    files=set(group)
    out={}
    for name in ANCHORS:
        if name not in files:out[name]='not_in_tree';continue
        blob=cmd('git','--no-optional-locks','cat-file','blob',rev+':'+name)
        local=(ROOT/name).read_bytes()
        if local==blob:out[name]='exact'
        elif local.replace(b'\r\n',b'\n')==blob.replace(b'\r\n',b'\n'):out[name]='same_lf'
        else:out[name]='different'
    return out


def collect():
    start=utc();head=git('rev-parse','HEAD');branch=git('branch','--show-current');r=api('');ref=refs()
    if r['full_name']!=REPO or r['default_branch']!='main' or branch!=BRANCH:raise ValueError('Review branch selection')
    releases=api('/releases?per_page=100');only=[x for x in releases if x.get('tag_name')==COMP]
    comp=asset_summary(only[0]) if len(only)==1 else None
    revs={name:revision(value) for name,value in {**ref,'HEAD':head}.items()}
    anchors={name:seen(row['commit']) for name,row in revs.items()}
    count=len([n for n in cmd('git','--no-optional-locks','ls-files','-z','--','publication/').split(bytes([0])) if n])
    license_file=(ROOT/'LICENSE').read_bytes()
    if ref!=refs() or head!=git('rev-parse','HEAD'):raise ValueError('Revision moved during observation')
    return {'started_utc':start,'finished_utc':utc(),'scope':'Metadata only. Selected paths in local Git objects for observed remote tips; not a complete source tree comparison, permission review, DOI search or a release. Remote metadata uses authorized GitHub CLI read operations.',
        'repo':r['full_name'],'visibility':r.get('visibility'),'github_license_spdx':(r.get('license') or {}).get('spdx_id'),
        'local_license_heading':license_file.decode('utf-8-sig').splitlines()[0],'local_license_sha256':sha(license_file),
        'local_branch':branch,'default_branch':r['default_branch'],'revisions':revs,'selected_anchors':anchors,
        'publication_files_tracked_in_local_index':count,'report_component':comp,
        'github_release_query_page_size':100,'github_release_query_count':len(releases),
        'published_nonprereleases_observed':sum(not x['draft'] and not x['prerelease'] for x in releases),
        'study_software_version':'NOT ESTABLISHED','long_term_deposit':'NOT VERIFIED','publication':'HOLD'}


if __name__=='__main__':
    arg=argparse.ArgumentParser(description=__doc__);arg.add_argument('--out',type=Path,required=True)
    opt=arg.parse_args()
    if opt.out.exists():raise FileExistsError('Choose a new receipt')
    data=collect();save(opt.out,data)
    print('Observed',data['github_release_query_count'],'record(s); non-draft stable releases observed:',data['published_nonprereleases_observed'])
    print('Research release and deposit:',data['publication'])
