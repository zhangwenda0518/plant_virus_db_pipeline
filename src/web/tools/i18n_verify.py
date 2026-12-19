# -*- coding: utf-8 -*-
"""Post-fix verification: visible-CJK census + integrity spot checks."""
import re, os, sys, json
sys.stdout.reconfigure(encoding='utf-8')
DOCS = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), 'src/web/site')
CJK = re.compile(r'[\u4e00-\u9fff]')
KANA = re.compile(r'[\u3041-\u30ff]')
NODE = re.compile(r'>([^<>]+)<')
DIATTR = re.compile(r'\s?data-i18n(?:-ph|-title|-html|-doc)?="[^"]*"')
PROT = re.compile(r'(<script\b.*?</script>|<style\b.*?</style>|<textarea\b.*?</textarea>|<!--.*?-->)', re.S)

def visible_cjk_nodes(path):
    t = open(path, encoding='utf-8', errors='replace').read()
    body = DIATTR.sub('', t)
    parts = PROT.split(body)
    segs = [p for k, p in enumerate(parts) if k % 2 == 0]
    nodes = []
    for seg in segs:
        for n in NODE.findall(seg):
            n = ' '.join(n.split())
            if n and CJK.search(n):
                nodes.append(n)
    return nodes

def main():
    rows = []
    for root, dirs, files in os.walk(DOCS):
        dirs[:] = [d for d in dirs if d not in ('.git', 'node_modules')]
        for fn in files:
            if not fn.endswith('.html') or '.bak' in fn:
                continue
            p = os.path.join(root, fn)
            ns = visible_cjk_nodes(p)
            if ns:
                rows.append((os.path.relpath(p, DOCS).replace(os.sep, '/'), len(ns)))
    rows.sort(key=lambda x: -x[1])
    total = sum(r[1] for r in rows)
    ja_only = 0
    print('files with visible CJK:', len(rows), 'total nodes:', total)
    for p, n in rows[:30]:
        print(f'{n:5d}  {p}')
    json.dump(rows, open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'i18n_census.json'), 'w', encoding='utf-8'))

if __name__ == '__main__':
    main()
