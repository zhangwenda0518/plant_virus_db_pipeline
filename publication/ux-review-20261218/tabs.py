"""Public profile navigation only; log tab labels and bounds, not record data."""
from observe import OUT, start, openpage, sync_playwright, datetime, timezone, json
with sync_playwright() as pl:
    b=pl.chromium.launch(channel='chrome');c,p=start(b,390)
    log={'utc':datetime.now(timezone.utc).isoformat(),'chrome':b.version,'observations':[]}
    try:
        openpage(p,log,'/viruspage/')
        target='Cucumber mosaic virus'
        p.get_by_text(target,exact=True).first.click();p.wait_for_timeout(2500)
        tabs=p.locator('.module-tabs a:visible')
        log['tab_count']=tabs.count()
        for i in range(min(5,log['tab_count'])):
            if i:
                tabs.nth(i).click();p.wait_for_timeout(2300)
            item=p.evaluate(r'''()=>{let a=document.querySelector('.module-tabs a.on'); if(!a)return {};let r=a.getBoundingClientRect();return {page:location.pathname,label:a.innerText.split('\n')[0],left:Math.round(r.left),right:Math.round(r.right),pageWidth:document.documentElement.scrollWidth}}''')
            item['name_in_header']=target in p.locator('body').inner_text()[:250]
            item['title']=tabs.nth(i).inner_text().splitlines()[1:2]
            p.screenshot(path=OUT/('tab'+str(i+1)+'.jpg'),type='jpeg',quality=80,animations='disabled')
            log['observations'].append(item);print(item,flush=True)
    except Exception as e:log['exception']=str(e)[:175];print(log['exception'])
    finally:
        (OUT/'tab_check.json').write_text(json.dumps(log,ensure_ascii=False,indent=2),encoding='utf8');c.close();b.close()

