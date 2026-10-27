# -*- coding: utf-8 -*-
"""列出"仍无照片"的病毒（gap_photo 候选），供新通道使用。"""
import csv
import json
import pathlib

ROOT = pathlib.Path(".")
out = []

# 1) 覆盖矩阵里 has_photo=0 且属于 5,098 分母的行
with (ROOT / "20.coverage_audit/out/coverage_matrix.tsv").open(encoding="utf-8", newline="") as f:
    rd = csv.DictReader(f, delimiter="\t")
    for r in rd:
        name = (r.get("species") or r.get("ictv_name") or "").strip()
        if not name:
            continue
        hp = (r.get("has_photo") or "0").strip()
        if hp not in ("0", "", "0.0"):
            continue
        out.append({
            "virus": name,
            "family": (r.get("family") or "").strip(),
            "genus": (r.get("genus") or "").strip(),
            "ref_records": int(float(r.get("ref_records") or 0)),
            "n_papers": int(float(r.get("n_papers") or 0)),
        })

print("gap viruses:", len(out))
out.sort(key=lambda x: (-x["n_papers"], -x["ref_records"], x["virus"]))

# 2) 补 ICTV 名（用于图注匹配）：取 crosswalk 的 Species_ICTV
cw = {}
with (ROOT / "docs/data/species_crosswalk.tsv").open(encoding="utf-8", newline="") as f:
    for r in csv.DictReader(f, delimiter="\t"):
        cw[(r.get("Species_NCBI") or "").strip().lower()] = (r.get("Species_ICTV") or "").strip()

for r in out:
    r["ictv"] = cw.get(r["virus"].lower(), "")

pathlib.Path("21.symptom_harvest/batch/photo_gap_full.json").write_text(
    json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")

print("ref>=20:", sum(1 for r in out if r["ref_records"] >= 20),
      "| >=10:", sum(1 for r in out if r["ref_records"] >= 10),
      "| >=5:", sum(1 for r in out if r["ref_records"] >= 5),
      "| n_papers>0:", sum(1 for r in out if r["n_papers"] > 0))
for r in out[:8]:
    print(" ", r)
