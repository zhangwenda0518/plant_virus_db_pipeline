from pathlib import Path
from playwright.sync_api import sync_playwright
from urllib.parse import urlsplit
import json,sys
F=Path(__file__).resolve().parent
sys.path.insert(0,str(F.parent/'pvdp-interior-review'))
from check_pages import LocalPages,SITE
from check_interactions import change
origin='--origin' in sys.argv
live=origin or '--live' in sys.argv
if live:SITE='https://pvdp.cn'
with sync_playwright() as pw:
 b=pw.chromium.launch(channel='chrome');p=b.new_page(service_workers='block');p.set_default_timeout(6000);r=LocalPages();r.content='<html lang="en"><head><meta charset="utf-8"><script src="/lib/site-nav.js"></script></head><body></body></html>';results=[]
 def route(req):
  q=req.request;k=urlsplit(q.url)
  if origin:
   name=Path(__import__('os').environ['PVDP_TEST_ORIGIN'])/(k.path.strip('/').replace('/','-') or 'home')
   if name.is_file():return req.fulfill(path=name,content_type='application/javascript' if k.path.endswith('.js') else 'text/css' if k.path.endswith('.css') else 'text/html; charset=utf-8')
   return req.abort()
  if not live:return r.serve(req)
  if q.method=='GET' and k.netloc=='pvdp.cn' and (q.resource_type=='document' or k.path in ['/lib/site-nav.js','/i18n.js','/data/i18n_vocab.json'] or k.path.endswith('.css')):return req.continue_()
  return req.abort()
 p.route('**/*',route)
 for width,lang in [(1440,'en'),(390,'zh')]:
  p.set_viewport_size({'width':width,'height':820})
  for i,dest in enumerate(['/identify/','/virus-structure/','/tools/sdt/']):
   p.goto(SITE+'/',wait_until='domcontentloaded',timeout=14000);p.wait_for_selector('#pvdb-nav');p.wait_for_timeout(300);change(p,lang)
   if width<1200:p.locator('.nav-toggle').click()
   p.locator('.grp:has(.am-menu)>.grp-btn').click();menu=p.locator('.am-menu');menu.locator('.am-category').nth(i).click();assert menu.locator('.am-panel').nth(i).is_visible() and urlsplit(p.url).path=='/'
   link=menu.locator('.am-destination').nth(i);name=link.inner_text();assert link.get_attribute('href')==dest
   if i==0:menu.screenshot(path=str(F/('links-'+str(width)+'.png')))
   with p.expect_response(lambda x:x.request.resource_type=='document' and urlsplit(x.url).path==dest) as response:link.click()
   p.wait_for_url(SITE+dest,wait_until='domcontentloaded');assert response.value.status==200;results.append([width,name,dest,response.value.status])
 print(results);(F/('origin-links.json' if origin else 'live-links.json' if live else 'local-links.json')).write_text(json.dumps(results,ensure_ascii=False),encoding='utf8');b.close()