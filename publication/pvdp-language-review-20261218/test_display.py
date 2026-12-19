"""Offline UI test. Serve only the translation runtime, vocabulary and local markup."""
from pathlib import Path
from playwright.sync_api import sync_playwright
import re
from urllib.parse import urlsplit
D=Path(__file__).resolve().parents[2]/'src/web/site'
fixture='''<html><title>Aa — Host | Plant Virus DB</title><body><input value="Relations">
<pre>Relations</pre><select><option>Relations</option></select><div id="target"></div>
<div contenteditable="true">Relations</div><span translate="no">Relations</span></body></html>'''

def serve(route):
    path=urlsplit(route.request.url).path
    if path in ['/i18n.js','/data/i18n_vocab.json']:
        return route.fulfill(path=D/path[1:])
    if path=='/test':
        src=fixture
    elif path in ['/help/'+s+'.html' for s in ('api-tools','parameter-wiki','output-formats')]:
        src=re.sub(r'<script\b.*?</script>', '', (D/path[1:]).read_text(encoding='utf8'),flags=re.S|re.I)
    else:
        return route.abort()
    route.fulfill(content_type='text/html; charset=utf-8',body=src+'<script src="/i18n.js"></script>')

def run(browser):
    ctx=browser.new_context();ctx.route('**/*',serve);p=ctx.new_page();errors=[]
    p.on('pageerror',lambda e:errors.append(str(e)))
    p.goto('https://local.test/test');p.add_script_tag(url='https://local.test/i18n.js')
    p.evaluate('PVDB_i18n.setLang("zh")')
    p.wait_for_function('document.querySelector("option").textContent==="关联关系"',timeout=5000)
    assert p.locator('select').input_value()=='Relations'
    assert p.locator('input').input_value()=='Relations'
    assert p.locator('pre,[contenteditable],[translate=no]').all_text_contents()==['Relations']*3
    assert '宿主' in p.title() and p.locator('#pvdb-lang-btn').count()==1
    p.evaluate('''() => {const d=document.querySelector('#target');d.append(' Relations ');
        d.insertAdjacentHTML('beforeend','<button data-i18n="Sample|样例" data-i18n-aria="Open sample|打开样例"></button>')}''')
    p.wait_for_function('target.textContent===" 关联关系 样例"',timeout=3000)
    assert p.locator('#target button').get_attribute('aria-label')=='打开样例'
    p.evaluate('target.firstChild.data="Methods & limits"')
    p.wait_for_function('target.firstChild.data==="方法与局限"',timeout=3000)
    p.evaluate('PVDB_i18n.setLang("en")');assert p.locator('#target').text_content()=='Methods & limitsSample'
    assert p.title()=='Aa — Host | Plant Virus DB'
    p.evaluate("""() => {
      target.innerHTML = '<div data-i18n-html="<b>Example</b>|<b>示例</b>"></div><select><option value="v">Search</option></select><input data-i18n-ph="Find|查找">';
      PVDB_i18n.setLang('zh');
      target.insertAdjacentHTML('beforeend','<section data-i18n-html="<em>Ready</em>|<em>就绪</em>"></section>');
    }""")
    p.wait_for_function('target.querySelector("em")?.textContent==="就绪"',timeout=3000)
    assert p.locator('#target input').get_attribute('placeholder')=='查找'
    assert p.locator('#target select').input_value()=='v'
    p.evaluate('PVDB_i18n.setLang("en")')
    assert p.locator('#target em').text_content()=='Ready'
    assert p.locator('#target b').text_content()=='Example'
    assert p.locator('#target input').get_attribute('placeholder')=='Find'
    assert p.locator('#target select').input_value()=='v'
    other=ctx.new_page();other.goto('https://local.test/test')
    other.evaluate('PVDB_i18n.setLang("zh")')
    p.wait_for_function('document.documentElement.lang==="zh-CN"',timeout=3000)
    other.close();p.evaluate('PVDB_i18n.setLang("en")')
    for name in ('api-tools','parameter-wiki','output-formats'):
        p.goto('https://local.test/help/'+name+'.html')
        for lang,other in [('en','zh'),('zh','en'),('en','zh')]:
            p.evaluate('l=>PVDB_i18n.setLang(l)',lang)
            assert p.locator('[data-ui-lang='+lang+']:visible').count()>0
            assert not p.locator('[data-ui-lang='+other+']:visible').count()
    assert not errors,errors
    print(browser.browser_type.name,browser.version,'PASS');ctx.close()

if __name__=='__main__':
    with sync_playwright() as pw:
        for kind,opts in [(pw.chromium,dict(channel='chrome')),(pw.chromium,dict(channel='msedge')),(pw.firefox,{})]:
            browser=kind.launch(**opts);run(browser);browser.close()
