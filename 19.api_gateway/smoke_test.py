# -*- coding: utf-8 -*-
"""全端点冒烟测试：遍历注册表请求每个端点（page_size=1），报告非 200。
同时预热全部 SQLite 缓存。用法：python smoke_test.py [base_url] [delay_seconds]

delay_seconds defaults to 0 for local hosts, 0.6 for the public instance
(120 req/min/IP at nginx); 429 responses are retried once after 30 s.
"""
import json
import sys
import time
import urllib.request

import registry

BASE = sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:5011'
DELAY = float(sys.argv[2]) if len(sys.argv) > 2 else (
    0.6 if '127.0.0.1' not in BASE and 'localhost' not in BASE else 0.0)


def get(path, timeout=600):
    req = urllib.request.Request(BASE + path, headers={'Accept': 'application/json'})
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = r.read()
            return r.status, body, time.time() - t0
    except urllib.error.HTTPError as e:
        return e.code, e.read(), time.time() - t0


fails, ok = [], 0
t_start = time.time()

targets = []
for ds in registry.DATASETS:
    module, name = ds['id'].split('.', 1)
    targets.append(('/api/v1/%s/%s?page_size=1' % (module, name), ds['id']))
for module, docs in registry.PASSTHROUGH.items():
    for name in docs:
        targets.append(('/api/v1/%s/%s' % (module, name), '%s.(doc)%s' % (module, name)))
targets += [('/api/v1', 'catalog'), ('/api/v1/health', 'health'),
            ('/api/v1/openapi.json', 'openapi'), ('/api/v1/search?q=tylcv&limit=1', 'search'),
            ('/api/v1/reference/refseqs/aggregate?group_by=VMR_Family&limit=1', 'aggregate'),
            ('/api/v1/compounds?page_size=1', 'compounds'),
            ('/api/v1/phylo/molecular/Potyviridae', 'phylo-family'),
            ('/api/v1/literature/years/2024', 'lit-year')]

# 用一个真实存在的药名测详情（写死的名字可能不在库中）
_status, _body, _ = get('/api/v1/compounds?page_size=1')
try:
    _name = json.loads(_body)['data'][0]['name']
    import urllib.parse
    targets.append(('/api/v1/compounds/' + urllib.parse.quote(_name), 'compound-detail'))
except Exception:
    pass

for path, label in targets:
    status, body, dt = get(path)
    if status == 429:
        time.sleep(30)
        status, body, dt = get(path)
    detail = ''
    if status == 200:
        try:
            doc = json.loads(body)
            n = len(doc.get('data', [])) if isinstance(doc, dict) else '-'
            detail = 'rows=%s %.2fs' % (n, dt)
            ok += 1
        except Exception as e:
            status, detail = 'BADJSON', '%s %.2fs' % (e, dt)
    else:
        detail = body[:160].decode('utf-8', 'replace')
        fails.append((label, path, status, detail))
    print('%-6s %-42s %s' % (status, label, detail))
    if DELAY:
        time.sleep(DELAY)

print('\n%d/%d OK in %.0fs' % (ok, len(targets), time.time() - t_start))
if fails:
    print('\nFAILURES:')
    for label, path, status, detail in fails:
        print(' %-40s %s -> %s\n   %s' % (label, path, status, detail))
    sys.exit(1)
