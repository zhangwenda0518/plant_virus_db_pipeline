"""Compare public client declarations, not the development branch. No client execution."""
import argparse
import ast
from collections import Counter
import hashlib
import io
import json
import os
from pathlib import Path
import re
from urllib.request import urlopen
import zipfile

PATHS = ['help/api.html','downloads/pvdp-mcp.zip','downloads/pvdp-agent-skills.zip']
RECEIPT = 'help/client-manifest.json'
ROOT = Path(__file__).resolve().parents[1]


def check(ok,msg):
    if not ok:
        raise ValueError(msg)


def analyse(data):
    page,connector,skills=(data[name] for name in PATHS)
    with zipfile.ZipFile(io.BytesIO(connector)) as z:
        source=z.read('pvdp-mcp/mcp_server.py')
        readme=z.read('pvdp-mcp/README.md').decode()
    with zipfile.ZipFile(io.BytesIO(skills)) as z:
        guide=z.read('skills/plant-virus-db/SKILL.md').decode()
        overview=z.read('skills/README.md').decode()
        packages=sorted(name.split('/')[1] for name in z.namelist() if re.fullmatch('skills/[^/]+/SKILL.md',name))
    names=[]
    counts=Counter()
    for node in ast.parse(source).body:
        for deco in getattr(node,'decorator_list',[]):
            if not isinstance(deco,ast.Call):continue
            kind=ast.unparse(deco.func)
            counts[kind]+=1
            if kind=='mcp.tool':
                names.append(next((ast.literal_eval(k.value) for k in deco.keywords if k.arg=='name'),node.name))
    check(names and len(names)==len(set(names)), 'Duplicate or missing tools')
    html=page.decode().split('id="mcp"',1)[1].split('id="skills"',1)[0]
    docs=re.findall(r'<code>([a-z][a-z0-9_]+)</code>',html.split('resources and',1)[0])
    rows=re.findall(r'^\|\s*\x60(\w+)\(',guide.split('## MCP tools',1)[1].split('## ',1)[0],re.M)
    for label,listed in [('developer page',docs),('Skill tool table',rows)]:
        check(Counter(names)==Counter(listed),label+' and public connector differ')
    for text in [html,guide,readme,overview]:
        check(set(re.findall(r'\b(\d+) tools\b',text))=={str(len(names))},'Missing or stale tool count')
    for kind in ['resource','prompt']:
        check(str(counts['mcp.'+kind])+' '+kind+'s' in html,kind+' count differs')
    check(len(packages)==3 and all(('<code>'+p+'</code>') in page.decode() for p in packages),'Skills differ')
    return dict(schema='pvdp.client-manifest/1',edition='2026.12.18',scope='Public downloads; static declarations, not access permissions or runtime validation.',
                transport='local stdio',tool_count=len(names),resource_declarations=counts['mcp.resource'],
                prompt_count=counts['mcp.prompt'],skills=packages,
                files=[dict(path='/'+key,size_bytes=len(data[key]),sha256=hashlib.sha256(data[key]).hexdigest()) for key in PATHS[1:]])


def read_local(site):
    """Use PVDP_CLIENT_ARCHIVE_DIR only for ZIPs, never for the pinned receipt."""
    archives = Path(os.environ.get('PVDP_CLIENT_ARCHIVE_DIR') or site / 'downloads')
    receipt = json.loads((site / RECEIPT).read_bytes())
    entries = {entry['path']: entry for entry in receipt['files']}
    data = {PATHS[0]: (site / PATHS[0]).read_bytes()}
    errors = []
    for key in PATHS[1:]:
        path = archives / Path(key).name
        entry = entries['/' + key]
        if not path.is_file():
            errors.append(f'{path}: missing')
            continue
        content = path.read_bytes()
        if len(content) != entry['size_bytes'] or hashlib.sha256(content).hexdigest() != entry['sha256']:
            errors.append(f'{path}: expected {entry["size_bytes"]} bytes and SHA-256 {entry["sha256"]}')
            continue
        data[key] = content
    check(not errors, 'Frozen archives (PVDP_CLIENT_ARCHIVE_DIR): ' + '; '.join(errors))
    return data


def read_web(origin,name):
    url=origin+'/'+name
    with urlopen(url,timeout=18) as r:
        check(r.status==200 and r.url==url,'Unexpected redirect')
        content=r.read(2_000_001)
        check(len(content)<=2_000_000,'Document too large')
        return content


def compare_worktree(data, actual):
    """Separate versioned package identity from a future-release readiness check."""
    different=[]
    with zipfile.ZipFile(io.BytesIO(data[PATHS[2]])) as bundle:
        for skill in actual['skills']:
            name='skills/'+skill+'/SKILL.md'
            local=ROOT/name
            if not local.is_file() or bundle.read(name)!=local.read_bytes():
                different.append(skill)
    return different


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--origin',help='Check public HTTPS downloads against their published manifest')
    parser.add_argument('--package-only',action='store_true',
        help='Verify the frozen public package and its documentation; still report working-tree drift separately.')
    args=parser.parse_args()
    if args.origin and args.package_only:
        parser.error('A live package check already excludes worktree contents.')
    if args.origin:check(re.fullmatch('https://[a-zA-Z0-9.-]+',args.origin),'HTTPS origin required')
    def get(name):
        return read_web(args.origin,name) if args.origin else (ROOT/'src/web/site'/name).read_bytes()
    data={key:get(key) for key in PATHS} if args.origin else read_local(ROOT/'src/web/site')
    actual=analyse(data)
    check(actual==json.loads(get(RECEIPT)), 'Release receipt mismatch')
    if args.origin:
        catalog=json.loads(get('data/download_manifest.json'))
        by_url={f['href']:f for r in catalog['resources'] for f in r['files']}
        for entry in actual['files']:
            f=by_url[entry['path']]
            check(f['sha256']==entry['sha256'] and f['size_bytes']==entry['size_bytes'],'Catalogue differs')
    else:
        different=compare_worktree(data,actual)
        if different:
            print('WORKTREE DIFFERS:',len(different),'of',len(actual['skills']),'skill documents;',
                  'not a release of the current worktree.')
            if not args.package_only:
                parser.exit(1, 'HOLD: pending a separate version review: '+', '.join(different)+'\n')
    print('PASS',actual['tool_count'],'public tool declarations;',len(actual['skills']),'skills')


if __name__=='__main__':main()
