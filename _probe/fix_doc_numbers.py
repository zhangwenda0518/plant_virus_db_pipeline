# -*- coding: utf-8 -*-
"""一次性刷新 docs/ 里过期的 vector 侧数字（1,375 -> 2,083 等）。

原则：
- 只做「旧串 -> 新串」的精确替换，每处断言命中次数、命中数不符就整条跳过并报错；
- 改前对每个文件留 .bak_before_numbers；
- 新数字全部来自 8.plant-insect/virus_vector_host.tsv 与 docs/network/network.json
  （2026-10-27 15:29 重建）：rows 2,083 / viruses 674 / vectors 158 / hosts 468 /
  virus-vector only 247 / virus-vector pairs 889 / virus-host pairs 1,228 /
  merged entries 1,858 / routes 1,181；GenBank accessions 按 NUMBERS.md full_records=211,378。
"""
from __future__ import annotations

import shutil
from collections import defaultdict
from pathlib import Path

PAIRS = [
    # ---- docs/index.html ----
    ("docs/index.html",
     "15,197 virus&ndash;host pairs from 211,132 GenBank accessions; 1,375 validated vector triplets",
     "15,197 virus&ndash;host pairs from 211,378 GenBank accessions; 2,083 validated vector triplets"),
    ("docs/index.html",
     "15,197 virus-host pairs across 211,132 GenBank accessions",
     "15,197 virus-host pairs across 211,378 GenBank accessions"),
    # ---- docs/resources.html + docs/help/resources.html（同一段双语）----
    ("docs/resources.html",
     "583 virus-insect transmissions; 855 virus-plant; 1,375 triples",
     "889 virus-insect transmissions; 1,228 virus-plant; 2,083 triples"),
    ("docs/help/resources.html",
     "583 virus-insect transmissions; 855 virus-plant; 1,375 triples",
     "889 virus-insect transmissions; 1,228 virus-plant; 2,083 triples"),
    ("docs/resources.html",
     "583 条病毒-昆虫传播、855 条病毒-植物、1,375 个三元组",
     "889 条病毒-昆虫传播、1,228 条病毒-植物、2,083 个三元组"),
    ("docs/help/resources.html",
     "583 条病毒-昆虫传播、855 条病毒-植物、1,375 个三元组",
     "889 条病毒-昆虫传播、1,228 条病毒-植物、2,083 个三元组"),
    # ---- docs/help/index.html ----
    ("docs/help/index.html",
     "15,197 pairs from 211,132 GenBank accessions; 1,375 validated vector triplets over 447 viruses",
     "15,197 pairs from 211,378 GenBank accessions; 2,083 validated vector triplets over 674 viruses"),
    ("docs/help/index.html",
     "1,803 merged virus entries across VIP-DB and WUR, of which 447 carry vector associations (1,375 validated triplets)",
     "1,858 merged virus entries across VIP-DB and WUR, of which 674 carry vector associations (2,083 validated triplets)"),
    # ---- docs/help/relations.html ----
    ("docs/help/relations.html",
     "built from <b>211,132 GenBank accessions</b>",
     "built from <b>211,378 GenBank accessions</b>"),
    ("docs/help/relations.html",
     "merges two sources into <b>1,803 virus entries</b>",
     "merges two sources into <b>1,858 virus entries</b>"),
    ("docs/help/relations.html",
     "VIP-DB supplies <b>447</b> viruses with vector associations (<b>1,375</b> validated triplets, <b>120</b> of them virus–vector only)",
     "VIP-DB supplies <b>674</b> viruses with vector associations (<b>2,083</b> validated triplets, <b>247</b> of them virus–vector only)"),
    ("docs/help/relations.html",
     "and <b>1,186</b> viruses carry controlled-vocabulary",
     "and <b>1,181</b> viruses carry controlled-vocabulary"),
    ("docs/help/relations.html",
     "Triplet network of the 1,375 experimentally validated",
     "Triplet network of the 2,083 experimentally validated"),
    ("docs/help/relations.html",
     "over all 1,803 merged virus entries, <b>1,186</b> of which",
     "over all 1,858 merged virus entries, <b>1,181</b> of which"),
    # ---- docs/help/vector.html ----
    ("docs/help/vector.html",
     "(1,375 experimentally validated virus–vector–host triplets across 447 viruses)",
     "(2,083 experimentally validated virus–vector–host triplets across 674 viruses)"),
    ("docs/help/vector.html",
     "Merging them yields <b>1,803 virus entries</b> in total, of which <b>447</b> carry vector associations, <b>1,186</b> carry",
     "Merging them yields <b>1,858 virus entries</b> in total, of which <b>674</b> carry vector associations, <b>1,181</b> carry"),
    # ---- docs/network/index.html ----
    ("docs/network/index.html",
     "1,375 literature-validated triplets|1,375 条文献验证三元组",
     "2,083 literature-validated triplets|2,083 条文献验证三元组"),
    ("docs/network/index.html",
     "1,375 literature-validated triplets</small>",
     "2,083 literature-validated triplets</small>"),
    ("docs/network/index.html",
     "// 120 triplets are virus–vector only (no host recorded)",
     "// 247 triplets are virus-vector only (no host recorded)"),
    ("docs/network/index.html",
     "另 120 条仅验证病毒–媒介关系，只画媒介连线",
     "另 247 条仅验证病毒–媒介关系，只画媒介连线"),
    ("docs/network/index.html",
     "120 records are virus–vector only",
     "247 records are virus-vector only"),
    ("docs/network/index.html",
     "其中 120 条仅验证病毒–媒介关系",
     "其中 247 条仅验证病毒–媒介关系"),
    ("docs/network/index.html",
     "120 of them are virus–vector relationships only",
     "247 of them are virus-vector relationships only"),
    # ---- docs/relations/index.html ----
    ("docs/relations/index.html",
     '<b>1,803</b> <span data-i18n="merged virus entries|合并病毒条目">',
     '<b>1,858</b> <span data-i18n="merged virus entries|合并病毒条目">'),
    ("docs/relations/index.html",
     '<b>1,375</b> <span data-i18n="validated triplets|验证三元组">',
     '<b>2,083</b> <span data-i18n="validated triplets|验证三元组">'),
    ("docs/relations/index.html",
     "媒介–病毒–宿主三元组网络（1,375 组）",
     "媒介–病毒–宿主三元组网络（2,083 组）"),
    ("docs/relations/index.html",
     "s: {en: '1,375 validated triplets', zh: '1,375 组文献验证三元组'}",
     "s: {en: '2,083 validated triplets', zh: '2,083 组文献验证三元组'}"),
    ("docs/relations/index.html",
     "<b>1,375</b> virus–vector–host triplets (<b>100</b> vectors × <b>447</b> viruses × <b>380</b> hosts), each edge carrying its transmission mode, with <b>120</b> of them virus–vector only",
     "<b>2,083</b> virus–vector–host triplets (<b>158</b> vectors × <b>674</b> viruses × <b>468</b> hosts), each edge carrying its transmission mode, with <b>247</b> of them virus–vector only"),
    ("docs/relations/index.html",
     "<b>1,375</b> 组病毒–媒介–宿主关系（<b>100</b> 种媒介 × <b>447</b> 种病毒 × <b>380</b> 种宿主），每条边带传毒机制，其中 <b>120</b> 组只验证了病毒–媒介关系",
     "<b>2,083</b> 组病毒–媒介–宿主关系（<b>158</b> 种媒介 × <b>674</b> 种病毒 × <b>468</b> 种宿主），每条边带传毒机制，其中 <b>247</b> 组只验证了病毒–媒介关系"),
    ("docs/relations/index.html",
     "1,803 merged entries · 9,958 literature links",
     "1,858 merged entries · 9,958 literature links"),
    ("docs/relations/index.html",
     "1,803 条合并条目 · 9,958 条文献链接",
     "1,858 条合并条目 · 9,958 条文献链接"),
    ("docs/relations/index.html",
     "<b>1,803</b> virus entries merged from VIP-DB and WUR, of which <b>447</b> carry vector associations (<b>1,375</b> validated triplets) and <b>1,186</b> carry controlled-vocabulary transmission routes.",
     "<b>1,858</b> virus entries merged from VIP-DB and WUR, of which <b>674</b> carry vector associations (<b>2,083</b> validated triplets) and <b>1,181</b> carry controlled-vocabulary transmission routes."),
    ("docs/relations/index.html",
     "The <b>1,375</b> triplets are the subset that feeds the network view above",
     "The <b>2,083</b> triplets are the subset that feeds the network view above"),
    ("docs/relations/index.html",
     "<b>1,803</b> 条病毒条目，其中 <b>447</b> 种带媒介关系（<b>1,375</b> 组验证三元组）、<b>1,186</b> 种带受控词表传毒途径",
     "<b>1,858</b> 条病毒条目，其中 <b>674</b> 种带媒介关系（<b>2,083</b> 组验证三元组）、<b>1,181</b> 种带受控词表传毒途径"),
    ("docs/relations/index.html",
     "其中 <b>1,375</b> 组三元组构成上面网络图的数据源",
     "其中 <b>2,083</b> 组三元组构成上面网络图的数据源"),
]

# GenBank accession 总数在 docs 里统一写 211,132，实际 Plant_Virus_Full.Info.tsv 已 211,378 条
GLOBAL = [
    ("docs/download.html", "211,132", "211,378"),
    ("docs/association/index.html", "211,132", "211,378"),
    ("docs/network/index.html", "211,132", "211,378"),
    ("docs/relations/index.html", "211,132", "211,378"),
]


def main() -> int:
    by_file: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for f, old, new in PAIRS:
        by_file[f].append((old, new))
    applied = failed = 0
    for f, pairs in by_file.items():
        p = Path(f)
        s = p.read_text(encoding="utf-8")
        orig = s
        for old, new in pairs:
            c = s.count(old)
            if c != 1:
                print(f"SKIP {f}: hits={c} for {old[:70]!r}")
                failed += 1
                continue
            s = s.replace(old, new)
            applied += 1
        if s != orig:
            shutil.copy2(p, str(p) + ".bak_before_numbers")
            p.write_text(s, encoding="utf-8", newline="")
    for f, old, new in GLOBAL:
        p = Path(f)
        s = p.read_text(encoding="utf-8")
        c = s.count(old)
        if not c:
            print(f"SKIP(global) {f}: 0 hits")
            failed += 1
            continue
        if not Path(str(p) + ".bak_before_numbers").exists():
            shutil.copy2(p, str(p) + ".bak_before_numbers")
        p.write_text(s.replace(old, new), encoding="utf-8", newline="")
        print(f"global {f}: {c} x {old} -> {new}")
        applied += c
    print(f"\napplied={applied} skipped={failed}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
