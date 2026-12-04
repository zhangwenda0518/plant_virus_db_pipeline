#!/usr/bin/env python3
"""诊断：为什么纠正后仍不一致？把「不一致」拆成可归因的几类。

对每条 GenBank CDS：
  exact / start_only / stop_only / both / missed
再对非 exact 的，按预测 ORF 的参考命中情况分层：
  no_hit（无同源）/ frag（query << subject，预测只是参考的一段）/
  poly（query >> subject，参考只是预测的一段）/ match（长度相当）
并对每条 CDS 比较 base → corrected 的类型转移（fixed / broken / same）。

输出：validation/BOUNDARY_DIAGNOSIS.tsv / .md
用法：python 24.orf_annotation/validation/21_diagnose_boundary.py
"""
import collections
import csv
import os
import pickle

from Bio.Align import PairwiseAligner, substitution_matrices
from Bio.Seq import Seq

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
CDS = os.path.join(ROOT, "24.orf_annotation", "static_data", "reference_cds.tsv")
GENOMES = os.path.join(ROOT, "24.orf_annotation", "static_data", "reference_genomes.fna")
REFPROT = os.path.join(ROOT, "analysis", "acvirus_plant", "db", "refprot.faa")
WINDOW = 180
LOW = {"Solemoviridae", "Amalgaviridae", "Potyviridae", "Tombusviridae",
       "Geminiviridae", "Betaflexiviridae"}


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


def translate(seq, s, e, strand):
    sub = seq[s - 1:e]
    if strand == "-":
        sub = str(Seq(sub).reverse_complement())
    return str(Seq(sub).translate(table=1)).rstrip("*")


def classify(gold, pred):
    """返回 (type, overlap_frac, pred_index)。"""
    s, e, st = gold
    L = e - s + 1
    best, bi, bf = 0, -1, 0.0
    for i, (ps, pe, pst) in enumerate(pred):
        if pst != st:
            continue
        ov = max(0, min(e, pe) - max(s, ps) + 1)
        if ov > best:
            best, bi = ov, i
    if bi < 0:
        return "missed", 0.0, -1
    bf = best / L
    ps, pe, _ = pred[bi]
    if ps == s and pe == e:
        return "exact", 1.0, bi
    if bf < 0.5:
        return "missed", bf, bi
    if ps == s:
        return "stop_only", bf, bi
    if pe == e:
        return "start_only", bf, bi
    return "both", bf, bi


def correct_one(seq, orf, subject, aligner):
    s, e, st = orf
    if not subject or e - s + 1 < 60:
        return orf
    best = (None, -1e18)
    if st == "+":
        coding_end = e - 3
        lo, hi = max(1, s - WINDOW), min(coding_end, s + WINDOW)
        cands = [p for p in range(lo, hi + 1) if (coding_end - p + 1) % 3 == 0]
    else:
        coding_start = s + 3
        lo, hi = max(coding_start, e - WINDOW), min(len(seq), e + WINDOW)
        cands = [p for p in range(lo, hi + 1) if (p - coding_start + 1) % 3 == 0]
    for p in cands:
        if st == "+":
            codon = seq[p - 1:p + 2].upper()
            if codon not in ("ATG", "GTG", "TTG"):
                continue
            prot = translate(seq, p, e, "+")
        else:
            codon = str(Seq(seq[p - 3:p]).reverse_complement()).upper()
            if codon not in ("ATG", "GTG", "TTG"):
                continue
            prot = translate(seq, s, p, "-")
        if len(prot) < 20:
            continue
        try:
            score = aligner.score(prot, subject)
        except Exception:
            continue
        sc = score + (1.0 if codon == "ATG" else 0.0)
        if sc > best[1]:
            best = ((p, e, "+") if st == "+" else (s, p, "-"), sc)
    return best[0] if best[0] else orf


def ratio_bucket(qlen, slen):
    if not slen:
        return "na"
    r = qlen / slen
    if r < 0.55:
        return "frag"
    if r > 1.8:
        return "poly"
    return "match"


def main():
    seqs = load_fasta(GENOMES)
    refseq = load_fasta(REFPROT)
    orfs = pickle.load(open(os.path.join(HERE, "_all_orfs.pkl"), "rb"))
    hits = pickle.load(open(os.path.join(HERE, "_all_hits.pkl"), "rb"))
    aligner = PairwiseAligner()
    aligner.mode = "global"
    aligner.substitution_matrix = substitution_matrices.load("BLOSUM62")
    aligner.open_gap_score = -11
    aligner.extend_gap_score = -1

    gold = collections.defaultdict(list)
    fam = {}
    for r in csv.DictReader(open(CDS, encoding="utf-8"), delimiter="\t"):
        if r.get("in_42fam") != "1":
            continue
        gold[r["genome"]].append((int(r["start"]), int(r["end"]), r["strand"]))
        fam[r["genome"]] = r["family"]

    rows = []
    for g, gs in gold.items():
        if g not in orfs or g not in seqs:
            continue
        seq = seqs[g]
        o = orfs[g]
        base = [(x["s"], x["e"], x["st"]) for x in o]
        corr = []
        for x in o:
            h = hits.get(x["pid"])
            sub = refseq.get(h[0]) if h else None
            corr.append(correct_one(seq, (x["s"], x["e"], x["st"]), sub, aligner) if sub
                        else (x["s"], x["e"], x["st"]))
        for cds in gs:
            tb, fb, ib = classify(cds, base)
            tc, fc, ic = classify(cds, corr)
            idx = ib if ib >= 0 else -1
            has_hit = False
            bucket = "no_hit"
            if idx >= 0:
                h = hits.get(o[idx]["pid"])
                if h:
                    has_hit = True
                    bucket = ratio_bucket(len(o[idx]["prot"]), len(refseq.get(h[0], "")))
            rows.append({"genome": g, "family": fam.get(g, ""), "gold": "%d-%d%s" % cds,
                         "len": cds[1] - cds[0] + 1,
                         "base_type": tb, "base_cov": round(fb, 3),
                         "corr_type": tc, "corr_cov": round(fc, 3),
                         "has_hit": int(has_hit), "hit_bucket": bucket,
                         "changed": int((cds[0] != (corr[idx][0] if idx >= 0 else 0)))})

    out = os.path.join(HERE, "BOUNDARY_DIAGNOSIS.tsv")
    with open(out, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()), delimiter="\t")
        w.writeheader()
        w.writerows(rows)

    n = len(rows)
    md = ["# 边界差异诊断（全库 20,631 CDS）", "", f"CDS 总数 {n}", ""]

    def dist(key):
        c = collections.Counter(r[key] for r in rows)
        return c

    b, c = dist("base_type"), dist("corr_type")
    md += ["## 错误类型分布", "", "| 类型 | 基线 | 纠正后 |", "|---|---:|---:|"]
    for t in ("exact", "start_only", "stop_only", "both", "missed"):
        md.append(f"| {t} | {b[t]/n:.1%} ({b[t]}) | {c[t]/n:.1%} ({c[t]}) |")

    # 转移
    md += ["", "## 基线 → 纠正后（转移）", "", "| 基线 | 纠正后 | CDS |", "|---|---|---:|---:|"]
    tr = collections.Counter((r["base_type"], r["corr_type"]) for r in rows)
    for (x, y), v in sorted(tr.items(), key=lambda kv: -kv[1]):
        if x == y and x == "exact":
            continue
        md.append(f"| {x} | {y} | {v} |")

    # 非 exact 的归因：命中状态
    md += ["", "## 纠正后仍非 exact 的归因", "",
           "| 科 | 非exact | 无同源 | frag(q<<s) | match | poly(q>>s) |",
           "|---|---:|---:|---:|---:|---:|"]
    for f in ["", ] + sorted(set(r["family"] for r in rows)):
        sel = [r for r in rows if (r["family"] == f if f else True)]
        bad = [r for r in sel if r["corr_type"] != "exact"]
        if not bad:
            continue
        cc = collections.Counter(r["hit_bucket"] for r in bad)
        nm = f or "**ALL**"
        md.append(f"| {nm} | {len(bad)} | {cc['no_hit']} | {cc['frag']} | "
                  f"{cc['match']} | {cc['poly']} |")
        if not f:
            continue

    # 低分科的详细分布
    md += ["", "## 低分科：纠正后类型分布", "",
           "| 科 | CDS | exact | start_only | stop_only | both | missed |",
           "|---|---:|---:|---:|---:|---:|---:|"]
    for f in sorted(LOW):
        sel = [r for r in rows if r["family"] == f]
        if not sel:
            continue
        cc = collections.Counter(r["corr_type"] for r in sel)
        md.append(f"| {f} | {len(sel)} | {cc['exact']/len(sel):.1%} | {cc['start_only']/len(sel):.1%} | "
                  f"{cc['stop_only']/len(sel):.1%} | {cc['both']/len(sel):.1%} | {cc['missed']/len(sel):.1%} |")

    with open(os.path.join(HERE, "BOUNDARY_DIAGNOSIS.md"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(md) + "\n")
    print("\n".join(md))
    print("->", out)


if __name__ == "__main__":
    main()
