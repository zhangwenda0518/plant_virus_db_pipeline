from pathlib import Path
from urllib.parse import urlsplit
import sys,json
from playwright.sync_api import sync_playwright
F=Path(__file__).resolve().parent; D=F.parents[1]/'src/web/site';sys.path.insert(0,str(F.parent/'pvdp-interior-review'));from check_interactions import change
live='--live' in sys.argv
root='https://pvdp.cn' if live else 'https://pvdp.test'
def route(r):
 u=urlsplit(r.request.url);k=u.path
 if r.request.method!='GET' or not root.endswith(u.netloc):return r.abort()
 if k not in ['/lib/site-nav.js','/i18n.js','/analyze/','/data/i18n_vocab.json'] and not k.endswith('.css'):return r.abort()
 if live:return r.continue_()
 f=D/k.lstrip('/')
 if k.endswith('/'):f=f/'index.html'
 if f.is_file():return r.fulfill(path=f)
 return r.abort()
with sync_playwright() as pw:
 b=pw.chromium.launch(channel='chrome');pg=b.new_page(viewport={'width':1440,'height':840},service_workers='block');pg.route('**/*',route);pg.set_default_timeout(5000);errors=[];pg.on('pageerror',lambda e:errors.append(str(e)[:90]));pg.goto(root+'/analyze/',timeout=14000);rail=pg.locator('#pv-analysis-rail');rail.wait_for();pg.wait_for_timeout(300);out=[]
 for lang in ['en','zh']:
  change(pg,lang)
  for width in [1440,1280,1200,390]:
   pg.set_viewport_size({'width':width,'height':820});pg.wait_for_timeout(130)
   if width<1200:pg.locator('#pv-rail-open').click()
   assert rail.is_visible() and rail.locator('.pa-base a[aria-current]').get_attribute('href')=='/analyze/'
   assert rail.locator(':scope > details').count()==3 and rail.locator('a').first.get_attribute('href')=='/analyze/'
   assert pg.evaluate('document.documentElement.scrollWidth-innerWidth')<2
   if width==1440:
    rail.screenshot(path=str(F/f'workbench-{lang}.png'));group=pg.locator('.grp:has(.am-menu)>.grp-btn');group.press('ArrowDown');pg.wait_for_timeout(250);menu=pg.locator('.am-menu');assert menu.locator('a').first.get_attribute('href')=='/analyze/';assert set(menu.locator('.am-more span, .am-category span').all_text_contents())=={'›'};menu.screenshot(path=str(F/f'analysis-{lang}.png'));pg.keyboard.press('Escape')
   if width<1200:pg.keyboard.press('Escape')
   out.append([lang,width])
 print(out,errors);assert not errors;(F/('workbench-live.json' if live else 'workbench-test.json')).write_text(json.dumps(out));b.close()