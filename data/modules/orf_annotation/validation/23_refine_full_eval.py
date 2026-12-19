#!/usr/bin/env python3
"""全库验证 orf_refine 模块（生产版补全+纠正），与离线脚本 22 对照。

用法：python 24.orf_annotation/validation/23_refine_full_eval.py [--workers N] [--limit N]
输出：validation/REFINE_FULL.tsv / REFINE_FULL.md
"""
import argparse
import collections
import csv
import os
import pickle
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(ROOT, "24.orf_annotation"))

import orf_refine as R  # noqa: E402

CDS = os.path.join(ROOT, "24.orf_annotation", "static_data", "reference_cds.tsv")
GENOMES = os.path.join(ROOT, "24.orf_annotation", "static_data", "reference_genomes.fna")
REFPROT = os.path.join(ROOT, "analysis", "acvirus_plant", "db", "refprot.faa")
DMND = "D:/tmp/acvirus_plant/refprot.dmnd"
DIAMOND = "D:/tmp/tools/diamond/diamond.exe"
WORK = "D:/tmp/orfref_full"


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
    ap.add_argument("--workers", type=int, default=16)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--no-dedupe", action="store_true", default=True)
    args = ap.parse_args()

    seqs = load_fasta(GENOMES)
    refseq = load_fasta(REFPROT)
    gold = collections.defaultdict(list)
    fam = {}
    for r in csv.DictReader(open(CDS, encoding="utf-8"), delimiter="\t"):
        if r.get("in_42fam") != "1":
            continue
        s, e, st = int(r["start"]), int(r["end"]), r["strand"]
        # 统一成 orf_finder 口径：end 不含终止密码子
        gold[r["genome"]].append((s, e - 3, st) if st == "+" else (s + 3, e, st))
        fam[r["genome"]] = r["family"]
    V = HERE
    base = pickle.load(open(os.path.join(V, "_all_orfs.pkl"), "rb"))
    bh = pickle.load(open(os.path.join(V, "_all_hits.pkl"), "rb"))

    genomes = sorted(g for g in gold if g in seqs and g in base)
    if args.limit:
        genomes = genomes[:args.limit]

    orfs, hits = [], {}
    for g in genomes:
        for x in base[g]:
            s, e, st = x["s"], x["e"], x["st"]
            s2, e2 = (s, e - 3) if st == "+" else (s + 3, e)
            oid = R._orf_id(g, s2, e2, st)
            orfs.append({"orf_id": oid, "genome": g, "strand": st,
                         "start": s2, "end": e2, "length": (e2 - s2 + 1) // 3})
            h = bh.get(x["pid"])
            if h:
                hits[oid] = {"sseqid": h[0], "pident": 0.0, "qcov": 0.0,
                             "evalue": 0.0, "bitscore": h[1], "len_ratio": 1.0}
    print("genomes %d  base ORFs %d" % (len(genomes), len(orfs)))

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
        print("%-22s exact %.1f%%  recall90 %.1f%%  locus %.1f%%  preds %d  fp %d"
              % (tag, 100 * s("exact") / n, 100 * s("recall90") / n,
                 100 * s("locus") / n, s("n_pred"), s("fp")))
        return rows, n

    t0 = time.time()
    r_base, n = evaluate(orfs, "base")
    cfg = R.RefineConfig(refseq=refseq, dmnd=DMND, diamond_bin=DIAMOND,
                         threads=args.workers, min_aa=30,
                         workdir=WORK, dedupe_subject=False,
                         log=lambda m: print("  " + m, flush=True))
    orfs2, hits2, st = R.refine({g: seqs[g] for g in genomes}, orfs, hits, cfg)
    r_final, _ = evaluate(orfs2, "refine (模块)")

    by = collections.defaultdict(lambda: [0, 0, 0, 0])
    for a, b in zip(r_base, r_final):
        f = a["family"]
        by[f][0] += a["n_gold"]
        by[f][1] += a["exact"]
        by[f][2] += b["exact"]
        by[f][3] += b["n_pred"] - a["n_pred"]

    with open(os.path.join(HERE, "REFINE_FULL.tsv"), "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=["genome", "family", "n_gold", "n_pred",
                                           "exact", "recall90", "locus", "fp"],
                           delimiter="\t")
        w.writeheader()
        w.writerows(r_final)

    md = ["# orf_refine 模块全库验证", "",
          f"基因组 {len(genomes)}；GenBank CDS {n}；用时 {time.time()-t0:.0f}s；"
          f"新增 {st['added']} ORF，纠正起点 {st['corrected']} 条。", "",
          "| 方案 | exact | recall90 | locus | 预测数 | 多余预测 |", "|---|---:|---:|---:|---:|---:|"]
    for tag, rows in (("基线（pyrodigal-rv）", r_base), ("补全 + 起点纠正（模块）", r_final)):
        ss = lambda k: sum(r[k] for r in rows)  # noqa: E731
        md.append("| %s | %.1f%% | %.1f%% | %.1f%% | %d | %d |"
                  % (tag, 100 * ss("exact") / n, 100 * ss("recall90") / n,
                     100 * ss("locus") / n, ss("n_pred"), ss("fp")))
    md += ["", "## 按科", "", "| 科 | CDS | 基线 | 补全+纠正 | Δpp | 新增 |",
           "|---|---:|---:|---:|---:|---:|"]
    rows = []
    for f, (g, b, c, a) in by.items():
        if g < 50:
            continue
        rows.append((c - b, f, g, b, c, a))
    for d, f, g, b, c, a in sorted(rows, reverse=True):
        md.append("| %s | %d | %.1f%% | %.1f%% | %+.1f | %d |"
                  % (f, g, 100 * b / g, 100 * c / g, 100 * d / g, a))
    with open(os.path.join(HERE, "REFINE_FULL.md"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(md) + "\n")
    print("->", os.path.join(HERE, "REFINE_FULL.md"))


if __name__ == "__main__":
    main()
