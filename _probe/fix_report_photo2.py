# -*- coding: utf-8 -*-
"""把照片扩张后的数字刷进 COVERAGE_REPORT.md（幂等：只在命中旧值时替换）。"""
import pathlib

p = pathlib.Path("20.coverage_audit/out/COVERAGE_REPORT.md")
s = p.read_text(encoding="utf-8")
backup = p.with_suffix(".md.bak_before_photo2")
if not backup.exists():
    backup.write_text(s, encoding="utf-8")

rep = [
    ("照片 393→495（+102）", "照片 393→528（+135）"),
    ("| 有照片 | 495 | 9.6% |", "| 有照片 | 528 | 10.4% |"),
    ("| 无照片 | 4,603 |", "| 无照片 | 4,570 |"),
    ("| 有照片 | 393 | **495** | +102 | `unified_gallery.json` 2,975→3,104 行 + `global_search_index.json` 重建 |",
     "| 有照片 | 393 | **528** | +135 | `unified_gallery.json` 2,975→3,155 行（10-27 新增 51 张 PDF 缺口图 + 11 张网页图 + 图库扩展名归一）+ `global_search_index.json` 重建 |"),
    ("| 无照片 | 4,784 | 4,603 | -181 | 同上 |", "| 无照片 | 4,784 | 4,570 | -214 | 同上 |"),
]
for a, b in rep:
    if a not in s:
        print("MISS:", a[:60])
    s = s.replace(a, b)
p.write_text(s, encoding="utf-8")
print("bytes", len(s))
