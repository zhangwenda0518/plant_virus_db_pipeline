# -*- coding: utf-8 -*-
"""给"仍无照片"的病毒补上文献里常用的名字（ICTV 双名 vs 常见名）。

ICTV 双名（Begomovirus sidaureivenae）在文献检索里几乎检不到——论文用的是
常见名（Sida yellow vein virus）。这里把三者（ICTV / NCBI 名 / Canonical）都收进来，
并去掉 GenBank 的分离物后缀 ` - [Hn32]`。
"""
import collections
import csv
import json
import pathlib
import re

ROOT = pathlib.Path(".")
GAP = ROOT / "21.symptom_harvest/batch/photo_gap_full.json"
REF = ROOT / "docs/data/Plant_Virus_Ref.Info.tsv"

BAD = re.compile(r"\b(sp\.|spp\.|uncultured|unidentified|associated alphasatellite|"
                 r"satellite DNA|synthetic|clone)\b", re.I)


def clean(n: str) -> str:
    n = re.sub(r"\s*-\s*\[[^\]]*\]\s*$", "", (n or "").strip())
    n = re.sub(r"\s*\([^)]*\)\s*$", "", n).strip()
    return n


alias = collections.defaultdict(list)
with REF.open(encoding="utf-8", newline="") as f:
    for r in csv.DictReader(f, delimiter="\t"):
        ictv = (r.get("Species_ICTV") or "").strip()
        if not ictv:
            continue
        for v in ((r.get("Species_NCBI") or ""), (r.get("Virus name(s)") or ""),
                  (r.get("Species_Canonical") or "")):
            v = clean(v)
            if len(v) < 5 or BAD.search(v):
                continue
            if v.lower() not in [x.lower() for x in alias[ictv.lower()]]:
                alias[ictv.lower()].append(v)

rows = json.loads(GAP.read_text(encoding="utf-8"))
n_alias = 0
for r in rows:
    key = r["virus"].strip().lower()
    al = alias.get(key) or alias.get((r.get("ictv") or "").strip().lower()) or []
    # 常见名排前（含 "virus" 结尾且不是 "<Genus> <epithet>" 形式）
    def rank(v):
        bino = 1 if re.match(r"^[A-Z][a-z]+ [a-z]{3,}$", v) else 0
        return (bino, -len(v))
    al = sorted(set(al), key=rank)
    r["aliases"] = [a for a in al if len(a) >= 5][:3]
    if r["aliases"]:
        n_alias += 1

GAP.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
print("gap", len(rows), "with aliases", n_alias)
for r in rows[:6]:
    print(" ", r["virus"], "->", r["aliases"])
print("no alias sample:", [r["virus"] for r in rows if not r["aliases"]][:6])
