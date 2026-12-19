from check_four import sync_playwright,route,SCAN
import json,sys
from pathlib import Path
with sync_playwright() as pw:
 b=pw.chromium.launch(channel='chrome');p=b.new_page();p.route('**/*',route);p.goto('https://pvdp.test/variants/dashboard.html');p.wait_for_timeout(750)
 result={}
 for ident in ['tobrfv','pstvd','gcva','overview']:
  p.locator('#vdx-virus').select_option(ident,timeout=2500);p.wait_for_timeout(350)
  tabs=p.locator('#vdx-tabs .vdx-tab');print(ident,tabs.count(),flush=True)
  for j in range(tabs.count()):
   tabs.nth(j).evaluate('el=>el.click()');p.wait_for_timeout(460);data=p.evaluate(SCAN);result[ident+str(j)]=data['candidates']
 Path(sys.argv[1]).write_text(json.dumps(result,ensure_ascii=False),encoding='utf8');b.close()
 assert len(result)==14 and not any(result.values()), 'Dashboard tab language regression'
