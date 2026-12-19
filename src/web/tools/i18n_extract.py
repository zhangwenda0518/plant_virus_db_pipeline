# -*- coding: utf-8 -*-
"""Extract translatable text nodes from HTML pages.

Usage:
  python tools/i18n_extract.py src/web/site/docking/index.html [more pages...]
  python tools/i18n_extract.py --en src/web/site/relations/hosts/index.html   (en-only short labels)

Prints unique visible text nodes (script/style/textarea/comments stripped,
data-i18n attribute values stripped). Copy the normalized text EXACTLY as the
zh (or en) side of a vocab entry. [LONG>500] lines need a direct HTML edit.
"""
import re, os, sys
sys.stdout.reconfigure(encoding='utf-8')
DOCS = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
CJK = re.compile(r'[\u4e00-\u9fff]')
KANA = re.compile(r'[\u3041-\u30ff]')
NODE = re.compile(r'>([^<>]+)<')
PROT = re.compile(r'(<script\b.*?</script>|<style\b.*?</style>|<textarea\b.*?</textarea>|<!--.*?-->)', re.S)
DIATTR = re.compile(r'\s?data-i18n(?:-ph|-title|-html|-doc)?="[^"]*"')

def norm(s):
    return ' '.join(s.split())

def nodes_of(path, en_mode=False):
    t = open(path, encoding='utf-8', errors='replace').read()
    body = t
    body = DIATTR.sub('', body)
    parts = PROT.split(body)
    segs = [p for k, p in enumerate(parts) if k % 2 == 0]
    out = []
    for seg in segs:
        for n in NODE.findall(seg):
            n = norm(n)
            if not n:
                continue
            has_cjk = bool(CJK.search(n))
            has_kana = bool(KANA.search(n))
            if en_mode:
                if has_cjk or has_kana or not re.search(r'[A-Za-z]{2}', n):
                    continue
                if len(n) > 90:
                    continue
                if re.match(r'^[0-9.,:% /+\-()]+$', n):
                    continue
                out.append(n)
            else:
                if not has_cjk:
                    continue
                tag = '[JA] ' if has_kana else ''
                flag = ' [LONG>500]' if len(n) > 500 else ''
                out.append(tag + flag + n[:600])
    seen = []
    for n in out:
        if n not in seen:
            seen.append(n)
    return seen

def main():
    args = sys.argv[1:]
    en_mode = '--en' in args
    args = [a for a in args if a != '--en']
    for a in args:
        cand = a.replace('/', os.sep)
        p = cand if os.path.isabs(cand) else os.path.join(DOCS, 'src/web/site', cand)
        if not os.path.exists(p):
            print('MISSING', p)
            continue
        ns = nodes_of(p, en_mode)
        print('====', os.path.relpath(p, DOCS), len(ns), 'nodes')
        for n in ns:
            print('  |', n)

if __name__ == '__main__':
    main()
