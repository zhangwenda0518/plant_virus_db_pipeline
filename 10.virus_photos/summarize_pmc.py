#!/usr/bin/env python3
"""summarize_pmc.py — 把 harvest_pmc.py 的增量产物汇总成可审核的表。

用途
----
1. 后置过滤：抓取阶段的图注闸门只看得到当次；这里按同一套规则再扫一遍，
   把系统发育树 / 凝胶 / 坐标轴类图注剔掉（caption 已存在 candidates.jsonl 里）。
2. 去重：同一病毒同一论文同一图只留一条。
3. 出审核表 pmc_review.csv：`decision` 列留空，人工填 keep / drop；
   再把 keep 的行合并成 photo_index 追加项（--merge-out）。

用法
----
    python summarize_pmc.py --run /opt/plant_virus_db/harvest/pmc/runfull
    python summarize_pmc.py --run ... --merge-out pmc_photo_index_add.json
"""
from __future__ import annotations

import argparse
import csv
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

HARD_NEG = re.compile(
    r"(phylogen|dendrogram|sequence alignment|multiple alignment|"
    r"electrophoresis|gel\b|rt-pcr|qpcr|standard curve|detection limit|"
    r"x[\s\-]?axis|y[\s\-]?axis|heat ?map|workflow|flow ?chart|"
    r"genome organization|genome structure|schematic|diagram)", re.I)
STRONG_VIS = re.compile(
    r"(symptom|show(?:ing|n|ed)?|exhibit(?:ing|ed)?|typical|display(?:ing|ed)?|"
    r"infected plants?|develop(?:ing|ed)?)", re.I)
SYMPTOM_RE = re.compile(
    r"(symptom|mosaic|mottl|chloros|chlorotic|yellow|necros|ringspot|ring spot|"
    r"leaf curl|stunt|dwarf|vein|blotch|streak|stripe|wrinkl|crinkl|distort|"
    r"lesion|spotting|bushy|shoot|enation|pucker|fleck|cleav|shrink|gall)", re.I)


def good(row: dict) -> bool:
    cap = row.get("caption") or ""
    if not SYMPTOM_RE.search(cap):
        return False
    if HARD_NEG.search(cap) and not STRONG_VIS.search(cap):
        return False
    return True


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", required=True, help="harvest 输出目录")
    ap.add_argument("--merge-out", default="", help="把通过的条目写成 photo_index 风格 JSON")
    args = ap.parse_args()

    run = Path(args.run)
    jl = run / "candidates.jsonl"
    if not jl.exists():
        raise SystemExit("no candidates.jsonl in %s" % run)

    rows = [json.loads(l) for l in jl.read_text(encoding="utf-8").splitlines() if l.strip()]
    seen = set()
    kept, dropped = [], 0
    for r in rows:
        key = (r.get("virus"), r.get("pmcid"), r.get("file"))
        if key in seen:
            continue
        seen.add(key)
        if not good(r):
            dropped += 1
            continue
        kept.append(r)

    by_virus = defaultdict(list)
    for r in kept:
        by_virus[r["virus"]].append(r)

    lic = Counter(r.get("license", "unknown") for r in kept)
    gate = Counter(r.get("gate", "") for r in kept)

    out_csv = run / "pmc_review.csv"
    with open(out_csv, "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh)
        w.writerow(["decision", "virus", "file", "license", "gate", "journal", "year", "doi", "caption", "page"])
        for r in sorted(kept, key=lambda x: (x["virus"], x.get("pmcid", ""))):
            w.writerow(["", r["virus"], r["file"], r.get("license", ""), r.get("gate", ""),
                        r.get("journal", ""), r.get("year", ""), r.get("doi", ""),
                        (r.get("caption") or "")[:300], r.get("page", "")])

    if args.merge_out:
        byv = {}
        for v, rs in by_virus.items():
            first = rs[0]
            byv[v] = {"n": len(rs), "t": "/photos/data/pmc_images/" + rs[0]["file"],
                      "v": v, "license": first.get("license", ""), "src": "PMC"}
        Path(args.merge_out).write_text(json.dumps(byv, ensure_ascii=False, indent=1), encoding="utf-8")

    print(f"rows {len(rows)} -> kept {len(kept)} (drop {dropped} 图表类) · viruses {len(by_virus)}")
    print("license", dict(lic))
    print("gate", dict(gate))
    print("top:", sorted(((v, len(rs)) for v, rs in by_virus.items()), key=lambda x: -x[1])[:10])
    print("review table:", out_csv)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
