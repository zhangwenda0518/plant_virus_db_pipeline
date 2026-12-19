#!/usr/bin/env python3
"""pv_orf 的 RV 风格基准（对齐 pyrodigal-rv 仓库口径），参考库留一基因组出。

为什么必须留一：panel 的 382 条蛋白全部在参考库里，直接跑等于自命中。
这里把 panel 的蛋白从参考库剔除后重建 DIAMOND 库，再预测。

口径与 16_rv_style_orf_bench.py 一致：
  - complete genome、长度 1–20 kb、N≤0.5%、≥2 CDS，按科分层抽样
  - 指标：exact / start_diff / stop_diff / both_diff / missed / recall90 / locus / fp

用法：python 24.orf_annotation/validation/27_pv_orf_rvbench.py [--n 100]
输出：validation/PV_ORF_RVBENCH.md
"""
import argparse
import collections
import csv
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(ROOT, "24.orf_annotation"))

import pv_orf as P  # noqa: E402

CDS = os.path.join(ROOT, "24.orf_annotation", "static_data", "reference_cds.tsv")
GENOMES = os.path.join(ROOT, "24.orf_annotation", "static_data", "reference_genomes.fna")
REFPROT = os.path.join(ROOT, "analysis", "acvirus_plant", "db", "refprot.faa")
DIAMOND = "D:/tmp/tools/diamond/diamond.exe"
WORK = "D:/tmp/pv_rvbench"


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


def compare(gold, pred):
    """gold/pred: [(start,end,strand)]，GenBank 口径（含终止密码子）。"""
    exact = sd = ed = both = missed = r90 = locus = 0
    for s, e, st in gold:
        L = e - s + 1
        same = [(ps, pe) for ps, pe, pst in pred if pst == st]
        hit = [(ps, pe) for ps, pe in same if ps == s and pe == e]
        if hit:
            exact += 1
            r90 += 1
            locus += 1
            continue
        ov = [(ps, pe, max(0, min(e, pe) - max(s, ps) + 1)) for ps, pe in same]
        ov = [x for x in ov if x[2] > 0]
        if ov:
            best = max(ov, key=lambda x: x[2])
            if best[2] / L >= 0.9:
                r90 += 1
            if best[2] / L >= 0.5:
                locus += 1
            if best[0] == s and best[1] != e:
                ed += 1
            elif best[1] == e and best[0] != s:
                sd += 1
            else:
                both += 1
        else:
            missed += 1
    fp = 0
    for ps, pe, pst in pred:
        ok = False
        for s, e, st in gold:
            if st != pst:
                continue
            if ps == s and pe == e:
                ok = True
                break
            if max(0, min(e, pe) - max(s, ps) + 1) >= 0.5 * (e - s + 1):
                ok = True
                break
        if not ok:
            fp += 1
    return {"exact": exact, "start_diff": sd, "stop_diff": ed, "both_diff": both,
            "missed": missed, "recall90": r90, "locus": locus,
            "n_pred": len(pred), "fp": fp}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=100)
    ap.add_argument("--min-ident", type=float, default=40.0)
    ap.add_argument("--threads", type=int, default=16)
    args = ap.parse_args()
    os.makedirs(WORK, exist_ok=True)

    panel = sorted({r["genome"] for r in
                    csv.DictReader(open(os.path.join(HERE, "RV_STYLE_BENCH.tsv"),
                                        encoding="utf-8"), delimiter="\t")})[:args.n]
    seqs = load_fasta(GENOMES)
    gold = collections.defaultdict(list)
    panel_pids = set()
    for r in csv.DictReader(open(CDS, encoding="utf-8"), delimiter="\t"):
        if r["genome"] in set(panel):
            panel_pids.add(r["protein_id"])
        if r.get("in_42fam") == "1" and r["genome"] in set(panel):
            gold[r["genome"]].append((int(r["start"]), int(r["end"]), r["strand"]))
    print("panel %d genomes / %d gold CDS / %d panel proteins"
          % (len(panel), sum(len(v) for v in gold.values()), len(panel_pids)))

    # 留一：参考库剔除 panel 自身蛋白
    filt = os.path.join(WORK, "refprot_loo.faa")
    n_keep = 0
    with open(filt, "w", encoding="utf-8") as out:
        keep = False
        for line in open(REFPROT, encoding="utf-8"):
            if line.startswith(">"):
                keep = line[1:].split()[0] not in panel_pids
                n_keep += keep
            if keep:
                out.write(line)
    dbdir = os.path.join(WORK, "refprot_loo")
    subprocess.run([DIAMOND, "makedb", "--in", filt, "--db", dbdir, "--quiet"],
                   check=True)
    print("leave-one-out DB: %d proteins (removed %d)" % (n_keep, len(panel_pids)))

    cfg = P.PvConfig(refseq=load_fasta(filt), dmnd=dbdir + ".dmnd",
                     diamond_bin=DIAMOND, threads=args.threads,
                     min_aa=30, circular="auto", min_ident=args.min_ident,
                     workdir=os.path.join(WORK, "run"),
                     log=lambda m: None)
    t = time.time()
    rows = []
    for g in panel:
        pred = []
        for r in P.call_orfs(g, seqs[g], cfg):
            s, e, st = r["start"], r["end"], r["strand"]
            # pv_orf 口径（不含终止）→ GenBank 口径（含终止）
            pred.append((s, e + 3, st) if st == "+" else (s - 3, e, st))
        m = compare(gold[g], pred)
        m["genome"] = g
        rows.append(m)
    # 对照：pyrodigal-rv + orf_refine（同一留一库）
    import orf_refine as R
    from orf_finder import predict_rv
    rcfg = R.RefineConfig(refseq=cfg.refseq, dmnd=cfg.dmnd, diamond_bin=DIAMOND,
                          threads=args.threads, min_aa=30,
                          workdir=os.path.join(WORK, "refine"),
                          dedupe_subject=False, log=lambda m: None)
    agg2 = collections.Counter()
    for g in panel:
        orfs = []
        for r in predict_rv(g, seqs[g], 1, 30, closed=True):
            if r["aa_len"] < 30:
                continue
            orfs.append({"orf_id": r["orf_id"], "genome": g, "strand": r["strand"],
                         "start": r["start"], "end": r["end"], "length": r["aa_len"]})
        faa = os.path.join(rcfg.workdir, "b.faa")
        os.makedirs(rcfg.workdir, exist_ok=True)
        with open(faa, "w", encoding="utf-8") as fh:
            for o in orfs:
                fh.write(">{0}\n{1}\n".format(o["orf_id"], P.translate_orf(
                    seqs[g], o["start"], o["end"], o["strand"])))
        hits = R._run_diamond(rcfg, faa, os.path.join(rcfg.workdir, "b.tsv"))
        o2, _, _ = R.refine({g: seqs[g]}, orfs, hits, rcfg)
        pred = [(o["start"], o["end"] + 3, o["strand"]) if o["strand"] == "+"
                else (o["start"] - 3, o["end"], o["strand"]) for o in o2]
        m = compare(gold[g], pred)
        for k, v in m.items():
            agg2[k] += v
    for k in ("exact", "start_diff", "stop_diff", "both_diff", "missed",
              "recall90", "locus", "n_pred", "fp"):
        agg2.setdefault(k, 0)

    agg = collections.Counter()
    for r in rows:
        for k in ("gold", "exact", "start_diff", "stop_diff", "both_diff",
                  "missed", "recall90", "locus", "n_pred", "fp"):
            if k == "gold":
                agg[k] += len(gold[r["genome"]])
            else:
                agg[k] += r[k]
    n = agg["gold"]
    md = ["# pv_orf 的 RV 风格基准（留一参考库）", "",
          f"面板 {len(panel)} 个 complete genome / {n} 条 GenBank CDS；"
          f"参考库剔除面板自身 {len(panel_pids)} 条蛋白后重建（{n_keep} 条）。",
          f"阈值 identity≥{args.min_ident:.0f}%；用时 {time.time()-t:.0f}s。",
          "对照行用 closed=True（与 pyrodigal-rv 仓库口径一致：complete genome 视为环状闭合）。", "",
          "| 工具 | gold | exact | exact% | start_diff | stop_diff | both_diff | missed | recall90% | locus% | 预测数 | 多余预测 |",
          "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
          "| pv_orf（留一参考库） | %d | %d | %.1f%% | %d | %d | %d | %d | %.1f%% | %.1f%% | %d | %d |"
          % (n, agg["exact"], 100 * agg["exact"] / n, agg["start_diff"],
             agg["stop_diff"], agg["both_diff"], agg["missed"],
             100 * agg["recall90"] / n, 100 * agg["locus"] / n,
             agg["n_pred"], agg["fp"]),
          "| **pyrodigal-rv + orf_refine（同库）** | %d | %d | **%.1f%%** | %d | %d | %d | %d | **%.1f%%** | **%.1f%%** | %d | %d |"
          % (n, agg2["exact"], 100 * agg2["exact"] / n, agg2["start_diff"],
             agg2["stop_diff"], agg2["both_diff"], agg2["missed"],
             100 * agg2["recall90"] / n, 100 * agg2["locus"] / n,
             agg2["n_pred"], agg2["fp"])]
    with open(os.path.join(HERE, "PV_ORF_RVBENCH.md"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(md) + "\n")
    print("\n".join(md[4:]))


if __name__ == "__main__":
    main()
