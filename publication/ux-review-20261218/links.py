"""Inspect only public footer destinations. Do not use their forms."""
from observe import OUT, start, snap, openpage, sync_playwright, datetime, timezone, json

allowed={'/help/api.html':'api','/help/tutorial-zh.html':'tutorial','/privacy.html':'privacy','/license.html':'license','/metabuli/#inputCard':'sample'}
with sync_playwright() as pl:
    b=pl.chromium.launch(channel='chrome')
    c,p=start(b,390)
    record={'utc':datetime.now(timezone.utc).isoformat(),'chrome':b.version}
    openpage(p,record,'/')
    record['links']=p.locator('footer a:visible').evaluate_all('els=>els.map(e=>[e.innerText.trim(),e.getAttribute("href")]).filter(x=>x[1].startsWith("/"))')
    print(record['links'],flush=True)
    c.close()
    for label,path in record['links']:
        if path not in allowed: continue
        name=allowed[path]+'390';d=record[name]={}
        c,p=start(b,390)
        try:
            openpage(p,d,path);snap(p,d,name)
            d['anchor']=p.evaluate('()=>location.hash?!!document.getElementById(location.hash.slice(1)):null')
            print(name,d['http'],d['pageW'],d['lang'],d['anchor'],flush=True)
        except Exception as e:d['exception']=str(e)[:125];print(name,d['exception'],flush=True)
        finally:c.close()
    b.close()
    (OUT/'links.json').write_text(json.dumps(record,ensure_ascii=False,indent=2),encoding='utf8')

