"""Local display only. No remote accounts, uploads, or real API operations."""
from check_four import sync_playwright,SCAN,D
from urllib.parse import urlsplit
import json,sys
from pathlib import Path
paths=['/help/','/download.html','/help/api.html','/help/mcp.html']
def serve(route):
    u=urlsplit(route.request.url);p=u.path
    if u.netloc!='pvdp.test' or route.request.method!='GET':return route.abort()
    if p in paths+['/i18n.js','/lib/site-nav.js','/lib/autofill-guard.js','/data/i18n_vocab.json','/data/download_manifest.json']:
        return route.fulfill(path=D/('help/index.html' if p=='/help/' else p[1:]))
    if p=='/api/v1':return route.fulfill(json={'modules':{'Demo':{'label':'PVDP','datasets':[{'endpoint':'/example','count':3,'description':'PVDP','filter':['x'],'search':['x']}]}},'custom_endpoints':[]})
    if p=='/api/agent/v2/whoami':return route.fulfill(json={'logged_in':False})
    return route.abort()
with sync_playwright() as pw:
    b=pw.chromium.launch(channel='chrome');report={}
    for idx,path in enumerate(paths):
        ctx=b.new_context(service_workers='block');ctx.route('**/*',serve);p=ctx.new_page();errors=[]
        p.on('pageerror',lambda e:errors.append(str(e)[:130]))
        p.goto('https://pvdp.test'+path,wait_until='domcontentloaded');p.wait_for_timeout(750)
        selector=['#help-filter','#dlq','#catalog-search','#tok-name'][idx]
        p.locator(selector).click(timeout=3500)
        p.locator(selector).fill(['MCP','TSV','example','Demo'][idx],timeout=3500)
        results=[]
        for lang in ['en','zh','en']:
            p.evaluate('lang=>PVDB_i18n.setLang(lang)',lang);p.wait_for_timeout(430)
            scan=p.evaluate(SCAN);label=p.locator(['#help-count','#dlcount','#catalog-count','#tok-status'][idx]).text_content()
            assert p.locator(selector).input_value()==['MCP','TSV','example','Demo'][idx]
            if idx==3:assert p.locator('#overview + .card > p:first-child').text_content().count('/mcp')==1
            results.append([lang,scan['title'],label,len(scan['candidates']),scan['candidates'][:2] if lang=='en' else []])
        assert not errors and not results[0][3] and not results[2][3] and results[0][2]==results[2][2] and results[0][2]!=results[1][2], results
        print(path,results,errors[:2],flush=True);report[path]=[results,errors];ctx.close()
    b.close();Path(sys.argv[1]).write_text(json.dumps(report,ensure_ascii=False),encoding='utf8')
