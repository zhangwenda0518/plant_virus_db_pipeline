# -*- coding: utf-8 -*-
"""Revert wrong auto-splits, restore original node text."""
import re, os, sys
sys.stdout.reconfigure(encoding='utf-8')
DOCS = r'D:\桌面\C-host_classify\plant_virus_db_pipeline\docs'
TAG = re.compile(r'<([a-zA-Z][^\s>/]*)((?:[^>"\']|"[^"]*"|\'[^\']*\')*)>([^<>]{1,500})(?=<)')
CJK = re.compile(r'[\u4e00-\u9fff]')
# (en_prefix, zh_prefix) combos to revert
BAD = [
    ('GenBank', '为主 · 文献补充'),
    ('GenBank', '无 · 文献合并'),
    ('GenBank', '无 · 文献合并 · 三层'),
    ('ChEMBL', '无植物病毒蛋白级靶标'),
    ('AI', '对话绘图界面'),
    ('TaxID', '分类号 TaxID'),

]
BAD = [
    ('GenBank', '为主 · 文献补充'),
    ('GenBank', '无 · 文献合并'),
    ('GenBank', '无 · 文献合并 · 三层'),
    ('ChEMBL', '无植物病毒蛋白级靶标'),
    ('AI', '对话绘图界面'),
    ('TaxID', '分类号 TaxID'),
    ('SPS', '仅保留与植物病毒关联的通报'),
    ('7XCD', '现场对接'),
    ('PV-miRNA', 'PV-miRNA预测'),
    ('Relations', '策略–病毒关系'),
    ('Quarantine', '检疫性（含未发生·已发生）'),
]
NBSP = re.compile(r'^(&nbsp;|1&nbsp;|&nbsp;&gt;)$')
def revert(m):
    tagname, attrs, node = m.group(1), m.group(2), m.group(3)
    im = re.search(r'data-i18n="([^"<]{1,30})\|([^"]*)"', attrs)
    if not im:
        return m.group(0)
    en, zh = im.group(1), im.group(2)
    hit = False
    if NBSP.match(en) and (len(zh) >= 3):
        hit = True
    for be, bz in BAD:
        if en == 'GenBank' and len(zh) > 30:
            hit = True
        if en == be and zh.startswith(bz):
            hit = True
    if not hit:
        return m.group(0)
    orig = en + ' ' + zh
    new_attrs = attrs.replace(im.group(0), '')
    return '<' + tagname + new_attrs + '>' + orig

fixed = 0
for root, dirs, files in os.walk(DOCS):
    for fn in files:
        if not fn.endswith('.html') or '.bak' in fn:
            continue
        p = os.path.join(root, fn)
        t = open(p, encoding='utf-8', errors='replace').read()
        t2 = TAG.sub(revert, t)
        if t2 != t:
            open(p, 'w', encoding='utf-8', newline='\n').write(t2)
            fixed += 1
print('repaired files:', fixed)
