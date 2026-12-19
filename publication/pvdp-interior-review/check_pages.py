"""Local interface-only checks. No live services, accounts or scientific workflows.
Run with: python -B publication/pvdp-interior-review/check_pages.py --out path
Stylesheets, the shared nav and locale script are real. Page application scripts,
iframes, downloads and outbound requests are disabled. Rendered shells are not
proof of live data/task behavior or of all generated records individually.
"""
import argparse, json, re, sys, subprocess, hashlib
from collections import Counter
from pathlib import Path
from urllib.parse import urlsplit, unquote
from playwright.sync_api import sync_playwright
from lxml import html

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / 'src/web/site'
SCRIPT = Path(__file__).resolve().parent
SITE = 'https://pvdp.test'
STATIC_JS = {'/lib/site-nav.js', '/i18n.js', '/lib/module-shell.js', '/lib/command-palette.js'}
# Local HTML fixtures only. The same nav is also inserted in server-rendered templates.
EXTRA = {
 'src/tools/identify/identify_page.html': '/identify/', 'src/knowledge/literature_tracker/web/index.html': '/literature/',
 'src/tools/plant_insect/vector_page.html': '/vector/', 'src/tools/sra_surveillance/run_cold.html': '/sra/run/',
 'src/tools/sra_surveillance/run_warm.html': '/sra/run/index.html', 'src/tools/docking/run_page.html': '/docking/run/',
 'src/tools/rvpsd_structures/webapp/index.html':'/structures3d/', 'src/tools/uniprot_structures/webapp/index.html':'/structures3d/atlas/',
 'src/db_builder/protein_annotation/templates/base.html':'/protein_annotation/', 'src/db_builder/orf_annotation/templates/base.html':'/orfann/',
 'src/db_builder/ncbi_submission/templates/index.html':'/ncbisub/', 'src/tools/taxablast/templates/index.html':'/taxablast/',
 'src/tools/fold_web/templates/index.html':'/fold/', 'src/tools/pamirdb/backend/index_new.html':'/pamirdb/',
 'src/tools/serratus_explorer/index.html':'/serratus/', 'src/tools/virus_primer/static/vhir.html':'/primers/vhir.html',
 'src/tools/pamirdb/backend/network.html':'/pamirdb/network.html', 'src/tools/rvpsd_structures/webapp/lite.html':'/structures3d/lite.html',
 'src/tools/rvpsd_structures/webapp/rvpsd.html':'/structures3d/rvpsd.html', 'src/tools/rvpsd_structures/webapp/vad.html':'/structures3d/vad.html',
 'src/tools/uniprot_structures/webapp/viewer.html':'/structures3d/atlas/viewer.html',
}

# These public URLs are served from other local packages in the deployment.
EXTRA_CSS = {
    '/tools/sdt/style.css':'src/tools/sdt_wasm/web/style.css',
    '/tools/wasm-consensus/assets/index-DLPA7aaF.css':'src/tools/wasm_consensus/app/dist/assets/index-DLPA7aaF.css',
    '/tools/wasm-consensus/pvdb-theme.css':'src/tools/wasm_consensus/app/dist/pvdb-theme.css',
    '/taxablast/static/style.css':'src/tools/taxablast/static/style.css',
    '/structures3d/vendor/pdbe-molstar-light-3.11.0.css':'src/tools/rvpsd_structures/webapp/vendor/pdbe-molstar-light-3.11.0.css',
}

# Read declarative HTML constants only. Do not import or start the servers.
TEMPLATE_PAGES = {
    'tools/vgv_jobs/account.py#LOGIN_HTML':'/account/login',
    'tools/vgv_jobs/account.py#REGISTER_HTML':'/account/register',
    'tools/vgv_jobs/account.py#SHELL':'/account/',
    'tools/vgv_jobs/admin.py#LOGIN_HTML':'/admin/login',
    'tools/vgv_jobs/admin.py#SHELL':'/admin/',
    'tools/vgv_jobs/task_center.py#PAGE':'/task-center/',
    'src/knowledge/rag/api_server.py#PAGE':'/knowledge/',
    'src/knowledge/rag/research_api.py#PAGE':'/knowledge/research/',
    'src/tools/sra_surveillance/sra_app.py#LAYOUT':'/sra/',
}
EXTRA.update({
    'src/tools/virus_explorer/assets/rna_forna_viewer.html':'/explorer/rna-viewer.html',
    **{f'src/db_builder/ncbi_submission/templates/{page}.html':f'/ncbisub/{page}'
       for page in ('batch','edit','ledger','package','pipeline')},
})
EXTRA_CSS.update({
    '/protein_annotation/static/style.css':'src/db_builder/protein_annotation/static/style.css',
    '/orfann/static/style.css':'src/db_builder/orf_annotation/static/style.css',
    '/ncbisub/static/ncbisub.css':'src/db_builder/ncbi_submission/static/ncbisub.css',
})


def constant(filename, name):
    text=(ROOT/filename).read_text(encoding='utf-8-sig')
    pattern=r'(?ms)^'+re.escape(name)+r'\s*=\s*[rRuU]*(["\x27]{3})(.*?)\1'
    found=re.search(pattern,text)
    if not found:raise ValueError('Missing HTML fixture: '+filename+'#'+name)
    return found[2]


def markup(source):
    filename,_,part=source.partition('#')
    if part:
        data=constant(filename,part)
        if filename.startswith('tools/vgv_jobs/'):
            data=data.replace('{{ css|safe }}',constant('tools/vgv_jobs/ui.py','CSS'))
            # Offline visual fixture only. No messages, credentials or submissions.
            data=re.sub(r'{% if (?:lookup_job|error|is_admin|message|success|jobid_q) %}.*?{% endif %}', '',data,flags=re.S)
            data=data.replace('{{ email }}','reader@example.test').replace('{{ title }}','Account').replace('{{ title_zh }}','账户')
        data=re.sub(r'{%.*?%}|{{.*?}}','',data,flags=re.S)
    else:
        data=(ROOT/filename).read_text(encoding='utf-8-sig')
    for base,route in [('src/db_builder/protein_annotation/','/protein_annotation/'), ('src/db_builder/orf_annotation/','/orfann/')]:
        if filename.startswith(base):data=data.replace("{{ u('static', filename='style.css') }}",route+'static/style.css')
    data=data.replace("{{ u('ncbisub_css') }}",'/ncbisub/static/ncbisub.css')
    return data


def catalogue():
    output = subprocess.check_output(['rg','--files','--no-ignore','src/web/site','-g','*.html'],cwd=ROOT).decode()
    pages = {}; generated = Counter()
    for name in sorted(set(output.splitlines())|{str(f.relative_to(ROOT)) for f in (DOCS/'virus').rglob('*.html')}):
        path = Path(name).as_posix()
        if any(key in path for key in ['/vendor/','/downloads/regulatory/', '/examples/output/', '_tmp_dump', '.bak-', 'te_head']):
            continue
        match = re.match(r'src/web/site/((?:i|virus|relations/(?:mode|host|vector)))/[^/]+/',path)
        if match:
            family=match[1]; generated[family]+=1
            if generated[family]>1:continue
        url = path[4:]
        if url.endswith('/index.html'):url=url[:-10]
        if url=='/':continue
        text=(ROOT/path).read_text(encoding='utf-8-sig')
        if re.search(r'<meta[^>]+http-equiv=["\x27]?refresh',text,re.I) or url in ['/result/','/relations/explorer/']:continue
        # Keep one source per sample, but exercise its canonical route/alias.
        if url in ('/phylo/','/globe/','/phylo/molecular/families/','/sequences.html'):url='/reference'+url
        if url=='/reference_index.html':url='/reference/'
        if url=='/photos.html':url='/photos/'
        pages[path]=url
    pages.update({k:v for k,v in EXTRA.items() if (ROOT/k).exists()})
    pages.update({k:v for k,v in TEMPLATE_PAGES.items() if (ROOT/k.split('#')[0]).exists()})
    return pages,generated

def clean(text):
    # Never execute the application; mimic initial markup with inert controls.
    doc=html.document_fromstring(text,parser=html.HTMLParser(huge_tree=True))
    for item in doc.xpath('//script|//meta[@http-equiv]|//base|//noscript|//link|//object|//embed'):
        tag=item.tag; src=item.get('src',''); href=item.get('href','')
        if tag=='script' and urlsplit(src).path in STATIC_JS:continue
        if tag=='link' and item.get('rel')=='stylesheet':continue
        if item.getparent() is not None:item.drop_tree()
    for el in doc.xpath('//*'):
        for key in list(el.attrib):
            if key.startswith('on') or key in ('srcdoc','srcset') or (key=='src' and el.tag!='script'):el.attrib.pop(key,None)
    return '<!doctype html>'+html.tostring(doc,encoding='unicode')

class LocalPages:
    def __init__(self):
        self.content='';self.missing=set();self.staff=False;self.member=False
    def serve(self,r):
        req=r.request;u=urlsplit(req.url);path=unquote(u.path)
        if req.method!='GET' or u.netloc!='pvdp.test':return r.abort()
        # Match the /reference/lib/ alias in plant-virus.conf (shared CSS).
        if path.startswith('/reference/lib/'):path=path[len('/reference'):]
        if req.resource_type=='document':return r.fulfill(body=self.content,content_type='text/html; charset=utf-8')
        if path=='/account/whoami':
            return r.fulfill(json={'ok':True,'email':'reader@example.test','is_admin':self.staff,'logged_in':True} if self.member else {},status=200 if self.member else 401)
        if path in STATIC_JS or path=='/data/i18n_vocab.json' or path.startswith('/help/images/') or path.endswith(('.css','.woff2','.woff','.ttf')):
            if path in EXTRA_CSS and (ROOT/EXTRA_CSS[path]).is_file():return r.fulfill(path=ROOT/EXTRA_CSS[path])
            f=(DOCS/path.lstrip('/')).resolve()
            if f.is_relative_to(DOCS.resolve()) and f.is_file():return r.fulfill(path=f)
            if path.endswith('.css') or path.startswith('/help/images/'):self.missing.add(path[:120])
        return r.abort()

MEASURE="""()=>{
const nav=document.getElementById('pvdb-nav'), body=document.body, root=document.documentElement;
const show=el=>el&&el.getBoundingClientRect().width&&el.getBoundingClientRect().height&&getComputedStyle(el).visibility!=='hidden';
const label=e=>e.localName+(e.id?'#'+e.id:'')+(e.getAttribute('class')?'.'+e.getAttribute('class').slice(0,48):'');
const g=nav?[...nav.querySelectorAll('.grp:not(.admin-grp) .grp-btn')].filter(show):[];
const row=nav?[...nav.children].filter(show):[], hh=document.querySelector('.pvdb-hero-band h1,main h1,header h1,.hero h1,h1');
const overlaps=row.slice(1).some((e,i)=>{let a=e.getBoundingClientRect(),b=row[i].getBoundingClientRect();return a.left+1<b.right&&a.right-1>b.left&&a.top+1<b.bottom&&a.bottom-1>b.top});
const offenders=()=>Array.from(body.querySelectorAll('*')).filter(e=>{const r=e.getBoundingClientRect();if(!show(e)||r.right<=innerWidth+2)return false;for(let p=e.parentElement;p&&p!==body;p=p.parentElement){if(getComputedStyle(p).overflowX!=='visible')return false}return true}).slice(0,5).map(label);
const dx=Math.max(0,root.scrollWidth-innerWidth);
// Flag very low contrast for manual review, not a comprehensive WCAG test.
const lum=val=>{
 const c=(val.match(/[0-9.]+/g)||[]).map(Number);
 if(c.length<3||(c.length>3&&c[3]<0.85))return null;
 const [r,g,b]=c.slice(0,3).map(v=>v/255<=.04045?v/3294.6:Math.pow((v/255+.055)/1.055,2.4));
 return .2126*r+.7152*g+.0722*b;
};
const weak=[];
if(innerWidth===1440){
 const seen=new Set();
 for (const e of body.querySelectorAll('h1,h2,h3,h4,p,small,b,span,a,button,strong,label,summary,.lead,.sub,.hint,.tag,.meta,.note,.eyebrow,.stat,.kpi,.desc,.muted,.back')){
  if(weak.length>=12)break;
  if(!show(e)||!e.childNodes.length||e.closest('svg,#pvdb-nav,dialog,[hidden]'))continue;
  const box=e.getBoundingClientRect();if(box.y>1800||box.y<0||box.x<0||!Array.from(e.childNodes).some(t=>t.nodeType===3&&t.textContent.trim()))continue;
  const s=getComputedStyle(e), fg=lum(s.color);if(fg==null)continue;
  const key=label(e.parentElement)+' > '+label(e);if(seen.has(key))continue;
  let bg=null;
  // A mask uses currentColor as ink, not as the text background.
  const maskInk=s.maskImage!=='none' && s.fontSize==='0px';
  for(let a=maskInk?e.parentElement:e;a;a=a.parentElement){let p=getComputedStyle(a);if(p.backgroundImage!=='none')break;bg=lum(p.backgroundColor);if(bg!=null)break;}
  if(bg==null)continue;
  const contrast=(Math.max(bg,fg)+.05)/(Math.min(bg,fg)+.05);
  if(contrast<2.96){seen.add(key);weak.push([key,Math.round(contrast*100)/100,s.color])}
 }
}
return {width:innerWidth,lang:root.lang,weak,navItems:g.map(el=>el.textContent.trim()),active:nav?.querySelectorAll('.grp.on').length,nav:!!nav,theme:!!document.querySelector('link[href*="pvdp-interior.css"],style[data-pvdp-interior]')?.sheet,navHeight:nav?.offsetHeight,groupCount:g.length,
navOverflow:nav?Math.max(0,nav.scrollWidth-nav.clientWidth):0,overlaps:innerWidth>=1200&&overlaps,
languageSlot:!!nav&&!!nav.querySelector('#pvdb-lang-slot #pvdb-lang-btn'),
visibleAdmin:!!nav&&!!show(nav.querySelector('.admin-grp')),overflow:dx,offenders:dx>2?offenders():[],
heading:show(hh)?[label(hh),getComputedStyle(hh).fontSize,getComputedStyle(hh).color]:null,
clipped:[...document.querySelectorAll('button,h1,h2,summary,.pvdb-subnav a')].filter(e=>show(e)&&e.clientWidth&&e.scrollWidth>e.clientWidth+2&&['hidden','clip'].includes(getComputedStyle(e).overflowX)&&getComputedStyle(e).textOverflow!=='ellipsis'&&!e.matches('.sr-only,.visually-hidden')).slice(0,6).map(label)};
}"""

def state_errors(url,state):
    issues=[]
    if not state['theme'] and url!='/help/literature-check.html':issues.append('theme not loaded')
    for k in ('overflow','navOverflow','overlaps','visibleAdmin','clipped'):
        if state.get(k):issues.append(k)
    if any('a.xlink' in k for k,_,_ in state['weak']):issues.append('illegible cross-view link')
    if state.get('nav') and not state['languageSlot']:issues.append('language switch outside header')
    if (state.get('active') or 0)>1:issues.append('duplicate active groups')
    if state.get('nav') and state['width']>=1200 and state['groupCount']!=5:issues.append('unexpected group count')
    return issues


def render(browser,pages,out,widths,langs,shots,full=False):
    results={};router=LocalPages()
    ctx=browser.new_context(service_workers='block',viewport={'width':widths[0],'height':960},device_scale_factor=1 if full else .55)
    ctx.route('**/*',router.serve);p=ctx.new_page();p.set_default_timeout(6000)
    errors=[];p.on('pageerror',lambda e:errors.append(str(e)[:90]))
    for source,url in pages.items():
        errors.clear();router.missing.clear();row=results[source]=dict(url=url,states=[])
        try:
            router.content=clean(markup(source))
            p.goto(SITE+url,wait_until='load');p.wait_for_timeout(60)
            for lang in langs:
                if p.evaluate('!!window.PVDB_i18n'):
                    p.evaluate('s=>PVDB_i18n.setLang(s)',lang);p.wait_for_timeout(55)
                if p.locator('#pvdb-nav').count():p.wait_for_selector('#pvdb-lang-btn',state='attached')
                for width in widths:
                    p.set_viewport_size(dict(width=width,height=960));p.wait_for_timeout(55)
                    state=p.evaluate(MEASURE);state['requestedLang']=lang;state['issues']=state_errors(url,state);row['states'].append(state)
                    if shots:
                        name=(url.strip('/').replace('/','_') or 'root')+'-'+lang+'-'+str(width)
                        p.screenshot(path=str(out/(name+'.png')),animations='disabled',timeout=4500)
            row.update(errors=list(errors),missing=sorted(router.missing))
        except Exception as e:row['failed']=str(e)[:150]
    ctx.close();return results

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out',required=True,type=Path);parser.add_argument('--widths',default='1440,1280,390')
    parser.add_argument('--langs',default='en');parser.add_argument('--only',default='');parser.add_argument('--shots',action='store_true');parser.add_argument('--full',action='store_true')
    args=parser.parse_args();out=args.out;out.mkdir(parents=True,exist_ok=True)
    pages,generated=catalogue()
    if args.only:pages={src:url for src,url in pages.items() if url.strip('/') in args.only.split(',')}
    assert pages
    with sync_playwright() as pw:
        b=pw.chromium.launch(channel='chrome');version=b.version;rows=render(b,pages,out,[int(v) for v in args.widths.split(',')],args.langs.split(','),args.shots,args.full);b.close()
    (out/'report.json').write_text(json.dumps(dict(browser="chrome",version=version,pages=rows,generated=generated),ensure_ascii=False,indent=1),encoding='utf8')
    states=[st for r in rows.values() for st in r['states']]
    print('pages',len(rows),'states',len(states),'failed',sum('failed' in r for r in rows.values()),'errors',sum(bool(r.get('errors')) for r in rows.values()))
    print('overflow',Counter(s['width'] for s in states if s['overflow']>2),'nav overflow',Counter(s['width'] for s in states if s['navOverflow']>2))
    bad=[(row['url'],state['width'],state['issues']) for row in rows.values() for state in row['states'] if state['issues']]
    missing=sorted(set(k for row in rows.values() for k in row.get('missing',[])))
    if bad or missing or any(row.get('failed') or row.get('errors') for row in rows.values()):
        print('failed layouts',len(bad),bad[:4],'missing styles',missing[:4]);raise SystemExit(1)
if __name__=='__main__':main()
