from pathlib import Path
import hashlib,zipfile,tempfile,sys,subprocess,shutil
D=Path(__file__).resolve().parent
source=D.parent/'public-edition-20261218'
name='pvdp-reporting-2026.12.18'
original=source/'pvdp-public-docs-2026.12.18.zip'
sha=lambda b:hashlib.sha256(b).hexdigest()
if sha(original.read_bytes())!= (source/'SHA256SUMS.txt').read_text(encoding='utf8').split()[0]:raise ValueError('Earlier package drift')
with zipfile.ZipFile(original) as z:
    files={n.split('/',1)[1]:z.read(n) for n in z.namelist() if not n.endswith('SHA256SUMS.txt')}
files['DOCUMENTATION.md']=files['README.md'];files['README.md']=(D/'RELEASE.md').read_bytes()
files['verify_pair.py']=(D/'verify_pair.py').read_bytes()
for ext in ['csv','json']:
    path=D.parents[1]/'src/web/site/help'/('qa-study-20261218.'+ext);files[path.name]=path.read_bytes()
files['SHA256SUMS.txt']=''.join(f'{sha(v)}  {k}\n' for k,v in sorted(files.items())).encode()
with tempfile.TemporaryDirectory(dir=D) as td:
    target=Path(td)/(name+'.zip')
    with zipfile.ZipFile(target,'x') as z:
        for k,v in sorted(files.items()):
            if Path(k).is_absolute() or '..' in Path(k).parts or Path(k).suffix not in ('','.txt','.md','.js','.py','.json','.csv','.html','.css'):raise ValueError(k)
            z.writestr(zipfile.ZipInfo(name+'/'+k,(2026,12,18,0,0,0)),v,compress_type=zipfile.ZIP_DEFLATED)
    with zipfile.ZipFile(target) as z:z.extractall(td)
    for script in ['verify_pair.py','verify_saved.py']:subprocess.run([sys.executable,'-B',script],cwd=Path(td)/name,check=True)
    output=D/target.name
    if output.exists() and output.read_bytes()!=target.read_bytes():raise ValueError('Use a new release version')
    target.replace(output)
    sums=Path(td)/'SHA256SUMS.txt';sums.write_text(f'{sha(output.read_bytes())}  {output.name}\n',encoding='utf8');sums.replace(D/sums.name)
