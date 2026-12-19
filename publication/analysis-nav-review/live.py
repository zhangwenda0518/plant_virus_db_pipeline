from playwright.sync_api import sync_playwright
from urllib.parse import urlsplit
from pathlib import Path
import json,re
F=Path(__file__).resolve().parent
base='https://39.106.101.94'
paths=["/identify/","/tools/wasm-consensus/","/taxablast/","/orfann/","/ncbisub/","/virus-structure/","/docking/","/pamirdb/","/tools/sdt/","/tools/phylo/","/tools/evolution/","/tools/walrus/app/index.html"]
with sync_playwright() as pw:
 b=pw.chromium.launch(channel='chrome');pg=b.new_page(viewport={'width':1440,'height':860},service_workers='block');pg.set_default_timeout(4500);out=[]
 def allow(r):
  q=r.request;url=urlsplit(q.url);k=url.path
  if q.method=='GET' and url.netloc=='39.106.101.94' and (k in paths or k in ['/lib/site-nav.js','/i18n.js','/data/i18n_vocab.json'] or k.endswith(('.woff2','.css'))):return r.continue_()
  return r.abort()
 pg.route('**/*',allow)
 for i,path in enumerate(paths):
  try:
   resp=pg.goto(base+path,wait_until='domcontentloaded',timeout=9000);pg.wait_for_selector('#pv-analysis-rail a[aria-current]');pg.wait_for_timeout(180)
   item=pg.evaluate('''()=>{let rail=document.querySelector('#pv-analysis-rail'),nav=document.querySelector('#pvdb-nav');return [rail.querySelector('a[aria-current]').pathname,rail.querySelectorAll(':scope>details').length,document.documentElement.scrollWidth-innerWidth,rail.scrollWidth-rail.clientWidth,Math.round(rail.getBoundingClientRect().top-nav.getBoundingClientRect().bottom)]}''');out.append([path,resp.status,item]);
   if i in [0,5,9]:pg.locator('#pv-analysis-rail').screenshot(path=str(F/f'live-{i}.png'))
  except Exception as e:out.append([path,str(e)[:85]])
 print('checked',len(out),'exceptions',[x for x in out if x[1]!=200 or x[2]!=[x[0],3,0,0,0]]);(F/'live.json').write_text(json.dumps(out,indent=1));b.close()