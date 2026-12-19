"""Second-pass keyboard and file-identity tests, not a scientific or live job test.

Check only published, static documentation and author example file checksums.
Prevent actual navigation on both rendered pages during Enter-key tests. An
isolated display fixture never opens a real result URL. Offline negative tests
serve a copy of the help fragment with no connection to any upstream system.
"""
from pathlib import Path
from urllib.parse import urlsplit
import argparse,json,requests
from playwright.sync_api import sync_playwright
from bs4 import BeautifulSoup
import public_walk as pw

ROOT=pw.DOCS
PUB='/examples/output/end_to_end/'
GUIDE='/help/output-formats.html'
FILES=['summary.tsv','manifest.json','README.txt']
TARGETS=(GUIDE,'/examples/manifest.json',*(PUB+name for name in FILES))


def static_receipts():
    manifest=json.loads((ROOT/'examples/manifest.json').read_bytes())
    rows=[]
    for path in TARGETS:
        row=dict(path=path,utc=pw.clock());rows.append(row)
        ref=(ROOT/path.lstrip('/')).read_bytes()
        marker=manifest['files'].get(path.removeprefix('/examples/'))
        if not marker and path in {PUB+'summary.tsv',PUB+'README.txt'}:raise ValueError('Missing declared file')
        if marker is not None:
            if marker['sha256']!=pw.sha(ref) or marker['bytes']!=len(ref):raise ValueError('Local manifest mismatch')
        with requests.get(pw.HOME+path,timeout=(7,18),allow_redirects=False,stream=True) as r:
            row.update(http=r.status_code,content_type=r.headers.get('Content-Type','').split(';')[0])
            if r.status_code!=200:continue
            data=bytearray()
            for chunk in r.iter_content(8192):
                data.extend(chunk)
                if len(data)>max(2*len(ref),1000000):raise ValueError('Unexpected response length')
            row.update(bytes=len(data),sha256=pw.sha(data),exact_local=ref==data,
                       expected_by_example_manifest=marker is not None)
    return rows


def press(page,locator,path):
    elem=page.locator(locator+':visible').first
    if not elem.is_visible() or elem.get_attribute('href')!=path:return False
    # Firefox sets click.detail to one, even for a trusted Enter activation.
    # Require the keyboard event itself, not a specific engine's click count.
    elem.evaluate('''a=>{let enter=false;
      a.addEventListener('keydown',e=>{enter=e.isTrusted && e.key==='Enter' && document.activeElement===a}, {capture:true,once:true});
      a.addEventListener('click',e=>{
        e.preventDefault(); e.stopImmediatePropagation();
        a.dataset.receipt=(enter && e.isTrusted && e.currentTarget===a) ? 'key' : 'no';
    },{capture:true,once:true})}''')
    elem.press('Enter')
    return elem.get_attribute('data-receipt')=='key'


def actions(page,public):
    root='#files ' if public else '#result-downloads '
    base=PUB if public else '/analyze/api/jobs/EXAMPLE-DISPLAY-ONLY/files/'
    section='aside[aria-labelledby="read-example"] ' if public else ''
    d={'guide':press(page,section+'a[href="'+GUIDE+'"]',GUIDE)}
    for name in FILES[:2]:
        href=base+name
        d[name]=press(page,root+'a[href="'+href+'"]',href)
    if public:
        d['readme']=press(page,'#files a[href="'+PUB+'README.txt"]',PUB+'README.txt')
    else:
        control=page.locator('#result-summary details summary')
        control.press('Enter');closed=not page.locator('#result-summary details pre').is_visible()
        control.press('Enter');d['inline_manifest_toggle']=closed and page.locator('#result-summary details pre').is_visible()
    return d


def live(browser):
    ctx=browser.new_context(service_workers='block',viewport={'width':1366,'height':800})
    def intercept(route):
        request=route.request;path=urlsplit(request.url).path
        if request.method=='GET' and request.url.startswith(pw.HOME+'/') and (path in {'/examples/',PUB+'blocks.json','/i18n.js','/data/i18n_vocab.json','/reference/data/site_stats.json','/favicon.svg','/manifest-static.json'} or
           (path.startswith('/lib/') and request.resource_type in {'script','stylesheet','font','image'})):
            return route.continue_()
        return route.abort()
    ctx.route('**/*',intercept)
    try:
        p=ctx.new_page();p.set_default_timeout(11000)
        r=p.goto(pw.HOME+'/examples/',wait_until='domcontentloaded',timeout=24000)
        if not r or r.status!=200:raise ValueError('Unavailable example')
        p.locator('#result table').first.wait_for()
        go=p.locator('a[href="#files"]').first
        go.press('Enter');p.wait_for_url(pw.HOME+'/examples/#files')
        return actions(p,True)
    finally:ctx.close()


def offline_help(browser):
    soup=BeautifulSoup((ROOT/'help/index.html').read_text(encoding='utf-8-sig'),'html.parser')
    fragment=soup.select_one('#publication-years');script,=[s for s in soup.select('script:not([src])') if 'getElementById(\'publication-years\')' in s.text]
    html='<!doctype html><html><body>'+str(fragment)+str(script)+'</body></html>'
    reader=(ROOT/'help/literature-check.html').read_text(encoding='utf-8-sig')
    edition=fragment.select_one('[data-edition]')['data-edition']
    cases=[('missing',404,'text/html','Not Found'),('wrong_edition',200,'text/html',reader.replace(edition,'0'*64)),
        ('wrong_mime',200,'text/plain',reader),('incomplete',200,'text/html',edition),('matching',200,'text/html',reader)]
    ctx=browser.new_context(service_workers='block');result={}
    try:
        for name,status,mime,body in cases:
            page=ctx.new_page();seen=[]
            def handler(route):
                if route.request.url==pw.FAKE:return route.fulfill(status=200,content_type='text/html; charset=utf-8',body=html)
                if route.request.url==pw.FAKE.rstrip('/')+pw.READER:
                    seen.append(True)
                    return route.fulfill(status=status,content_type=mime+'; charset=utf-8',body=body)
                return route.abort()
            page.route('**/*',handler);page.set_default_timeout(5000)
            page.add_init_script('''const original=window.fetch;
              window.fetch=(...args)=>original(...args).then(r=>{
                if(!r.ok || !/^text\\/html/i.test(r.headers.get('content-type')||'')) {
                  setTimeout(()=>window.readerDone=true,0);return r;}
                const text=r.text.bind(r);r.text=()=>text().then(t=>{setTimeout(()=>window.readerDone=true,0);return t;});return r;
              })''')
            page.goto(pw.FAKE);link=page.locator('#publication-years a[data-page]')
            was_hidden=not link.is_visible() and not link.get_attribute('href')
            page.locator('summary').press('Enter');page.wait_for_function('window.readerDone===true')
            shown=link.is_visible() and link.get_attribute('href')==pw.READER
            safe_hidden=not link.is_visible() and not link.get_attribute('href')
            result[name]=bool(was_hidden and len(seen)==1 and page.locator('#publication-years p').first.is_visible()
                              and (shown if name=='matching' else safe_hidden))
            page.close()
    finally:ctx.close()
    return result


def run():
    result={'scope':'Public example: live rendered controls. Ordinary result: isolated rendering of production visual functions with made-up metadata. Enter captured before navigation. Public static bytes checked separately by HTTPS. No personal job URLs requested. Offline help fragment fallback tests use intercepted responses, not server faults.',
            'start_utc':pw.clock(),'static':static_receipts(),'browsers':[]}
    fx=pw.fixture();result['view_hashes']=fx['hashes']
    with sync_playwright() as play:
        for name,engine,options in [('Chrome',play.chromium,{'channel':'chrome'}),('Edge',play.chromium,{'channel':'msedge'}),('Firefox',play.firefox,{})]:
            browser=engine.launch(headless=True,**options)
            try:
                public=live(browser);regular={}
                pw.ordinary(browser,fx,1366,after_render=lambda p:regular.update(actions(p,False)))
                helper=offline_help(browser)
                row={'browser':name,'version':browser.version,'public':public,'ordinary_display':regular,'offline_help':helper}
                result['browsers'].append(row)
                print(name,'example',sum(public.values()),'fixture',sum(regular.values()),'offline states',sum(helper.values()),flush=True)
            finally:browser.close()
    hits=all(entry.get('exact_local') for entry in result['static'])
    inputs=all(all(r[part].values()) for r in result['browsers'] for part in ['public','ordinary_display','offline_help'])
    result.update(end_utc=pw.clock(),activation_and_static_checks='PASS' if hits and inputs else 'REVIEW',ordinary_live_job='NOT TESTED')
    return result


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--out',type=Path,required=True);params=parser.parse_args()
    if params.out.exists():raise FileExistsError('Retain earlier observations')
    doc=run();pw.store(params.out,doc)
    if doc['activation_and_static_checks']!='PASS':raise SystemExit(1)
