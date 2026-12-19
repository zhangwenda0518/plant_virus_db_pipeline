"""Build two separate, allow-listed archives. Never publish to any external service."""
import argparse,hashlib,json,io,re,zipfile,tempfile,sys,subprocess
from pathlib import Path,PurePosixPath
from literature import save
from verify import verify,ROOT
from build_viewer import render

COMPONENT='PVDP-literature-check-2026.12.18-rc1.zip'
INTERNAL='PVDP-NAR-internal-review-v2.1.zip'
PUBLIC=[
 'Component-release.md','Literature-protocol.md','literature.py','verify.py','test_literature.py',
 'build_viewer.py','literature-check.html','viewer/page.html','viewer/page.css',
 'viewer/compare.js','viewer/ui.js','check_viewer.py','viewer-checks.json',
 'literature-evidence/literature-sample.tsv','literature-evidence/literature-results.tsv',
 'literature-evidence/literature-receipt.json','Table1-bibliography.tsv','Figure1-dates.pdf',
 'Figure1-dates.svg','Figure1-dates.png']
NOTES=['README.md','PVDP-readiness.zh.pdf','Public-observations.zh.md','Author-and-site-review.zh.md',
       'Version-audit.zh.md','Method-and-claims.zh.md','Release-plan.zh.md','Research-status.zh.md',
       'Proposal-v2.md','Proposal-v2.zh.md','Proposal-v2.pdf','Proposal-v2.zh.pdf',
       'Table2-paired.tsv','Figure2-QA.pdf','Figure2-QA.png','Figure2-QA.svg','Figure-legends.md',
       'figures.py','before-documents.json','readiness.json','public-documents.json',
       'release-observation.json','page-checks.json','test-receipt.json','test_bundle.py',
       'link-recheck.json','page-checks-2.json','test-receipt-2.json','test-receipt-3.json','test-receipt-final.json','page-checks-final.json',
       'copy-local.json','copy-public.json','copy-public-confirmation.json','Link-review.zh.md','check_copy.py',
       'example-trace.json','example_trace.py','trace_figure.py','PVDP-example-trace.pdf',
       'PVDP-example-trace.png','PVDP-example-trace.svg']


def checked(name):
    f=ROOT/name
    if f.is_symlink() or ROOT not in f.resolve().parents:raise ValueError('Expected workspace source: '+name)
    b=f.read_bytes()
    if not b or len(b)>5*1024*1024:raise ValueError(name)
    return b


def sha(b):return hashlib.sha256(b).hexdigest()


def issues(name,blob):
    if name.endswith(('.pdf','.png')):return False
    return bool(re.search(rb'(?i)(?:[a-z]:[\\/](?:users|windows)[\\/]|private-pilot[\\/]private|BEGIN (?:OPENSSH |RSA )?PRIVATE KEY|pvdb_ak_[a-zA-Z0-9]{8,}|/returns/[^/\s]+\.json)',blob))


def build(items):
    if any(issues(k,v) for k,v in items.items()):raise ValueError('Unexpected private path or credential-like content')
    files=dict(items)
    files['SHA256SUMS.txt']=''.join(sha(files[n])+'  '+n+'\n' for n in sorted(files)).encode()
    raw=io.BytesIO()
    with zipfile.ZipFile(raw,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=9) as z:
        for name in sorted(files):
            info=zipfile.ZipInfo(name,date_time=(2026,12,18,0,0,0))
            info.create_system=3;info.external_attr=0o100644<<16;info.compress_type=zipfile.ZIP_DEFLATED
            z.writestr(info,files[name])
    result=raw.getvalue()
    verify_zip(result,set(items))
    return result


def verify_zip(blob,expected):
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        if z.testzip() is not None or len(z.namelist())!=len(expected)+1 or set(z.namelist())!=expected|{'SHA256SUMS.txt'}:
            raise ValueError('Archive member verification failed')
        for k in z.namelist():
            if '..' in PurePosixPath(k).parts or k.startswith('/') or '\\' in k:raise ValueError('Unexpected archive path')
        hashes={n:h for h,n in [s.split('  ',1) for s in z.read('SHA256SUMS.txt').decode().splitlines()]}
        if set(hashes)!=expected or any(sha(z.read(n))!=h for n,h in hashes.items()):raise ValueError('Member digest mismatch')


def test_unpacked(blob,internal):
    with tempfile.TemporaryDirectory(prefix='pvdp-report-') as tmp:
        root=Path(tmp)
        with zipfile.ZipFile(io.BytesIO(blob)) as z:
            for key in z.namelist():
                path=root/key;path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(z.read(key))
        for name in ['verify.py','test_literature.py']+(['test_bundle.py','example_trace.py'] if internal else []):
            r=subprocess.run([sys.executable,'-B',name],cwd=root,capture_output=True,timeout=90)
            if r.returncode:raise RuntimeError('Offline archive verification failed: '+name+'\n'+r.stderr.decode(errors='replace')[-800:])
        if internal:
            for file in root.glob('*.md'):
                for dest in re.findall(r'\]\(([^)]+)\)',file.read_text(encoding='utf-8')):
                    if '://' not in dest and not dest.startswith(('#','mailto:')) and not (root/dest).is_file():raise ValueError(str(file.name)+': '+dest)


def make(dest):
    verify();assert render()==checked('literature-check.html')
    assert checked('literature-check.html')==(ROOT.parents[1]/'src/web/site/help/literature-check.html').read_bytes()
    license_file=ROOT.parents[1]/'LICENSE'
    if not license_file.read_bytes().startswith(b'MIT License'):raise ValueError('Confirm the project license')
    primary={n:checked(n) for n in PUBLIC}
    primary['LICENSE']=license_file.read_bytes()
    kit={**primary,**{n:checked(n) for n in NOTES}}
    primary['README.md']=primary.pop('Component-release.md')
    # Paths outside the review package are project-local references, not public links.
    for name in ('Research-status.zh.md','Version-audit.zh.md'):
        content=kit[name].decode('utf-8')
        content=re.sub(r'\[([^\]]+)\]\(\.\./([^)]+)\)',r'\1（原工作区 publication/\2）',content)
        kit[name]=content.encode('utf-8')
    bundle={COMPONENT:build(primary),INTERNAL:build(kit)}
    for name,bytes_ in bundle.items():
        test_unpacked(bytes_,name==INTERNAL)
        save(dest/name,bytes_)
        print(name,len(bytes_),'bytes; extracted and verified offline')
    save(dest/'SHA256SUMS.txt',''.join(sha(b)+'  '+n+'\n' for n,b in bundle.items()).encode())


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',type=Path,default=ROOT/'review-2.1')
    make(p.parse_args().output)
