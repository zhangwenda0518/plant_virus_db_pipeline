"""Homepage UI checks. Synthetic roles are confined to an offline .invalid origin.
The optional public check only loads the homepage as a fresh anonymous visitor.
"""
import argparse
import json
from pathlib import Path
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright

DOCS = Path(__file__).resolve().parents[2] / 'src/web/site'
OFFLINE = 'https://ui.invalid'
LIVE = 'https://39.106.101.94'
ROLES = {'guest': {'logged_in': False}, 'member': {'logged_in': True, 'is_admin': False},
         'admin': {'logged_in': True, 'is_admin': True}, 'offline': None}
SCREENS = [(1280,720),(1366,768),(1440,900),(1920,1080),(2560,1440),(390,844)]


def fixture(route, role):
    req = route.request
    if not req.url.startswith(OFFLINE + '/') or req.method != 'GET':
        return route.abort()
    path = urlsplit(req.url).path
    if path == '/account/whoami':
        return route.fulfill(json=ROLES[role], status=200 if ROLES[role] else 503)
    if path.startswith('/account/'):
        return route.abort()
    file = DOCS / (path[1:] + ('index.html' if path.endswith('/') else ''))
    if file.resolve().is_relative_to(DOCS) and file.is_file() and file.suffix in ('.js','.html','.css','.svg'):
        return route.fulfill(path=file)
    return route.abort()


def check(browser, role, live=False, screenshot=None):
    assert not live or role == 'guest'
    origin = LIVE if live else OFFLINE
    admin = role == 'admin'
    page = browser.new_page(viewport={'width':1366,'height':768}, service_workers='block')
    page.set_default_timeout(8000)
    if not live:
        page.route('**/*',lambda route: fixture(route,role))
    errors=[]
    page.on('pageerror',lambda e: errors.append(str(e)[:100]))
    page.goto(origin+'/',wait_until='domcontentloaded',timeout=40000)
    page.wait_for_function('window.PVDB_mode && window.PVDB_mode.isAdmin() !== null && document.querySelector("#pvai-input") && document.querySelector("#pvdb-account-slot a")')
    page.wait_for_function('document.fonts.status === "loaded"')
    assert bool(page.locator('#pvdbAcct').count()) == (role in ('admin','member')), role
    assert page.locator('.pv-tasks,.pv-docs,.pv-support,.sf-nar-links').count()==0
    assert page.locator('#pvdb-nav a[href="/numbers.html"]:not(.admin-only)').count() <= int(admin)
    assert page.locator('#pvdb-nav .admin-grp').count()==int(admin)
    assert page.locator('.home-left .card-hit[href="/viruspage/"],.home-left .card-hit[href="/explore/"],.home-left .card-hit[href="/help/"],.home-left .card-hit[href="/download.html"]').count()==4
    assert page.locator('#analysis').count()==1
    assert page.locator('#pvdb-nav a[href="/help/#examples"],#pvdb-nav a[href="/help/#methods"],#pvdb-nav a[href="/help/api.html"],#pvdb-nav a[href="/citation.html"]').count()>=4
    rows=[]
    for w,h in SCREENS:
        page.set_viewport_size(dict(width=w,height=h))
        page.evaluate('() => new Promise(done=>requestAnimationFrame(()=>requestAnimationFrame(()=>done())))')
        result=page.evaluate('''() => ({
            width:innerWidth, height:innerHeight,
            overflow:document.documentElement.scrollWidth-innerWidth,
            inputBottom:Math.ceil(document.querySelector('#pvai-input').getBoundingClientRect().bottom),
            cards:Array.from(document.querySelectorAll('.home-left .card')).filter(c=>c.getClientRects().length).length,
            internal:Array.from(document.querySelectorAll('#adminSection .card')).filter(c=>c.getClientRects().length).length,
            ledger:Array.from(document.querySelectorAll('a[href^="/numbers.html"]')).filter(c=>c.getClientRects().length).length
        })''')
        assert result['overflow']<=1 and result['cards']==(45 if admin else 36), (role,result)
        assert result['internal']==(7 if admin else 0) and result['ledger']==int(admin), (role,result)
        if w>=1101:
            assert result['inputBottom']<=h,(role,result)
        rows.append(result)
        if screenshot and w==1366:
            page.screenshot(path=str(screenshot))
    page.set_viewport_size(dict(width=1366,height=768))
    if not live:
        page.keyboard.press('Control+k')
        query=page.locator('.pvdb-pal-head input')
        query.fill('Numbers Ledger')
        assert ('Numbers Ledger' in page.locator('#pvdp-options').inner_text())==admin
        page.keyboard.press('Escape')
        page.goto(origin+'/help/',wait_until='domcontentloaded')
        page.wait_for_function('window.PVDB_mode && window.PVDB_mode.isAdmin() !== null')
        guides = page.locator('.wrap > .grid .card:visible')
        assert guides.count() == (48 if admin else 44)
        assert guides.locator('h3').count() == guides.count()
        page.locator('#help-filter').fill('Serratus Discovery')
        assert page.locator('a.card[href="/serratus/"]').is_visible()==admin
        assert page.locator('#guide-empty').is_visible()!=admin
        assert page.locator('tr.admin-only:visible').count()==(2 if admin else 0)
    assert not errors, errors
    page.close()
    return rows


if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--live',action='store_true')
    cli.add_argument('--output',type=Path)
    cli.add_argument('--screenshot',type=Path)
    args=cli.parse_args()
    with sync_playwright() as pw:
        browser=pw.chromium.launch()
        results={role:check(browser,role,args.live,args.screenshot if role=='guest' else None)
                 for role in (['guest'] if args.live else ROLES)}
        browser.close()
    if args.output:
        with args.output.open('x',encoding='utf8') as stream:
            json.dump(results, stream,indent=2)
    print('PASS', 'anonymous public' if args.live else 'offline role fixtures',list(results),sum(map(len,results.values())))
