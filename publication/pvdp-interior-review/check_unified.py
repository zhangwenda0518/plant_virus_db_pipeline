from pathlib import Path
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright
import json,sys
S=Path(__file__).resolve().parent;D=S.parents[1]/'src/web/site';F=S/'unified-nav';F.mkdir(exist_ok=True)
from check_workspace import Workspace
role='admin';w=Workspace();errors=[];writes=[];report=[]
def serve(r):
 u=urlsplit(r.request.url);k=u.path
 if r.request.method!='GET':writes.append(k);return r.abort()
 if u.netloc!='pvdp.test':return r.abort()
 if k=='/account/whoami':return r.fulfill(json={'email':'preview@example.test','is_admin':role=='admin','logged_in':True} if role!='guest' else {},status=200 if role!='guest' else 401)
 if k in w.samples:return r.fulfill(json=w.samples[k])
 f=(D/k.lstrip('/')).resolve()
 if k.endswith('/'):f=f/'index.html'
 if f.is_relative_to(D.resolve()) and f.is_file() and f.suffix in ('.js','.css','.html','.woff2','.svg','.json','.webp','.jpg','.png') and f.stat().st_size<10000000:return r.fulfill(path=f)
 return r.abort()
with sync_playwright() as pw:
 b=pw.chromium.launch(channel='chrome');ctx=b.new_context(service_workers='block');ctx.route('**/*',serve);p=ctx.new_page();p.set_default_timeout(4000);p.on('pageerror',lambda e:errors.append(str(e)[:100]))
 def go(path):
  p.goto('https://pvdp.test'+path,wait_until='domcontentloaded');p.wait_for_selector('#pvdb-nav');p.wait_for_timeout(500)
 def measure(path):
  for width in (1920,1440,1366,1280,1200,1024,768,390,320):
   p.set_viewport_size({'width':width,'height':860});p.wait_for_timeout(100)
   a=p.evaluate("""()=>{let n=document.querySelector('#pvdb-nav'),r=n.getBoundingClientRect(),c=[...n.children].map(x=>x.getBoundingClientRect()).filter(x=>x.width&&x.height).sort((a,b)=>a.left-b.left);return [n.scrollWidth-n.clientWidth,document.documentElement.scrollWidth-innerWidth,Math.round(r.height),c.some((x,i)=>i&&x.left<c[i-1].right-1),...['.pv-agent','#pvdb-search-trigger','.pv-home'].map(k=>!!n.querySelector(k).offsetWidth)]}""")
   report.append([path,role,width,a]);
   if width in (1280,390,1920) and role=='admin':p.screenshot(path=str(F/(path+str(width)+'.png')))
 go('/');measure('home');p.set_viewport_size({'width':1366,'height':860});p.wait_for_timeout(280)
 print('admin',p.locator('.pv-admin-menu').count(),p.locator('#pvai-btn').count());p.locator('#pvdbAcct > summary').click();p.locator('.pv-admin-menu summary').click();assert p.locator('.pv-admin-menu a').first.is_visible();p.keyboard.press('Escape');assert not p.locator('#pvdbAcct').evaluate('n=>n.open');p.locator('#home-showcase').scroll_into_view_if_needed();p.wait_for_timeout(400);p.locator('.home-ai').screenshot(path=str(F/'gallery.png'));p.keyboard.press('Control+k');p.wait_for_timeout(400);assert p.evaluate('document.activeElement.getAttribute("role")==="combobox"');print('palette',p.evaluate('document.activeElement.outerHTML.slice(0,104)'));p.keyboard.press('Escape');p.wait_for_timeout(250)
 p.locator('#mode-agent').click();p.locator('#ask-text').fill('Preview draft');p.locator('#ask-text').press('Enter');p.wait_for_url('**/agent/**');p.wait_for_selector('#composer');p.wait_for_timeout(650);assert p.locator('#composer').input_value()=='Preview draft';assert 'Preview' not in p.url;print('draft restored');p.locator('#btn-context').click();p.wait_for_selector('#context-panel');p.screenshot(path=str(F/'panel.png'));p.keyboard.press('Escape');p.locator('.ag-fold').first.click();assert p.locator('#project-list').is_hidden();p.locator('.ag-fold').first.click();measure('agent');p.evaluate("PVDB_i18n.setLang('zh')");measure('agent-zh')
 p.set_viewport_size({'width':1280,'height':860});go('/');p.locator('#gsq').click();p.locator('#gsq').fill('PVDP');p.wait_for_selector('#gsres [data-ai]');p.locator('#gsres [data-ai]').first.click();p.wait_for_selector('#composer');assert p.locator('#composer').input_value()=='PVDP';print('results handoff verified')
 for role in ['guest','member']:
  go('/');assert not p.locator('.pv-admin-menu').count();measure('home-zh' if role=='guest' else 'member');p.evaluate("PVDB_i18n.setLang('en')")
 issues=[x for x in report if x[3][0]>1 or x[3][1]>1 or x[3][3] or not all(x[3][4:6]) or (x[2]>=1200 and not x[3][6])];print('errors',errors,'writes',writes,'issues',issues[:12]);(F/'report.json').write_text(json.dumps(dict(states=report,errors=errors,writes=writes,issues=issues)),encoding='utf8');b.close();assert not errors and not writes and not issues