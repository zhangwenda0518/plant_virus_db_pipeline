"""Read-only UX observations of public interfaces, no jobs or logins."""
import json,time,sys,re,hashlib
from urllib.parse import urlsplit
from pathlib import Path
from datetime import datetime,timezone
from playwright.sync_api import sync_playwright
OUT=Path(__file__).resolve().parent
BASE='https://39.106.101.94'
METRICS=r"""()=>{
const vis=e=>e.getClientRects().length && getComputedStyle(e).visibility!=='hidden' && e.offsetWidth && e.offsetHeight;
const all=s=>[...document.querySelectorAll(s)].filter(vis),links=all('a[href]'),btns=all('button'),controls=all('input:not([type=hidden]),select,textarea');
const label=e=>e.getAttribute('aria-label')||e.getAttribute('title')||e.innerText?.trim()||e.querySelector('img[alt]')?.alt||e.getAttribute('aria-labelledby')||(e.labels?.length?'label':'');
const ny=e=>Math.round(e.getBoundingClientRect().top+scrollY), t=performance.getEntriesByType('resource');
return {title:document.title,lang:document.documentElement.lang, w:innerWidth, pageW:document.documentElement.scrollWidth,h:document.documentElement.scrollHeight,sy:scrollY,
 h1:all('h1').map(e=>e.innerText.slice(0,75)), h2:all('h2').slice(0,10).map(e=>[e.innerText.slice(0,42),ny(e)]),
 unspecified_controls:controls.filter(e=>!label(e)).slice(0,10).map(e=>e.id||e.placeholder||e.tagName),
 anchors:links.length,invalidFragments:links.filter(e=>e.hash&&e.pathname==location.pathname&&!document.getElementById(decodeURIComponent(e.hash.slice(1)))).length,
 cards:all('.card-hit').length,visible_cards:all('.card-hit').filter(e=>ny(e)+e.offsetHeight<=innerHeight).length,
 external_targets:links.filter(e=>e.target=='_blank').length,examples:links.filter(e=>/example|demo|示例/i.test(label(e))).length,
 unnamedBtns:btns.filter(e=>!label(e)).length,smallBtns:btns.filter(e=>e.offsetHeight<24||e.offsetWidth<24).length,
 downloads:all('a[download]').length,lead:document.body.innerText.trim().replace(/\s+/g,' ').slice(0,250),
 requests:t.length,bytes:t.reduce((sum,v)=>sum+v.transferSize,0),
 clipped:all('h1,h2,h3,p,.card,button,nav,header,input').filter(e=>e.getBoundingClientRect().right>innerWidth+5).slice(0,4).map(e=>e.tagName+'.'+String(e.className).slice(0,32))};
}"""

def guard(route):
    u=urlsplit(route.request.url)
    if (u.scheme in ('http','https') and (u.hostname!='39.106.101.94' or route.request.method not in ['GET','HEAD'])):
        return route.abort()
    route.continue_()

def start(b,w):
    ctx=b.new_context(viewport={'width':w,'height':880 if w>500 else 844},locale='en-US',service_workers='block',accept_downloads=False)
    ctx.route('**/*',guard);pg=ctx.new_page();pg.set_default_timeout(5500)
    return ctx,pg

def snap(pg,record,name):
    record.update(pg.evaluate(METRICS))
    pg.screenshot(path=OUT/(name+'.jpg'),type='jpeg',quality=78,animations='disabled',timeout=6500)

def openpage(pg,record,path):
    note=[];errors=[];record.update(path=path,failed_http=note,errors=errors)
    pg.on('pageerror',lambda e:errors.append(str(e)[:92]) if len(errors)<4 else None)
    def onresponse(r):
        if r.status>=400 and len(note)<8:note.append([r.status,urlsplit(r.url).path[:74]])
    pg.on('response',onresponse)
    r=pg.goto(BASE+path,wait_until='domcontentloaded',timeout=32000)
    record['http']=r.status;record['final_path']=urlsplit(pg.url).path
    pg.wait_for_timeout(2600)

def run(paths,label,widths):
    logs={}
    with sync_playwright() as pl:
        b=pl.chromium.launch(channel='chrome');print(b.version,flush=True)
        for key,path in paths.items():
            for w in widths:
                c,pg=start(b,w);name=key+str(w);d=logs[name]=dict(utc=datetime.now(timezone.utc).isoformat(),chrome=b.version)
                try:
                    openpage(pg,d,path);snap(pg,d,name)
                    if key=='home':
                        d['buttons']=pg.locator('button:visible').evaluate_all("els=>els.slice(0,13).map(e=>[e.id,e.getAttribute('title'),e.innerText.slice(0,25)])")
                        d['form']=pg.locator('input:visible').evaluate_all("els=>els.slice(0,5).map(e=>[e.id,e.placeholder])")
                    print(name,d['http'],d['pageW'],d['h'],d['lead'][:52],flush=True)
                except Exception as e:d['exception']=str(e)[:180];print(name,d['exception'][:84],flush=True)
                finally:
                    c.close();(OUT/(label+'.json')).write_text(json.dumps(logs,ensure_ascii=False,indent=2),encoding='utf8')
        b.close()
if __name__=='__main__':
    mode=sys.argv[1]
    if mode=='core':run({'home':'/','profile':'/viruspage/','examples':'/help/#examples','download':'/download.html'},mode,[1440,390])
    if mode=='extra':run({'explore':'/explore/','numbers':'/numbers.html','citation':'/citation.html','about':'/about.html','compare':'/compare/databases.html','knowledge':'/knowledge/'},mode,[390])
