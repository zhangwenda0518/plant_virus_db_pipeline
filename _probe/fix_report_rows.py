# -*- coding: utf-8 -*-
"""修 COVERAGE_REPORT.md 里被 \\a 转义事故打坏的行 + 同步最新缺口数。"""
import pathlib
import re

P = pathlib.Path("20.coverage_audit/out/COVERAGE_REPORT.md")
s = P.read_text(encoding="utf-8")

# 1) 修坏掉的文件名/路径片段
fix = {
    "nalysis/audit_20261027/nonplant_review.tsv": "analysis/audit_20261027/nonplant_review.tsv",
    "aapply_facts.py": "apply_facts.py",
    "irus_vector_host.tsv": "virus_vector_host.tsv",
    "pply_facts.py": "apply_facts.py",
}
for a, b in fix.items():
    s = s.replace(a, b)

# 2) §2 缺口表同步到最新 coverage_summary
gaps = [
    (r"\|\s*无引物\s*\|\s*391\s*\|", "| 无引物 | 319 |"),
    (r"\|\s*无结构\s*\|\s*1,481\s*\|", "| 无结构 | 1,436 |"),
    (r"\|\s*无 DPV\s*\|\s*4,878\s*\|", "| 无 DPV | 4,799 |"),
    (r"\|\s*无 AI 文献\s*\|\s*3,986\s*\|", "| 无 AI 文献 | 3,907 |"),
    (r"\|\s*无地理信息\s*\|\s*633\s*\|", "| 无地理信息 | 614 |"),
]
for pat, rep in gaps:
    s, n = re.subn(pat, rep, s)
    if not n:
        print("!! 未命中:", pat)

P.write_text(s, encoding="utf-8")
print("bell:", "\x07" in s, "| 残留 aapply/irus_/nalysis:",
      any(k in s for k in ("aapply", "irus_vector", "nalysis/audit")))
for i, l in enumerate(s.split("\n")[44:52], 45):
    if l.startswith("|"):
        print(i, l[:150])
