# -*- coding: utf-8 -*-
"""2026-11-29 夜间修复: app.py 404 处理器 setcomp unhashable 修复。
用法: python -I _patch_app_404.py
"""
import ast
import io

P = '19.api_gateway/app.py'
src = io.open(P, encoding='utf-8').read()

OLD = ("        known = sorted({i.split('.', 1) for i in list(_DS_INDEX) + list(_PT_INDEX)\n"
       "                        if i.split('.', 1)[0] == module and '.' in i}, key=lambda t: t[1])")
NEW = ("        # 2026-11-29 P0 修复: 原 {i.split(' 1) for ...} 是\"列表集合\"→ unhashable\n"
       "        # TypeError，任何未知 endpoint 的 404 都会在 404 处理器里二次崩溃成 500。\n"
       "        known = sorted({i for i in list(_DS_INDEX) + list(_PT_INDEX)\n"
       "                        if i.split('.', 1)[0] == module and '.' in i},\n"
       "                       key=lambda t: t.split('.', 1)[1])")

if OLD not in anchor
raise SystemExit
