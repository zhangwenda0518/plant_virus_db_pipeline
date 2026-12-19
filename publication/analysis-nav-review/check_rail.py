from pathlib import Path
import re,json,hashlib,shutil,os
p=Path('src/web/site/lib/site-nav.js');s=p.read_text(encoding='utf8')
F=Path('publication/analysis-nav-review');F.mkdir(exist_ok=True);B=Path(os.environ['TEMP'])/('pvdp-analysis-nav-'+hashlib.sha256(str(p.resolve()).encode()).hexdigest()[:8]);B.mkdir(exist_ok=True)
def save(f,x):
 f=Path(f);b=B/f;b.parent.mkdir(exist_ok=True,parents=True)
 if f.is_file() and not b.exists():shutil.copy2(f,b)
 t=f.with_suffix(f.suffix+'.pvtmp');t.write_bytes(x if isinstance(x,bytes)else x.encode());os.replace(t,f)
import subprocess as sp,urllib.request as u,concurrent.futures as cf
B=B/'sidebar';B.mkdir(exist_ok=True);D=Path('src/web/site');base='https://39.106.101.94';paths=re.findall(r"^      \{ t: '[^']+', h: '([^']+)'",s[s.index("{ sec: true, t: 'Identification"):s.index("{ t: 'Data & Support'")],re.M)
import sys
from playwright.sync_api import sync_playwright
from lxml import html
sys.path.insert(0,str(F.parent/'pvdp-interior-review'));from check_pages import LocalPages,SITE
with sync_playwright() as pw:
 b=pw.chromium.launch(channel='chrome');pg=b.new_page();pg.set_default_timeout(3000);r=LocalPages();pg.route('**/*',r.serve);errors=[];pg.on('pageerror',lambda e:errors.append(str(e)[:95]));out=[]
 for i,path in enumerate(paths):
  doc=html.fromstring((B/f'{i}.html').read_text(encoding='utf8'))
  for el in doc.xpath('//script[not(contains(@src,"/lib/site-nav.js"))]|//iframe|//object|//meta[@http-equiv]'):el.drop_tree()
  for el in doc.iter():
   for k in list(el.attrib):
    if k.startswith('on'):del el.attrib[k]
  r.content=html.tostring(doc,encoding='unicode');pg.set_viewport_size(dict(width=1440,height=830));pg.goto(SITE+path);pg.wait_for_selector('#pv-analysis-rail');pg.wait_for_timeout(110)
  for w in [1440,1366,1280,390]:
   pg.set_viewport_size(dict(width=w,height=820));pg.wait_for_timeout(65)
   if w==1280:pg.evaluate("PVDB_i18n.setLang('zh')")
   if w<1366:pg.locator('#pv-rail-open').click()
   rect=pg.evaluate('''()=>{let rail=document.querySelector('#pv-analysis-rail'),n=document.querySelector('#pvdb-nav'),a=rail.querySelector('a[aria-current]');return [Math.round(rail.getBoundingClientRect().width),Math.round(rail.getBoundingClientRect().top-n.getBoundingClientRect().bottom),Math.round(n.getBoundingClientRect().left),document.documentElement.scrollWidth-innerWidth,rail.scrollWidth-rail.clientWidth,!!a?.offsetWidth,rail.querySelectorAll(':scope>details').length]}''')
   if w==1440 and i in [0,5,9]:pg.locator('#pv-analysis-rail').screenshot(path=str(F/f'rail-{i}.png'))
   if w<1366:pg.keyboard.press('Escape');assert pg.locator('#pv-rail-open').is_visible()
   out.append([i,w,rect]);
  pg.evaluate("PVDB_i18n.setLang('en')")
 print('states',len(out),'errors',errors[:3],'issues',[x for x in out if x[2][1:]!=[0,0,0,0,True,3]][:18]);save(F/'rail-results.json',json.dumps(out,indent=1));b.close();assert not errors and all(x[2][1:]==[0,0,0,0,True,3] for x in out)