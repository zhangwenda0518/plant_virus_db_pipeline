"""Audit repository-relative Markdown paths in a Git tree without checking it out."""
import argparse
import collections
import html
import posixpath
import re
import subprocess
import sys
from urllib.parse import unquote

LINK = re.compile(r'''\]\(\s*(?:<([^>\n]+)>|([^\s)]+))|^\s{0,3}\[[^\]\n]+\]:\s*<?([^\s>]+)|<(?:a|img|source)\b[^>]*?\b(?:href|src)=["']([^"']+)["']''', re.I)

def targets(text):
    fence = ''
    for num, line in enumerate(text.splitlines(), 1):
        match = re.match(r'^\s*([`]{3,}|~{3,})', line)
        if match:
            mark = match[1]
            if not fence:
                fence = mark
            elif mark.startswith(fence):
                fence = ''
            continue
        if fence:
            continue
        for item in LINK.finditer(re.sub(r'`+[^`]*`+', '', line)):
            url = html.unescape(next(v for v in item.groups() if v))
            url = re.split('[?#]', url, 1)[0]
            if url and not re.match(r'^(?:[a-z][a-z0-9+.-]*:|//)', url, re.I):
                yield num, unquote(url)

def scan(rev):
    git = subprocess.check_output
    tree = git(['git','rev-parse','--verify',rev+'^{tree}']).strip().decode()
    paths = {}
    for entry in git(['git','ls-tree','-r','-t','-z',tree]).split(b'\0'):
        if entry:
            meta, path = entry.split(b'\t',1)
            paths[path.decode()] = meta.split()[2]
    count = collections.Counter()
    broken = []
    with subprocess.Popen(['git','cat-file','--batch'], stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:
        for path, oid in paths.items():
            if not path.lower().endswith('.md'):
                continue
            proc.stdin.write(oid+b'\n');proc.stdin.flush()
            size = int(proc.stdout.readline().split()[-1])
            data = proc.stdout.read(size)
            if len(data)!=size or proc.stdout.read(1)!=b'\n':
                raise ValueError('Incomplete git response')
            count['documents'] += 1
            for num, link in targets(data.decode('utf-8-sig', errors='replace')):
                count['paths'] += 1
                dest = posixpath.normpath(posixpath.join(posixpath.dirname(path),link)).lstrip('/')
                if dest not in paths and dest != '.':
                    broken.append((path,num,link))
        proc.stdin.close()
        if proc.wait():
            raise RuntimeError('git cat-file failed')
    return count, broken

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--rev',default='HEAD')
    parser.add_argument('--base',help='Fail only on new broken path occurrences compared with this tree')
    opts=parser.parse_args()
    counts, errors=scan(opts.rev)
    print(dict(counts), 'unresolved:',len(errors))
    if opts.base:
        baseline=collections.Counter((p,l) for p,_,l in scan(opts.base)[1])
        fresh=[]
        for path,num,link in errors:
            if baseline[path,link]:
                baseline[path,link]-=1
            else:
                fresh.append((path,num,link))
        errors=fresh
        print('new:',len(errors))
    for path,num,link in errors[:40]:
        print(f'{path}:{num}: {link}')
    sys.exit(bool(errors))
