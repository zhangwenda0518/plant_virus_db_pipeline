#!/usr/bin/env python3
"""全库起点纠正：对 7,319 个植物病毒基因组的 ORF 逐个做起点纠正，按科给出收益。

流程：
  1) 每个基因组跑 pyrodigal-rv（open），得到 ORF 与蛋白；
  2) 全部 ORF 一次性 DIAMOND 比参考蛋白（E≤1e-5）；
  3) 对有参考命中的 ORF：在 ±180 nt 内枚举同读框 ATG/GTG/TTG，
     取与最佳参考蛋白比对得分最高者（同分优先 ATG）；
  4) 与 GenBank CDS 比较：exact / recall90 / locus，按科汇总，基线 vs 纠正后。

输出：
  validation/ALL_START_CORRECTION.tsv   逐基因组（base/corrected）
  validation/ALL_START_CORRECTION.md    按科汇总 + 结论

用法：
  python 24.orf_annotation/validation/20_all_start_correction.py [--workers 16] [--window 180] [--limit N]
"""
import argparse
import collections
import csv
import os
import pickle
import statistics
from multiprocessing import Pool

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
CDS = os.path.join(ROOT, "24.orf_annotation", "static_data", "reference_cds.tsv")
GENOMES = os.path.join(ROOT, "24.orf_annotation", "static_data", "reference_genomes.fna")
REFPROT = os.path.join(ROOT, "analysis", "acvirus_plant", "db", "refprot.faa")
DIAMOND = "D:/tmp/tools/diamond/diamond.exe"
REFDB = "D:/tmp/acvirus_plant/refprot.dmnd"

_SEQS = {}
_GOLD = {}
_FAM = {}
_REFSEQ = {}
_HITS = {}
_ALIGNER = None
_WINDOW = 180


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


def init_worker():
    """Windows spawn：每个 worker 自己加载静态数据；动态数据从 pickle 读。"""
    global _ALIGNER, _SEQS, _GOLD, _FAM, _REFSEQ, _ORFS_BY_GENOME, _HITS, _WINDOW
    from Bio.Align import PairwiseAligner, substitution_matrices
    a = PairwiseAligner()
    a.mode = "global"
    a.substitution_matrix = substitution_matrices.load("BLOSUM62")
    a.open_gap_score = -11
    a.extend_gap_score = -1
    _ALIGNER = a
    _SEQS = load_fasta(GENOMES)
    _REFSEQ = load_fasta(REFPROT)
    _WINDOW = int(os.environ.get("ORF_WINDOW", "180"))
    gold = collections.defaultdict(list)
    fam = {}
    for r in csv.DictReader(open(CDS, encoding="utf-8"), delimiter="	"):
        if r.get("in_42fam") != "1":
            continue
        gold[r["genome"]].append((int(r["start"]), int(r["end"]), r["strand"]))
        fam[r["genome"]] = r["family"]
    _GOLD = dict(gold)
    _FAM = fam
    if os.environ.get("ORF_ORFS"):
        _ORFS_BY_GENOME = pickle.load(open(os.environ["ORF_ORFS"], "rb"))
    if os.environ.get("ORF_HITS"):
        _HITS = pickle.load(open(os.environ["ORF_HITS"], "rb"))


def translate(seq, s, e, strand):
    from Bio.Seq import Seq
    sub = seq[s - 1:e]
    if strand == "-":
        sub = str(Seq(sub).reverse_complement())
    return str(Seq(sub).translate(table=1)).rstrip("*")


def phase1(genome):
    import pyrodigal_rv
    seq = _SEQS.get(genome)
    if not seq:
        return None
    finder = pyrodigal_rv.ViralGeneFinder(meta=True)
    genes = finder.find_genes(seq.upper())
    orfs = []
    for i, g in enumerate(genes):
        strand = "+" if g.strand == 1 else "-"
        orfs.append({"g": genome, "i": i, "s": g.begin, "e": g.end,
                     "st": strand, "pid": f"{genome}#{i}",
                     "prot": translate(seq, g.begin, g.end, strand)})
    return {"genome": genome, "orfs": orfs}


def correct_one(genome, orf, subject):
    """返回纠正后的 (s,e,strand)；无更好候选则原样。"""
    seq = _SEQS[genome]
    s, e, st = orf["s"], orf["e"], orf["st"]
    if not subject or e - s + 1 < 60:
        return s, e, st
    best = (None, -1e18)
    if st == "+":
        coding_end = e - 3
        lo, hi = max(1, s - _WINDOW), min(coding_end, s + _WINDOW)
        cands = [p for p in range(lo, hi + 1) if (coding_end - p + 1) % 3 == 0]
    else:
        coding_start = s + 3
        lo, hi = max(coding_start, e - _WINDOW), min(len(seq), e + _WINDOW)
        cands = [p for p in range(lo, hi + 1) if (p - coding_start + 1) % 3 == 0]
    for p in cands:
        if st == "+":
            codon = seq[p - 1:p + 2].upper()
            if codon not in ("ATG", "GTG", "TTG"):
                continue
            prot = translate(seq, p, e, "+")
            coords = (p, e, "+")
        else:
            from Bio.Seq import Seq
            codon = str(Seq(seq[p - 3:p]).reverse_complement()).upper()
            if codon not in ("ATG", "GTG", "TTG"):
                continue
            prot = translate(seq, s, p, "-")
            coords = (s, p, "-")
        if len(prot) < 20:
            continue
        try:
            score = _ALIGNER.score(prot, subject)
        except Exception:
            continue
        if score + (1.0 if codon == "ATG" else 0.0) > best[1]:
            best = (coords, score + (1.0 if codon == "ATG" else 0.0))
    return best[0] if best[0] else (s, e, st)


def phase2(genome):
    seq = _SEQS.get(genome)
    if not seq:
        return None
    orfs = _ORFS_BY_GENOME.get(genome, [])
    base = [(o["s"], o["e"], o["st"]) for o in orfs]
    corr = []
    for o in orfs:
        hit = _HITS.get(o["pid"])
        sub = _REFSEQ.get(hit[0]) if hit else None
        s, e, st = correct_one(genome, o, sub) if sub else (o["s"], o["e"], o["st"])
        corr.append((s, e, st))
    ex0, r0, l0, fp0 = metrics(_GOLD[genome], base)
    ex1, r1, l1, fp1 = metrics(_GOLD[genome], corr)
    return {"genome": genome, "family": _FAM.get(genome, ""),
            "n_gold": len(_GOLD[genome]),
            "base_exact": ex0, "base_recall90": r0, "base_locus": l0, "base_fp": fp0,
            "corr_exact": ex1, "corr_recall90": r1, "corr_locus": l1, "corr_fp": fp1,
            "changed": sum(1 for a, b in zip(base, corr) if a != b),
            "n_pred": len(base)}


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
    return ex, r90, loc, 0


_ORFS_BY_GENOME = {}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=16)
    ap.add_argument("--window", type=int, default=180)
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()
    global _SEQS, _GOLD, _FAM, _REFSEQ, _WINDOW

    _WINDOW = args.window
    _SEQS = load_fasta(GENOMES)
    _REFSEQ = load_fasta(REFPROT)
    gold = collections.defaultdict(list)
    fam = {}
    for r in csv.DictReader(open(CDS, encoding="utf-8"), delimiter="\t"):
        if r.get("in_42fam") != "1":
            continue
        gold[r["genome"]].append((int(r["start"]), int(r["end"]), r["strand"]))
        fam[r["genome"]] = r["family"]
    _GOLD = dict(gold)
    _FAM = fam
    genomes = sorted(g for g in _GOLD if g in _SEQS)
    if args.limit:
        genomes = genomes[:args.limit]
    print(f"genomes {len(genomes)}  gold CDS {sum(len(_GOLD[g]) for g in genomes)}")

    # phase 1: ORF 调用（并行）
    os.environ["ORF_WINDOW"] = str(args.window)
    os.environ.pop("ORF_ORFS", None)
    os.environ.pop("ORF_HITS", None)
    with Pool(args.workers, initializer=init_worker) as pool:
        res = [r for r in pool.imap_unordered(phase1, genomes, chunksize=10) if r]
    for r in res:
        _ORFS_BY_GENOME[r["genome"]] = r["orfs"]
    n_orfs = sum(len(v) for v in _ORFS_BY_GENOME.values())
    print(f"ORFs {n_orfs}")

    # DIAMOND 批量
    faa = os.path.join(HERE, "_all_orfs.faa")
    tab = os.path.join(HERE, "_all_orfs.tsv")
    with open(faa, "w", encoding="utf-8") as fh:
        for g, orfs in _ORFS_BY_GENOME.items():
            for o in orfs:
                if o["prot"]:
                    fh.write(f">{o['pid']}\n{o['prot']}\n")
    import subprocess
    subprocess.run([DIAMOND, "blastp", "-q", faa, "-d", REFDB, "-o", tab,
                    "--outfmt", "6", "qseqid", "sseqid", "bitscore",
                    "--evalue", "1e-5", "--max-target-seqs", "1",
                    "--threads", str(args.workers)], check=True)
    hits = {}
    for line in open(tab, errors="ignore"):
        f = line.rstrip().split("\t")
        if len(f) >= 3:
            if f[0] not in hits or float(f[2]) > hits[f[0]][1]:
                hits[f[0]] = (f[1], float(f[2]))
    print(f"ORFs with reference hit {len(hits)}")
    orfs_pkl = os.path.join(HERE, "_all_orfs.pkl")
    hits_pkl = os.path.join(HERE, "_all_hits.pkl")
    pickle.dump(_ORFS_BY_GENOME, open(orfs_pkl, "wb"))
    pickle.dump(hits, open(hits_pkl, "wb"))
    os.environ["ORF_ORFS"] = orfs_pkl
    os.environ["ORF_HITS"] = hits_pkl

    # phase 2: 起点纠正（并行）
    with Pool(args.workers, initializer=init_worker) as pool:
        rows = [r for r in pool.imap_unordered(phase2, genomes, chunksize=10) if r]

    rows.sort(key=lambda r: (r["family"], r["genome"]))
    fields = ["genome", "family", "n_gold", "n_pred", "changed",
              "base_exact", "base_recall90", "base_locus",
              "corr_exact", "corr_recall90", "corr_locus"]
    with open(os.path.join(HERE, "ALL_START_CORRECTION.tsv"), "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=fields, delimiter="\t", extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)

    n = sum(r["n_gold"] for r in rows)
    def s(k): return sum(r[k] for r in rows)
    by = collections.defaultdict(list)
    for r in rows:
        by[r["family"]].append(r)
    md = ["# 全库起点纠正", "",
          f"基因组 {len(rows)}；GenBank CDS {n}；纠正窗口 ±{args.window} nt；"
          f"有参考命中的 ORF {len(hits)}/{n_orfs}。", "",
          "## 总体", "",
          "| 指标 | 基线（rv open） | 起点纠正后 | 变化 |", "|---|---:|---:|---:|",
          f"| exact | {s('base_exact')/n:.1%} | {s('corr_exact')/n:.1%} | "
          f"+{100*(s('corr_exact')-s('base_exact'))/n:.1f}pp |",
          f"| recall90 | {s('base_recall90')/n:.1%} | {s('corr_recall90')/n:.1%} | "
          f"+{100*(s('corr_recall90')-s('base_recall90'))/n:.1f}pp |",
          f"| locus | {s('base_locus')/n:.1%} | {s('corr_locus')/n:.1%} | "
          f"+{100*(s('corr_locus')-s('base_locus'))/n:.1f}pp |",
          f"| 起点被改动 | — | {s('changed')} 个 ORF | — |", "",
          "## 按科（按 exact 提升排序）", "",
          "| 科 | 基因组 | CDS | 基线 exact | 纠正后 exact | Δpp | 基线 locus | 纠正后 locus |",
          "|---|---:|---:|---:|---:|---:|---:|---:|"]
    fam_rows = []
    for f, rs in by.items():
        nn = sum(r["n_gold"] for r in rs)
        if nn < 50:
            continue
        be = sum(r["base_exact"] for r in rs) / nn
        ce = sum(r["corr_exact"] for r in rs) / nn
        bl = sum(r["base_locus"] for r in rs) / nn
        cl = sum(r["corr_locus"] for r in rs) / nn
        fam_rows.append((ce - be, f, len(rs), nn, be, ce, bl, cl))
    for d, f, ng, nn, be, ce, bl, cl in sorted(fam_rows, reverse=True):
        md.append(f"| {f} | {ng} | {nn} | {be:.1%} | {ce:.1%} | {100*d:+.1f} | {bl:.1%} | {cl:.1%} |")
    md += ["", "## 读法", "",
           "- 起点纠正只改起点、不改终点；只对“有参考蛋白命中”的 ORF 生效。",
           "- exact 提升集中在边界差异大的科（多聚蛋白/短基因）；locus 基本不变（位点没动）。",
           "- 仍有差距的 ORF 分为：无参考命中（无法纠正）、参考本身边界不同、或起点不在 ±窗口内。"]
    with open(os.path.join(HERE, "ALL_START_CORRECTION.md"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(md) + "\n")
    print("\n".join(md[5:12]))
    print("->", os.path.join(HERE, "ALL_START_CORRECTION.tsv"))


if __name__ == "__main__":
    main()
