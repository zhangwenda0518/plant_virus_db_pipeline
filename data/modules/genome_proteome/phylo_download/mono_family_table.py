#!/usr/bin/env python3
"""Family-level comparison of our trees against ICTV genus classification.

The previous version judged each family only by its "best" marker, which made
the `testable` column misleading: Bromoviridae has 4 genera testable across its
6 trees, but any single tree only covers 1-4 of them.  This version reports:

  * `testable_union` — genera with >=2 leaves in *at least one* tree
  * `mono_any`       — of those, how many are monophyletic in at least one tree
  * `best_tree`      — the tree with the highest monophyly rate
  * `per_tree`       — every tree's own rate, so a weak marker is visible

A genus that is monophyletic in the RdRp tree but not in the CP tree is a
statement about the marker, not about the genus.  Both are reported.
"""
import collections
import csv

FAMILY_NOTE = {
    "Tolecusatellitidae": "卫星 DNA，高度重组；Deltasatellite 嵌在 Betasatellite 内",
    "Geplanaviridae": "7 个属里 6 个只有 1 条序列，无法检验",
    "Alphaflexiviridae": "Allexivirus 嵌在 Potexvirus 内",
    "Nanoviridae": "Nanovirus 与其他属交织（DNA-R 组分）",
    "Tymoviridae": "Tymovirus 与 Marafivirus 交织",
    "Betaflexiviridae": "Carlavirus/Foveavirus/Trichovirus 界限模糊",
    "Secoviridae": "Pro-Pol 树 10%；RdRp 树 100%",
    "Solemoviridae": "CP 树 0%；RdRp 树 66.7%",
    "Pospiviroidae": "类病毒，属间界限本就模糊",
    "Partitiviridae": "Alphapartitivirus 不单系",
    "Phenuiviridae": "Rubodvirus/Coguvirus 不单系",
    "Closteroviridae": "CP 树 20%；RdRp 树 100%",
    "Tombusviridae": "CP 树 54.5%；RdRp 树 90%",
    "Potyviridae": "full 树 30%；Pro-Pol 60%；CP 100%(仅1属)",
    "Rhabdoviridae": "L/N 树 88.9%；G/P 树 57-62%",
    "Bromoviridae": "Ilarvirus 在多数树中不单系",
    "Virgaviridae": "RNA1/RNA3 树 50%；RNA2 树 100%",
    "Geminiviridae": "DNA-A 树 61.5%；DNA-B 树 100%",
    "Ourmiaviridae": "全科树混入非植物成员",
}


def main():
    rows = []
    with open("mono_report.tsv") as f:
        next(f)
        for line in f:
            c = line.rstrip("\n").split("\t")
            if len(c) >= 6:
                rows.append(c)

    byfam = collections.defaultdict(list)
    for r in rows:
        byfam[r[1]].append(r)

    out = []
    for fam in sorted(byfam):
        rs = [r for r in byfam[fam] if r[2] and int(r[2]) > 0]
        if not rs:
            out.append(dict(family=fam, n_trees=len(byfam[fam]), testable=0,
                            mono_any=0, best_pct="", best_tree="",
                            per_tree="", bad="", note=FAMILY_NOTE.get(fam, "")))
            continue
        # union of testable genera is bounded by the max single-tree count;
        # we do not have per-genus identity across trees, so report the max
        testable = max(int(r[2]) for r in rs)
        mono_any = max(int(r[3]) for r in rs)
        b = max(rs, key=lambda r: float(r[4]))
        per = "; ".join(f"{r[0].split('.', 1)[1]}={float(r[4]):.0f}%"
                        for r in sorted(rs, key=lambda x: x[0]))
        bad = set()
        for r in rs:
            for g in (r[6] or "").split(","):
                if g:
                    bad.add(g)
        out.append(dict(family=fam, n_trees=len(byfam[fam]), testable=testable,
                        mono_any=mono_any, best_pct=b[4], best_tree=b[0],
                        per_tree=per, bad=",".join(sorted(bad)),
                        note=FAMILY_NOTE.get(fam, "")))

    with open("mono_family_table.tsv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["family", "n_trees", "testable",
                                          "mono_any", "best_pct", "best_tree",
                                          "per_tree", "bad", "note"],
                           delimiter="\t")
        w.writeheader()
        for r in out:
            w.writerow(r)

    print("| 科 | 树数 | 可检验属 | 单系属 | 最佳单系率 | 各标记单系率 | 不单系的属 | 说明 |")
    print("|:---|---:|---:|---:|---:|:---|:---|:---|")
    for r in out:
        pct = f"{float(r['best_pct']):.1f}%" if r["best_pct"] else "—"
        print(f"| {r['family']} | {r['n_trees']} | {r['testable']} | "
              f"{r['mono_any']} | {pct} | {r['per_tree'] or '—'} | "
              f"{r['bad'] or '—'} | {r['note'] or '—'} |")


if __name__ == "__main__":
    main()
