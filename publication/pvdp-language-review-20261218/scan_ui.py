"""Read local HTML as inert templates, exercise only the shared language runtime.
No page scripts, remote assets, real accounts, task calls or model calls. The
review list is not a count of defects: citations, names and IDs are retained.
"""
from pathlib import Path
from collections import Counter,defaultdict
from playwright.sync_api import sync_playwright
import argparse,csv,hashlib,json,re,sys,subprocess,io
import lxml.html as html
ROOT=Path(__file__).resolve().parents[2];DOCS=ROOT/'src/web/site'
SOURCES=('src/tools/virus_primer/static/vhir.html','src/knowledge/literature_tracker/index.html','src/tools/identify/index.html',
         'src/tools/antiviral_genes/index.html','src/tools/antiviral_genes/gene_browser.html','src/tools/pamirdb/backend/index.html',
         'src/tools/pamirdb/backend/index_new.html','src/tools/pamirdb/backend/network.html','src/tools/serratus_explorer/index.html',
         'src/tools/virus_explorer/assets/rna_forna_viewer.html','src/tools/docking/viewer_template.html','src/web/explore_hub/dimension.template.html')

def inventory():
    raw=subprocess.check_output(['rg','--files','--no-ignore','src/web/site','-g','*.html'],cwd=ROOT).decode().splitlines()
    names=set((ROOT/f) for f in raw)|set(ROOT.glob('*/templates/**/*.html'))|set(ROOT.glob('src/*/*/templates/**/*.html'))
    names.update((DOCS/'virus').rglob('*.html'))  # linked public mirror, read only
    names.update(ROOT/f for f in SOURCES if (ROOT/f).is_file())
    for k in ('src/tools/rvpsd_structures/webapp','src/tools/uniprot_structures/webapp'):
        names.update((ROOT/k).glob('*.html'))
    return sorted(names)

def category(p):
    if not p.startswith('src/web/site/'):return 'template' if '/templates/' in p else 'frontend-source'
    if p.startswith('src/web/site/downloads/regulatory/'):return 'third-party-document'
    if '/vendor/' in p:return 'vendor'
    if any(x in p for x in ('_tmp_dump','.bak-','te_head','te_index_')):return 'backup'
    if p=='src/web/site/examples/output/end_to_end/report.html':return 'archived-report'
    if re.match(r'src/web/site/(i|virus)/[^/]+/',p):return 'generated'
    if re.match('src/web/site/relations/(host|vector|mode)/[^/]+/',p):return 'generated'
    if p=='src/web/site/help/literature-check.html':return 'standalone-bilingual'
    return 'page'


def cleaned(src):
    doc=html.document_fromstring(src,parser=html.HTMLParser(huge_tree=True))
    for el in doc.xpath('//script|//style|//noscript|//link|//iframe|//object|//embed|//meta|//base|//template|//svg/defs'):
        if el.getparent() is not None:el.drop_tree()
    for el in doc.iter():
        if not isinstance(el.tag,str):continue
        for name in list(el.attrib):
            if name.startswith('on') or name in ('src','srcset','href','style','poster','xlink:href','srcdoc','formaction'):el.attrib.pop(name)
    return html.tostring(doc,encoding='unicode')

SCAN=r'''rows=>rows.map(([name,text])=>{
  // Each fragment gets a new detached document. Scripts and resources remain inert.
  const doc=new DOMParser().parseFromString(text,'text/html');
  const app=window.makeApp(doc,name);
  const manual=name.endsWith('/help/review-example.html') ?
    Array.from(doc.querySelectorAll('[data-zh]'),el=>[el,el.textContent]) : [];
  function sample(lang){
    app.switchLanguage(lang);
    for(const [el,en] of manual) el.textContent=lang==='zh'?el.dataset.zh:en;
    const seen=new Set(), found=[], counts={nodes:0,opposite:0};
    function check(s,el,attr){
      if(!s || !el || el.closest('code,pre,kbd,samp,textarea,script,style,math,[translate=no],[data-i18n-skip],#pvdb-lang-btn'))return;
      if(el.closest(lang==='en'?'#tut-zh,[data-ui-lang=zh]':'#tut-en,[data-ui-lang=en]'))return;
      const tag=el.localName;
      let v=s.replace(/\s+/g,' ').trim();
      if(!v || v.length>3000 || !/[A-Za-z\u3400-\u9fff]/.test(v))return;
      // Jinja comments and control statements do not render in a browser.
      if(name.includes('/templates/')){
        const visible=v.replace(/\{(?:%.*?%|#.*?#|\{.*?\})\}/g,'').trim();
        if(!/[A-Za-z\u3400-\u9fff]/.test(visible) || /^[\W0-9A-Z]+$/.test(visible))return;
      }
      if(manual.length && el.id==='lang' && el.lang==='zh-CN' && v==='中文')return;
      counts.nodes++;
      if(lang==='en'?!/[\u3400-\u9fff]/.test(v):(/[\u3400-\u9fff]/.test(v)||!/[a-zA-Z]{2,}/.test(v)))return;
      if(lang==='zh' && (/^(https?:|\/|www\.|\S+@\S+\.|\{\{)/.test(v)||/^[\s\W0-9A-Z]+$/.test(v)))return;
      if(/^(?:src\/web\/site|docs)\/(i|virus)\//.test(name) && lang==='zh' && !attr){
        if(el.matches('h1,title') && !/isolate|Plant Virus Database Platform/.test(v))return;
        if(el.matches('p.sub') && /^[a-z]+(?:viridae|viroidae) ·$/i.test(v))return;
        if(el.closest('td') && !el.closest('button') && !/^(sequence-derived|GenBank title|[0-3]\/3 |Taxonomy|Host source|Reference\/structure counts|Synonyms)/.test(v))return;
      }
      if(name.includes('/relations/') && el.closest('tbody') && !el.closest('button,th,[role=button]') && !attr && lang==='zh')return;
      if(name.includes('/relations/') && lang==='zh' && /^(h1|title)$/.test(tag) && !attr && !/Host|Vector|Transmission|Mechanism|Route|Persistence/.test(v))return;
      let key=[tag,attr,v].join('~');if(seen.has(key))return;seen.add(key);counts.opposite++;
      if(found.length<1000)found.push([tag,attr,v.slice(0,650)]);
    }
    const tree=doc.createTreeWalker(doc,NodeFilter.SHOW_TEXT);
    while(tree.nextNode())check(tree.currentNode.nodeValue,tree.currentNode.parentElement,'');
    for(const e of doc.querySelectorAll('[title],[aria-label],[alt],[placeholder],optgroup[label],input[type=submit],input[type=reset]')){
      for(const a of ['title','aria-label','alt','placeholder','label'])check(e.getAttribute(a),e,a);
      if(e.matches('input[type=submit],input[type=reset]'))check(e.getAttribute('value'),e,'value');
    }
    return {counts,found,title:doc.title};
  }
  const en=sample('en'),zh=sample('zh'),back=sample('en');
  return {name,en,zh,restore:en.title===back.title&&JSON.stringify(en.found)===JSON.stringify(back.found),back:back.counts.opposite};
})'''


def setup(page):
    # Use real runtime methods with a virtual document and immediate vocabulary.
    script=(DOCS/'i18n.js').read_text(encoding='utf-8-sig');pos=script.rindex("  if (document.readyState === 'loading')")
    script=script[:pos]+"  window.test={switchLanguage(L){localStorage.setItem('pvdb_lang',L);apply()}};mergeVocab(mainDict);\n})();"
    page.evaluate(r'''([script,main])=>{
      const compile=new Function('document','window','localStorage','location','mainDict',script);
      window.makeApp=(doc,path)=>{let lang='en';const w={};const store={getItem:()=>lang,setItem:(k,v)=>{lang=v}};
        compile(doc,w,store,{pathname:'/'+path.replace(/^(?:src\/web\/site|docs)\//,'')},main);return w.test;};
    }''',[script,json.loads((ROOT/'data/site/i18n_vocab.json').read_bytes())])


def run(args):
    results=[];batch=[];details=defaultdict(set);records={};todo=inventory()
    with sync_playwright() as pw:
        b=pw.chromium.launch(channel='chrome',headless=True);ctx=b.new_context(service_workers='block')
        ctx.route('**/*',lambda route:route.abort());page=ctx.new_page();setup(page)
        def flush():
            if not batch:return
            for val in page.evaluate(SCAN,batch):
                path=val['name'];r=records[path]
                r['restore']=val['restore'];r['en_back_candidates']=val['back']
                for lang in ['en','zh']:
                    part=val[lang];r[lang+'_nodes']=part['counts']['nodes'];r[lang+'_candidates']=part['counts']['opposite']
                    r[lang+'_title']=part['title'][:135]
                    for tag,attr,t in part['found']:
                        if tag=='title' and r['category']=='generated':continue
                        details[lang,tag,attr,t].add(path)
            batch.clear()
        for i,f in enumerate(todo):
            key=f.relative_to(ROOT).as_posix();raw=f.read_bytes();src=raw.decode('utf-8-sig',errors='replace');kind=category(key)
            if args.focus and kind=='generated' and i%500:continue
            status=kind in ['page','generated','template','frontend-source']
            rec=dict(path=key,category=kind,runtime=('i18n.js' in src or 'site-nav.js' in src),
                     switched=status,source_sha256=hashlib.sha256(raw).hexdigest())
            results.append(rec);records[key]=rec
            if status:
                batch.append([key,cleaned(src)])
                if len(batch)>=32 or len(src)>420000:flush()
        flush();b.close()
    print('Inventory:',Counter(x['category'] for x in results))
    for lang in ('en','zh'):
        print(lang,'candidate pages',sum(row.get(lang+'_candidates',0)>0 for row in results),'distinct texts',sum(1 for k in details if k[0]==lang))
    print('Nonidentical review lists after switching back:',sum(r.get('restore') is False for r in results))
    args.dest.mkdir(exist_ok=False,parents=True)
    with (args.dest/'inventory.tsv').open('w',encoding='utf-8',newline='') as out:
        writer=csv.DictWriter(out,sorted(set().union(*(set(r)for r in results))),delimiter='\t');writer.writeheader();writer.writerows(results)
    (args.dest/'review.json').write_text(json.dumps([[*k,sorted(v)] for k,v in details.items()],ensure_ascii=False),encoding='utf-8')

if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('dest',type=Path);ap.add_argument('--focus',action='store_true')
    run(ap.parse_args())
