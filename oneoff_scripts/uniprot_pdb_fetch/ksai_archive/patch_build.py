# -*- coding: utf-8 -*-
"""给远端 build_premsa_json.py 的 JSON 构造加 templates 字段。"""
p = '/root/pv/build_premsa_json.py'
src = open(p).read()
old = "'pairedMsa': ''}}],"
new = "'pairedMsa': '', 'templates': []}}],"
assert old in src, 'pattern not found: ' + old
if "'templates': []" not in src:
    src = src.replace(old, new)
    open(p, 'w').write(src)
    print('patched OK')
else:
    print('already patched')
