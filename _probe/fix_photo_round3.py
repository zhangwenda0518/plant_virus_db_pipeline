# -*- coding: utf-8 -*-
"""照片第三轮（OA 论文 PDF）后的站内数字与覆盖报告回写。幂等：命中数先断言再替换。"""
import json
import pathlib
import re

ROOT = pathlib.Path(".")
OLD, NEW = "3,155", "3,183"

for rel in ("docs/photos.html", "docs/index.html"):
    p = ROOT / rel
    s = p.read_text(encoding="utf-8")
    n = s.count(OLD)
    if n == 0 and NEW in s:
        print("%s: 已是 %s，跳过" % (rel, NEW))
        continue
    assert n > 0, "%s 里找不到 %s" % (rel, OLD)
    p.with_suffix(p.suffix + ".bak_before_photocount3").write_text(s, encoding="utf-8")
    p.write_text(s.replace(OLD, NEW), encoding="utf-8")
    print("%s: %s -> %s，%d 处" % (rel, OLD, NEW, n))

rep = ROOT / "20.coverage_audit/out/COVERAGE_REPORT.md"
s = rep.read_text(encoding="utf-8")
before = s
s = s.replace("528", "554").replace("4,570", "4,544").replace("9.6%→10.4%", "9.6%→10.9%")
s = s.replace("照片覆盖 528", "照片覆盖 554").replace("（528 种）", "（554 种）")
if s != before:
    rep.with_suffix(".md.bak_before_photo3").write_text(before, encoding="utf-8")
    rep.write_text(s, encoding="utf-8")
    print("COVERAGE_REPORT.md: 已回写 528->554 / 4,570->4,544")
else:
    print("COVERAGE_REPORT.md: 无变化")

g = json.loads((ROOT / "docs/data/unified_gallery.json").read_text(encoding="utf-8"))
oa = [r for r in g if r.get("source") == "oa_pdf"]
print("图库 %d 行 / %d 病毒；oa_pdf %d 张 / %d 病毒" % (
    len(g), len({(r.get("virus_ictv") or r.get("virus") or "").lower() for r in g}),
    len(oa), len({(r.get("virus") or "").lower() for r in oa})))
