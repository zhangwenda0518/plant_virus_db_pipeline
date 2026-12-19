"""Local UI acceptance tests. No live sessions, user submissions or external services.
Serve these presentation assets from disk to a browser with all other requests blocked.
Account appearances are layout fixtures; they do not test authentication or privileges.
"""
from pathlib import Path
from urllib.parse import urlsplit
import argparse
import json
from playwright.sync_api import sync_playwright
from check_pages import DOCS, SITE, MEASURE, LocalPages, STATIC_JS, clean, markup, state_errors

PAGES = {
    '/help/resources.html':'help/resources.html',
    '/help/releases.html':'help/releases.html','/help/qa-study.html':'help/qa-study.html',
    '/help/api-tools.html':'help/api-tools.html','/help/parameter-wiki.html':'help/parameter-wiki.html',
    '/help/output-formats.html':'help/output-formats.html','/help/virus-profile.html':'help/virus-profile.html',
    '/methods.html':'methods.html','/compare/databases.html':'compare/databases.html',
    '/help/knowledge.html':'help/knowledge.html','/help/reference.html':'help/reference.html',
    '/help/mcp.html':'help/mcp.html','/help/implementation.html':'help/implementation.html',
    '/help/agent-privacy.html':'help/agent-privacy.html','/help/saved-result.html':'help/saved-result.html',
    '/license.html':'license.html','/citation.html':'citation.html','/resources.html':'resources.html',
    '/examples/':'examples/index.html','/privacy.html':'privacy.html','/terms.html':'terms.html',
    **{'/viruspage/'+n+'.html':'viruspage/'+n+'.html' for n in ('dossier','sequence','control','regulation')},
    '/help/':'help/index.html', '/download.html':'download.html',
    '/help/api.html':'help/api.html', '/viruspage/methods.html':'viruspage/methods.html',
    '/viruspage/':'viruspage/index.html', '/explore/':'explore/index.html',
    '/help/literature-check.html':'help/literature-check.html',
    '/help/review-example.html':'help/review-example.html',
    '/explore/time/':'explore/time/index.html',
    '/about.html':'about.html', '/statistics/':'statistics/index.html',
}
FILES = STATIC_JS | {
    '/examples/output/end_to_end/blocks.json',
    '/lib/ai-assistant.js','/assets/brand/mascot.png','/lib/katex/katex.min.js','/lib/katex/contrib/auto-render.min.js',
    '/lib/autofill-guard.js', '/lib/toast.js', '/lib/site-version.js', '/data/i18n_vocab.json',
    '/viruspage/app.js','/viruspage/totop.js', '/explore/app.js',
    '/lib/plotly.min.js','/data/explore/explore_dim_time.json',
    '/data/download_manifest.json','/data/explore/explore_hub.json','/data/site_stats.json',
    '/data/virus_pages/index.json','/data/virus_pages/index_lite.json',
    '/help/literature-check.html',
}


class Fixture(LocalPages):
    def serve(self,r):
        req=r.request; u=urlsplit(req.url); path=u.path
        if req.method!='GET' or u.netloc!='pvdp.test':return r.abort()
        if req.resource_type=='document':
            if path not in PAGES:return r.abort()
            return r.fulfill(path=DOCS/PAGES[path],content_type='text/html; charset=utf-8')
        if path=='/reference/data/site_stats.json':path='/data/site_stats.json'
        if path in FILES:
            f=DOCS/path.lstrip('/')
            if f.is_file():return r.fulfill(path=f)
        return super().serve(r)


def change(p,lang):
    if not p.evaluate('!!window.PVDB_i18n'):
        switch=p.locator('button#lang')
        if switch.count() and not p.locator('html').get_attribute('lang').startswith(lang):
            switch.click();p.wait_for_timeout(120)
        return
    if p.evaluate('PVDB_i18n.lang()')!=lang:
        if urlsplit(p.url).path.startswith('/explore/'):
            # Explore reloads on pvdb:langchange. Let the browser finish
            # navigating before reading the new document (especially Firefox).
            with p.expect_navigation(wait_until='load',timeout=12000):
                p.evaluate('l=>{setTimeout(()=>PVDB_i18n.setLang(l),10)}',lang)
            p.wait_for_function('!!window.PVDB_i18n && !!document.querySelector("#pvdp-interior")?.sheet')
            p.wait_for_selector('#tableWrap tbody tr' if urlsplit(p.url).path=='/explore/time/' else '.cards .card')
        else:
            p.evaluate('l=>PVDB_i18n.setLang(l)',lang)
    p.wait_for_timeout(180)


def visit(p,path):
    p.goto(SITE+path,wait_until='load')
    if path not in ['/help/literature-check.html','/help/review-example.html']:
        p.wait_for_selector('#pvdb-nav')
        p.wait_for_function('!!window.PVDB_i18n && !!document.querySelector("#pvdp-interior")?.sheet')
    if path.startswith('/viruspage/') and 'methods' not in path:p.wait_for_selector('#landing-q')
    if path=='/explore/':p.wait_for_selector('.cards .card')
    if path=='/explore/time/':p.wait_for_selector('#tableWrap tbody tr')
    p.wait_for_timeout(250)


# Check real SVG bounds as well as container dimensions; a drawing can be
# absolutely positioned above the following table even without page overflow.
PLOTS = """() => {
 const box=x=>x.getBoundingClientRect();
 const ids=['chart','matrix','familyHeatmap'];
 const tableTop=box(document.querySelector('#entries')).top;
 const rows=ids.flatMap(id=>{
   const holder=document.getElementById(id);
   if (!holder || holder.closest('[hidden]') || !box(holder).height) return [];
   const svgs=Array.from(holder.querySelectorAll('.svg-container > svg.main-svg'));
   if (!svgs.length) return [{id,ok:false,error:'No displayed drawing'}];
   const base=box(holder), bottom=Math.max(...svgs.map(svg=>box(svg).bottom));
   const note=box(document.getElementById(id+'Note'));
   const clearance=Math.min(note.top,base.bottom,tableTop)-bottom;
   return [{id,ok:clearance>=-1 && bottom>base.top,overflow:Math.max(0,Math.ceil(-clearance)),gapToTable:Math.round(tableTop-bottom)}];
 });
 return rows;
}"""


def wait_for_chart(p):
    p.wait_for_selector('#chart .main-svg')
    p.wait_for_selector('#familyHeatmap .main-svg')
    p.wait_for_timeout(310)  # Plotly throttles window.resize.


def shots(browser,out,paths,widths):
    data={}; router=Fixture();ctx=browser.new_context(service_workers='block')
    ctx.route('**/*',router.serve);p=ctx.new_page();p.set_default_timeout(6000)
    errors=[];p.on('pageerror',lambda e:errors.append(str(e)[:120]))
    for path in paths:
        errors.clear();router.missing.clear();row=data[path]={'states':[]};slug=path.strip('/').replace('/','_')
        try:
            visit(p,path)
            for lang in ['en','zh','en']:
                change(p,lang)
                if lang=='en' and row['states']:break
                for w in widths:
                    p.set_viewport_size({'width':w,'height':844 if w<700 else 940})
                    p.wait_for_timeout(150)
                    if path=='/explore/time/':wait_for_chart(p)
                    state=p.evaluate(MEASURE);state['requestedLang']=lang
                    state['issues']=state_errors(path,state)
                    if not state['lang'].startswith(lang):state['issues'].append('language')
                    if path=='/examples/' and p.locator('#errorBox:visible').count():state['issues'].append('example loading')
                    if path=='/explore/time/':
                        state['plots']=p.evaluate(PLOTS)
                        if len(state['plots'])!=2 or not all(r['ok'] for r in state['plots']):state['issues'].append('plot bounds')
                    row['states'].append(state)
                    name=slug+'-'+lang+'-'+str(w)+'.png'
                    p.screenshot(path=str(out/name),animations='disabled',timeout=6000)
                    if path=='/explore/time/':
                        p.locator('#familyHeatmapPanel').evaluate('t=>t.scrollIntoView({block:"start",behavior:"instant"})')
                        p.wait_for_timeout(110);p.screenshot(path=str(out/('heatmap_'+name)),animations='disabled')
                        p.locator('#entries').evaluate('t=>t.scrollIntoView({block:"start",behavior:"instant"})')
                        p.wait_for_timeout(160);p.screenshot(path=str(out/('table_'+name)),animations='disabled')
                        p.evaluate('window.scrollTo({top:0,behavior:"instant"})')
            row.update(errors=errors[:],missing=list(router.missing))
        except Exception as e:row.update(failed=str(e)[:180],errors=errors[:]);print(path,row['failed'],flush=True)
    ctx.close();return data


def exercise(browser,out):
    results=[];router=Fixture();ctx=browser.new_context(service_workers='block',viewport={'width':1440,'height':900})
    ctx.route('**/*',router.serve);p=ctx.new_page();p.set_default_timeout(4000)
    errors=[];p.on('pageerror',lambda e:errors.append(str(e)[:110]))
    def check(name,condition,detail=None):
        row={'check':name,'ok':bool(condition)}
        if detail is not None:row['info']=detail
        results.append(row)
    try:
        visit(p,'/help/');change(p,'en')
        check('guest / five groups',p.locator('#pvdb-nav .grp:visible').count()==5)
        check('guest / no admin group',not p.locator('#pvdb-nav .admin-grp').is_visible())
        p.locator('#pvdb-lang-btn').click();p.wait_for_timeout(260)
        check('language switch / zh',p.evaluate('PVDB_i18n.lang()')=='zh' and '帮助' in p.locator('h1').first.inner_text())
        p.locator('#pvdb-lang-btn').click();p.wait_for_timeout(250)
        check('language switch / en',p.evaluate('PVDB_i18n.lang()')=='en' and 'Help' in p.locator('h1').first.inner_text())
        btn=p.locator('#pvdb-nav .grp-btn').first
        btn.focus();p.keyboard.press('ArrowDown');p.wait_for_timeout(210)
        check('keyboard down / menu',btn.get_attribute('aria-expanded')=='true' and p.locator('#pvdb-nav .menu a:focus').count()==1)
        p.keyboard.press('Escape');p.wait_for_timeout(100)
        check('keyboard escape / menu',btn.get_attribute('aria-expanded')=='false')
        p.keyboard.press('Control+k');p.locator('.pvdb-pal-ov input').wait_for(state='visible')
        check('keyboard search / visible',p.locator('.pvdb-pal-ov input').is_visible())
        p.keyboard.press('Escape');p.wait_for_timeout(180)
        check('keyboard search / close',not p.locator('.pvdb-pal-ov input').is_visible())
        # Hover and nested menus must stay inside a relatively short desktop window.
        p.locator('h1').first.click();p.mouse.move(0,500)
        for w in (1200, 1366, 1920):
            p.set_viewport_size(dict(width=w,height=650))
            for n in [0,4]:
                grp=p.locator('#pvdb-nav .grp').nth(n)
                grp.locator('.grp-btn').hover();p.wait_for_timeout(140)
                target=grp.locator('.menu .has-sub:visible').last
                target.locator('a.mi-sub-link').hover();p.wait_for_timeout(200)
                inner=target.locator('.sub').bounding_box()
                check('submenu / bounds / '+str(n)+' / '+str(w),inner and inner['x']>=-1 and inner['y']>=-1 and inner['x']+inner['width']<=w+1 and inner['y']+inner['height']<=652,inner)
                p.mouse.move(0,500);p.keyboard.press('Escape');p.wait_for_timeout(180)
        p.set_viewport_size(dict(width=1440,height=900))
        visit(p,'/help/agent-privacy.html')
        check('deferred translation / one toggle in nav',p.locator('#pvdb-nav #pvdb-lang-btn').count()==1 and p.locator('#pvdb-lang-btn').count()==1)
        check('deferred translation / resource highlight',p.locator('#pvdb-nav .grp.on').count()==1 and 'Resource' in p.locator('#pvdb-nav .grp.on button').first.inner_text())
        visit(p,'/help/');change(p,'en')
        p.locator('h1').first.click()
        for lang in ['en','zh']:
            change(p,lang)
            for width in [1200,1366,1920]:
                p.set_viewport_size({'width':width,'height':768})
                for i in range(5):
                    grp=p.locator('#pvdb-nav .grp').nth(i)
                    grp.locator('.grp-btn').hover();p.wait_for_timeout(180)
                    r=grp.locator('.menu').first.bounding_box()
                    valid=r and r['x']>=-1 and r['x']+r['width']<=width+1 and r['y']+r['height']<=769
                    check(f'menu {i+1} / {lang} / {width}',valid,r if not valid else None)
                    if i==3 and lang=='en' and width==1366:
                        p.screenshot(path=str(out/'menu-en-1366.png'),animations='disabled')
                p.mouse.move(0,500);p.keyboard.press('Escape')
        p.set_viewport_size({'width':390,'height':844});p.wait_for_timeout(120)
        toggle=p.locator('#pvdb-nav .nav-toggle');toggle.click();p.wait_for_timeout(180)
        btn.click();p.wait_for_timeout(180)
        check('mobile / disclosure',p.locator('#pvdb-nav.mopen .grp.open .menu:visible').count()>0)
        check('mobile / menu fits',p.locator('#pvdb-nav').evaluate('n=>n.scrollWidth <= n.clientWidth + 1'))
        p.screenshot(path=str(out/'menu-zh-390.png'),animations='disabled')
        p.keyboard.press('Escape');p.wait_for_timeout(150)
        check('mobile / escape',p.locator('#pvdb-nav.mopen').count()==0)
        p.set_viewport_size({'width':1440,'height':900});change(p,'en')
        guides=p.locator('.pv-help .grid .card:visible');full=guides.count()
        p.locator('#help-filter').click();p.locator('#help-filter').fill('API');p.wait_for_timeout(160)
        check('guides / filter',0<guides.count()<full,[guides.count(),full]);p.locator('#guide-reset').click()
        check('guides / reset',guides.count()==full)
        visit(p,'/download.html');change(p,'en')
        cards=p.locator('.shell .grid .card:visible');full=cards.count()
        p.locator('#dlq').click();p.locator('#dlq').fill('JSON');p.wait_for_timeout(180)
        check('downloads / filter',0<cards.count()<full,[cards.count(),full])
        p.locator('#dlclear').click();p.wait_for_timeout(140)
        check('downloads / clear',cards.count()==full)
        visit(p,'/viruspage/');change(p,'en')
        check('profiles / five module links',p.locator('#landing .module-card[href]').count()==5)
        visit(p,'/explore/');change(p,'en')
        check('explore / populated cards',p.locator('.cards a.card[href]').count()>0)
        p.locator('#dimension-filter input').click();p.locator('#dimension-filter input').fill('time period');p.wait_for_timeout(200)
        check('explore / topic filter',p.locator('.cards a.card:visible').count()==1)
        p.locator('#dimension-filter button').click();check('explore / reset',p.locator('.cards a.card:visible').count()>1)
        visit(p,'/explore/time/');change(p,'en')
        check('explore / table rendered',p.locator('#tableWrap tbody tr').count()>0)
        check('explore / distribution rendered',p.locator('#chart svg').count()>0)
        # Open and close the eleven original dimension links with a keyboard.
        switch=p.locator('details.dimnav-switch summary');switch.focus();p.keyboard.press('Enter')
        check('dimensions / keyboard open',p.locator('#dimNav .dimnav-card:visible').count()==11)
        check('dimensions / active link',p.locator('#dimNav [aria-current=page]').count()==1)
        p.screenshot(path=str(out/'dimensions-en-1440.png'),animations='disabled')
        p.keyboard.press('Enter');check('dimensions / keyboard close',not p.locator('#dimNav').is_visible())
        for width in [1440,390,1280,320,1920]:
            p.set_viewport_size({'width':width,'height':844 if width<700 else 940});wait_for_chart(p)
            plots=p.evaluate(PLOTS)
            check('plot / resize / '+str(width),len(plots)==2 and all(q['ok'] for q in plots),plots)
            p.locator('.dimnav-jump').click();p.wait_for_timeout(360)
            check('table / jump / '+str(width),p.evaluate('''()=>{const rect=document.querySelector('#entries .toolbar').getBoundingClientRect();return rect.top>=document.querySelector('#pvdb-nav').getBoundingClientRect().bottom-1 && rect.bottom<innerHeight}'''))
            p.evaluate('window.scrollTo({top:0,behavior:"instant"})')
        p.set_viewport_size({'width':1440,'height':900})
        visit(p,'/help/review-example.html');change(p,'en')
        p.locator('#records button').nth(1).click();p.locator('#flag').check();change(p,'zh')
        check('offline guide / keep choice',p.locator('#flag').is_checked() and p.locator('#example').inner_text().startswith('E02') and '标记' in p.locator('#conclusion').inner_text())
        p.locator('#reset').click();change(p,'en')
        check('offline guide / restore',not p.locator('#flag').is_checked() and 'No flag' in p.locator('#conclusion').inner_text())
        visit(p,'/help/literature-check.html');change(p,'zh')
        check('offline reader / own language control',p.locator('html').get_attribute('lang').startswith('zh'))
        # Resource directory aliases keep separate lists and the same layout.
        for path,expected in (('/resources.html',25),('/help/resources.html',24)):
            visit(p,path);change(p,'en')
            toc=p.locator('.pv-resource-index details.toc')
            check('directory / valid targets '+path,toc.locator('a').count()==expected and toc.evaluate("e=>[...e.querySelectorAll('a')].every(a=>document.getElementById(a.hash.slice(1)))"))
            check('directory / aligned heading '+path,p.evaluate('''()=>Math.abs(document.querySelector('h1').getBoundingClientRect().left-document.querySelector('details.toc').getBoundingClientRect().left)<2'''))
            summary=toc.locator('summary');summary.focus();p.keyboard.press('Enter')
            check('directory / fold '+path,not toc.locator('.toc-links').is_visible())
            p.keyboard.press('Enter');toc.locator('a[href="#rvdb"]').click();p.wait_for_timeout(460)
            check('directory / jump '+path,p.evaluate('''()=>{const y=document.getElementById('rvdb').getBoundingClientRect().top;return y>=document.getElementById('pvdb-nav').getBoundingClientRect().bottom-1 && y<innerHeight}'''))
            change(p,'zh');p.set_viewport_size({'width':390,'height':844});p.wait_for_timeout(200)
            check('directory / narrow '+path,summary.inner_text()=='按主题浏览' and p.evaluate('''()=>{const t=document.querySelector('.pv-resource-index table');return document.documentElement.scrollWidth===innerWidth&&t.scrollWidth>t.clientWidth&&getComputedStyle(t.querySelector('th')).position==='sticky'}'''))
            p.set_viewport_size({'width':1440,'height':900})
        # Local UI only: neither a question nor any settings are submitted.
        visit(p,'/help/');change(p,'en')
        launcher=p.locator('#pvai-btn');panel=p.locator('#pvai-panel');launcher.click()
        check('assistant / open',panel.is_visible() and launcher.get_attribute('aria-expanded')=='true' and p.locator('#pvai-input:focus').count()==1)
        for language in ['en','zh']:
            change(p,language)
            if not panel.is_visible():launcher.click()
            check('assistant / localized controls / '+language,p.locator('#pvai-send').inner_text()==('发送' if language=='zh' else 'Send') and p.locator('[data-pvai=close]').get_attribute('aria-label')==('关闭助手' if language=='zh' else 'Close assistant'))
            for w,h in [(1440,900),(1366,665),(980,480),(390,844),(320,570)]:
                p.set_viewport_size(dict(width=w,height=h));p.wait_for_timeout(100)
                ok=p.evaluate('''()=>{
                  const box=document.getElementById('pvai-panel');const r=box.getBoundingClientRect();
                  return r.left>=0&&r.right<=innerWidth+1&&r.top>=0&&r.bottom<=innerHeight+1&&box.scrollWidth<=box.clientWidth+1&&
                    Array.from(box.querySelectorAll('#pvai-send, #pvai-input, [data-pvai=close], [data-pvai=mode-toggle]')).every(el=>{
                      const b=el.getBoundingClientRect();return el.contains(document.elementFromPoint(b.left+b.width/2,b.top+b.height/2))
                    });
                }''')
                check(f'assistant / unobstructed / {language} / {w}x{h}',ok)
                if w in (1440,390,320):p.screenshot(path=str(out/f'assistant-{language}-{w}.png'),animations='disabled')
            mode=p.locator('[data-pvai=mode-toggle]');mode.click();p.wait_for_timeout(80)
            check('assistant / mode menu / '+language,p.locator('.pvai-mode-menu:visible').count()==1 and p.locator('.pvai-mode-menu').bounding_box()['x']>=0)
            p.keyboard.press('Escape');check('assistant / menu escape / '+language,mode.get_attribute('aria-expanded')=='false' and panel.is_visible())
            settings=p.locator('[data-pvai=settings]');settings.click();p.wait_for_timeout(100)
            check('assistant / settings / '+language,p.locator('#pvai-settings').is_visible() and settings.get_attribute('aria-expanded')=='true')
            p.keyboard.press('Escape');check('assistant / settings escape / '+language,not p.locator('#pvai-settings').is_visible() and panel.is_visible())
        p.keyboard.press('Escape');check('assistant / escape returns focus',not panel.is_visible() and p.locator('#pvai-btn:focus').count()==1)
        p.set_viewport_size(dict(width=1440,height=900))
        # Test locally vendored math typography on an ordinary formula.
        p.add_style_tag(url=SITE+'/lib/katex/katex.min.css')
        p.add_script_tag(url=SITE+'/lib/katex/katex.min.js')
        p.add_script_tag(url=SITE+'/lib/katex/contrib/auto-render.min.js')
        math=p.evaluate('''async()=>{
          const el=document.createElement('div');el.textContent='$$x^2+y^2=1$$';document.body.appendChild(el);
          window.renderMathInElement(el); el.getBoundingClientRect(); await document.fonts.ready;
          return {version:katex.version,math:!!el.querySelector('.katex math'),font:Array.from(document.fonts).some(f=>f.family.includes('KaTeX')&& f.status==='loaded')};
        }''')
        check('math / typesetting and fonts',math['math'] and math['font'],math)
        check('no page exceptions',not errors,errors)
    except Exception as e:check('unexpected error',False,str(e)[:330]);print(str(e)[:280])
    ctx.close();return results


def role_layout(browser,out):
    # Static, synthetic visual states only: no live role service is loaded.
    data=[];router=LocalPages();ctx=browser.new_context(service_workers='block')
    ctx.route('**/*',router.serve);p=ctx.new_page();p.set_default_timeout(4000)
    template=clean(markup('src/web/site/help/index.html'))
    for label in ('guest','member','admin-layout'):
        router.member=label!='guest';router.staff=label=='admin-layout'
        router.content=template.replace('<html ', '<html data-pvdb-admin="1" ',1) if router.staff else template
        p.goto(SITE+'/help/');p.wait_for_timeout(190)
        if router.member:p.locator('#pvdbAcct').wait_for(state='visible')
        for lang in ['zh','en']:
            change(p,lang)
            for width in [320,390,768,1024,1199,1200,1280,1366,1440,1600,1680,1920,2560]:
                p.set_viewport_size({'width':width,'height':800});p.wait_for_timeout(65)
                # Let Firefox settle the 2560 -> 320 breakpoint and account font before measuring.
                p.evaluate('''async()=>{await document.fonts.ready;await new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))}''')
                s=p.evaluate(MEASURE)
                account_admin=p.locator('#pvdbAcct .pv-admin-menu').count()==1
                ok=not s['overlaps'] and not s['navOverflow'] and not s['visibleAdmin'] and account_admin==router.staff and s['groupCount']==(5 if width>=1200 else 0)
                data.append({'role':label,'width':width,'lang':lang,'accountAdmin':account_admin,'adminGroupVisible':s['visibleAdmin'],'headerPx':s['navHeight'],'overflow':s['navOverflow'],'ok':ok})
                if not ok:p.screenshot(path=str(out/f'role-{label}-{lang}-{width}.png'),animations='disabled')
    ctx.close();return data


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out',required=True,type=Path);parser.add_argument('--shots',action='store_true')
    parser.add_argument('--only',default='');parser.add_argument('--widths',default='1440,390')
    parser.add_argument('--browser',choices=['chrome','msedge','firefox'],default='chrome')
    parser.add_argument('--actions',action='store_true');parser.add_argument('--roles',action='store_true')
    args=parser.parse_args();out=args.out;out.mkdir(parents=True,exist_ok=True)
    with sync_playwright() as pw:
        b=pw.firefox.launch() if args.browser=='firefox' else pw.chromium.launch(channel=args.browser)
        summary={'browser':args.browser,'version':b.version}
        if args.shots:
            selected=[url for url in PAGES if url.strip('/') in args.only.split(',')] if args.only else list(PAGES)
            if not selected:raise ValueError('No matching pages')
            summary['pages']=shots(b,out,selected,[int(a) for a in args.widths.split(',')]); print('pages',len(summary['pages']))
        if args.actions:summary['checks']=exercise(b,out)
        if args.roles:summary['roles']=role_layout(b,out)
        b.close()
    (out/'interactions.json').write_text(json.dumps(summary,ensure_ascii=False,indent=1),encoding='utf8')
    bad=[r for k in ('checks','roles') for r in summary.get(k,[]) if not r['ok']]
    for k in ('checks','roles'):
        if k in summary:print(k,len(summary[k]),'failed',sum(not row['ok'] for row in summary[k]))
    inspected=summary.get('pages',{})
    bad_pages=[(path,r.get('errors'),r.get('failed'),r.get('missing')) for path,r in inspected.items() if r.get('failed') or r.get('errors') or r.get('missing') or not r['states']]
    states=[s for r in inspected.values() for s in r['states']]
    bad_states=[(path,s['width'],s['requestedLang'],s['issues']) for path,r in inspected.items() for s in r['states'] if s['issues']]
    if args.shots:print('layouts',len(states),'failed pages',len(bad_pages),'failed layouts',len(bad_states))
    if bad or bad_pages or bad_states:
        print(str(bad[:4]+bad_pages[:4]+bad_states[:6])[:850]);raise SystemExit(1)


if __name__=='__main__':main()
