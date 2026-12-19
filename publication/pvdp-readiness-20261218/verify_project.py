"""Run narrow documentation / privacy / reporting regression checks from the original workspace.

No jobs, actual user submissions or models are executed. Public client checks only if requested.
"""
from pathlib import Path
from datetime import datetime, timezone
import argparse, hashlib, json, re, subprocess, sys
from literature import save

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
SITE='https://39.106.101.94'
TESTS=['tests/test_publication_privacy.py','tests/test_pvdp_public_help.py','tests/test_admin_entry_visibility.py',
       'tests/test_task_ux.py','tests/test_help_implementation.py','tests/test_task_center_retention.py']
FILES=['tools/vgv_jobs/job_privacy.py','tools/vgv_jobs/store.py','tools/vgv_jobs/app.py','tools/vgv_jobs/account.py',
       'tools/vgv_jobs/admin.py','tools/vgv_jobs/task_center.py','tools/pvdb_jobs.py','tools/pvdb_sso.py',
       'tools/analyze_jobs/app.py','tools/evolution_example_archive.py','scripts/public_clients.py',
       'src/web/site/privacy.html','src/web/site/terms.html','src/web/site/examples/index.html','src/web/site/analyze/index.html','src/web/site/help/index.html',
       'src/web/site/help/api.html','src/web/site/help/implementation.html','src/web/site/help/mcp.html','src/web/site/help/agent-privacy.html',
       'src/web/site/help/literature-check.html','src/web/site/tools/evolution/index.html','src/web/site/tools/evolution/app/index.html',
       'src/db_builder/ncbi_submission/templates/index.html','src/web/site/lib/site-nav.js',*TESTS]


def now():return datetime.now(timezone.utc).isoformat(timespec='seconds')


def run(args, *, allow_hold=False):
    res=subprocess.run(args,capture_output=True,cwd=ROOT,timeout=180)
    output=(res.stdout+res.stderr).decode('utf-8',errors='replace')
    if res.returncode and not (allow_hold and res.returncode==1 and 'HOLD: pending a separate version review:' in output):
        raise RuntimeError('Test failed: '+Path(str(args[0])).name+'; inspect the test locally.')
    return res.returncode,output


def main(dest, public):
    if dest.exists():raise FileExistsError('Please keep the previous test receipt.')
    report={'scope':'Selected local tests, offline synthetic HTTP fixtures and public documentation contracts; not a deployed runtime or scientific validation.',
            'start_utc':now(),'unit_groups':{}}
    start={f:hashlib.sha256((ROOT/f).read_bytes()).hexdigest() for f in FILES}
    for f in FILES:
        if f.endswith('.py'):compile((ROOT/f).read_bytes(),f,'exec')
    run(['node','--check','src/web/site/lib/site-nav.js'])
    py=[sys.executable,'-B']
    _,msg=run(py+['-m','pytest','-q','--tb=short',*TESTS,'-k','not test_retention and not test_analyze_app and not test_similarity_service'])
    report['unit_groups']['selected_web_and_privacy']=int(re.search(r'(\d+) passed',msg).group(1))
    report['out_of_scope_tests_deselected']=int(re.search(r'(\d+) deselected',msg).group(1))
    for f in ['scripts/test_publication.py','scripts/test_public_status.py','scripts/test_public_metadata.py',HERE/'test_bundle.py', HERE/'test_literature.py', HERE/'test_copy.py']:
        _,msg=run(py+[str(f)])
        if not re.search(r'\bOK\b',msg) or 'skipped=' in msg:raise RuntimeError('Unexpected skipped tests')
        report['unit_groups'][Path(f).name]=int(re.search(r'Ran (\d+) tests',msg).group(1))
    report['all_selected_passed']=sum(report['unit_groups'].values())
    client=py+['scripts/public_clients.py']
    for args,label in [(['--package-only'],'frozen_package'),([],'current_development_tree'),*([(['--origin',SITE],'public_package')] if public else [])]:
        rc,out=run(client+args,allow_hold=not args)
        report[label]={'state':'HOLD' if rc else 'PASS','checked_utc':now(),'message':out.strip()[:500]}
    if any(hashlib.sha256((ROOT/f).read_bytes()).hexdigest()!=h for f,h in start.items()):
        raise RuntimeError('An input changed during the checks; rerun against the current working tree.')
    report['files_sha256_at_check']=start
    report['finished_utc']=now()
    save(dest,report)
    print('PASS:',report['all_selected_passed'],'selected checks;',report['out_of_scope_tests_deselected'],'not run.')
    for k in ('frozen_package','public_package','current_development_tree'):
        if k in report:print(k,report[k]['state'])


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--out',type=Path,required=True)
    p.add_argument('--public',action='store_true',help='Read the public connector package and status manifest without running it.')
    args=p.parse_args();main(args.out,args.public)
