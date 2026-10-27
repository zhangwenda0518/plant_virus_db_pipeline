# -*- coding: utf-8 -*-
"""跨表口径一致性审查（2026-10-27 收口用）。

每个检查打印 PASS/FAIL；FAIL 数 > 0 时返回 1。
"""
from __future__ import annotations

import csv
import json
import pathlib
import re
import sys

ROOT = pathlib.Path(".")
fails: list[str] = []


def check(name: str, ok: bool, detail: str) -> None:
    print(("PASS  " if ok else "FAIL  ") + name + "  " + detail)
    if not ok:
        fails.append(name)


def rows(p: str) -> list[dict]:
    with (ROOT / p).open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def js(p: str):
    return json.loads((ROOT / p).read_text(encoding="utf-8"))


tsv = rows("8.plant-insect/virus_vector_host.tsv")
net = js("docs/network/network.json")["meta"]["stats"]
mer = js("8.plant-insect/virus_vector_merged.json")["stats"]
ps = js("docs/data/platform_stats.json")["stats"]
ss = js("docs/data/site_stats.json")
cw = rows("docs/data/species_crosswalk.tsv")
np = rows("docs/data/nonplant_species.tsv")
npx = rows("docs/data/species_crosswalk_excluded.tsv")
sym = js("docs/data/symptom_table.json")
gal = js("docs/data/unified_gallery.json")
cov = js("20.coverage_audit/out/coverage_summary.json")

vir = {r["Virus Name"].strip() for r in tsv}
vec = {(r["Vector"] or "").strip() for r in tsv}
vec = {v for v in vec if v and v.upper() not in ("NA", "N/A", "NONE", "-")}

check("tsv 行数 = network.vh_triplets = platform.vector_triplets",
      len(tsv) == net["vh_triplets"] == ps["vector_triplets"],
      "%d / %d / %d" % (len(tsv), net["vh_triplets"], ps["vector_triplets"]))
check("tsv 病毒数 = network.vh_viruses = platform.vector_assoc_viruses",
      len(vir) == net["vh_viruses"] == ps["vector_assoc_viruses"],
      "%d / %d / %d" % (len(vir), net["vh_viruses"], ps["vector_assoc_viruses"]))
check("tsv 介体数(去 NA) = network.vh_vectors",
      len(vec) == net["vh_vectors"], "%d / %d" % (len(vec), net["vh_vectors"]))
check("merged.total_viruses = platform.vector_virus_entries",
      mer["total_viruses"] == ps["vector_virus_entries"],
      "%d / %d" % (mer["total_viruses"], ps["vector_virus_entries"]))
check("merged.vh_relationships = platform.vector_merged_relationships",
      mer["vh_relationships"] == ps["vector_merged_relationships"],
      "%d / %d" % (mer["vh_relationships"], ps["vector_merged_relationships"]))
check("crosswalk 行数 = 覆盖审计 species_total",
      len(cw) == cov["species_total"], "%d / %d" % (len(cw), cov["species_total"]))
check("nonplant 清单 = crosswalk_excluded = 79",
      len(np) == len(npx) == 79, "%d / %d" % (len(np), len(npx)))
check("symptom_table 行数 = 4,324", len(sym) == 4324, str(len(sym)))
check("gallery 行数 = platform.symptom_photos",
      len(gal) == ps["symptom_photos"], "%d / %d" % (len(gal), ps["symptom_photos"]))
check("platform.species = site_stats.species", ps["species"] == ss["species"],
      "%d / %d" % (ps["species"], ss["species"]))
check("evidence_status 合计 = 行数",
      sum(1 for r in tsv if (r.get("evidence_status") or "").strip()) == len(tsv),
      str(len(tsv)))
check("17 列", len(tsv[0]) == 17, str(len(tsv[0])))

# 文案：vector 上下文里不得残留旧值
ctx = re.compile(r"triplet|\bvector\b|VIP-DB|媒介|介体|WUR", re.I)
stale = ["2,083", "1,858", "1,170", "1,228", "889"]
bad = []
for p in sorted((ROOT / "docs").rglob("*.html")):
    for i, line in enumerate(p.read_text(encoding="utf-8").split("\n"), 1):
        if not ctx.search(line):
            continue
        for t in stale:
            if t in line:
                bad.append("%s:%d:%s" % (p, i, t))
check("docs 无过期介体数字", not bad, str(bad[:4]))

# JSON 可解析
for p in ["docs/data/platform_stats.json", "docs/data/site_stats.json", "docs/network/network.json",
          "8.plant-insect/virus_vector_merged.json", "8.plant-insect/vector_host_lit.json",
          "20.coverage_audit/out/coverage_summary.json", "20.coverage_audit/out/deepseek/facts_reconciled.tsv"]:
    try:
        if p.endswith(".json"):
            js(p)
        else:
            rows(p)
        ok = True
    except Exception:  # noqa: BLE001
        ok = False
    check("可解析 " + p, ok, "")

print("\nFAIL 数:", len(fails))
sys.exit(1 if fails else 0)
