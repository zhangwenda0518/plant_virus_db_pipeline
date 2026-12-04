# -*- coding: utf-8 -*-
"""给远端 build_3lib_json.py 的 JSON 构造加 templates 字段。"""
p = '/root/pv/build_3lib_json.py'
src = open(p).read()
old = "'pairedMsa': ''}}],"
new = "'pairedMsa': '', 'templates': []}}],"
if old in src:
    src = src.replace(old, new)
    open(p, 'w').write(src)
    print('patched OK')
elif "'templates': []" in src:
    print('already patched')
else:
    print('PATTERN NOT FOUND — need manual inspection')
    import re
    for m in re.finditer(r".*pairedMsa.*", src):
        print('ctx:', m.group(0))
