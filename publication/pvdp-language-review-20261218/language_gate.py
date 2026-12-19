"""Offline language regression gate. Run from pytest or directly; inspect before accepting a baseline."""
import hashlib,json,re,subprocess,sys
from pathlib import Path
import scan_ui as ui
L=Path(__file__).resolve().parent
BASE=L/'language-baseline.json'
DYNAMIC=re.compile(r'''(?:\b(alert|prompt|confirm|toast|showError|Error)\s*\(\s*|\b(title|placeholder|textContent|innerText)\s*=\s*)(['"\x60])([^\n]{1,260}?)\3''')
HAN=re.compile('[一-鿿]')
MOVED = {new.rstrip('/') + '/': old.rstrip('/') + '/'
         for new, old in re.findall(r'\| `(src/[^`]+)` \| `([^`]+)`',
                                    (ui.ROOT / 'docs/MODULE_MAP.md').read_text(encoding='utf8'))}


def legacy_path(path):
    # Preserve pre-migration finding IDs without accepting new wording.
    for prefix, original in MOVED.items():
        if path.startswith(prefix):
            return original + path[len(prefix):]
    return path

def audit():
    findings={};pages=[];batch=[]
    def add(path,kind,message,line=0):
        key=hashlib.sha256(json.dumps([legacy_path(path),kind,message],ensure_ascii=False).encode()).hexdigest()[:24]
        findings[key]=[path,kind,line,message[:180]]
    def dynamic(path,src):
        for m in DYNAMIC.finditer(src):
            if 'data-i18n-' in src[max(0,m.start()-10):m.start()]:continue
            if not HAN.search(m[4]):continue
            # Template-literal concatenation commonly embeds the paired helper
            # directly (for example ``t('Settings', '设置')``).  The runtime
            # chooses one side, so the source mention of Chinese is not a
            # language leak in the rendered UI.
            line_start=src.rfind('\n',0,m.start())+1
            line_end=src.find('\n',m.end())
            line=src[line_start:line_end if line_end >= 0 else len(src)]
            if re.search(r"\b(?:t|T|[A-Za-z_]\w*T)\(\s*[\'\"`]", line):
                continue
            add(path,'literal:'+str(m[1] or m[2]),m[4],src.count('\n',0,m.start())+1)
    with ui.sync_playwright() as pw:
        browser=pw.chromium.launch(channel='chrome');pg=browser.new_page(service_workers='block');pg.route('**/*',lambda r:r.abort());ui.setup(pg)
        # Dynamic titles are translated through the attribute path, not text-node lookup.
        hints = '<button title="点击查看 11 条句级证据"></button><span title="该病毒关联 7 条句级证据"></span>'
        test=pg.evaluate(ui.SCAN,[['src/web/site/diseases/index.html',hints]])[0]
        assert test['restore'] and test['en']['counts']==dict(nodes=2,opposite=0),test
        def flush():
            if not batch:return
            for x in pg.evaluate(ui.SCAN,batch):
                name=x['name'];pages.append(name)
                if not x['restore']:add(name,'restore','en-zh-en')
                for lang in ['en','zh']:
                    for tag,attr,s in x[lang]['found']:add(name,lang+':'+tag+':'+attr,s)
            batch.clear()
        for f in ui.inventory():
            name=f.relative_to(ui.ROOT).as_posix()
            if ui.category(name) not in ('page','template','frontend-source'):continue
            src=f.read_text(encoding='utf-8-sig',errors='replace');dynamic(name,src)
            batch.append([name,ui.cleaned(src)])
            if len(batch)>=15:flush()
        flush();browser.close()
    js=subprocess.check_output(['rg','--files','--no-ignore','src/web/site','-g','*.js','-g','!*.min.js','-g','!**/vendor/**','-g','!**/node_modules/**'],cwd=ui.ROOT).decode().splitlines()
    for name in js:
        f=ui.ROOT/name;dynamic(f.relative_to(ui.ROOT).as_posix(),f.read_text(encoding='utf-8-sig',errors='replace'))
    print('HTML',len(pages),'JS',len(js),'candidates',len(findings),flush=True)
    return findings

def check(report=None,accept=False):
    result=audit();known=set(json.loads(BASE.read_text(encoding='utf8'))) if BASE.exists() else set()
    new=sorted(set(result)-known)
    if report:Path(report).write_text(json.dumps(list(result.values()),ensure_ascii=False,indent=1),encoding='utf8')
    if accept:
        tmp=BASE.with_suffix('.tmp');tmp.write_text(json.dumps(sorted(result),indent=1),encoding='utf8');tmp.replace(BASE);return
    assert not new, (len(new),[result[k] for k in new[:8]])
if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser();p.add_argument('--report');p.add_argument('--accept',action='store_true');check(**vars(p.parse_args()))
