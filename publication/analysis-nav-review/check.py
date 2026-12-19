from pathlib import Path
import sys,json
from playwright.sync_api import sync_playwright
F=Path(__file__).resolve().parent
sys.path.insert(0,str(F.parent/'pvdp-interior-review'))
from check_pages import LocalPages,SITE
from check_interactions import change
with sync_playwright() as pw:
 b=pw.chromium.launch(channel='chrome');p=b.new_page(viewport={'width':1366,'height':750});p.set_default_timeout(3000)
 r=LocalPages();r.content='<html lang="en"><head><meta charset="utf-8"><script src="/lib/site-nav.js"></script></head><body style="margin:0;background:#f5f9fc"></body></html>';p.route('**/*',r.serve);errors=[];p.on('pageerror',lambda e:errors.append(str(e)))
 p.goto(SITE+'/help/');p.wait_for_timeout(400)
 menu=p.locator('.am-menu');group=p.locator('.grp:has(.am-menu)>.grp-btn');cats=menu.locator('.am-category');data=[]
 for width in (1366,1200,1920,390,320):
  p.set_viewport_size({'width':width,'height':750});p.mouse.move(1,700)
  for lang in ['en','zh']:
   change(p,lang);p.wait_for_timeout(120)
   if width<1200 and not group.is_visible():p.locator('.nav-toggle').click()
   group.focus();group.press('ArrowDown');p.wait_for_timeout(170);assert menu.is_visible()
   for i,n in enumerate([5,3,4]):
    cat=cats.nth(i)
    if width>=1200:cat.hover()
    else:cat.click()
    p.wait_for_timeout(160);panel=menu.locator('.am-panel:visible');assert panel.count()==1
    assert panel.locator(':scope > a,:scope > .am-tool').count()==n,(width,lang,i,panel.inner_text())
    rect=menu.bounding_box();assert rect['x']>=-1 and rect['x']+rect['width']<=width+1,rect
    if width in (1366,390) and (lang=='en' or i==2):menu.screenshot(path=str(F/f'{width}-{lang}-{i}.png'))
    more=panel.locator('.am-more').first;more.click();assert panel.locator('.am-children:visible a').count()>0;more.click();data.append([width,lang,i,n]);cat.focus()
   cats.last.press('ArrowUp');assert cats.nth(1).get_attribute('aria-expanded')=='true';p.keyboard.press('ArrowRight');assert p.locator('.am-panel a:focus').count()==1;p.keyboard.press('ArrowLeft');assert p.locator('.am-category:focus').count()==1;p.keyboard.press('Escape');assert not menu.is_visible()
 goals=[('/ncbisub/',0),('/docking/',1),('/tools/phylo-marker/',2)]
 p.set_viewport_size({'width':1280,'height':720})
 for path,i in goals:
  p.goto(SITE+path);group.press('ArrowDown');assert cats.nth(i).get_attribute('aria-expanded')=='true';p.keyboard.press('Escape')
 print(len(data),errors);assert not errors;(F/'results.json').write_text(json.dumps(data));b.close()
