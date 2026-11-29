# -*- coding: utf-8 -*-
"""2026-11-29 夜间修复: 为 ncbisub_api.py 的 4 个台账路由插入 _ledger_gate() 调用。
跑一次即完成；幂等（已插入则跳过）。用法: python _patch_ledger_gate.py
"""
import ast
import io

P = '28.ncbi_submission/ncbisub_api.py'
src = io.open(P, encoding='utf-8').read()

GATE = ('    _g = _ledger_gate()\n'
        '    if _g is not None:\n'
        '        return _g\n')

targets = [
    # (def 行, 是否需跳过 docstring)
    ('def ledger_page():\n', False),
    ('def api_ledger_update(pkg_id):\n', False),
    ('def ledger_update_form(pkg_id):\n', True),
    ('def ledger_csv():\n', False),
]

changed = 0
for anchor, skip_docstring in targets:
    if anchor not in src:
        raise SystemExit('[FAIL] anchor missing: %r' % anchor)
    idx = src.index(anchor)
    ins_at = idx + len(anchor)
    if skip_docstring:
        doc = '    """无 JS 兜底：表单提交后重定向回 /ledger。"""\n'
        if src[ins_at:ins_at + len(doc)] == doc:
            ins_at += len(doc)
        else:
            raise SystemExit('[FAIL] ledger_update_form docstring not found right after def')
    seg = src[ins_at:ins_at + len(GATE)]
    if seg == GATE:
        print('[skip] already gated:', anchor.strip())
        continue
    src = src[:ins_at] + GATE + src[ins_at:]
    changed += 1
    print('[ok] gated:', anchor.strip())

io.open(P, 'w', encoding='utf-8', newline='\n').write(src)
ast.parse(io.open(P, encoding='utf-8').read())
print('[verify] ast.parse OK, changed=%d' % changed)
