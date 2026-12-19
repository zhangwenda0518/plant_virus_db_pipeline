"""Offline integration checks for the documentation shell. No live backend or user sessions."""
import argparse, json, mimetypes, hashlib
from pathlib import Path
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright
from jinja2 import Template
from bs4 import BeautifulSoup as Soup

HERE=Path(__file__).resolve().parent
ROOT=HERE.parent.parent
DOCS=ROOT/'src/web/site'
URL='https://local-docs.invalid'
PAGES=['/help/','/help/api.html','/help/agent-privacy.html','/help/implementation.html','/privacy.html','/terms.html','/ncbisub/','/examples/']
READER='/help/literature-check.html'


def source(path):
    if path=='/ncbisub/':
        html=Template((ROOT/'src/db_builder/ncbi_submission/templates/index.html').read_text(encoding='utf-8-sig')).render(recent=[],u=lambda *args,**kw:'#')
    else:
        p=DOCS/path.strip('/')
        html=(p/'index.html' if p.is_dir() else p).read_text(encoding='utf-8-sig')
    if path in ['/ncbisub/','/examples/']:
        # Test navigation, published copy and form accessibility only, not job
        # scripts, inputs, scientific output or analysis-related UI logic.
        dom=Soup(html,'html.parser')
        for el in dom.find_all('script',src=False):el.decompose()
        html=str(dom)
    return html.encode()


def check(browser,name,width,assets):
    context=browser.new_context(service_workers='block',viewport={'width':width,'height':780})
    page=context.new_page();page.set_default_timeout(5000)
    unhandled=[]
    reader_requests=[]
    mode={1366:'matching',390:'not_found',1920:'wrong_edition'}[width]
    page.on('pageerror',lambda e:unhandled.append(str(e)[:120]))
    def fulfill(route):
        r=route.request;path=urlsplit(r.url).path
        if not r.url.startswith(URL+'/') or r.method!='GET':return route.abort()
        if path==READER:
            reader_requests.append(path)
            if mode=='not_found':return route.fulfill(status=404,body='Not found')
            body=(DOCS/READER[1:]).read_bytes()
            if mode=='wrong_edition':
                edition=json.loads((HERE/'literature-evidence/literature-receipt.json').read_bytes())['result_sha256'].encode()
                assert edition in body
                body=body.replace(edition,b'0'*64)
            return route.fulfill(content_type='text/html; charset=utf-8',body=body)
        if path in assets and r.resource_type=='document':
            return route.fulfill(body=assets[path],content_type='text/html; charset=utf-8')
        if path in ('/lib/site-nav.js','/lib/mode.js','/i18n.js','/lib/site-version.js','/data/i18n_vocab.json',
                    '/lib/autofill-guard.js','/help/portal.css','/favicon.svg'):
            file=DOCS/path[1:]
            if file.is_file():return route.fulfill(path=file)
        if path.endswith('.css') and path.startswith('/lib/'):
            file=(DOCS/path[1:]).resolve()
            if (DOCS/'lib').resolve() in file.parents and file.is_file():return route.fulfill(path=file)
        if path.endswith('.js'):return route.fulfill(content_type='text/javascript',body='')
        return route.fulfill(status=404,content_type='application/json',body='{}')
    context.route('**/*',fulfill)
    observations=[]
    try:
        for path in PAGES:
            page.goto(URL+path,wait_until='load')
            page.wait_for_function('!!window.PVDB_i18n')
            for lang in ('en','zh'):
                page.evaluate('(l)=>window.PVDB_i18n.setLang(l)',lang)
                bad=page.evaluate('''() => {
                    const blocked=new Set(['/dev/','/help/fold.html','/coverage/','/numbers.html','/data/','/reference/data/','/genes/data/','/help/review-example.html','/api/v1','/api/v1/']);
                    return [...document.querySelectorAll('a[href]')].filter(a=>a.getClientRects().length && getComputedStyle(a).visibility!=='hidden' && blocked.has(a.pathname)).map(a=>a.pathname)
                }''')
                assert not bad,(name,width,path,lang,bad)
                if path=='/help/':
                    for href in ['/examples/','/help/qa-study.html']:
                        a=page.locator('#examples a[href="'+href+'"]')
                        assert a.count()==1 and a.is_visible(),href
                    assert not page.locator('a[href="/help/fold.html"]').first.is_visible()
                    tree=page.locator('a.card[href="/relations/hosts/"]')
                    assert tree.count()==1 and tree.is_visible(),(name,width,path,lang)
                    assert tree.locator('.path').inner_text().strip()=='/relations/hosts/'
                    reader=page.locator('#publication-years a[data-page]')
                    summary=page.locator('#publication-years summary')
                    if lang=='en':
                        assert not reader_requests and reader.get_attribute('href') is None
                        assert not reader.is_visible()
                        with page.expect_request_finished(lambda r:r.url==URL+READER):
                            summary.focus();summary.press('Enter')
                        if mode=='matching':reader.wait_for(state='visible')
                        else:page.evaluate('()=>new Promise(done=>requestAnimationFrame(()=>requestAnimationFrame(done)))')
                    assert reader_requests==[READER]
                    copy=page.locator('#publication-years p')
                    assert copy.is_visible() and ('print year' if lang=='en' else '印刷年份') in copy.inner_text()
                    assert reader.is_visible()==(mode=='matching')
                    assert reader.get_attribute('href')==(READER if mode=='matching' else None)
                elif path=='/help/api.html':
                    assert page.locator('a[href="/data/download_manifest.json"]').count()>=1
                    assert page.locator('.wrap a[href="/download.html"]').count()>=1
                elif path=='/privacy.html':
                    body=page.locator('body').inner_text()
                    assert ('private by default' if lang=='en' else '默认私有') in body
                    assert 'pvdb_guest' in body
                elif path=='/ncbisub/':
                    assert page.locator('input[type=email][required][aria-describedby]').count()==4
                    assert page.locator('input[type=email]').evaluate_all('els=>els.every(el=>el.labels.length && document.getElementById(el.getAttribute("aria-describedby")))')
                elif path=='/examples/':
                    assert page.locator('#read-example').is_visible()
                    assert ('报告' if lang=='zh' else 'report') in page.locator('#read-example').inner_text()
                overflow=page.evaluate('Math.max(0, document.documentElement.scrollWidth-innerWidth)')
                observations.append([path,lang,overflow])
        assert not unhandled,(name,width,unhandled)
    finally:context.close()
    return dict(browser=name,version=browser.version,width=width,checks=len(observations),supplement=mode,
                horizontal_overflow_px=[x for x in observations if x[2]>1])


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--quick',action='store_true');p.add_argument('--out',type=Path);args=p.parse_args()
    items=[];assets={p:source(p) for p in PAGES}
    with sync_playwright() as play:
        specs=[('Chrome',play.chromium,{'channel':'chrome'}),('Edge',play.chromium,{'channel':'msedge'}),('Firefox',play.firefox,{})]
        for name,engine,opts in specs[:1] if args.quick else specs:
            b=engine.launch(headless=True,**opts)
            try:
                for w in [1366,390] if args.quick else [1366,390,1920]:
                    item=check(b,name,w,assets);items.append(item);print(item,flush=True)
            finally:b.close()
    if args.out:
        data={'scope':'Offline visitor UI in the local documentation shell only. Backend calls unavailable. No task or login. No analysis scripts on example or form. Overflow is descriptive; the template has no live application styling.',
              'pages':PAGES,'results':items,'sha256_of_test_html':{k:hashlib.sha256(v).hexdigest() for k,v in assets.items()}}
        with args.out.open('x',encoding='utf-8',newline='\n') as f:json.dump(data,f,indent=2)
