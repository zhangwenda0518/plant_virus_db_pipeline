"""Acceptance of public pages and a fully isolated metadata-only display fixture.

Public URLs are fixed. Never submit, execute a calculation, query a personal job,
open an outside link or retain visitor identities. The ordinary result side is a
local UI test of the generic functions of the released JS, NOT a backend test.
"""
import argparse, datetime, hashlib, json, os, re, tempfile
from pathlib import Path
from urllib.parse import urlsplit, urljoin
from collections import Counter
from bs4 import BeautifulSoup
from playwright.sync_api import sync_playwright
import requests

HOME='https://39.106.101.94'
READER='/help/literature-check.html'
ROOT=Path(__file__).resolve().parents[1].parent
SOURCE=ROOT/'publication/pvdp-readiness-20261218'
DOCS=ROOT/'src/web/site'
FAKE='https://results.invalid/'
DISPLAY_NAMES=('summary_table','summary_tsv','output_manifest','format_help','guidance','absence_explained',
               'source_anchor','manifest_inline','zip_action','personal_return','output_readme','example_return')


def clock():return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds')


def sha(data):return hashlib.sha256(data).hexdigest()


def store(target, obj):
    target.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile('wb',dir=target.parent,delete=False) as tmp:
        tmp.write((json.dumps(obj,indent=2,ensure_ascii=False)+chr(10)).encode('utf-8'))
    try:os.link(tmp.name,target)
    finally:Path(tmp.name).unlink(missing_ok=True)


def get_same(url,local):
    if urlsplit(url).netloc!=urlsplit(HOME).netloc or urlsplit(url).scheme!='https':raise ValueError('Unexpected host')
    r=requests.get(url,headers={'User-Agent':'PVDP-document-acceptance/1.0'},allow_redirects=False,timeout=(7,20))
    r.raise_for_status();assert r.status_code==200
    def normalized(b):return b.replace(bytes([13,10]),bytes([10]))
    if normalized(r.content)!=normalized(local.read_bytes()):
        if local!=DOCS/'analyze/index.html':raise ValueError('Public version changed: '+local.name)
        def panel(blob):return BeautifulSoup(blob.decode('utf-8-sig'),'html.parser').select_one('#result-panel')
        if not panel(r.content) or str(panel(r.content))!=str(panel(local.read_bytes())):
            raise ValueError('Result panel in production differs from the workspace.')
    return r.content.decode('utf-8-sig'),sha(r.content)


def fixture():
    url=HOME+'/analyze/'
    body,homepage_hash=get_same(url,DOCS/'analyze/index.html')
    soup=BeautifulSoup(body,'html.parser')
    jsref=soup.select_one('script[src^="app.js"]')['src']
    cssref=soup.select_one('link[rel=stylesheet][href^="analyze.css"]')['href']
    script,script_hash=get_same(urljoin(url,jsref),DOCS/'analyze/app.js')
    style,style_hash=get_same(urljoin(url,cssref),DOCS/'analyze/analyze.css')
    # Only UI helpers for labels, metadata tables, visibility and static link labels.
    # Calling the workbench boot sequence is expressly excluded.
    allow=['$','$$','isZh','t','pickText','h','appendChildren','clear','getPath','fmtValue',
           'resultHeading','addTable','emptyNote','addBlockNote','renderSummary',
           'renderGenericBlock','renderBlocks','renderManifest','renderDownloads','renderResult']
    pieces=[]
    for name in allow:
        start='  function '+name+'('
        pos=script.index(chr(10)+start)+1
        line_end=script.index(chr(10),pos)
        end=line_end if script[pos:line_end].rstrip().endswith('}') else script.index(chr(10)+'  }',pos)+4
        chunk=script[pos:end]
        if any(i in chunk for i in ('fetch(', 'XMLHttpRequest', 'WebSocket(', 'submit(', 'location.href =')):
            raise ValueError('Non-display logic found in '+name)
        pieces.append(chunk)
    pieces.append('const BLOCK_TITLES={},KNOWN_BLOCKS=[],BLOCK_RENDERERS={};')
    panel=soup.select_one('#result-panel')
    assert panel and soup.select_one('a[href="/help/output-formats.html"]')
    panel.attrs.pop('hidden',None)
    links=''.join(str(n) for n in soup.select('a[href="/help/output-formats.html"],a[href="/examples/"]')[:2])
    html='<!doctype html><html lang="en"><head><meta charset="utf-8"></head><body>'+links+str(panel)+'</body></html>'
    return dict(html=html,style=style,js=chr(10).join(pieces),hashes={'html':homepage_hash,'css':style_hash,'js':script_hash},helpers=allow)


def ordinary(browser,fx,width,after_render=None):
    ctx=browser.new_context(viewport={'width':width,'height':810},service_workers='block')
    p=ctx.new_page();p.set_default_timeout(6500);events=[]
    def deny(route):
        if route.request.url==FAKE and route.request.resource_type=='document':
            return route.fulfill(status=200,body=fx['html'],content_type='text/html; charset=utf-8')
        events.append(route.request.resource_type);route.abort()
    ctx.route('**/*',deny)
    try:
        p.goto(FAKE);p.add_style_tag(content=fx['style']);p.add_script_tag(content=fx['js'])
        # Fabricated display metadata only: no processable scientific input and no real task ID.
        fields={'summary':[{'key':'edition','value':'DISPLAY-CHECK'}],
                'manifest':{'edition':'DISPLAY-CHECK','scope':'local display only'},
                'blocks':{'catalogue_note':{'items':[{'title':'Demonstration record','source_url':'https://citation.invalid/'}]},'empty_note':{}}}
        p.evaluate('obj=>renderResult(obj,"EXAMPLE-DISPLAY-ONLY")',fields)
        assert p.locator('#result-summary table').get_by_text('DISPLAY-CHECK').is_visible()
        details=p.locator('#result-summary details summary');details.press('Enter')
        assert 'DISPLAY-CHECK' in p.locator('#result-summary details pre').inner_text()
        assert p.locator('#result-blocks').get_by_text('Demonstration record').is_visible()
        assert p.locator('#result-blocks').get_by_text('https://citation.invalid/').is_visible()
        assert not events
        if after_render is not None:
            after_render(p)
            assert not events
        return inspect(p,False)
    finally:ctx.close()


def inspect(p,example):
    def yes(sel):return any(n.is_visible() for n in p.locator(sel).all())
    root='#result' if example else '#result-blocks'
    controls={
        'summary_table':yes('#result table' if example else '#result-summary table'),
        'summary_tsv':yes('a[href$="/summary.tsv"]'),
        'output_manifest':yes('a[href$="/end_to_end/manifest.json"]' if example else '#result-downloads a[href$="/manifest.json"]'),
        'format_help':yes('a[href="/help/output-formats.html"]'),
        'guidance':yes('#read-example, #result-panel [data-reading-guide]'),
        'absence_explained':yes('#read-example + p') if example else yes('#result-blocks .wb-empty'),
        'source_anchor':yes(root+' a[href^="https://"]'),
        'manifest_inline':yes('#result-summary details summary, #result details summary'),
        'zip_action':yes('a[href$=".zip"]'),
        'personal_return':yes('#result-page-link'),
        'output_readme':yes('a[href$="/end_to_end/README.txt"]'),
        'example_return':yes('a[href="/examples/"]') if not example else None,
    }
    if example:
        counts=p.locator('#read-example').locator('..').inner_text().lower()
        controls['absence_explained']=('empty section' in counts or '缺失' in counts or '空白' in counts)
    return {'controls':controls,'horizontal_overflow':p.evaluate('Math.max(0,document.documentElement.scrollWidth-innerWidth)')}
 

def walk(browser,name,width):
    ctx=browser.new_context(viewport={'width':width,'height':820},locale='en-US',service_workers='block',accept_downloads=True)
    p=ctx.new_page();p.set_default_timeout(17000);blocked=Counter();requests_seen=Counter();errors=[]
    permitted={'/help/',READER,'/help/portal.css','/examples/','/examples/output/end_to_end/blocks.json',
               '/favicon.svg','/i18n.js','/data/i18n_vocab.json','/reference/data/site_stats.json','/manifest-static.json'}
    def guard(route):
        r=route.request;u=urlsplit(r.url)
        if r.url.startswith(HOME+'/') and r.method=='GET' and (u.path in permitted or
            (u.path.startswith('/lib/') and r.resource_type in ('stylesheet','font','script','image'))):
            requests_seen[u.path]+=1
            return route.continue_()
        blocked[r.resource_type]+=1
        route.abort()
    ctx.route('**/*',guard)
    p.on('pageerror',lambda err:errors.append(type(err).__name__))
    def hub():
        r=p.goto(HOME+'/help/#examples',wait_until='domcontentloaded',timeout=40000)
        assert r and r.status==200
        p.wait_for_function('!!window.PVDB_i18n')
        p.evaluate('()=>PVDB_i18n.setLang("en")')
    try:
        hub();anchor=p.locator('#publication-years a[data-page]')
        assert not anchor.is_visible()
        p.locator('#publication-years summary').press('Enter');anchor.wait_for(state='visible')
        assert anchor.get_attribute('href')==READER
        anchor.press('Enter');p.wait_for_url(HOME+READER,wait_until='domcontentloaded')
        p.wait_for_selector('#record-L001');assert p.locator('#export-count').inner_text()=='(200)'
        assert p.locator('#finding .ratio').inner_text()=='14 / 16'
        p.locator('#review').click();assert p.locator('#export-count').inner_text()=='(16)'
        p.locator('#group').select_option('unresolved');assert p.locator('#export-count').inner_text()=='(2)'
        p.locator('#inspect').press('Enter');assert p.locator('#info-L094').is_visible()
        assert p.locator('#export-count').inner_text()=='(1)'
        p.locator('#lang').click();assert p.locator('html').get_attribute('lang')=='zh-Hans'
        p.locator('#clear').click();assert p.locator('#export-count').inner_text()=='(200)'
        with p.expect_download() as d:p.locator('#export').click()
        tab=d.value.path().read_bytes();assert tab==(SOURCE/'literature-evidence/literature-results.tsv').read_bytes()
        reader={'entered_from_help':True,'counts':'200/16/2/1/200','bilingual':True,'tsv_bytes':len(tab),
                'tsv_sha256':sha(tab),'table_matches':True,'overflow':p.evaluate('Math.max(0,document.documentElement.scrollWidth-innerWidth)')}
        hub();main=p.locator('#examples a[href="/examples/"]');assert main.is_visible()
        main.press('Enter');p.wait_for_url(HOME+'/examples/',wait_until='domcontentloaded')
        p.wait_for_selector('#result table');p.wait_for_selector('#read-example')
        state=inspect(p,True)
        state['viewport_overflow']={}
        for test_width in (1280,1366,1920,390,width):
            p.set_viewport_size({'width':test_width,'height':820})
            p.evaluate('()=>new Promise(done=>requestAnimationFrame(()=>requestAnimationFrame(done)))')
            state['viewport_overflow'][str(test_width)]=p.evaluate('Math.max(0,document.documentElement.scrollWidth-innerWidth)')
        assert p.locator('#result table').count() and p.locator('#result a').count()
        assert p.locator('a[href="#files"]').first.is_visible()
        p.locator('a[href="#files"]').first.press('Enter');p.wait_for_url(HOME+'/examples/#files')
        assert p.locator('#files table').is_visible()
        state.update(help_link=True,navigate_files=True,tables=p.locator('#result table').count(),
                     credentials_required=p.locator('input[type="password"]:visible, input[type="email"][required]:visible').count())
        assert state['credentials_required']==0
        return {'browser':name,'version':browser.version,'width':width,'utc':clock(),'reader':reader,'example':state,
                'js_errors':len(errors),'blocked_unrelated':dict(blocked),'reader_requests':requests_seen[READER]}
    except Exception as err:
        print('Observed step:',name,'width',width,'path',urlsplit(p.url).path,'unrelated',dict(blocked),'JS errors',errors[:3]);raise
    finally:ctx.close()


def main():
    q=argparse.ArgumentParser(description=__doc__);q.add_argument('--out',type=Path,required=True);q.add_argument('--quick',action='store_true')
    opts=q.parse_args();assert not opts.out.exists()
    report={'scope':'Live: public help, reader, author example only. Other requests blocked. Ordinary: isolated metadata-only browser rendering of generic display functions from deployed HTML/JS/CSS. No scientific operation, authentic job, upload, account or private result. Link presence is not a file download or semantic equivalence.',
            'start_utc':clock(),'origin':HOME,'results':[]}
    fx=fixture();report['source_hashes']=fx['hashes'];report['generic_helpers']=fx['helpers']
    with sync_playwright() as play:
        specs=[('Chrome',play.chromium,{'channel':'chrome'}),('Edge',play.chromium,{'channel':'msedge'}),('Firefox',play.firefox,{})]
        for name,engine,options in (specs[:1] if opts.quick else specs):
            browser=engine.launch(headless=True,**options)
            try:
                width=1366
                generic=ordinary(browser,fx,width)
                result=walk(browser,name,width);result['ordinary_fixture']=generic
                generic['viewport_overflow']={str(width):generic['horizontal_overflow']}
                for w in (1280,1920,390):
                    check=ordinary(browser,fx,w)
                    generic['viewport_overflow'][str(w)]=check['horizontal_overflow']
                    assert check['controls']==generic['controls']
                report['results'].append(result);print(name,width,'reader verified; public page and isolated generic controls checked',flush=True)
            finally:browser.close()
    rows=report['results'];report['control_matrix']={key:{kind:[r[kind]['controls'][key] for r in rows] for kind in ['example','ordinary_fixture']} for key in DISPLAY_NAMES}
    report['end_utc']=clock();report['personal_live_path']='NOT TESTED';report['full_equivalence']='NOT ESTABLISHED'
    report['note']='The isolated generic source URL is a test cell, not an assertion that every specialized renderer lacks source links. HTML match required for the result panel only; exact normalized identity required for both JS and CSS.'
    store(opts.out,report)


if __name__=='__main__':main()
