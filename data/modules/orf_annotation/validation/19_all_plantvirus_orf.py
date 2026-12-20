#!/usr/bin/env python3
"""全量植物病毒 ORF 分析：把参考库里的每一条基因组都跑一遍 pyrodigal-rv / pyrodigal，
与 GenBank CDS 逐条比较，按科汇总。

目的：把 100 条 panel 的结论扩展到**全部植物病毒基因组**，找出哪些科/哪些长度的基因
是 ORF 调用的薄弱环节。

输出：
  validation/ALL_PLANTVIRUS_ORF.tsv      逐基因组
  validation/ALL_PLANTVIRUS_ORF.md       按科汇总 + 分长度 + 结论

用法：
  python 24.orf_annotation/validation/19_all_plantvirus_orf.py [--workers 16] [--limit N]
"""
import argparse
import collections
import csv
import os
import statistics
import sys
from multiprocessing import Pool

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
CDS = os.path.join(ROOT, "24.orf_annotation", "static_data", "reference_cds.tsv")
GENOMES = os.path.join(ROOT, "24.orf_annotation", "static_data", "reference_genomes.fna")

_SEQS = {}
_GOLD = {}
_FINDERS = {}


def load_all():
    seqs, cur, buf = {}, None, []
    for line in open(GENOMES, encoding="utf-8"):
        if line.startswith(">"):
            if cur:
                seqs[cur] = "".join(buf)
            cur = line[1:].split()[0]
            buf = []
        else:
            buf.append(line.strip())
    if cur:
        seqs[cur] = "".join(buf)
    gold = collections.defaultdict(list)
    fam = {}
    for r in csv.DictReader(open(CDS, encoding="utf-8"), delimiter="\t"):
        if r.get("in_42fam") != "1":
            continue
        gold[r["genome"]].append((int(r["start"]), int(r["end"]), r["strand"]))
        fam[r["genome"]] = r["family"]
    return seqs, dict(gold), fam


def init_worker():
    global _SEQS, _GOLD
    if not _SEQS:
        _SEQS, _GOLD, _ = load_all()


def metrics(gold, pred):
    ex = r90 = loc = 0
    for s, e, st in gold:
        L = e - s + 1
        best = 0
        idx = False
        for ps, pe, pst in pred:
            if pst != st:
                continue
            if ps == s and pe == e:
                idx = True
                best = L
                break
            ov = max(0, min(e, pe) - max(s, ps) + 1)
            if ov > best:
                best = ov
        if idx:
            ex += 1
        if best / L >= 0.9:
            r90 += 1
        if best / L >= 0.5:
            loc += 1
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
    return ex, r90, loc, fp


_CLOSED = False


def worker(genome):
    import pyrodigal
    import pyrodigal_rv
    seq = _SEQS.get(genome)
    if not seq or genome not in _GOLD:
        return None
    gold = _GOLD[genome]
    out = {"genome": genome, "n_gold": len(gold), "len": len(seq),
           "gc": round((seq.upper().count("G") + seq.upper().count("C")) / len(seq), 3)}
    for name, cls in (("rv", pyrodigal_rv.ViralGeneFinder), ("pyrodigal", pyrodigal.GeneFinder)):
        f = _FINDERS.get(name)
        if f is None:
            f = cls(meta=True, closed=os.environ.get("ORF_CLOSED") == "1")
            _FINDERS[name] = f
        try:
            genes = f.find_genes(seq.upper())
            pred = [(g.begin, g.end, "+" if g.strand == 1 else "-") for g in genes]
        except Exception as e:
            out[f"{name}_error"] = str(e)[:120]
            continue
        ex, r90, loc, fp = metrics(gold, pred)
        out.update({f"{name}_exact": ex, f"{name}_recall90": r90,
                    f"{name}_locus": loc, f"{name}_fp": fp, f"{name}_n_pred": len(pred)})
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=16)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--closed", action="store_true")
    args = ap.parse_args()

    seqs, gold, fam = load_all()
    genomes = [g for g in gold if g in seqs]
    genomes.sort()
    if args.limit:
        genomes = genomes[:args.limit]
    print(f"genomes with gold CDS: {len(genomes)}")

    os.environ["ORF_CLOSED"] = "1" if args.closed else "0"
    with Pool(args.workers, initializer=init_worker) as pool:
        rows = [r for r in pool.imap_unordered(worker, genomes, chunksize=20) if r]

    for r in rows:
        r["family"] = fam.get(r["genome"], "")
    rows.sort(key=lambda r: (r["family"], r["genome"]))

    fields = ["genome", "family", "n_gold", "len", "gc",
              "rv_exact", "rv_recall90", "rv_locus", "rv_fp", "rv_n_pred",
              "pyrodigal_exact", "pyrodigal_recall90", "pyrodigal_locus",
              "pyrodigal_fp", "pyrodigal_n_pred"]
    suffix = "_closed" if args.closed else ""
    with open(os.path.join(HERE, f"ALL_PLANTVIRUS_ORF{suffix}.tsv"), "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=fields, delimiter="\t", extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)

    # 按科汇总
    by_fam = collections.defaultdict(list)
    for r in rows:
        by_fam[r["family"]].append(r)
    summ = []
    for f, rs in by_fam.items():
        n = sum(r["n_gold"] for r in rs)
        def s(k):
            return sum(r.get(k, 0) for r in rs)
        summ.append({"family": f, "n_genomes": len(rs), "n_gold": n,
                     "rv_exact": s("rv_exact") / max(1, n),
                     "rv_recall90": s("rv_recall90") / max(1, n),
                     "rv_locus": s("rv_locus") / max(1, n),
                     "pyrodigal_exact": s("pyrodigal_exact") / max(1, n),
                     "pyrodigal_recall90": s("pyrodigal_recall90") / max(1, n)})
    summ.sort(key=lambda r: r["rv_locus"])

    tot = sum(r["n_gold"] for r in rows)
    md = ["# 全量植物病毒 ORF 分析", "",
          f"基因组：{len(rows)}；GenBank CDS：{tot}；工具：pyrodigal-rv / pyrodigal（meta，{'closed' if args.closed else 'open'}）。", "",
          "## 总体", "",
          "| 指标 | pyrodigal-rv | pyrodigal |", "|---|---:|---:|",
          f"| exact | {sum(r.get('rv_exact',0) for r in rows)/max(1,tot):.1%} | "
          f"{sum(r.get('pyrodigal_exact',0) for r in rows)/max(1,tot):.1%} |",
          f"| recall90 | {sum(r.get('rv_recall90',0) for r in rows)/max(1,tot):.1%} | "
          f"{sum(r.get('pyrodigal_recall90',0) for r in rows)/max(1,tot):.1%} |",
          f"| locus(≥50%) | {sum(r.get('rv_locus',0) for r in rows)/max(1,tot):.1%} | "
          f"{sum(r.get('pyrodigal_locus',0) for r in rows)/max(1,tot):.1%} |", "",
          "## 按科（rv locus 升序，最差在前）", "",
          "| 科 | 基因组 | CDS | rv exact | rv recall90 | rv locus | pyrodigal exact |",
          "|---|---:|---:|---:|---:|---:|---:|"]
    for s in summ:
        md.append(f"| {s['family']} | {s['n_genomes']} | {s['n_gold']} | {s['rv_exact']:.1%} | "
                  f"{s['rv_recall90']:.1%} | {s['rv_locus']:.1%} | {s['pyrodigal_exact']:.1%} |")
    md += ["", "## 读法", "",
           "- 这是全库参考基因组上的“与 GenBank 注释一致率”，不是绝对真值；部分记录本身注释不全。",
           "- `locus` 低说明该科连基因位点都难找（短基因/重叠/高变）；`exact` 低但 locus 高说明主要是起点差异。",
           "- 全量未加 `-c`（closed），因为参考库含部分/边缘不完整的记录；完整基因组上的 closed 结果见 `RV_STYLE_BENCH.md`。"]
    with open(os.path.join(HERE, f"ALL_PLANTVIRUS_ORF{suffix}.md"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(md) + "\n")
    print("\n".join(md[:9]))
    print("->", os.path.join(HERE, f"ALL_PLANTVIRUS_ORF{suffix}.tsv"))


if __name__ == "__main__":
    main()
