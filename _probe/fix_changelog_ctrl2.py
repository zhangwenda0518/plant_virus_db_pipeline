# -*- coding: utf-8 -*-
"""二次修复 CHANGELOG.md 里仍缺首字母的脚本/文件名词（PowerShell 转义吞字符的残留）。"""
import pathlib

p = pathlib.Path("CHANGELOG.md")
s = p.read_text(encoding="utf-8")

FIX = {
    "pply_facts.py": "apply_facts.py",
    "vidence_status": "evidence_status",
    "nalysis/audit_20261027": "analysis/audit_20261027",
}
for a, b in FIX.items():
    s = s.replace(a, b)

p.write_text(s, encoding="utf-8")
for w in ("apply_facts.py", "evidence_status", "analysis/audit_20261027"):
    print(w, s.count(w))
for bad in ("pply_facts", "vidence_status", "nalysis/audit"):
    print("left:", bad, s.count(bad))
