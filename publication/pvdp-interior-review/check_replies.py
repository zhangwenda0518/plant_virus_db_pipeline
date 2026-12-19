from pathlib import Path
import json,sys
S=Path(__file__).resolve().parent;D=S.parents[1]/'src/web/site';R=S/'render-review';R.mkdir(exist_ok=True);read=lambda p:p.read_text(encoding='utf8')
sys.path.insert(0,str(S));import check_workspace as cw
code=read(D/'agent/agent.js')
code=code.rsplit('})();',1)[0]+'window.testUI={appendDelta,finalizeDone,selectConversation};})();'
router=cw.Workspace();msg='## Example report\n**Preview only** — [Documentation](/help/)\n\n- One\n- Two\n\n| Field | Value |\n| --- | --- |\n| Mode | Preview |\n\n> Sample note\n\nInline: \x60report.txt\x60'
msg+='\n\nInline $x^2$ and \\(y^2\\)\n\n$z = 3$\n\n\x60\x60\x60text\nhello\n\x60\x60\x60'
refs=[{'title':'Example article','doi':'10.1234/demo'},{'source':'Example index','snapshot':'2026','truncated':True}]
router.samples['/api/agent/conversations/demo']={'conversation':{'id':'demo','title':'Demo','project_id':'preview','messages':[{'role':'assistant','content':msg,'meta':{'evidence':refs,'model':'local','model_label':'Preview'}}]}}
def serve(route):
 if cw.urlsplit(route.request.url).path in ['/lib/markdown-it/markdown-it.umd.min.js','/lib/katex/katex.min.js']:return route.fulfill(path=D/cw.urlsplit(route.request.url).path.lstrip('/'))
 if cw.urlsplit(route.request.url).path=='/agent/agent.js':return route.fulfill(body=code,content_type='application/javascript')
 return router.serve(route)
with cw.sync_playwright()as pw:
 b=pw.chromium.launch(channel='chrome');ctx=b.new_context(viewport={'width':1440,'height':900},service_workers='block');ctx.route('**/*',serve);p=ctx.new_page();p.set_default_timeout(5000);p.goto(cw.SITE+'/agent/');p.wait_for_selector('.ag-welcome-kicker');p.wait_for_timeout(350);checks={};fragments=[];p.evaluate('r=>{window.refs=r}',refs);p.on('pageerror',lambda err:print(str(err)[:140]))
 for name,expr in [('stream','async m=>{await testUI.selectConversation("demo");document.querySelector("#messages").replaceChildren();testUI.appendDelta(m)}'),('final','m=>testUI.finalizeDone({evidence:window.refs,answer:m,model:"local",model_label:"Preview"},"Example",{})'),('history','m=>testUI.selectConversation("demo")')]:
  if name=='final':router.samples['/api/agent/conversations']={'conversations':[{'id':'demo','title':'Demo','project_id':'preview'}]}
  print(name);p.evaluate(expr,msg);p.wait_for_timeout(300);box=p.locator('#messages .ag-msg-assistant .ag-md').last;fragments.append(box.inner_html());checks[name]=box.evaluate('e=>Object.fromEntries(["strong","code","a","table","li","blockquote",".katex",".ag-code-copy"].map(k=>[k,e.querySelectorAll(k).length]))');box.screenshot(path=str(R/(name+'.png')))
 checks['links']=p.locator('.ag-sources a').count();checks['sources']=p.locator('.ag-sources li').count()
 cw.change(p,'zh');p.wait_for_timeout(350);checks['zh']=p.locator('.ag-evidence summary').inner_text();checks['zhCopy']=p.locator('.ag-code-copy').inner_text()
 p.set_viewport_size({'width':360,'height':800});p.wait_for_timeout(350);checks['overflow']=p.evaluate('document.documentElement.scrollWidth-innerWidth');b.close();checks['final_equals_history']=fragments[1]==fragments[2];checks['writes']=router.writes;print(checks);(R/'render.json').write_text(json.dumps(checks),encoding='utf8')
assert all(checks[k]['table']==1 and checks[k]['.katex']==3 and checks[k]['li']==2 and checks[k]['blockquote']==1 for k in ('stream','final','history'))
assert checks['links']==1 and checks['sources']==2 and checks['final_equals_history'] and not checks['overflow'] and not checks['writes']
assert checks['zh']=='来源与工具记录' and checks['zhCopy']=='复制代码'
