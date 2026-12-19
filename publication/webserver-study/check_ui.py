"""Local UI tests; no uploads. Temporary survey responses are discarded."""
import tempfile
import json
from pathlib import Path
from urllib.parse import urlsplit,unquote
from playwright.sync_api import sync_playwright
from study import ROOT,HERE,build,analyse,save,table

BASE='https://pvdb.test'


def local(route):
    u=urlsplit(route.request.url); root=(ROOT/'src/web/site').resolve()
    f=(root/unquote(u.path).lstrip('/')).resolve()
    if f.is_dir(): f=f/'index.html'
    if u.hostname!='pvdb.test' or not f.is_relative_to(root) or not f.is_file() or f.stat().st_size>3000000:
        route.abort();return
    mime={'.js':'application/javascript','.css':'text/css','.html':'text/html','.json':'application/json'}.get(f.suffix)
    if mime:route.fulfill(body=f.read_bytes(),content_type=mime+'; charset=utf-8')
    else:route.fulfill(path=f)


def exercise(page,width):
    page.route('**/*',local);page.set_default_timeout(6000)
    page.goto(BASE+'/help/#examples',wait_until='domcontentloaded')
    page.locator('a[href="/help/review-example.html"]').first.click()
    page.wait_for_selector('#records button')
    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
    assert page.is_checked('#flag')
    page.select_option('#conf','Low')
    assert 'Low confidence' in page.inner_text('#copy')
    assert page.input_value('#stage')=='Needs review' and page.is_checked('#flag')
    page.click('#reset');assert page.input_value('#conf')=='High'
    if width==1440:page.screenshot(path=HERE/'Guide_preview.png',full_page=True)
    page.get_by_role('button',name='E02').click()
    assert not page.is_checked('#flag') and 'Applied' in page.inner_text('#copy')
    page.get_by_role('button',name='E03').click();assert 'Pending' in page.inner_text('#copy')
    for code in ('needs_review','applied'):
        page.locator(f'a[href="/evidence/?status={code}"]').click()
        page.wait_for_selector('#list article.card')
        assert page.input_value('#status')==code
        assert page.locator('#list article.card').count()>0
        assert page.evaluate("s=>[...document.querySelectorAll('#list article.card')].every(el=>el.querySelector('.pill').classList.contains('st-'+s))",code)
        page.goto(BASE+'/help/review-example.html',wait_until='domcontentloaded')
    page.goto(BASE+'/download.html',wait_until='domcontentloaded')
    notices=page.locator('a[href="/numbers.html#unpaired"]')
    assert notices.count()>=2
    notices.first.click()
    page.wait_for_selector('#unpaired')
    assert '308 unmatched headers' in page.inner_text('#unpaired')
    assert '1,981 unmatched metadata rows' in page.inner_text('#unpaired')


def forms(browser):
    with tempfile.TemporaryDirectory() as temp:
        folder=Path(temp)/'instrument';build(folder)
        page=browser.new_page(accept_downloads=True);page.set_default_timeout(4500)
        page.route('http://**/*',lambda r:r.abort());page.route('https://**/*',lambda r:r.abort())
        try:
            case=next((folder/'participants').glob('*.html'))
            page.goto(case.as_uri());page.fill('#code',case.stem);page.check('#consent');page.click('#start')
            for _ in range(2):
                page.select_option('#source','Catalogue');page.select_option('#status','Applied')
                page.locator('#answer button').first.click();page.click('#proceed')
            for block in range(2):
                if block:
                    with page.expect_download() as info:page.click('#checkpoint')
                    cp=folder/'block.json';info.value.save_as(cp)
                    page.reload();page.fill('#code',case.stem);page.check('#consent')
                    wrong=json.loads(cp.read_text(encoding='utf8'));wrong['rows'].reverse()
                    save(folder/'wrong.json',json.dumps(wrong))
                    page.set_input_files('#resume',str(folder/'wrong.json'));page.click('#restore')
                    page.wait_for_selector('#message:not(:empty)')
                    page.set_input_files('#resume',str(cp));page.click('#restore')
                    page.wait_for_selector('h1:has-text("Block 2")')
                page.click('#begin')
                for j in range(4):
                    if not j:page.click('#skip');continue
                    page.select_option('#source','Catalogue');page.select_option('#status','Pending')
                    page.locator('#answer button').first.click()
            with page.expect_download() as info:page.click('#export')
            info.value.save_as(folder/'returns/q.json')
            summary=analyse(folder)
            assert summary['participant_returns']==summary['resumed_returns']==1
            assert summary['by_view']['split']['skip_rate']==0.25
            page.goto((folder/'Expert-R1.html').as_uri());page.wait_for_selector('#pair select')
            assert page.locator('#pair select').count()==10 and page.locator('#final').is_disabled()
            page.locator('#pair select').first.select_option('1');page.click('#next')
            with page.expect_download() as info:page.click('#checkpoint')
            cp=folder/'cp.json';info.value.save_as(cp);page.reload();page.set_input_files('#restore',str(cp))
            page.wait_for_function("document.querySelector('#notice').innerText.includes('restored')")
            page.click('#prev');assert page.locator('#pair select').first.input_value()=='1'
            key=json.loads((folder/'private/key.json').read_text(encoding='utf8'))
            for token,mapping in key['reviews'].items():
                scores={k:[[1]*5,[1]*5] for k in mapping}
                if token=='R1':scores[next(iter(mapping))][0][3]=2
                save(folder/'returns'/f'{token}.json',json.dumps(dict(
                    token=token,study=key['study'],scores=scores,final=True)))
            review=analyse(folder)['adjudication']
            page.goto((folder/'private'/review['folder']/'Expert-R3.html').as_uri())
            page.wait_for_selector('#pair select')
            assert page.locator('#pair select').count()==1 and 'Citation' in page.inner_text('#pair label')
            page.select_option('#pair select','-1')
            with page.expect_download() as info:page.click('#checkpoint')
            cp=folder/'third.json';info.value.save_as(cp);page.reload();page.set_input_files('#restore',str(cp))
            page.wait_for_function("document.querySelector('#notice').innerText.includes('restored')")
            with page.expect_download() as info:page.click('#final')
            info.value.save_as(folder/'returns/third.json')
            assert analyse(folder)['adjudication']['unassessable']==1
        finally:page.close()


def run():
    rows=[['browser','version','viewport','guide_filters_and_inventory_notice','synthetic_forms_desktop']]
    with sync_playwright() as p:
        for name,engine,opts in [('Chrome',p.chromium,{'channel':'chrome'}),('Edge',p.chromium,{'channel':'msedge'}),
                ('Firefox',p.firefox,{})]:
            try:browser=engine.launch(**opts)
            except Exception as e:
                print(name,str(e)[:100]);rows.append([name,'-','-','NOT RUN','NOT RUN']);continue
            try:
                for width in [1440,390]:
                    try:pg=browser.new_page(viewport={'width':width,'height':880},locale='en-US')
                    except Exception as e:
                        print(name,width,str(e)[:100]);rows.append([name,browser.version,width,'NOT RUN','NOT RUN']);continue
                    state='PASS';test='N/A';errors=[];pg.on('pageerror',lambda e:errors.append(str(e)[:75]))
                    try:
                        exercise(pg,width)
                        if errors:raise AssertionError(errors[:2])
                    except Exception as e:
                        state='FAIL';print(name,width,'guide',type(e).__name__,str(e)[:190],errors[:1])
                    finally:pg.close()
                    if width==1440:
                        try:forms(browser);test='PASS'
                        except Exception as e:test='FAIL';print(name,'forms',type(e).__name__,str(e)[:165])
                    rows.append([name,browser.version,width,state,test]);print(rows[-1])
            finally:browser.close()
    save(HERE/'Browser_checks.tsv',table(rows))
    return int(any(r[3]!='PASS' or r[4]=='FAIL' for r in rows[1:]))

if __name__=='__main__':raise SystemExit(run())
