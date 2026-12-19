#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""pv_product.py -- 产物层：读通 / −1 移码融合蛋白。

为什么单独一层
--------------
同一条 CDS 在不同位置切换读框，**基因组坐标不变，蛋白不同**。把这些产物塞进
ORF 坐标表会破坏「一个 ORF = 一段连续编码区」的语义，GFF/EMBL 导出、区间索引、
重叠判定全部失效。所以单独出 `products.tsv`：

    product_id  orf_id  kind(orf|readthrough|frameshift)  shift_codon
    start end strand  aa_len  subject  coverage  protein_id

植物病毒里真实存在的两类：
1. **读通**（Tombusviridae、Virgaviridae）：终止密码子被抑制，继续翻译到下一个
   同框终止，产物比 ORF 长几十个 aa。
2. **−1 移码**（Solemoviridae polerovirus 的 P1-P2、potyvirus 的 P3N-PIPO）：
   在 P1 终止前的位置后退一个碱基，读框切换，融合出 RdRp。

判定不看基序，只看证据
----------------------
对所有候选位点构造产物，与参考蛋白做比对，取覆盖最好的那个。滑序基序
（如 GGGAAAC）只作为同分时的加分项——不同病毒的滑序差异很大，硬编码会漏。

用法
----
    python pv_product.py --fasta g.fa --orfs orfs.tsv --dmnd refprot.dmnd \\
        --ref-faa refprot.faa --out products.tsv [--faa products.faa]
"""
import argparse
import collections
import csv
import os
import sys

__all__ = ["orf_product", "readthrough_product", "frameshift_product",
           "detect_product", "translate_from"]

_STOPS = ("TAA", "TAG", "TGA")
_COMP = str.maketrans("ACGTUNacgtun", "TGCAANtgcaan")
_CODE = {
    "TTT": "F", "TTC": "F", "TTA": "L", "TTG": "L",
    "CTT": "L", "CTC": "L", "CTA": "L", "CTG": "L",
    "ATT": "I", "ATC": "I", "ATA": "I", "ATG": "M",
    "GTT": "V", "GTC": "V", "GTA": "V", "GTG": "V",
    "TCT": "S", "TCC": "S", "TCA": "S", "TCG": "S",
    "CCT": "P", "CCC": "P", "CCA": "P", "CCG": "P",
    "ACT": "T", "ACC": "T", "ACA": "T", "ACG": "T",
    "GCT": "A", "GCC": "A", "GCA": "A", "GCG": "A",
    "TAT": "Y", "TAC": "Y", "TAA": "*", "TAG": "*",
    "CAT": "H", "CAC": "H", "CAA": "Q", "CAG": "Q",
    "AAT": "N", "AAC": "N", "AAA": "K", "AAG": "K",
    "GAT": "D", "GAC": "D", "GAA": "E", "GAG": "E",
    "TGT": "C", "TGC": "C", "TGA": "*", "TGG": "W",
    "CGT": "R", "CGC": "R", "CGA": "R", "CGG": "R",
    "AGT": "S", "AGC": "S", "AGA": "R", "AGG": "R",
    "GGT": "G", "GGC": "G", "GGA": "G", "GGG": "G",
}
# 已知的 −1 滑序（polerovirus / enamovirus / potyvirus PIPO 附近）
SLIP_MOTIFS = ("GGGAAAC", "UUUAAAC", "TTTAAAC", "AAAAAAC", "GGAAAAA")


def revcomp(seq):
    return seq.translate(_COMP)[::-1]


def _oriented(seq, strand):
    return seq.upper() if strand == "+" else revcomp(seq.upper())


def translate_from(seq, pos, strand, limit=None):
    """从 1-based pos 起按同一读框翻译到终止密码子。

    返回 (protein, stop_first_base)；stop_first_base 是终止密码子首碱基的
    1-based 正向坐标（无终止则 None）。
    """
    s = _oriented(seq, strand)
    L = len(s)
    i = pos - 1
    aa = []
    while i + 2 < L:
        c = _CODE.get(s[i:i + 3], "X")
        if c == "*":
            stop = i + 1
            if strand == "-":
                stop = len(seq) - (i + 3) + 1
            return "".join(aa), stop
        aa.append(c)
        i += 3
        if limit and len(aa) >= limit:
            break
    return "".join(aa), None


def orf_product(seq, start, end, strand, wrap=False):
    """ORF 自身产物：start..end，结束于终止密码子。"""
    if wrap:
        L = len(seq)
        if strand == "+":
            sub = seq[start - 1:] + seq[:end]
        else:
            sub = revcomp(seq[:end] + seq[start - 1:])
        s2 = sub.upper()
    else:
        s2 = _oriented(seq[start - 1:end], "+" if strand == "+" else "-")
    aa = []
    for i in range(0, len(s2) - 2, 3):
        c = _CODE.get(s2[i:i + 3], "X")
        if c == "*":
            break
        aa.append(c)
    return "".join(aa)


def _oriented_region(seq, start, end, strand):
    """统一到"正向读"的坐标：负链先反向互补，再按 1-based 区间返回。"""
    if strand == "+":
        return seq.upper(), start, end
    L = len(seq)
    rc = revcomp(seq.upper())
    return rc, L - end + 1, L - start + 1


_READTHROUGH_AA = {"TGA": "W", "TAG": "Q", "TAA": "Q"}


def readthrough_product(seq, start, end, strand, max_extra=3000):
    """读通：终止密码子被解成氨基酸，继续翻译到下一个同框终止。

    两个必须注意的点：
    1. 锚定 **ORF 自己的第一个同框终止**，不能用注释的 end——读通 CDS 的 end
       是融合后的终点（polerovirus CP 的 end 在 5504，真实内部终止在 4101）。
    2. 终止密码子要**解成氨基酸**（TGA->W、TAG/TAA->Q），不是跳过；跳过会让
       连接处后面的残基全部错位。
    """
    o, s, e = _oriented_region(seq, start, end, strand)
    base = orf_product(o, s, e, "+")
    q = s + 3 * len(base)                # 第一个同框终止密码子的首碱基
    stop_codon = o[q - 1:q + 2]
    if stop_codon not in _READTHROUGH_AA:
        return base, None
    ext, stop = translate_from(o, q + 3, "+", limit=max_extra)
    if not ext:
        return base, None
    return base + _READTHROUGH_AA[stop_codon] + ext, stop


def frameshift_product(seq, start, end, strand, shift_codon, shift=-1):
    """在 shift_codon 个密码子之后切换读框。

    shift=-1：下一密码子后退 1 nt（polerovirus P1-P2 等）
    shift=+1：下一密码子前进 1 nt
    返回 (protein, 正向坐标下的切换位点)。
    """
    if shift_codon < 1 or shift not in (-1, 1):
        return "", None
    o, s, e = _oriented_region(seq, start, end, strand)
    last = s + 3 * shift_codon - 1        # 第 k 个密码子的末碱基
    q = last if shift < 0 else last + 2   # 新读框第一个密码子的首碱基
    if q < s + 3 or q + 2 > len(o):
        return "", None
    nterm = orf_product(o, s, last, "+")
    cterm, _ = translate_from(o, q, "+", limit=3000)
    L = len(seq)
    site = q if strand == "+" else L - q + 1
    return nterm + cterm, site


_ALIGN = None
_ALPHABET = set("ARNDCQEGHILKMFPSTWYVBZX*")


def _clean(prot):
    """BLOSUM62 字母表外的残基（U=硒代半胱氨酸、O、J…）替换成 X，否则比对报错。"""
    if not prot:
        return ""
    return "".join(c if c in _ALPHABET else "X" for c in prot.upper())


def _aligner():
    global _ALIGN
    if _ALIGN is None:
        from Bio.Align import PairwiseAligner, substitution_matrices
        a = PairwiseAligner()
        a.mode = "local"
        a.substitution_matrix = substitution_matrices.load("BLOSUM62")
        a.open_gap_score = -11
        a.extend_gap_score = -1
        _ALIGN = a
    return _ALIGN


def _score_fast(prot, ref):
    """只打分不回溯——搜索阶段用，比 align() 快一个量级。"""
    if not prot or not ref:
        return 0.0
    try:
        return float(_aligner().score(_clean(prot), _clean(ref)))
    except Exception:
        return 0.0


def _coverage(prot, ref):
    if not prot or not ref:
        return 0.0
    try:
        aln = _aligner().align(_clean(prot), _clean(ref))[0]
    except Exception:
        return 0.0
    span = aln.aligned[1][-1][1] - aln.aligned[1][0][0]
    return span / max(1, len(ref))


# ---------------------------------------------------------------- 多次移码（递归扩展）
def _seg_translate(o, a, b):
    aa = []
    for i in range(a - 1, b - 2, 3):
        c = _CODE.get(o[i:i + 3], "X")
        if c == "*":
            break
        aa.append(c)
    return "".join(aa)


def build_events(o, start, events):
    """按 [(本段密码子数, ±1), ...] 拼接产物，返回 (protein, 每段 aa 长度, 末段起点)。"""
    aa, lens, pos = [], [], start
    for (n, sh) in events:
        seg_end = pos + 3 * n - 1
        p = _seg_translate(o, pos, seg_end)
        aa.append(p)
        lens.append(len(p))
        pos = seg_end if sh < 0 else seg_end + 2
    rest, _ = translate_from(o, pos, "+", limit=3000)
    aa.append(rest)
    lens.append(len(rest))
    return "".join(aa), lens, pos


def _aligned_end(prot, ref):
    if not prot or not ref:
        return 0
    try:
        aln = _aligner().align(_clean(prot), _clean(ref))[0]
    except Exception:
        return 0
    return int(aln.aligned[0][-1][1])


def multi_frameshift_product(seq, start, end, strand, ref, max_events=3,
                             window=24, min_gain=0.05):
    """自动决定切几次框：先找单点最优，再在断点处递归续切。

    每次只在上一次遗留的断点附近找新的切点（±window 个密码子），
    所以任意次数也不需要全空间搜索。
    """
    o, s, e = _oriented_region(seq, start, end, strand)
    base = orf_product(o, s, e, "+")
    best_prot, best_ev = base, []
    best_sc = _score_fast(base, ref)
    best_cov = _coverage(base, ref)

    # 第一跳：单点（等价于 detect_product 的 frameshift 分支）
    n_codons = max(1, len(base))
    for shift in (-1, 1):
        for k in range(max(1, n_codons - 160), n_codons + 1):
            p = build_events(o, s, [(k, shift)])[0]
            if len(p) <= len(base):
                continue
            sc = _score_fast(p, ref)
            if sc > best_sc:
                best_prot, best_ev, best_sc = p, [(k, shift)], sc
                best_cov = _coverage(p, ref)

    # 后续：在断点处续切
    for _ in range(max_events - 1):
        if best_cov >= 0.95 or not best_ev:
            break
        d = _aligned_end(best_prot, ref)
        _, lens, _ = build_events(o, s, best_ev)
        off = sum(lens[:-1])
        if d <= off:
            break
        k0 = d - off
        improved = False
        for shift in (-1, 1):
            for k in range(max(1, k0 - window), k0 + window + 1):
                ev = best_ev + [(k, shift)]
                p, _, _ = build_events(o, s, ev)
                if len(p) <= len(best_prot):
                    continue
                sc = _score_fast(p, ref)
                if sc <= best_sc:
                    continue
                cov = _coverage(p, ref)
                if cov - best_cov < min_gain:
                    continue
                best_prot, best_ev, best_sc, best_cov = p, ev, sc, cov
                improved = True
                break
            if improved:
                break
        if not improved:
            break
    return best_prot, best_ev, best_sc, best_cov


def detect_product(seq, start, end, strand, ref, window=160, min_gain=0.05,
                   multi=False, max_events=3):
    """在 ORF / 读通 / −1移码 里选与参考最匹配的产物。

    搜索用快速打分（aligner.score），选定后再算一次覆盖率做门槛。
    window：在 ORF 末尾多少个密码子内搜索移码位点（P1-P2 的位点就在 P1 尾部）。
    """
    base = orf_product(seq, start, end, strand)
    best = {"kind": "orf", "protein": base, "score": _score_fast(base, ref),
            "cov": 0.0, "shift": 0, "shift_type": 0}

    rt, _ = readthrough_product(seq, start, end, strand)
    if rt and len(rt) > len(base):
        sc = _score_fast(rt, ref)
        if sc > best["score"]:
            best = {"kind": "readthrough", "protein": rt, "score": sc,
                    "cov": 0.0, "shift": 0, "shift_type": 0}

    # 移码位点必然在**自身终止密码子之前**：融合产物的 end 可能是融合后的终点，
    # 用它算窗口会完全错过真实位点（polerovirus P1-P2 就栽在这里）。
    n_codons = max(1, len(base))
    lo = max(1, n_codons - window)
    for shift in (-1, 1):
        for k in range(lo, n_codons + 1):
            prot, site = frameshift_product(seq, start, end, strand, k, shift)
            if not prot or len(prot) <= len(base):
                continue
            sc = _score_fast(prot, ref)
            if sc > best["score"]:
                best = {"kind": "frameshift", "protein": prot, "score": sc,
                        "cov": 0.0, "shift": k, "shift_type": shift, "site": site}

    best["cov"] = _coverage(best["protein"], ref)
    if best["kind"] != "orf":
        base_cov = _coverage(base, ref)
        if best["cov"] - base_cov < min_gain:
            best = {"kind": "orf", "protein": base,
                    "score": _score_fast(base, ref), "cov": base_cov,
                    "shift": 0, "shift_type": 0}

    # 单点解释不了 → 自动决定要切几次框（递归续切）
    if multi and best["cov"] < 0.95:
        p2, ev2, sc2, cov2 = multi_frameshift_product(
            seq, start, end, strand, ref, max_events=max_events)
        if ev2 and cov2 > best["cov"] + 0.02 and sc2 > best["score"]:
            best = {"kind": "frameshift_multi" if len(ev2) > 1 else "frameshift",
                    "protein": p2, "score": sc2, "cov": cov2,
                    "shift": ev2[-1][0], "shift_type": ev2[-1][1],
                    "events": ev2}
    return best


def main(argv=None):
    ap = argparse.ArgumentParser(description="产物层：读通 / −1 移码")
    ap.add_argument("--fasta", required=True)
    ap.add_argument("--orfs", required=True, help="pv_orf / orf_refine 的 ORF 表")
    ap.add_argument("--hits", default="",
                    help="ORF->参考蛋白 的 TSV（orf_id, subject）；不给则用 --ref-faa+--dmnd 现场跑")
    ap.add_argument("--ref-faa", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--faa", default="")
    ap.add_argument("--window", type=int, default=160)
    ap.add_argument("--multi", action="store_true",
                    help="自动判定多次移码（递归续切，慢约 2 倍）")
    ap.add_argument("--min-gain", type=float, default=0.05)
    args = ap.parse_args(argv)

    from pv_orf import _read_fasta
    genomes = _read_fasta(args.fasta)
    refseq = _read_fasta(args.ref_faa)
    orfs = list(csv.DictReader(open(args.orfs, encoding="utf-8"), delimiter="\t"))
    subj = {}
    if args.hits:
        for r in csv.DictReader(open(args.hits, encoding="utf-8"), delimiter="\t"):
            subj[r["orf_id"]] = r["subject"]
    else:
        for r in orfs:
            if r.get("subject"):
                subj[r["orf_id"]] = r["subject"]

    rows = []
    faa = open(args.faa, "w", encoding="utf-8") if args.faa else None
    for r in orfs:
        g = r["genome"]
        seq = genomes.get(g)
        if not seq:
            continue
        s, e, st = int(r["start"]), int(r["end"]), r["strand"]
        ref = refseq.get(subj.get(r["orf_id"], ""), "")
        base = orf_product(seq, s, e, st)
        best = detect_product(seq, s, e, st, ref, args.window, args.min_gain,
                              multi=args.multi) if ref \
            else {"kind": "orf", "protein": base, "score": 0.0, "cov": 0.0, "shift": 0}
        pid = "%s|%s" % (r["orf_id"], best["kind"])
        rows.append({"product_id": pid, "orf_id": r["orf_id"], "genome": g,
                     "kind": best["kind"], "shift_codon": best["shift"],
                     "shift_type": best.get("shift_type", 0),
                     "start": s, "end": e, "strand": st,
                     "aa_len": len(best["protein"]), "subject": subj.get(r["orf_id"], ""),
                     "ref_cov": "%.3f" % best["cov"], "score": "%.1f" % best["score"]})
        if faa:
            faa.write(">%s\n%s\n" % (pid, best["protein"]))

    fields = ["product_id", "orf_id", "genome", "kind", "shift_codon",
              "shift_type", "start",
              "end", "strand", "aa_len", "subject", "ref_cov", "score"]
    with open(args.out, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=fields, delimiter="\t")
        w.writeheader()
        w.writerows(rows)
    if faa:
        faa.close()
    kinds = collections.Counter(r["kind"] for r in rows)
    print("pv_product: %d ORFs -> %s" % (len(rows), dict(kinds)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
