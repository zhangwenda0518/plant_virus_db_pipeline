"""Offline acceptance of a fresh, empty visitor task panel with session-only cookies.

The production JS digest is checked against the local LF version. An intercepted
browser uses an isolated Flask test client with an empty task store. No ports,
production credentials, scientific tools, live history or real task identifiers.
"""
from pathlib import Path
import argparse,hashlib,json,os,sys,tempfile
from unittest.mock import patch
from flask import Flask
from playwright.sync_api import sync_playwright
from public_walk import clock,store

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
SYNTH='https://visitor.invalid'
LIST='/task-center/api/jobs?limit=200'
JS='/lib/tasks.js'


def sha(b):return hashlib.sha256(b).hexdigest()


def receipt(name):return json.loads((HERE/name).read_bytes())


def check_sources():
    script=(ROOT/'src/web/site/lib/tasks.js').read_bytes().replace(b'\r\n',b'\n')
    observed={r['tasks_script_sha256'] for r in receipt('automatic-visit.json')['visits'] if r.get('tasks_script_loaded')}
    if observed!={sha(script)}:raise ValueError('Task panel JS changed')
    evidence={r['path']:r for r in receipt('privacy-preflight-anchored.json')['rows']}
    for n in ['src/web/tools/pvdb_sso.py','src/web/tools/vgv_jobs/task_center.py','src/web/tools/pvdb_jobs.py']:
        if evidence[n]['local_sha256']!=sha((ROOT/n).read_bytes()):raise ValueError('Recheck local privacy sources')
    return script


def observe(browser,server,script):
    ctx=browser.new_context(service_workers='block');p=ctx.new_page();calls=[];blocked=[]
    headers=[]
    def route(r):
        url=r.request.url
        if r.request.method=='GET' and url==SYNTH+'/':
            return r.fulfill(status=200,body='<!doctype html><html><body><main>Reading page</main><script src="'+JS+'"></script></body></html>',content_type='text/html; charset=utf-8')
        if r.request.method=='GET' and url==SYNTH+JS:
            return r.fulfill(status=200,body=script,content_type='text/javascript; charset=utf-8')
        if r.request.method=='GET' and url==SYNTH+LIST:
            response=server.get(LIST,base_url=SYNTH)
            obj=response.get_json()
            if not (response.status_code==200 and obj['ok'] and obj['jobs']==[] and obj['count']==0):raise ValueError('Fixture was not empty')
            calls.append(True)
            # The same isolated test client receives the follow-up. No browser credential is read or replayed.
            header=response.headers.get('Set-Cookie') or ''
            headers.append({'issued':bool(header),'session_only':bool(header) and not any(k in header.lower() for k in ['max-age=','expires=']),
                            'private_no_store':response.headers.get('Cache-Control')=='private, no-store',
                            'vary_cookie':'Cookie' in response.headers.get('Vary',''),'referrer':response.headers.get('Referrer-Policy')})
            return r.fulfill(status=200,body=response.data,headers=dict(response.headers))
        blocked.append(True);return r.abort()
    ctx.route('**/*',route)
    try:
        if ctx.cookies(SYNTH):raise ValueError('Not empty')
        states=[]
        for turn in range(2):
            with p.expect_response(lambda r:r.url==SYNTH+LIST,timeout=6000):
                p.goto(SYNTH+'/',wait_until='load',timeout=10000)
            p.wait_for_load_state('networkidle',timeout=8000)
            states.append([{'secure':c['secure'],'http_only':c['httpOnly'],'session':c['expires']<0,
                            'samesite':c['sameSite']} for c in ctx.cookies(SYNTH)])
        good=(len(calls)==2 and headers[0]['session_only'] and not headers[1]['issued']
            and all(x['private_no_store'] and x['vary_cookie'] and x['referrer']=='no-referrer' for x in headers)
            and all(len(a)==1 and a[0]['secure'] and a[0]['http_only'] and a[0]['session'] and a[0]['samesite']=='Lax' for a in states))
        return dict(requests=len(calls),blocked_other=len(blocked),headers=headers,observed=states,session_defaults='PASS' if good else 'REVIEW')
    finally:ctx.close()


def main():
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--out',type=Path,required=True);opts=ap.parse_args()
    if opts.out.exists():raise FileExistsError('Retain existing evidence')
    script=check_sources();document={'scope':'Offline only. Same task-panel JS after LF normalization, local revised Flask task-center code, fresh test client and new browser per engine. Test client maintains its own session; not a browser cookie round-trip or retention test. No other applications, login, proxy or deployment verified.',
            'start':clock(),'dock_lf_sha256':sha(script),'results':[]}
    sys.path[:0]=[str(ROOT/'src/web/tools/vgv_jobs'),str(ROOT/'src/web/tools')]
    with tempfile.TemporaryDirectory(prefix='pvdp-visitor-') as temp:
        t=Path(temp)
        with patch.dict(os.environ,{'PVDB_JOB_REGISTRY':str(t/'temporary.sqlite'),'PVDB_SSO_REVOCATIONS':str(t/'revocations.json'),
                                    'PVDB_SSO_SECRET':'local-test-only'}):
            import task_center,pvdb_jobs,pvdb_sso
            for module,rel in [(task_center,'vgv_jobs/task_center.py'),(pvdb_sso,'pvdb_sso.py'),(pvdb_jobs,'pvdb_jobs.py')]:
                if Path(module.__file__).resolve()!=ROOT/'src/web/tools'/rel:raise ValueError('Check module imports')
            app=Flask('anonymous_session_acceptance');app.config.update(TESTING=True)
            app.register_blueprint(task_center.make_task_center_blueprint({}))
            with sync_playwright() as pw:
                for name,engine,options in [('Chrome',pw.chromium,{'channel':'chrome'}),('Edge',pw.chromium,{'channel':'msedge'}),('Firefox',pw.firefox,{})]:
                    browser=engine.launch(headless=True,**options)
                    try:
                        row=observe(browser,app.test_client(),script);row.update(browser=name,version=browser.version)
                        print(name,row['session_defaults'],flush=True);document['results'].append(row)
                    finally:browser.close()
    document['end']=clock();store(opts.out,document)
    if any(r['session_defaults']!='PASS' for r in document['results']):raise SystemExit(1)


if __name__=='__main__':main()
