"""Exercise the local workspace UI with read-only, synthetic empty-state JSON.
No live accounts, API calls, submissions, or model responses are used.
"""
from pathlib import Path
from urllib.parse import urlsplit
import argparse
import json
from playwright.sync_api import sync_playwright
from check_pages import DOCS, SITE, LocalPages, MEASURE, state_errors
from check_interactions import change


class Workspace(LocalPages):
    def __init__(self):
        super().__init__()
        self.writes = 0
        self.samples = {
            '/api/agent/workspace/meta': {'authenticated': False, 'models': [{'id':'local','label':'Preview'}]},
            '/api/agent/skills': {'builtin': [], 'custom': []},
            '/api/agent/projects': {'projects': [{'title': 'Notebook A', 'id': 'preview', 'recipe_key': 'general'}]},
            '/api/agent/conversations': {'conversations': []},
        }

    def serve(self, route):
        req = route.request
        url = urlsplit(req.url)
        if req.method != 'GET':
            self.writes += 1
            return route.abort()
        if url.netloc != 'pvdp.test':
            return route.abort()
        if req.resource_type == 'document':
            if url.path == '/agent/':
                return route.fulfill(path=DOCS/'agent/index.html',content_type='text/html; charset=utf-8')
            return route.abort()
        if url.path in self.samples:
            return route.fulfill(json=self.samples[url.path])
        if url.path in ('/lib/markdown-it/markdown-it.umd.min.js', '/lib/katex/katex.min.js'):
            return route.fulfill(path=DOCS/url.path.lstrip('/'))
        if url.path == '/agent/agent.js':
            return route.fulfill(path=DOCS/'agent/agent.js')
        return super().serve(route)


def inspect(browser, out):
    ctx = browser.new_context(viewport={'width':1440,'height':960}, service_workers='block',color_scheme='dark')
    router = Workspace()
    ctx.route('**/*',router.serve)
    p = ctx.new_page()
    p.set_default_timeout(7000)
    errors = []
    p.on('pageerror',lambda e:errors.append(str(e)[:160]))
    p.goto(SITE+'/agent/')
    p.wait_for_selector('.ag-welcome-kicker')
    p.wait_for_function('!!window.PVDB_i18n && !!document.querySelector("#pvdp-interior")?.sheet')
    p.wait_for_timeout(450)
    states = []
    for theme in ('light','dark'):
        p.set_viewport_size({'width':1440,'height':960})
        if theme == 'dark':
            p.locator('#theme-toggle').click()
        for lang in ('en','zh'):
            change(p,lang)
            for w,h in ((1440,960),(1366,668),(1200,760),(1024,768),(768,930),(390,844),(320,570)):
                p.set_viewport_size({'width':w,'height':h})
                p.wait_for_timeout(260)
                s = p.evaluate(MEASURE)
                info = p.evaluate('''() => {
                    const $ = x=>document.querySelector(x);
                    const rect = x => $(x).getBoundingClientRect();
                    const exposed = x=>{const r=rect(x);return $(x).contains(document.elementFromPoint(r.x+r.width/2,r.y+r.height/2))};
                    return {title:$('.ag-welcome h2').innerText,submit:$('#btn-send').innerText,
                        brand:$('.ag-brand-text b').textContent,theme:document.documentElement.dataset.theme||'light',
                        project:$('.ag-welcome-context b').textContent,
                        drawerHidden:innerWidth>900||getComputedStyle($('#sidebar')).visibility==='hidden',
                        visible:['#btn-send','#composer','#btn-more'].every(exposed),
                        fits:rect('#btn-send').right <= rect('#composer-box').right-3,
                        contentWidth:$('#messages').scrollWidth-$('#messages').clientWidth,
                        top:Math.round(rect('.ag-topbar').top-rect('#pvdb-nav').bottom)};
                }''')
                issues = state_errors('/agent/', s)
                if info['theme']!=theme:issues.append('theme switch')
                if not info['fits']:issues.append('send button outside composer')
                if not info['visible']:issues.append('composer or toolbar obscured')
                if not info['drawerHidden']:issues.append('closed drawer not hidden')
                if abs(info['top'])>1:issues.append('header offset')
                if info['contentWidth']>1:issues.append('messages overflow')
                if info['project']!='Notebook A':issues.append('project title changed')
                expected = ['开始研究对话','发送','PVDP 智能体'] if lang=='zh' else ['Start a research conversation','Send','PVDP Agent']
                if [info['title'],info['submit'],info['brand']]!=expected:issues.append('interface language')
                states.append({'theme':theme,'lang':lang,'width':w,'height':h,'issues':issues,'details':info})
                if w in [1440,390,320] or issues:
                    p.screenshot(path=str(out/f'workspace-{theme}-{lang}-{w}.png'),animations='disabled')
            p.locator('#btn-sidebar').click()
            p.wait_for_timeout(320)
            if not p.locator('#sidebar').is_visible():errors.append('drawer cannot open')
            p.keyboard.press('Escape')
            p.wait_for_timeout(300)
            if p.locator('#sidebar').is_visible():errors.append('drawer still open')
    p.set_viewport_size({'width':1440,'height':900})
    p.locator('#composer').fill('Local draft | A')
    change(p,'en')
    if p.locator('#composer').input_value()!='Local draft | A':errors.append('draft changed')
    # Persistent manual choice is different from the initial OS preference.
    for expected in ('dark','light'):
        if expected=='light':p.locator('#theme-toggle').click()
        p.reload();p.wait_for_selector('.ag-welcome-kicker')
        if p.locator('html').get_attribute('data-theme')!=expected:errors.append('choice not saved: '+expected)
    ctx.close()
    return {'browser':browser.version, 'fixture':'local, synthetic project only','osTheme':'dark','initialTheme':'light','states':states,
            'errors':errors, 'missing':sorted(router.missing), 'writeAttempts':router.writes}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out',type=Path,required=True)
    parser.add_argument('--browser',choices=['chrome','msedge','firefox'],default='chrome')
    args=parser.parse_args()
    args.out.mkdir(exist_ok=True,parents=True)
    with sync_playwright() as pw:
        b=pw.firefox.launch() if args.browser=='firefox' else pw.chromium.launch(channel=args.browser)
        result=inspect(b,args.out)
        b.close()
    (args.out/'workspace.json').write_text(json.dumps(result,ensure_ascii=False,indent=1),encoding='utf8')
    problems=[(r['width'],r['lang'],r['issues']) for r in result['states'] if r['issues']]
    print('states',len(result['states']),'layout failures',len(problems),problems[:5])
    print('errors',result['errors'][:4],'missing',result['missing'],'write attempts',result['writeAttempts'])
    if problems or result['missing'] or result['errors'] or result['writeAttempts']:
        raise SystemExit(1)


if __name__=='__main__':main()
