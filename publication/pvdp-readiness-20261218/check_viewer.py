"""Browser regression tests for the self-contained metadata page only.

No website or real service is contacted: every URL is intercepted and either
fulfilled with a generated local page or rejected. No participant data.
"""
import argparse
from pathlib import Path
import hashlib, json, tempfile
from playwright.sync_api import sync_playwright
from build_viewer import render, DEFAULT

URL='https://pvdp-test.invalid/help/literature-check.html'


def download(page,locator):
    with page.expect_download() as complete:
        page.locator(locator).click()
    return complete.value.path().read_bytes()


def run_test(browser, engine, width, height, html, screenshots):
    ctx=browser.new_context(viewport={'width':width, 'height':height},locale='en-US',service_workers='block')
    page=ctx.new_page()
    page.set_default_timeout(5000)
    errors,external=[],[]
    def intercept(route):
        if route.request.url==URL and route.request.resource_type=='document':
            route.fulfill(status=200,content_type='text/html; charset=utf-8',body=html)
        else:
            external.append(route.request.url);route.abort()
    ctx.route('**/*',intercept)
    page.on('pageerror',lambda e:errors.append(str(e)))
    page.goto(URL)
    def fit():
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth+1'), (engine,width,'overflow')
        assert not page.locator('[id]').evaluate_all('(els)=>new Set(els.map(el=>el.id)).size!==els.length')
    def screenshot(tag):
        if screenshots and engine=='Chrome' and width in (390,1366,1920):
            screenshots.mkdir(exist_ok=True,parents=True)
            page.screenshot(path=str(screenshots/f'{tag}-{width}.png'),animations='disabled')
    def upload(body):
        page.set_input_files('#file',{'name':'fields.tsv','mimeType':'text/tab-separated-values','buffer':body})
    try:
        page.wait_for_selector('#record-L001')
        assert page.locator('#finding .ratio').text_content()=='14 / 16'
        assert page.locator('#list tr:not(.detail-row)').count()==10
        fit();screenshot('start')
        page.locator('#review').click()
        assert page.locator('#export-count').text_content()=='(16)'
        page.locator('#next').click()
        assert page.locator('#list tr:not(.detail-row)').count()==6
        page.locator('#prev').click()
        page.locator('#group').select_option('unresolved')
        assert page.locator('#export-count').text_content()=='(2)'
        page.locator('#inspect').click()
        assert page.locator('#info-L094').is_visible() and page.locator('#info-L094 a').count()==2
        assert page.locator('#export-count').text_content()=='(1)'
        fit();screenshot('details')
        page.locator('#record-L094').press('Enter');assert not page.locator('#info-L094').is_visible()
        page.locator('#lang').press('Enter');assert page.locator('html').get_attribute('lang')=='zh-Hans'
        assert page.locator('#export-count').text_content()=='(1)'
        page.locator('#clear').click();page.locator('#search').fill('10.1093/nar/gkac872')
        assert page.locator('#export-count').text_content()=='(1)'
        page.locator('#clear').click();page.locator('#group').select_option('doi')
        assert page.locator('#empty').is_visible() and page.locator('#export').is_disabled()
        page.locator('#clear').click();page.evaluate('window.scrollTo(0,0)');fit();screenshot('zh')
        page.locator('#format-open').click();assert page.locator('#format[open]').count()==1
        fit()
        if width==1366:
            assert download(page,'#export')==(DEFAULT/'literature-results.tsv').read_bytes()
            assert download(page,'#receipt')==(DEFAULT/'literature-receipt.json').read_bytes()
            sample=download(page,'#example-file')
            assert sample==(DEFAULT/'literature-sample.tsv').read_bytes()
            upload(download(page,'#template'))
            page.wait_for_selector('#restore');assert page.locator('#export-count').inner_text()=='(1)'
            assert not page.locator('#guide').is_visible()
            page.locator('#record-L001').click();assert page.locator('#info-L001 a').count()==0
            upload(sample);page.wait_for_selector('#record-L010')
            assert download(page,'#export')==(DEFAULT/'literature-results.tsv').read_bytes()
            assert not page.locator('#asof').is_visible()
            page.locator('#restore').click()
        head=b'pmid\tdoi\tlocal_year\tmed_doi\tmed_year\tcrossref_doi\tonline_year\tprint_year\n'
        row=b'123\t\t2020\t\t\t\t\t\n'
        upload(head+row);page.wait_for_selector('#restore')
        assert page.locator('#export-count').text_content()=='(1)' and not page.locator('#review').is_visible()
        assert '0 / 0' not in page.locator('#bars').inner_text()
        upload(head+row+row);page.wait_for_selector('#alert');assert '3' in page.locator('#alert').text_content()
        assert page.locator('#export-count').text_content()=='(1)'
        page.locator('#restore').click();assert not page.locator('#alert').is_visible()
        assert page.locator('#export-count').text_content()=='(200)'
        fit();assert not errors and not external,(errors,external)
        return dict(browser=engine,version=browser.version,viewport=f'{width}x{height}',layout='ok',
                    filter='16/2/1/0',languages='en+zh',import_restore='ok',external_requests=len(external),
                    byte_exact_exports=(width==1366))
    except Exception:
        print('Failure:',engine,width,'errors:',errors[:2],'unexpected requests:',len(external))
        raise
    finally:
        ctx.close()


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--quick', action='store_true');p.add_argument('--screenshots',type=Path)
    p.add_argument('--results',type=Path)
    a=p.parse_args(); html=render();results=[]
    with sync_playwright() as play:
        specs=[('Chrome',play.chromium,{'channel':'chrome'}),('Edge',play.chromium,{'channel':'msedge'}),('Firefox',play.firefox,{})]
        viewports=[(1366,768),(390,844),(320,640),(910,700),(1093,614),(1280,720),(1920,1080),(2560,1440)]
        for name,engine,opts in specs[:1] if a.quick else specs:
            browser=engine.launch(headless=True,**opts)
            try:
                for width,height in viewports[:2] if a.quick else viewports:
                    results.append(run_test(browser,name,width,height,html,a.screenshots))
                    print(name, width, 'PASS',flush=True)
            finally:browser.close()
    if a.results:
        data=dict(page_sha256=hashlib.sha256(html).hexdigest(),
                  scope='Isolated local render, CSS viewport widths not actual browser zoom, not live hosting or human feedback. Only 1366px includes exact export checks.',results=results)
        with a.results.open('x',encoding='utf-8',newline='\n') as f:json.dump(data,f,indent=2)
