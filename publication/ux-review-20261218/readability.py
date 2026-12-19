"""Read visible public documentation and check its navigation, not the services."""
from observe import OUT, start, snap, openpage, sync_playwright, datetime, timezone, json
with sync_playwright() as pl:
    b=pl.chromium.launch(channel='chrome')
    log={'utc':datetime.now(timezone.utc).isoformat(),'chrome':b.version}
    paths={'about':'/about.html','api':'/help/api.html','tutorial':'/help/tutorial-zh.html'}
    for key in ['about','methods','api','tutorial']:
        if key not in paths:continue
        d=log[key]={};c,p=start(b,390)
        try:
            openpage(p,d,paths[key]);d['width']=p.evaluate('document.documentElement.scrollWidth')
            if key=='about':
                links=p.locator('a:visible').evaluate_all('els=>els.filter(e=>/methods/i.test(e.innerText)&&e.origin===location.origin).map(e=>[e.innerText,e.pathname+e.search+e.hash])')
                d['links']=links
                if links: paths['methods']=links[0][1]
            if key=='methods':
                snap(p,d,'methods390')
                d['anchor']=p.evaluate('()=>location.hash?!!document.getElementById(location.hash.slice(1)):null')
            if key=='api':
                d['doc_headings']=p.locator('h2:visible,h3:visible,h4:visible').evaluate_all('els=>els.filter(e=>/MCP|Skills|OpenAPI|machine-readable/i.test(e.innerText)).map(e=>[e.innerText.slice(0,70),Math.round(e.getBoundingClientRect().top+scrollY)])')
                d['overhang']=p.evaluate('''()=>[...document.querySelectorAll('pre,table,code,p')].filter(e=>e.getBoundingClientRect().right>innerWidth+8).map(e=>[e.tagName,Math.round(e.getBoundingClientRect().right)]).sort((a,b)=>b[1]-a[1]).slice(0,5)''')
            if key=='tutorial':
                d['missing']=p.locator('img:visible').evaluate_all('els=>els.filter(x=>x.complete&&!x.naturalWidth).map(x=>x.getAttribute("src")).slice(0,6)')
            print(key,{k:d[k] for k in ('http','width','links','doc_headings','overhang','missing','failed_http') if k in d},flush=True)
        except Exception as e:d['exception']=str(e)[:125];print(d['exception'])
        finally:c.close()
    b.close()
    (OUT/'readability.json').write_text(json.dumps(log,ensure_ascii=False,indent=2),encoding='utf8')

