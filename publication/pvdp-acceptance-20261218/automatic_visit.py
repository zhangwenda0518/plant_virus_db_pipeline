"""Observe first-party task-dock behavior in a pristine browser with no user action.

Only public reading pages, published static assets, anonymous identity status and
the automatic history call for the same fresh visitor are allowed. No job lookup,
input, uploads, API credentials, cookie values or user records are retained.
"""
from pathlib import Path
from urllib.parse import urlsplit
import argparse,hashlib,re
from playwright.sync_api import sync_playwright
from public_walk import HOME,READER,clock,store
from visitor_check import ASSETS,HISTORY,state

VISIT=('/','/help/','/examples/',READER)
MORE=('/lib/tasks.js','/examples/output/end_to_end/blocks.json')


def observe(browser,path):
    ctx=browser.new_context(viewport={'width':1366,'height':810},locale='en-US',service_workers='block')
    page=ctx.new_page();page.set_default_timeout(15000);calls=[];record={};omitted=[]
    if state(ctx):raise ValueError('Fresh context required')
    def safe(route):
        request=route.request;u=urlsplit(request.url)
        if request.method=='GET' and request.url.startswith(HOME+'/'):
            if request.resource_type=='document' and u.path==path:return route.continue_()
            if u.path in ASSETS or u.path in MORE:return route.continue_()
            if u.path==HISTORY and u.query in ('','limit=200'):return route.continue_()
            if request.resource_type in ('stylesheet','font') and u.path.startswith(('/lib/','/help/','/css/')):return route.continue_()
        omitted.append('outside' if not request.url.startswith(HOME+'/') else 'other');return route.abort()
    def response(res):
        if not res.url.startswith(HOME+'/'):return
        p=urlsplit(res.url).path
        if p in (HISTORY,'/lib/tasks.js','/account/whoami',path):calls.append((p,res))
    ctx.route('**/*',safe);page.on('response',response)
    try:
        first=page.goto(HOME+path,wait_until='load',timeout=30000)
        # Idle time includes the scheduled initial refresh, not subsequent polling.
        page.wait_for_load_state('networkidle',timeout=17000)
        record={'path':path,'utc':clock(),'http':first.status if first else 0,
                'same_url':page.url==HOME+path,'user_actions':0,'cookie_attributes':state(ctx),
                'history_responses':[],'observed_set_cookie_sources':[],
                'visible_cookie_controls':page.locator('[aria-modal=true]:visible,[role=dialog]:visible,dialog[open]:visible,[id*=cookie i]:visible,[class*=cookie i]:visible').filter(has_text=re.compile('cookie|consent|同意',re.I)).count(),
                'tasks_script_loaded':False,'other_origin_requests_blocked':omitted.count('outside'),
                'other_same_origin_requests_blocked':omitted.count('other')}
        for p,res in calls:
            if res.header_value('set-cookie') is not None:record['observed_set_cookie_sources'].append(p)
            if p=='/lib/tasks.js':
                record['tasks_script_loaded']=res.status==200
                record['tasks_script_sha256']=hashlib.sha256(res.body()).hexdigest()
            if p==HISTORY:
                d=res.json() if res.status==200 and 'application/json' in res.headers.get('content-type','') else {}
                record['history_responses'].append({'http':res.status,
                    'empty':isinstance(d,dict) and d.get('ok') is True and d.get('jobs')==[] and d.get('count')==0,
                    'cache':res.headers.get('cache-control'),'vary_cookie':'cookie' in res.headers.get('vary','').lower()})
        record['persisted_before_input']=any(not x['session'] for x in record['cookie_attributes'])
        return record
    finally:ctx.close()


def main():
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--out',type=Path,required=True);args=ap.parse_args()
    if args.out.exists():raise FileExistsError('Choose a new file')
    doc={'start':clock(),'origin':HOME,'scope':'Separate new browser context per public page, initial load through first network-idle period. No click, form, login or pre-set consent. Essential same-site scripts including task dock only. No cookie names, values or job identifiers saved. Other requests blocked; no assertion about third parties, behavior after this interval, or presence of all possible consent UI.','visits':[]}
    with sync_playwright() as pw:
        for name,engine,options in [('Chrome',pw.chromium,{'channel':'chrome'}),('Edge',pw.chromium,{'channel':'msedge'}),('Firefox',pw.firefox,{})]:
            browser=engine.launch(headless=True,**options)
            try:
                for path in VISIT:
                    row=observe(browser,path);row.update(browser=name,version=browser.version);doc['visits'].append(row)
                    print(name,path,'history',len(row['history_responses']),'persistent',row['persisted_before_input'],flush=True)
            finally:browser.close()
    doc['end']=clock();doc['outcome']='HOLD' if any(r['persisted_before_input'] for r in doc['visits']) else 'NO PERSISTENCE OBSERVED IN SCOPE'
    store(args.out,doc)
    if doc['outcome']=='HOLD':raise SystemExit(1)


if __name__=='__main__':main()
