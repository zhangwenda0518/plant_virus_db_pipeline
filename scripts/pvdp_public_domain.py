"""Normalize public links; back up changed files outside docs; retain frozen examples."""
from pathlib import Path
import gzip, io, json, os, re, shutil, subprocess as sp, sys, tempfile, zipfile

OLD = re.compile(rb'https?://39\.106\.101\.94(?![\d.:])')
BASE = b'https://plantvirusdb.top'

def rewrite(p, data):
    if p.suffix == '.zip':
        out = io.BytesIO()
        changed = False
        with zipfile.ZipFile(io.BytesIO(data)) as z, zipfile.ZipFile(out, 'w') as dest:
            assert z.testzip() is None
            for item in z.infolist():
                raw = z.read(item)
                v = OLD.sub(BASE, raw) if item.filename.endswith(('.py','.md','.txt','.json')) else raw
                changed |= raw != v
                dest.writestr(item,v)
        return out.getvalue() if changed else data
    if p.suffix == '.html':
        data = re.sub(rb'(<a\b[^<>]*?\bhref=["\'])https?://39\.106\.101\.94(?=/)', rb'\1', data, flags=re.I)
    return OLD.sub(BASE,data)

def run():
    docs=Path('src/web/site'); assert docs.is_dir()
    prod=sys.platform.startswith('linux')
    backup=Path(tempfile.mkdtemp(prefix='pvdp-domain-',dir='/opt/backups' if prod else None))
    print('backup',backup,flush=True)
    writes={}
    def put(f,old,new):
        if old==new:return
        assert f.is_file() and not f.is_symlink() and f.read_bytes()==old
        bak=backup/f;bak.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(f,bak)
        assert bak.read_bytes()==old
        def replace(data):
            with tempfile.NamedTemporaryFile(dir=f.parent,delete=False) as t:t.write(data)
            shutil.copymode(f,t.name)
            if prod:os.chown(t.name,f.stat().st_uid,f.stat().st_gid)
            os.replace(t.name,f)
        replace(new);writes[f]=(new,replace)
    def update(f,old,new):
        if new==old:return
        put(f,old,new)
        for ext in ('.br','.gz'):
            c=Path(str(f)+ext)
            if not c.exists():continue
            if ext=='.gz':v=gzip.compress(new,mtime=0)
            elif prod:v=sp.check_output(['brotli','-q','5','-c'],input=new)
            else:
                import brotli
                v=brotli.compress(new,quality=5)
            put(c,c.read_bytes(),v)
    try:
        m=src/web/site/'manifest-static.json';old=m.read_bytes();meta=json.loads(old)
        paths=[]
        for folder,dirs,files in os.walk(docs):
            dirs[:]=[x for x in dirs if not x.startswith(('_','.')) and 'backup' not in x and '.bak' not in x and not (Path(folder)/x).is_symlink()]
            for name in files:
                f=Path(folder)/name
                if f.is_symlink() or name=='literature-check.html' or '.bak' in name:continue
                if f.suffix in ('.html','.js','.mjs','.css') or name=='robots.txt' or (name.startswith('sitemap') and name.endswith('.xml')) or name in ('pvdp-mcp.zip','pvdp-agent-skills.zip'):paths.append(f)
        if not prod:
            paths.extend(Path('scripts')/x for x in ('build_virus_static.py','build_isolate_pages.py','build_viruspage_sitemap.py','site_pages.py','build_analysis_docs.py'))
            paths.extend(Path('src/web/api_gateway')/x for x in ('mcp_server.py','mcp_tools_test.py'))
            paths.extend(f for f in Path('skills').rglob('*') if f.suffix in ('.md','.py') and not f.is_symlink())
        for f in paths:
            raw=f.read_bytes();update(f,raw,rewrite(f,raw))
        print('scanned',len(paths),'changed incl compressed',len(writes),flush=True)
        t=backup/'next.json';t.write_bytes(old)
        cmd=[sys.executable,'-B','scripts/build_static_manifest.py','--out',str(t)]
        for key,arg in [('roots','--root'),('include_files','--include')]:
            for x in meta[key]:cmd.extend([arg,x.lstrip('/')])
        sp.run(cmd,check=True);update(m,old,t.read_bytes())
        report=json.loads(sp.check_output([sys.executable,'-B','scripts/verify_static_assets.py','--compressed','--no-html','--json']))['manifest_check']
        print(report);assert not report['errors']
    except BaseException:
        for f,(v,restore) in reversed(list(writes.items())):
            if f.read_bytes()==v:restore((backup/f).read_bytes())
        raise

if __name__=='__main__':run()
