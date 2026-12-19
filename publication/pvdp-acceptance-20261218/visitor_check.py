"""Read-only visitor acceptance. Fixed public pages and the current new visitor's empty history.
No login, account action, submitted work, stored browser state, job URL, external asset or secret.
Run with installed Playwright and locally available Chrome, Edge and Firefox. Use a new --out path.
"""
from pathlib import Path
from urllib.parse import urlsplit
from collections import Counter
import argparse, re
from playwright.sync_api import sync_playwright
from public_walk import HOME, clock, store

HISTORY='/task-center/api/jobs'
PAGES=('/', '/help/', '/analyze/', '/tools/evolution/', '/privacy.html', '/terms.html', '/task-center/')
# Document reading only. No scientific boot scripts or job endpoints are needed.
ASSETS=('/account/whoami','/lib/mode.js','/lib/site-nav.js','/lib/site-version.js',
        '/i18n.js','/data/i18n_vocab.json','/reference/data/site_stats.json',
        '/manifest-static.json','/favicon.svg')


def state(ctx):
    # Expose attributes only. Never log a cookie value, domain or session identifier.
    return sorted(({'secure':v['secure'],'http_only':v['httpOnly'],
            'samesite':v['sameSite'],'session':v['expires']<0}
            for v in ctx.cookies(HOME)),key=lambda v:tuple(v.values()))


def history(browser):
    ctx=browser.new_context(service_workers='block')
    try:
        if state(ctx):raise RuntimeError('Expected a fresh visitor')
        rows=[]
        for visit in ('first','same_context'):
            response=ctx.request.get(HOME+HISTORY,fail_on_status_code=False,max_redirects=0,timeout=18000)
            try:
                headers=response.headers
                rec={'visit':visit,'utc':clock(),'http':response.status,
                     'cache_control':headers.get('cache-control',''),'vary_cookie':'cookie' in headers.get('vary','').lower(),
                     'referrer_policy':headers.get('referrer-policy',''),'attributes':state(ctx),
                     'empty_success':False}
                if response.status==200 and headers.get('content-type','').split(';')[0].strip()=='application/json':
                    doc=response.json()
                    rec['empty_success']=(isinstance(doc,dict) and doc.get('ok') is True and
                        doc.get('count')==0 and doc.get('jobs')==[])
                rows.append(rec)
                if not rec['empty_success']:break
            finally:response.dispose()
        return rows
    finally:ctx.close()


def landing(browser):
    ctx=browser.new_context(viewport={'width':1366,'height':810},locale='en-US',service_workers='block')
    counts=Counter();rows=[];page=ctx.new_page();page.set_default_timeout(14000)
    def route(control):
        req=control.request;u=urlsplit(req.url)
        if req.method=='GET' and req.url.startswith(HOME+'/'):
            if req.resource_type=='document' and u.path in PAGES:return control.continue_()
            if u.path in ASSETS:return control.continue_()
            if req.resource_type in ('stylesheet','font') and u.path.startswith(('/lib/','/analyze/','/help/','/tools/evolution/','/css/')):return control.continue_()
        counts['off_origin' if not req.url.startswith(HOME+'/') else 'not_needed']+=1
        return control.abort()
    ctx.route('**/*',route)
    try:
        if state(ctx):raise RuntimeError('Expected a fresh visitor')
        for path in PAGES:
            response=page.goto(HOME+path,wait_until='load',timeout=30000)
            rec={'path':path,'utc':clock(),'status':response.status if response else 0,
                 'same_page':page.url.split('#')[0]==HOME+path}
            if not response or response.status!=200 or not rec['same_page']:
                rows.append(rec);continue
            page.evaluate('()=>new Promise(done=>requestAnimationFrame(()=>requestAnimationFrame(done)))')
            rec['main_visible']=page.locator('h1' if path=='/task-center/' else 'main').first.is_visible()
            rec['credential_fields']=page.locator('input[type=email][required]:visible,input[type=password]:visible').count()
            rec['visible_admin_markers']=page.locator('.admin-only:visible').count()
            rec['cookie_dialog_markers']=page.locator('[aria-modal=true]:visible, [role=dialog]:visible, dialog[open]:visible, [id*=cookie i]:visible, [class*=cookie i]:visible').filter(has_text=re.compile('cookie|consent|同意',re.I)).count()
            rec['cookie_attributes']=state(ctx)
            if path=='/':
                rec['task_center_card']=page.locator('a.card-hit[href="/task-center/"]').first.is_visible()
                rec['task_card_inside_admin_section']=page.locator('#adminSection.admin-only a.card-hit[href="/task-center/"]').count()==1
                rec['admin_markers_total']=page.locator('.admin-only').count()
            if path=='/task-center/':
                rec['guest_empty_state']=page.locator('.tc-empty[data-i18n^="No jobs yet"]:visible').count()==1
                rec['cache_control']=response.headers.get('cache-control','')
                rec['vary_cookie']='cookie' in response.headers.get('vary','').lower()
            if path=='/help/':rec['example_link']=page.locator('#examples a[href="/examples/"]').first.is_visible()
            if path=='/analyze/':rec['form_present']=page.locator('form#wizard').count()==1
            if path=='/tools/evolution/':rec['workbench_link']=page.locator('a[href*="/tools/evolution/app/"]:visible').count()>0
            rows.append(rec)
        return {'checks':rows,'excluded_requests':dict(counts)}
    finally:ctx.close()


def classify(views,empty):
    pages=views['checks']
    read=(tuple(r['path'] for r in pages)==PAGES and all(r['status']==200 and r['same_page'] and
          r.get('main_visible') and r.get('credential_fields')==0 and r.get('visible_admin_markers')==0
          for r in pages) and pages[0].get('admin_markers_total',0)>0
          and pages[1].get('example_link') and pages[2].get('form_present') and pages[3].get('workbench_link')
          and pages[-1].get('guest_empty_state'))
    listing=(len(empty)==2 and all(r['empty_success'] and r['vary_cookie'] and
        {'private','no-store'}<={x.strip() for x in r['cache_control'].lower().split(',')} for r in empty))
    attrs=[c for row in empty for c in row['attributes']]+[c for row in pages for c in row.get('cookie_attributes',[])]
    return {'public_shells':'PASS' if read else 'REVIEW','own_empty_listing':'PASS' if listing else 'REVIEW',
        'home_task_card_visible':pages[0].get('task_center_card') if pages else None,
        'guest_center_html_no_store':bool(pages and pages[-1].get('vary_cookie') and 'no-store' in pages[-1].get('cache_control','').lower()),
        'persistent_seen':any(not item['session'] for item in attrs),
        'full_privacy':'NOT ESTABLISHED'}


def run():
    report={'started':clock(),'origin':HOME,'scope':'Fresh, uncredentialed contexts. Visible HTML shells and own empty history only. Browser routes restrict nonessential requests. History requests use Playwright context.request, not an independent network engine. No cookie identifiers retained. Consent selectors are only a heuristic, not a compliance determination. No jobs, personal records, account flows or external storage checked.','results':[]}
    with sync_playwright() as play:
        for name,engine,kwargs in [('Chrome',play.chromium,{'channel':'chrome'}),('Edge',play.chromium,{'channel':'msedge'}),('Firefox',play.firefox,{})]:
            browser=engine.launch(headless=True,**kwargs)
            try:
                shells=landing(browser);empty=history(browser);status=classify(shells,empty)
                report['results'].append(dict(name=name,version=browser.version,visitor=shells,own_history=empty,outcome=status))
                print(name,status,flush=True)
            finally:browser.close()
    report['finished']=clock();return report


if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--out',type=Path,required=True);opts=ap.parse_args()
    if opts.out.exists():raise FileExistsError('Keep earlier observations')
    doc=run();store(opts.out,doc)
    if any(r['outcome']['public_shells']!='PASS' or r['outcome']['own_empty_listing']!='PASS' or not r['outcome']['guest_center_html_no_store'] or r['outcome']['persistent_seen'] for r in doc['results']):
        print('HOLD: further review required.');raise SystemExit(1)
