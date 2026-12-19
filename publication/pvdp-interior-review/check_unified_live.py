from pathlib import Path
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright
import json,sys
S=Path(__file__).resolve().parent;D=S.parents[1]/'src/web/site';F=S/'unified-nav';F.mkdir(exist_ok=True)
from check_workspace import Workspace
role='guest';w=Workspace();errors=[];writes=[];report=[]
def serve(r):
 u=urlsplit(r.request.url);k=u.path
 if r.request.method!='GET':writes.append(k);return r.abort()
 if u.netloc!='39.106.101.94':return r.abort()
 if k=='/account/whoami':return r.fulfill(json={'email':'preview@example.test','is_admin':role=='admin','logged_in':True} if role!='guest' else {},status=200 if role!='guest' else 401)
 if k in w.samples:return r.fulfill(json=w.samples[k])
 if k in ['/','/agent/','/data/i18n_vocab.json','/data/global_search_index.json'] or k.endswith(('.woff2','.svg','.css','.js')):return r.continue_()
 return r.abort()
with sync_playwright() as pw:
 b=pw.chromium.launch(channel='chrome');ctx=b.new_context(service_workers='block');ctx.route('**/*',serve);p=ctx.new_page();p.set_default_timeout(4000);p.on('pageerror',lambda e:errors.append(str(e)[:100]))
 def go(path):
  p.goto('https://39.106.101.94'+path,wait_until='domcontentloaded');p.wait_for_selector('#pvdb-nav');p.wait_for_timeout(500)
 p.set_default_timeout(12000);p.set_viewport_size({'width':1440,'height':920});go('/');p.wait_for_selector('#mode-agent');assert p.locator('.pv-agent').is_visible() and not p.locator('#pvai-btn').count();assert p.locator('#pv-up-title').is_visible();p.screenshot(path=str(F/'live-home.png'));p.keyboard.press('Control+k');p.wait_for_selector('input[role=combobox]');p.keyboard.press('Escape');p.locator('#mode-agent').click();p.locator('#ask-text').fill('Preview draft');p.locator('#ask-text').press('Enter');p.wait_for_selector('#composer');p.wait_for_timeout(900);assert p.locator('#composer').input_value()=='Preview draft';p.locator('#btn-context').click();p.wait_for_selector('#context-panel');p.wait_for_timeout(240);p.screenshot(path=str(F/'live-agent.png'));print('live draft and context, palette OK',errors,writes);b.close()