from observe import *
import traceback

def details(pg):
    return pg.evaluate(r"""()=>{
    let width=innerWidth;
    const controls=[...document.querySelectorAll('a[href],input,button')].filter(e=>e.getClientRects().length);
    return {
    focus:document.activeElement?.id,
    skip:controls.filter(a=>/Skip to content/.test(a.textContent)).map(a=>[a.hash,!!document.getElementById(a.hash.slice(1))]),
    missing:controls.filter(a=>a.hash&&location.pathname===a.pathname&&!document.getElementById(a.hash.slice(1))).map(a=>[a.hash,a.textContent.slice(0,25)]).slice(0,4),
    overflow:[...document.querySelectorAll('body *')].filter(e=>e.getBoundingClientRect().right>width+3 && e.offsetWidth && !e.closest('nav') && !['svg','path'].includes(e.tagName)).slice(0,8).map(e=>[e.tagName,String(e.className).slice(0,34),Math.round(e.getBoundingClientRect().right)]),
    headings:[...document.querySelectorAll('h2')].map(e=>[e.innerText.slice(0,40),Math.round(e.getBoundingClientRect().top+scrollY)]).slice(0,7),
    cards:[...document.querySelectorAll('.card-hit')].filter(e=>e.offsetHeight).map(e=>e.getAttribute('aria-label')),
    total:document.documentElement.scrollWidth,
    short:[...document.querySelectorAll('.card')].filter(e=>e.offsetWidth).flatMap(e=>[...e.querySelectorAll('*')].filter(x=>x.scrollWidth>x.clientWidth+3&&x.clientWidth&&getComputedStyle(x).textOverflow==='ellipsis').map(x=>x.className)).length,
    langs:document.documentElement.lang};}""")

def screenshot(pg,title):pg.screenshot(path=OUT/(title+'.jpg'),quality=80,animations='disabled')

def test(pg,d,k):
    if k=='flow':
        openpage(pg,d,'/');d['first']=details(pg)
        pg.locator('#gsq').click();pg.locator('#gsq').fill('CMV');pg.wait_for_timeout(2300)
        d['suggest']=pg.locator('#gsres').inner_text()[:95];screenshot(pg,'suggest')
        pg.locator('#gsq').press('Escape');d['esc']=pg.locator('#gsres').is_visible()
        pg.locator('#gsq').fill('');pg.locator('#pvdb-lang-btn').click();pg.wait_for_timeout(1100)
        d['lang']=details(pg);screenshot(pg,'zhhome')
        pg.locator('a.card-hit[href="/viruspage/"]').first.click();pg.wait_for_timeout(2100);d['lang_next']=details(pg);screenshot(pg,'zhprofile')
    if k=='profile':
        openpage(pg,d,'/viruspage/');d['first']=details(pg)
        pg.get_by_text('Cucumber mosaic virus',exact=True).first.click();pg.wait_for_timeout(2700);d['opened']=details(pg);screenshot(pg,'entity');d['normal_url']=urlsplit(pg.url).path;d['with_query']=bool(urlsplit(pg.url).query)
    if k=='mobilemenu':
        openpage(pg,d,'/');d['first']=details(pg);pg.get_by_role('button').filter(has_text='☰').first.click();pg.wait_for_timeout(300);screenshot(pg,'menu')
        pg.keyboard.press('Escape');pg.wait_for_timeout(240);d['esc_menu_nav_links']=pg.locator('nav a:visible').count()
    if k=='compare':
        openpage(pg,d,'/compare/databases.html');d['first']=details(pg)
    if k=='footer':
        openpage(pg,d,'/');pg.evaluate('scrollTo(0,document.body.scrollHeight)');pg.wait_for_timeout(550);screenshot(pg,'footer')
        d['footer_targets']=pg.locator('footer a').evaluate_all('a=>a.map(x=>x.innerText.trim()).filter(x=>x.length>0).slice(0,20)')
    if k=='search':
        openpage(pg,d,'/');pg.locator('#gsq').click();pg.locator('#gsq').fill('CMV');pg.wait_for_timeout(2100);pg.locator('#gsq').press('Enter');pg.wait_for_timeout(2500);d['path_after_enter']=urlsplit(pg.url).path;screenshot(pg,'enter')

out=json.loads((OUT/'interaction.json').read_bytes()) if (OUT/'interaction.json').exists() else {}
with sync_playwright() as pw:
    b=pw.chromium.launch(channel='chrome')
    for k,w in [('flow',1440),('profile',390),('mobilemenu',390),('compare',390),('footer',1440),('search',390)]:
        if sys.argv[1:] and k not in sys.argv[1:]:continue
        c,pg=start(b,w);d=out[k]={'width':w,'utc':datetime.now(timezone.utc).isoformat()}
        try:test(pg,d,k);print(k,'ok',flush=True)
        except Exception as e:d['exception']=str(e)[:210];print(k,d['exception'],flush=True)
        finally:c.close();(OUT/'interaction.json').write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding='utf8')
    b.close()
