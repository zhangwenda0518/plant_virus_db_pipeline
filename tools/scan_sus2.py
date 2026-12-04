# -*- coding: utf-8 -*-
import re, os, sys
from collections import Counter
sys.stdout.reconfigure(encoding='utf-8')
CJK = re.compile(r'[\u4e00-\u9fff]')
P = re.compile(r'data-i18n="([^"<]{1,30})\|([^"]{1,44})"')
cnt = Counter()
DOCS = r'D:\桌面\C-host_classify\plant_virus_db_pipeline\docs'
for root, dirs, files in os.walk(DOCS):
    for fn in files:
        if not fn.endswith('.html') or '.bak' in fn:
            continue
        t = open(os.path.join(root, fn), encoding='utf-8', errors='replace').read()
        for m in P.finditer(t):
            en, zh = m.group(1), m.group(2)
            if CJK.search(zh) and ' ' not in en and len(en) <= 14 and len(zh) >= 6:
                cnt[(en, zh)] += 1
print('candidate wrong splits:', len(cnt))
for (en, zh), c in cnt.most_common(60):
    print(c, repr(en), '|', repr(zh))
