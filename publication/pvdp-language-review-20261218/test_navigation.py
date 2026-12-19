"""Offline navigation fixtures; no actual service, login or account requests."""
from pathlib import Path
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright
D=Path(__file__).resolve().parents[2]/'src/web/site'

def verify(browser,role):
    ctx=browser.new_context(service_workers='block')
    def fixture(route):
        path=urlsplit(route.request.url).path
        if path=='/':
            return route.fulfill(content_type='text/html; charset=utf-8',body='<!doctype html><body><script src="/lib/site-nav.js"></script><script src="/i18n.js"></script></body>')
        if path in ['/lib/site-nav.js','/i18n.js','/data/i18n_vocab.json']:
            return route.fulfill(path=D/path[1:])
        if path=='/account/whoami':
            return route.fulfill(json=dict(logged_in=role!='guest',email='fixture@example.invalid',role=role))
        return route.abort()
    ctx.route('**/*',fixture);p=ctx.new_page();p.goto('https://local.test/')
    box=p.locator('#pvdb-account-slot');box.locator('a').first.wait_for(state='attached',timeout=4000)
    if role!='guest':p.locator('#pvdbAcct').evaluate('(el)=>el.open=true')
    for language in ['en','zh','en']:
        p.evaluate('lang=>PVDB_i18n.setLang(lang)',language);p.wait_for_timeout(250)
        label=box.text_content();zh=language=='zh'
        if role=='guest':
            assert ('登录' if zh else 'Sign in') in label,label
            assert ('Sign in' if zh else '登录') not in label,label
        else:
            assert ('退出登录' if zh else 'Sign out') in label,label
            assert ('Sign out' if zh else '退出登录') not in label,label
            assert 'fixture@example.invalid' in label and p.locator('#pvdbAcct').evaluate('el=>el.open')
        assert box.locator('a[href="/admin/"]').count()==int(role=='admin')
        assert p.locator('#pvdb-lang-btn').count()==1
    print(role,'PASS');ctx.close()

if __name__=='__main__':
    with sync_playwright() as pw:
        browser=pw.chromium.launch(channel='chrome')
        for role in ['guest','user','admin']:verify(browser,role)
        browser.close()
