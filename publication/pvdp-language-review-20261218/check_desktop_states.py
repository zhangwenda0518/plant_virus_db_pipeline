"""Offline language, account rendering and desktop checks. No real accounts or writes."""
from check_four import D,sync_playwright,SCAN
from urllib.parse import urlsplit
import json,sys
from pathlib import Path
pages=['/help/index.html','/download.html','/help/api.html','/help/mcp.html','/variants/dashboard.html']
def serve(r):
    u=urlsplit(r.request.url);path=u.path
    if u.netloc!='pvdp.test' or r.request.method!='GET':return r.abort()
    if path=='/api/agent/v2/whoami':return r.fulfill(json={'logged_in':state!='guest'})
    if path=='/api/agent/v2/tokens':
        if state=='offline':return r.abort()
        return r.fulfill(json={'count':1,'tokens':[dict(name='Demo',token_prefix='TEST',created_at='2026',expires_at='2027',daily_byte_limit=100)]})
    f=(D/path.lstrip('/')).resolve()
    if f.is_relative_to(D.resolve()) and f.is_file() and (path in pages or f.suffix in ['.css','.woff2'] or path in ['/i18n.js','/lib/site-nav.js','/lib/autofill-guard.js','/data/i18n_vocab.json','/data/download_manifest.json']):return r.fulfill(path=f)
    return r.abort()
measure="""()=>({overflow:Math.max(0,document.documentElement.scrollWidth-innerWidth),clips:[...document.querySelectorAll('button,h1,h2,h3,summary,label,nav a,th')].filter(x=>x.clientWidth&&x.scrollWidth>x.clientWidth+2&&['hidden','clip'].includes(getComputedStyle(x).overflowX)).map(x=>x.textContent.trim().slice(0,48))})"""
report=[];state='guest'
with sync_playwright() as pw:
    b=pw.chromium.launch(channel='chrome');p=b.new_page(service_workers='block');p.route('**/*',serve);errors=[];p.on('pageerror',lambda e:errors.append(str(e)))
    for path in pages:
        state='guest';p.goto('https://pvdp.test'+path);p.wait_for_timeout(750)
        for state in (['guest','member','offline','guest'] if 'mcp' in path else ['guest']):
            if 'mcp' in path:
                p.locator('#tok-refresh').click(timeout=2500);p.wait_for_timeout(350)
            for lang in ['en','zh','en']:
                p.evaluate('l=>PVDB_i18n.setLang(l)',lang);p.wait_for_timeout(320)
                status=''
                if 'mcp' in path:
                    status=p.locator('#tok-status').inner_text();action=p.locator('#tok-list button').all_text_contents()
                    print(state,lang,status,action,flush=True)
                    expected={'guest':['Sign in','请登录'],'member':['Signed in','已登录'],'offline':['Token service unavailable','令牌服务暂不可用']}[state][lang=='zh']
                    assert expected in status and bool(action)==(state=='member')
                    if action:assert 'Demo' in p.locator('#tok-list').inner_text() and (action==['Revoke'])==(lang=='en')
                if 'index.html' in path and lang=='zh':
                    print(p.locator('.note').filter(has_text='独立复现').inner_text()[-65:]);assert '独立复现' in p.locator('body').text_content()
                for w in [1280,1366,1440,1920,2560]:
                    p.set_viewport_size(dict(width=w,height=900));p.wait_for_timeout(90)
                    report.append(dict(path=path,state=state,lang=lang,width=w,status=status,**p.evaluate(measure)))
    b.close()
Path(sys.argv[1]).write_text(json.dumps(dict(rows=report,errors=errors),ensure_ascii=False,indent=1),encoding='utf8')
print('checks',len(report),'overflow',sum(bool(x['overflow']) for x in report),'clips',sum(bool(x['clips']) for x in report),errors[:3]);assert not errors and not any(x['overflow'] or x['clips'] for x in report)
