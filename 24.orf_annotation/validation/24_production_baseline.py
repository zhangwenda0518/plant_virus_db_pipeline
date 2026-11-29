#!/usr/bin/env python3
"""生产基线：orf_finder（orfipy 枚举）+ orf_refine，与 GenBank CDS 对照。

为什么单独测：`ORF_COMPLETION.md` 的基线是 pyrodigal-rv（DP 单路径，结构上
无法输出嵌套基因），而生产流程用的是 orf_finder 的 orfipy 枚举——后者本来
就会输出所有 ORF。因此补全在两者上的收益完全不同，必须分开量化。

用法：python 24.orf_annotation/validation/24_production_baseline.py [--n 150]
输出：validation/PRODUCTION_BASELINE.md
"""
import argparse
import collections
import csv
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(ROOT, "24.orf_annotation"))

import orf_finder  # noqa: E402
import orf_refine as R  # noqa: E402

CDS = os.path.join(ROOT, "24.orf_annotation", "static_data", "reference_cds.tsv")
GENOMES = os.path.join(ROOT, "24.orf_annotation", "static_data", "reference_genomes.fna")
REFPROT = os.path.join(ROOT, "analysis", "acvirus_plant", "db", "refprot.faa")
DMND = "D:/tmp/acvirus_plant/refprot.dmnd"
DIAMOND = "D:/tmp/tools/diamond/diamond.exe"


def load_fasta(path):
    out, cur, buf = {}, None, []
    for line in open(path, encoding="utf-8"):
        if line.startswith(">"):
            if cur:
                out[cur] = "".join(buf)
            cur = line[1:].split()[0]
            buf = []
        else:
            buf.append(line.strip())
    if cur:
        out[cur] = "".join(buf)
    return out


def metrics(gold, pred):
    ex = r90 = loc = 0
    for s, e, st in gold:
        L = e - s + 1
        best = 0
        ok = False
        for ps, pe, pst in pred:
            if pst != st:
                continue
            if ps == s and pe == e:
                ok = True
                best = L
                break
            ov = max(0, min(e, pe) - max(s, ps) + 1)
            if ov > best:
                best = ov
        if ok:
            ex += 1
        if best / L >= 0.9:
            r90 += 1
        if best / L >= 0.5:
            loc += 1
    fp = 0
    for ps, pe, pst in pred:
        good = False
        for s, e, st in gold:
            if st != pst:
                continue
            if ps == s and pe == e:
                good = True
                break
            if max(0, min(e, pe) - max(s, ps) + 1) >= 0.5 * (e - s + 1):
                good = True
                break
        if not good:
            fp += 1
    return ex, r90, loc, fp


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=150)
    ap.add_argument("--workers", type=int, default=8)
    args = ap.parse_args()

    seqs = load_fasta(GENOMES)
    gold = collections.defaultdict(list)
    fam = {}
    for r in csv.DictReader(open(CDS, encoding="utf-8"), delimiter="\t"):
        if r.get("in_42fam") != "1":
            continue
        s, e, st = int(r["start"]), int(r["end"]), r["strand"]
        gold[r["genome"]].append((s, e - 3, st) if st == "+" else (s + 3, e, st))
        fam[r["genome"]] = r["family"]
    genomes = sorted(g for g in gold if g in seqs)[:args.n]

    orfs = []
    t0 = time.time()
    for g in genomes:
        for o in orf_finder.predict(g, seqs[g], 1, ("ATG", "GTG", "TTG"), 30):
            orfs.append({"orf_id": o["orf_id"], "genome": g, "strand": o["strand"],
                         "start": int(o["start"]), "end": int(o["end"]),
                         "length": int(o["aa_len"])})
    print("orf_finder: %d ORFs / %d genomes (%.1fs)"
          % (len(orfs), len(genomes), time.time() - t0))

    def evaluate(os_, tag):
        by = collections.defaultdict(list)
        for o in os_:
            by[o["genome"]].append((o["start"], o["end"], o["strand"]))
        rows = []
        for g in genomes:
            ex, r90, loc, fp = metrics(gold[g], by[g])
            rows.append({"genome": g, "family": fam[g], "n_gold": len(gold[g]),
                         "n_pred": len(by[g]), "exact": ex, "recall90": r90,
                         "locus": loc, "fp": fp})
        n = sum(r["n_gold"] for r in rows)
        s = lambda k: sum(r[k] for r in rows)  # noqa: E731
        print("%-24s exact %.1f%%  recall90 %.1f%%  locus %.1f%%  preds %d  fp %d"
              % (tag, 100 * s("exact") / n, 100 * s("recall90") / n,
                 100 * s("locus") / n, s("n_pred"), s("fp")))
        return rows, n

    r0, n = evaluate(orfs, "orf_finder")
    cfg = R.RefineConfig(refseq=load_fasta(REFPROT), dmnd=DMND, diamond_bin=DIAMOND,
                         threads=args.workers, min_aa=30, workdir="D:/tmp/orfref_prod",
                         dedupe_subject=False, log=lambda m: print("  " + m, flush=True))
    orfs2, _, st = R.refine({g: seqs[g] for g in genomes}, orfs, {}, cfg)
    r1, _ = evaluate(orfs2, "+ refine")

    by = collections.defaultdict(lambda: [0, 0, 0, 0])
    for a, b in zip(r0, r1):
        f = a["family"]
        by[f][0] += a["n_gold"]
        by[f][1] += a["exact"]
        by[f][2] += b["exact"]
        by[f][3] += b["n_pred"] - a["n_pred"]

    md = ["# 生产基线：orf_finder + orf_refine", "",
          f"{len(genomes)} 个基因组 / {n} 条 GenBank CDS；新增 {st['added']} ORF，"
          f"纠正起点 {st['corrected']} 条。", "",
          "| 方案 | exact | recall90 | locus | 预测数 | 多余预测 |", "|---|---:|---:|---:|---:|---:|"]
    for tag, rows in (("orf_finder（生产基线）", r0), ("+ refine", r1)):
        s = lambda k: sum(r[k] for r in rows)  # noqa: E731
        md.append("| %s | %.1f%% | %.1f%% | %.1f%% | %d | %d |"
                  % (tag, 100 * s("exact") / n, 100 * s("recall90") / n,
                     100 * s("locus") / n, s("n_pred"), s("fp")))
    md += ["", "## 按科", "", "| 科 | CDS | 基线 | +refine | Δpp | ORF变化 |",
           "|---|---:|---:|---:|---:|---:|"]
    rows = [(c - b, f, g, b, c, a) for f, (g, b, c, a) in by.items() if g >= 50]
    for d, f, g, b, c, a in sorted(rows, reverse=True):
        md.append("| %s | %d | %.1f%% | %.1f%% | %+.1f | %+d |"
                  % (f, g, 100 * b / g, 100 * c / g, 100 * d / g, a))
    with open(os.path.join(HERE, "PRODUCTION_BASELINE.md"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(md) + "\n")
    print("->", os.path.join(HERE, "PRODUCTION_BASELINE.md"))


if __name__ == "__main__":
    main()
