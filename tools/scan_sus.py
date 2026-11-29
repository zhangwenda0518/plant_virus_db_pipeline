# -*- coding: utf-8 -*-
import re, os, sys
from collections import Counter
sys.stdout.reconfigure(encoding='utf-8')
CJK = re.compile(r'[\u4e00-\u9fff]')
SUS = re.compile(r'data-i18n="([^"<]{1,28})\|([^"]{1,40})"')
cnt = Counter()
DOCS = r'D:\桌面\C-host_classify\plant_virus_db_pipeline\docs'
for root, dirs, files in os.walk(DOCS):
    for fn in files:
        if not fn.endswith('.html') or '.bak' in fn:
            continue
        p = os.path.join(root, fn)
        t = open(p, encoding='utf-8', errors='replace').read()
        for m in SUS.finditer(t):
            en, zh = m.group(1), m.group(2)
            if not re.search(r'[A-Za-z]', en) and len(en) <= 4:
                cnt[('NO-LETTER', en + '|' + zh)] += 1
            elif re.fullmatch(r'[A-Z][a-z]{1,11}', en) and len(zh) > 5 and not re.search(r'[A-Za-z]', zh):
                cnt[('CAP-WORD', en + '|' + zh)] += 1
print('types:', len(cnt))
for k, c in cnt.most_common(40):
    print(c, k[0], repr(k[1]))
