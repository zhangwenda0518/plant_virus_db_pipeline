import re, os, sys, json
sys.stdout.reconfigure(encoding='utf-8')
DOCS = r'D:\桌面\C-host_classify\plant_virus_db_pipeline\docs'
OUT = r'D:\桌面\C-host_classify\plant_virus_db_pipeline\_tmp_i18n_audit\vis_cjk.json'
CJK = re.compile(r'[\u4e00-\u9fff]')
NODE = re.compile(r'>([^<>]+)<')
LANGZH = re.compile(r'<html[^>]*lang="zh"')
rows = []
for root, dirs, files in os.walk(DOCS):
    dirs[:] = [d for d in dirs if d not in ('node_modules', '.git')]
    for fn in files:
        if not fn.endswith('.html') or '.bak' in fn:
            continue
        p = os.path.join(root, fn)
        t = open(p, encoding='utf-8', errors='replace').read()
        body = t.split('</head>', 1)[-1]
        body = re.sub(r'<script\b.*?</script>', ' ', body, flags=re.S)
        body = re.sub(r'<style\b.*?</style>', ' ', body, flags=re.S)
        nodes = NODE.findall(body)
        cjk = [n.strip() for n in nodes if CJK.search(n)]
        fam = os.path.relpath(p, DOCS).replace(os.sep, '/').split('/')[0]
        rows.append({
            'fam': fam, 'file': os.path.relpath(p, DOCS).replace(os.sep, '/'),
            'has_js': 'i18n.js' in t,
            'langzh': bool(LANGZH.search(t[:2000])),
            'n_nodes': len(cjk),
            'nodes': cjk
        })
with open(OUT, 'w', encoding='utf-8') as f:
    json.dump(rows, f, ensure_ascii=False, indent=1)
fam_sum = {}
for r in rows:
    s = fam_sum.setdefault(r['fam'], [0, 0, 0])
    s[0] += 1
    if r['n_nodes'] > 0:
        s[1] + 1
    s[2] += r['n_nodes']
print('files:', len(rows))
print('%-24s %5s %6s %7s' % ('family', 'files', 'w/CJK', 'nodes'))
for f, s in sorted(fam_sum.items(), key=lambda x: -x[1][2]):
    print('%-24s %5d %6d %7d' % (f, s[0], s[1], s[2]))
