#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""pv_orf.py -- 植物病毒专用 ORF 调用器。

为什么不用通用基因调用器
------------------------
植物病毒基因组的四个特征让通用 DP 调用器系统性失效：

1. **嵌套/重叠基因**（AC1/AC4、AC2/AC3、P1/P2）。Prodigal 的一条最优路径
   结构上无法同时输出互相包含的两条基因。全库 20,631 条 CDS 里 24.5% 属于此类。
2. **高编码密度 + 短基因**。一个 2.7 kb 的双生病毒有 6–9 个基因，30–100 aa
   的基因是常态，通用阈值（min 90–100 aa）会直接丢。
3. **环状基因组**（Geminiviridae、Nanoviridae、Caulimoviridae 部分）。跨原点
   的基因在单条线性序列上被切成两段。
4. **替代起始 / 读通 / −1 移码**（CTG、ATA 起始；Tombusviridae 读通；
   Solemoviridae P1-P2 移码）。这些产物不是标准 ORF。

本工具的顺序是：**先枚举、再用同源证据选**。不做 DP，所以能输出嵌套基因；
证据来自参考蛋白，所以不会像开放式枚举那样爆出 5 倍假 ORF。

流程
----
    枚举（6 框 / ±环状） → DIAMOND 取证据 → 阈值过滤 → 家族感知去冗
      → 同源起点纠正 → （可选）读通扩展

坐标口径
--------
1-based，`end` **不含**终止密码子，start < end。

用法
----
    python pv_orf.py --fasta g.fa --dmnd refprot.dmnd --ref-faa refprot.faa \\
        --out orfs.tsv --circular auto --threads 16

    # 作为库
    from pv_orf import PvConfig, call_orfs
"""
import argparse
import collections
import csv
import os
import subprocess
import sys
import tempfile

__all__ = ["PvConfig", "call_orfs", "enumerate_orfs", "translate_orf", "revcomp"]

STOPS = ("TAA", "TAG", "TGA")
STANDARD_STARTS = ("ATG", "GTG", "TTG")
# 植物病毒注释里真实出现过的替代起始（需同源证据支持才收）
EXTRA_STARTS = ("CTG", "ATA", "ATT", "ATC", "ACG")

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

_ALIGN = None


# ------------------------------------------------------------------ 序列
def revcomp(seq):
    return seq.translate(_COMP)[::-1]


def translate_orf(seq, start, end, strand, stop_at_stop=True, wrap=False):
    """wrap=True 表示跨原点：正向区间是 [start..L] + [1..end]。"""
    L = len(seq)
    if wrap:
        if strand == "+":
            sub = seq[start - 1:] + seq[:end]
        else:
            sub = revcomp(seq[:end] + seq[start - 1:])
    else:
        sub = seq[start - 1:end]
        if strand == "-":
            sub = revcomp(sub)
    aa = []
    for i in range(0, len(sub) - 2, 3):
        c = _CODE.get(sub[i:i + 3].upper(), "X")
        if c == "*" and stop_at_stop:
            break
        aa.append(c)
    return "".join(aa)


def _scan(seq, starts, min_aa, strand, offset=0, limit=None):
    """单链 3 框扫描。offset/limit 用于环状基因组的原点跨越扫描。"""
    out = []
    s2 = seq.upper() if strand == "+" else revcomp(seq.upper())
    L2 = len(s2)
    if limit is not None:
        s2 = s2[offset:offset + limit]
    n = len(s2)
    for frame in range(3):
        live = []
        for i in range(frame, n - 2, 3):
            codon = s2[i:i + 3]
            if codon in starts:
                live.append(i)
            elif codon in STOPS:
                for a0 in live:
                    if (i - a0) // 3 < min_aa:
                        continue
                    a, b = a0 + 1 + offset, i + offset
                    if strand == "+":
                        out.append((a, b, "+"))
                    else:
                        out.append((L2 - (i + offset) + 1, L2 - (a0 + offset), "-"))
                live = []
    return out


def enumerate_orfs(seq, starts=STANDARD_STARTS, min_aa=30, circular=False):
    """枚举全部完整 ORF。

    circular=True 时把序列首尾各接一段再扫，保留真正跨原点的 ORF
    （长度不超过基因组），坐标折回 1..L。
    """
    starts = {s.upper() for s in starts}
    L = len(seq)
    out = set(_scan(seq, starts, min_aa, "+"))
    out.update(_scan(seq, starts, min_aa, "-"))
    if circular and L > 200:
        pad = min(L, 3000)               # 原点两侧各看 3 kb 足够覆盖跨原点基因
        ext = seq[-pad:] + seq + seq[:pad]
        a, b = pad + 1, pad + L          # 原基因组在 ext 中的区间（1-based）
        for (s, e, st) in _scan(ext, starts, min_aa, "+") + _scan(ext, starts, min_aa, "-"):
            if e < a or s > b:
                continue
            if s >= a and e <= b:
                continue                 # 完全落在本体内，已扫到
            if e - s + 1 > L:
                continue                 # 绕了两圈，不是单个基因
            # 折回 1..L；e2 <= s2 表示跨原点（join 语义，长度 = L-s2+1+e2）
            s2 = (s - a) % L + 1
            e2 = (e - a) % L + 1
            out.add((s2, e2, st))
    return sorted(out)


# ------------------------------------------------------------------ 配置
class PvConfig(object):
    def __init__(self, refseq=None, dmnd=None, diamond_bin="diamond",
                 threads=8, evalue=1e-5, min_aa=30, max_nt=20000,
                 min_ident=40.0, min_qcov=0.7, min_len_ratio=0.85,
                 window=180, circular="auto", alt_starts=True,
                 readthrough=False, workdir=None, log=print,
                 min_cover=0.8):
        self.refseq = refseq or {}
        self.dmnd = dmnd
        self.diamond_bin = diamond_bin
        self.threads = threads
        self.evalue = evalue
        self.min_aa = min_aa
        self.max_nt = max_nt
        self.min_ident = min_ident
        self.min_qcov = min_qcov
        self.min_len_ratio = min_len_ratio
        self.window = window
        self.circular = circular
        self.alt_starts = alt_starts
        self.readthrough = readthrough
        self.workdir = workdir or tempfile.mkdtemp(prefix="pvorf_")
        os.makedirs(self.workdir, exist_ok=True)
        self.log = log
        self.min_cover = min_cover


# ------------------------------------------------------------------ DIAMOND
def _run_diamond(cfg, faa, out_tsv, chunk=80000):
    fq = os.path.join(cfg.workdir, "_chunk.faa")
    fo = os.path.join(cfg.workdir, "_chunk.tsv")
    hits = {}
    open(out_tsv, "w").close()

    def run_chunk():
        cmd = [cfg.diamond_bin, "blastp", "-q", fq, "-d", cfg.dmnd, "-o", fo,
               "--outfmt", "6", "qseqid", "sseqid", "pident", "length",
               "qlen", "slen", "evalue", "bitscore",
               "--evalue", "%.1e" % cfg.evalue,
               "--max-target-seqs", "1",
               "--threads", str(cfg.threads), "--quiet"]
        subprocess.run(cmd, check=True)
        with open(fo, encoding="utf-8", errors="replace") as fh, \
                open(out_tsv, "a", encoding="utf-8") as add:
            for line in fh:
                add.write(line)
                f = line.rstrip().split("\t")
                if len(f) < 8:
                    continue
                rec = {"sseqid": f[1], "pident": float(f[2]), "aln": int(f[3]),
                       "qcov": int(f[3]) / max(1, int(f[4])),
                       "len_ratio": int(f[4]) / max(1, int(f[5])),
                       "evalue": float(f[6]), "bitscore": float(f[7])}
                cur = hits.get(f[0])
                if cur is None or rec["bitscore"] > cur["bitscore"]:
                    hits[f[0]] = rec
        try:
            os.remove(fo)
        except OSError:
            pass

    with open(faa, encoding="utf-8") as src:
        cq = open(fq, "w", encoding="utf-8")
        n = 0
        for line in src:
            if line.startswith(">"):
                if n >= chunk:
                    cq.close()
                    run_chunk()
                    cq = open(fq, "w", encoding="utf-8")
                    n = 0
                n += 1
            cq.write(line)
        cq.close()
        if n:
            run_chunk()
    return hits


# ------------------------------------------------------------------ 工具
def _cov(inner, outer):
    ov = max(0, min(inner[1], outer[1]) - max(inner[0], outer[0]) + 1)
    return ov / max(1, inner[1] - inner[0] + 1)


def _oid(g, s, e, st):
    return "%s_%s_%d_%d" % (g, st, s, e)


def _aligner():
    global _ALIGN
    if _ALIGN is None:
        from Bio.Align import PairwiseAligner, substitution_matrices
        a = PairwiseAligner()
        a.mode = "global"
        a.substitution_matrix = substitution_matrices.load("BLOSUM62")
        a.open_gap_score = -11
        a.extend_gap_score = -1
        _ALIGN = a
    return _ALIGN


# ------------------------------------------------------------------ 主流程
def call_orfs(genome_id, seq, cfg):
    """对单条基因组调用 ORF，返回记录列表。"""
    L = len(seq)
    if L > cfg.max_nt:
        cfg.log("pv_orf: %s length %d > max_nt %d, 跳过环状扫描"
                % (genome_id, L, cfg.max_nt))
        circular = False
    else:
        circular = (cfg.circular is True) or (cfg.circular == "auto" and L <= cfg.max_nt)

    starts = STANDARD_STARTS + (EXTRA_STARTS if cfg.alt_starts else ())
    cands = enumerate_orfs(seq, starts, cfg.min_aa, circular)
    if not cands:
        return []

    faa = os.path.join(cfg.workdir, "%s.cand.faa" % genome_id)
    with open(faa, "w", encoding="utf-8") as fh:
        for (s, e, st) in cands:
            p = translate_orf(seq, s, e, st)
            if len(p) >= cfg.min_aa:
                fh.write(">%s\n%s\n" % (_oid(genome_id, s, e, st), p))
    hits = _run_diamond(cfg, faa, faa.replace(".faa", ".tsv"))

    # 证据过滤
    keep = []
    for (s, e, st) in cands:
        h = hits.get(_oid(genome_id, s, e, st))
        if not h:
            continue
        if (h["pident"] < cfg.min_ident or h["qcov"] < cfg.min_qcov
                or h["len_ratio"] < cfg.min_len_ratio):
            continue
        keep.append({"start": s, "end": e, "strand": st, "hit": h,
                     "wrap": e <= s})

    # 家族感知去冗：同一参考蛋白只留证据最强的一条；不同蛋白允许嵌套
    by_subj = collections.defaultdict(list)
    for c in keep:
        by_subj[c["hit"]["sseqid"]].append(c)
    chosen = []
    for subj, group in by_subj.items():
        group.sort(key=lambda c: (-c["hit"]["bitscore"],
                                  -(c["end"] - c["start"] + 1)))
        picked = []
        for c in group:
            if c["wrap"]:
                picked.append(c)
                continue
            if any(not p["wrap"] and c["strand"] == p["strand"] and
                   (_cov((c["start"], c["end"]), (p["start"], p["end"])) >= cfg.min_cover
                    or _cov((p["start"], p["end"]), (c["start"], c["end"])) >= cfg.min_cover)
                   for p in picked):
                continue
            picked.append(c)
        chosen.extend(picked)

    # 起点纠正（跨原点基因不纠正：坐标不是单区间）
    for c in chosen:
        if c["wrap"]:
            continue
        c["start"], c["end"] = _correct(seq, c["start"], c["end"], c["strand"],
                                        cfg.refseq.get(c["hit"]["sseqid"]), cfg.window)

    # 读通扩展（可选）
    if cfg.readthrough:
        for c in chosen:
            c["end"] = _readthrough(seq, c, cfg)

    out = []
    for c in sorted(chosen, key=lambda x: (x["start"], x["strand"])):
        s, e, st = c["start"], c["end"], c["strand"]
        nt = (L - s + 1 + e) if c["wrap"] else (e - s + 1)
        out.append({
            "orf_id": _oid(genome_id, s, e, st), "genome": genome_id,
            "strand": st, "start": s, "end": e, "wrap": int(c["wrap"]),
            "aa_len": nt // 3, "subject": c["hit"]["sseqid"],
            "pident": c["hit"]["pident"], "bitscore": c["hit"]["bitscore"],
        })
    return out


def _correct(seq, s, e, st, subj, window):
    if not subj:
        return s, e
    try:
        aln = _aligner()
    except Exception:
        return s, e
    if e - s + 1 < 60:
        return s, e
    best = (None, -1e18)
    if st == "+":
        lo, hi = max(1, s - window), min(e - 3, s + window)
        cands = [p for p in range(lo, hi + 1) if (e - p + 1) % 3 == 0]
    else:
        lo, hi = max(s + 3, e - window), min(len(seq), e + window)
        cands = [p for p in range(lo, hi + 1) if (p - s + 1) % 3 == 0]
    for p in cands:
        if st == "+":
            codon = seq[p - 1:p + 2].upper()
            if codon not in STANDARD_STARTS:
                continue
            prot, coord = translate_orf(seq, p, e, "+"), (p, e)
        else:
            codon = revcomp(seq[p - 3:p]).upper()
            if codon not in STANDARD_STARTS:
                continue
            prot, coord = translate_orf(seq, s, p, "-"), (s, p)
        if len(prot) < 20:
            continue
        try:
            sc = aln.score(prot, subj) + (1.0 if codon == "ATG" else 0.0)
        except Exception:
            continue
        if sc > best[1]:
            best = (coord, sc)
    return best[0] if best[0] else (s, e)


def _readthrough(seq, c, cfg):
    """终止密码子通读：若参考蛋白更长、且读通后比对更好，则把 end 推到下一个同框终止。"""
    s, e, st = c["start"], c["end"], c["strand"]
    subj = cfg.refseq.get(c["hit"]["sseqid"])
    if not subj:
        return e
    cur = translate_orf(seq, s, e, st)
    if len(cur) >= len(subj):
        return e

    L = len(seq)
    ext = None
    if st == "+":
        p = e + 1                      # 1-based 下一密码子首碱基
        while p + 2 <= L:
            if seq[p - 1:p + 2].upper() in STOPS:
                ext = p - 1
                break
            p += 3
    else:
        p = s - 3                      # 1-based，向低坐标方向
        while p >= 1:
            if revcomp(seq[p - 1:p + 2]).upper() in STOPS:
                ext = p + 2
                break
            p -= 3
    if ext is None:
        return e
    cand_end = ext if st == "+" else ext
    cand = translate_orf(seq, s, cand_end, st)
    try:
        if _aligner().score(cand, subj) > _aligner().score(cur, subj):
            return cand_end
    except Exception:
        pass
    return e


# ------------------------------------------------------------------ CLI
def _read_fasta(path):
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


def main(argv=None):
    ap = argparse.ArgumentParser(description="植物病毒专用 ORF 调用器")
    ap.add_argument("--fasta", required=True)
    ap.add_argument("--dmnd", required=True, help="参考蛋白 DIAMOND 库")
    ap.add_argument("--ref-faa", default="", help="参考蛋白 FASTA（起点纠正/读通）")
    ap.add_argument("--out", required=True)
    ap.add_argument("--diamond-bin", default="diamond")
    ap.add_argument("--workdir", default="")
    ap.add_argument("--threads", type=int, default=8)
    ap.add_argument("--min-aa", type=int, default=30)
    ap.add_argument("--min-ident", type=float, default=40.0)
    ap.add_argument("--min-qcov", type=float, default=0.7)
    ap.add_argument("--min-len-ratio", type=float, default=0.85)
    ap.add_argument("--window", type=int, default=180)
    ap.add_argument("--circular", choices=("auto", "on", "off"), default="auto")
    ap.add_argument("--no-alt-starts", action="store_true")
    ap.add_argument("--readthrough", action="store_true")
    args = ap.parse_args(argv)

    genomes = _read_fasta(args.fasta)
    refseq = _read_fasta(args.ref_faa) if args.ref_faa else {}
    cfg = PvConfig(refseq=refseq, dmnd=args.dmnd, diamond_bin=args.diamond_bin,
                   threads=args.threads, min_aa=args.min_aa,
                   min_ident=args.min_ident, min_qcov=args.min_qcov,
                   min_len_ratio=args.min_len_ratio, window=args.window,
                   circular={"auto": "auto", "on": True, "off": False}[args.circular],
                   alt_starts=not args.no_alt_starts,
                   readthrough=args.readthrough,
                   workdir=args.workdir or None)

    rows = []
    for g, seq in genomes.items():
        rows.extend(call_orfs(g, seq, cfg))
    with open(args.out, "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, delimiter="\t")
        w.writerow(["orf_id", "genome", "strand", "start", "end", "wrap",
                    "aa_len", "subject", "pident", "bitscore"])
        for r in rows:
            w.writerow([r["orf_id"], r["genome"], r["strand"], r["start"],
                        r["end"], r["wrap"], r["aa_len"], r["subject"],
                        "%.1f" % r["pident"], "%.1f" % r["bitscore"]])
    print("pv_orf: %d genomes -> %d ORFs -> %s" % (len(genomes), len(rows), args.out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
