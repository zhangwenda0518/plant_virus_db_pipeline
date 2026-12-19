from pathlib import Path
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright
import json,re,sys
L=Path(__file__).resolve().parent
D=L.parents[1]/'src/web/site'
paths=['/variants/dashboard.html','/tools/vgv/showcase/index.html','/tools/evolution/app/index.html','/tools/vgv/mul/index.html']

def route(r):
    u=urlsplit(r.request.url)
    if u.netloc!='pvdp.test' or r.request.method!='GET':return r.abort()
    if u.path in paths or u.path in ['/tools/evolution/lib/d3.min.js','/tools/evolution/lib/topojson-client.min.js','/tools/evolution/lib/treetime_viz.js','/i18n.js','/lib/site-nav.js','/data/i18n_vocab.json']:
        return r.fulfill(path=D/u.path.lstrip('/'))
    return r.abort()

SCAN=r'''()=>{
 const a=new Set();let count=0;
 function add(s){s=(s||'').trim().replace(/\s+/g,' ');if(/[\u3400-\u9fff]/.test(s))a.add(s)}
 add(document.title);
 for(const el of document.querySelectorAll('body *')){
  if(el.closest('code,pre,script,style,#pvdb-lang-btn,textarea,[translate=no],[data-i18n-skip]')||!el.getClientRects().length||getComputedStyle(el).visibility==='hidden')continue;
  for(const n of el.childNodes)if(n.nodeType===3){if(n.data.trim())count++;add(n.data)}
  for(const k of ['aria-label','title','placeholder','alt'])add(el.getAttribute(k));
 }return {count,candidates:[...a],title:document.title};
}'''

def run(b):
    results={}
    for path in paths:
        ctx=b.new_context(service_workers='block',viewport={'width':1440,'height':960});ctx.route('**/*',route);p=ctx.new_page();errors=[]
        p.on('pageerror',lambda e:errors.append(str(e)[:150]))
        p.goto('https://pvdp.test'+path,wait_until='domcontentloaded',timeout=20000)
        p.wait_for_function('!!window.PVDB_i18n',timeout=3500);p.wait_for_timeout(700)
        one=[]
        for lang in ['en','zh','en']:
            p.evaluate('l=>PVDB_i18n.setLang(l)',lang);p.wait_for_timeout(420);one.append(p.evaluate(SCAN))
        assert not errors, (path,errors)
        assert one[0]['count']>10 and one[1]['candidates'], path
        assert not one[0]['candidates'] and not one[2]['candidates'], path
        assert one[0]['title']==one[2]['title']!=one[1]['title'], path
        results[path]={'views':one,'errors':errors}
        print(path,[(x['count'],len(x['candidates'])) for x in one],errors[:2],flush=True);ctx.close()
    return results
if __name__=='__main__':
    with sync_playwright() as pw:
        b=pw.chromium.launch(channel='chrome');data=run(b);b.close()
    if len(sys.argv)>1:Path(sys.argv[1]).write_text(json.dumps(data,ensure_ascii=False),encoding='utf8')
