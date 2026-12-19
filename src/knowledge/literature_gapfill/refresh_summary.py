"""Rebuild inventory.tsv from inventory.jsonl (safe after resume / patch runs)."""

import csv
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
JSONL = HERE / "inventory" / "inventory.jsonl"
TSV = HERE / "inventory" / "inventory.tsv"

recs = []
for line in JSONL.read_text(encoding="utf-8").splitlines():
    line = line.strip()
    if not line:
        continue
    try:
        recs.append(json.loads(line))
    except Exception:
        continue

recs.sort(key=lambda r: (-r["n_S"], -r["n_oa"], r["ictv_name"]))
cols = ["ictv_name", "family", "ref_records", "vector_status", "n_S", "n_O", "n_G", "n_oa",
        "top_S_title", "top_S_doi", "top_OA_title", "top_OA_pmcid"]

with TSV.open("w", encoding="utf-8", newline="") as fh:
    w = csv.writer(fh, delimiter="\t")
    w.writerow(cols)
    for r in recs:
        s = (r.get("S") or [{}])[0]
        oa = (r.get("OA") or [{}])[0]
        w.writerow([r["ictv_name"], r.get("family", ""), r.get("ref_records", ""),
                    r.get("vector_status", ""), r["n_S"], r["n_O"], r["n_G"], r["n_oa"],
                    (s.get("title") or "")[:180], s.get("doi") or s.get("pmcid") or "",
                    (oa.get("title") or "")[:180], oa.get("pmcid") or oa.get("doi") or ""])

print("wrote", TSV, len(recs), "rows")
