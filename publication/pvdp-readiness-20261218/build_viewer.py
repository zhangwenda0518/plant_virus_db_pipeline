"""Render standalone HTML from verified, public bibliographic metadata only."""
from __future__ import annotations
import argparse, base64, hashlib, json, os, tempfile, re
from pathlib import Path
from urllib.parse import urlsplit
from verify import verify, ROOT, DEFAULT

SOURCE=ROOT/'viewer'
DEFAULT_FILE=ROOT/'literature-check.html'


def b64hash(text):
    return "'sha256-"+base64.b64encode(hashlib.sha256(text.encode('utf-8')).digest()).decode('ascii')+"'"


def render(origin='https://39.106.101.94'):
    receipt,rows,_=verify()
    if receipt['n']!=200 or receipt['population']!=33325 or rows[93]['pmid']!='36243973':
        raise ValueError('This version describes a particular sample. Revise the dates and narrative first.')
    domain=urlsplit(origin)
    if domain.scheme!='https' or not domain.netloc or domain.path not in ('','/') or not re.fullmatch('[a-zA-Z0-9.-]+',domain.netloc) or domain.query or domain.fragment:
        raise ValueError('A plain HTTPS site origin is required')
    def text(name):return (SOURCE/name).read_text(encoding='utf-8-sig')
    template=text('page.html')
    engine,ui=text('compare.js'),text('ui.js')
    data={key:(DEFAULT/('literature-'+file)).read_bytes().decode('utf-8')
          for key,file in [('tsv','sample.tsv'),('receipt','receipt.json')]}
    # Escaped data never becomes markup, code or an automatically requested URL.
    payload=json.dumps(data,ensure_ascii=True,separators=(',',':')).replace('<','\\u003c').replace('>','\\u003e').replace('&','\\u0026')
    parts=dict(CSS=text('page.css'),ENGINE=engine,UI=ui,SITE=origin.rstrip('/'),PAYLOAD=payload,
               HASHES=' '.join(map(b64hash,(engine,ui))))
    output=re.sub('@@([A-Z]+)@@',lambda m:parts[m[1]],template)
    if '@@' in output or output.count('</script>')!=3:raise ValueError('Template compilation')
    return output.encode('utf-8')


def write(path, content):
    path=Path(path)
    if path.exists():
        if path.read_bytes()==content:return
        raise FileExistsError('Choose a new output path to preserve earlier versions: '+str(path))
    path.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile('wb',dir=path.parent,delete=False) as f:
        f.write(content);f.flush();os.fsync(f.fileno())
    try:os.link(f.name,path)
    finally:Path(f.name).unlink(missing_ok=True)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--origin',default='https://39.106.101.94')
    p.add_argument('--output',type=Path,default=DEFAULT_FILE)
    directory=p.parse_args()
    blob=render(directory.origin)
    write(directory.output,blob)
    print('HTML:',directory.output,'bytes:',len(blob),'sha256:',hashlib.sha256(blob).hexdigest())
