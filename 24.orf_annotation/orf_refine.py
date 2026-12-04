#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""orf_refine.py -- ORF 证据补全 + 同源起点纠正（生产版）。

为什么需要
----------
1. **补全**：Prodigal/pyrodigal 用动态规划求一条最优基因路径，节点不能重复
   使用，**结构上无法同时输出互相包含的两条基因**。植物病毒里 AC1/AC4、
   AC2/AC3、P1/P2 这类嵌套极多。全库 20,631 条 CDS 里有 5,045 条（24.5%）
   本身是标准 ORF（ATG/GTG/TTG 起、终止密码子收、无内部终止），却从未被输出。
2. **起点纠正**：基因调用器的起点由 cscore+sscore 决定，不看同源性。面板实测
   起点错误率是终点的 3 倍（9.7% vs 3.1%）。起点错会改变蛋白 N 端，直接污染
   DIAMOND 的 qcov/identity/bitscore、属种阈值判定、HMM 域边界和成熟蛋白坐标。

本模块做且只做这两件事，全程不使用任何注释真值。

实测效果
--------
- 全库 7,319 基因组 / 20,631 CDS，pyrodigal-rv 基线：
  exact 55.6% -> 88.1%，recall90 77.1% -> 93.9%，locus 93.1% -> 98.9%
  （新增 9,034 条 ORF、纠正 7,612 个起点；validation/REFINE_FULL.md）
- 生产路径 orf_finder（orfipy 枚举）基线，150 基因组 / 718 CDS：
  exact 48.3% -> 82.9%，recall90 保持 98.3%
  （validation/PRODUCTION_BASELINE.md）
- 两条完全不同的调用器收敛到同一水平：边界质量主要由本模块决定，与调用器无关。

坐标口径
--------
与 `orf_finder.predict` 一致：**end 不含终止密码子**，start < end，1-based。
ORF id 是稳定标识符，纠正起点时**不改 id**（否则注释表、GFF、DIAMOND 命中全断链）。

依赖
----
必需：Python 3.8+；补全需要 DIAMOND 可执行文件与 .dmnd 库。
可选：Biopython（仅起点纠正的蛋白比对用；缺失时自动跳过纠正）。

独立用法
--------
    python orf_refine.py --fasta g.fa --dmnd refprot.dmnd --ref-faa refprot.faa \
        --out refined.tsv
"""
import argparse
import collections
import csv
import os
import subprocess
import sys
import tempfile

__all__ = ["RefineConfig", "refine", "complete", "correct_starts",
           "enumerate_orfs", "translate_orf", "revcomp"]

DEFAULT_STARTS = ("ATG", "GTG", "TTG")
STOPS = ("TAA", "TAG", "TGA")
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

_ALIGN_GLOBAL = None
_ALIGN_LOCAL = None


# ---------------------------------------------------------------- 序列基础
def revcomp(seq):
    return seq.translate(_COMP)[::-1]


def translate_orf(seq, start, end, strand, stop_at_stop=True):
    """翻译 1-based 闭区间 [start, end]（end 不含终止密码子；- 链自动反向互补）。"""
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


def enumerate_orfs(seq, starts=DEFAULT_STARTS, min_aa=30, both_strands=True):
    """枚举所有「起始密码子 -> 同框第一个终止密码子」的完整 ORF。

    同一终止密码子要回头枚举所有活跃起点——一个终止区可以有多条同框 ORF
    （嵌套的短基因、替代起点），只保留最近起点会丢掉绝大多数基因。

    返回 [(start, end, strand)]，1-based，end 不含终止密码子。
    """
    starts = {s.upper() for s in starts}
    strands = ("+", "-") if both_strands else ("+",)
    out = []
    L = len(seq)
    for strand in strands:
        s2 = seq.upper() if strand == "+" else revcomp(seq.upper())
        n = len(s2)
        for frame in range(3):
            live = []
            for i in range(frame, n - 2, 3):
                codon = s2[i:i + 3]
                if codon in starts:
                    live.append(i)
                elif codon in STOPS:
                    for a0 in live:
                        if (i - a0) // 3 >= min_aa:
                            a, b = a0 + 1, i
                            if strand == "+":
                                out.append((a, b, "+"))
                            else:
                                out.append((L - b + 1, L - a + 1, "-"))
                    live = []
    return out


# ---------------------------------------------------------------- 配置
class RefineConfig(object):
    """补全/纠正的参数。默认值即全库验证过的那一组。"""

    def __init__(self, refseq=None, dmnd=None, diamond_bin="diamond",
                 threads=8, evalue=1e-5, max_target_seqs=25,
                 min_ident=40.0, min_qcov=0.7, min_len_ratio=0.85,
                 min_aa=30, window=180, workdir=None, log=print,
                 dedupe_subject=False, protein_containment=False):
        self.refseq = refseq or {}
        self.dmnd = dmnd
        self.diamond_bin = diamond_bin
        self.threads = threads
        self.evalue = evalue
        self.max_target_seqs = max_target_seqs
        self.min_ident = min_ident
        self.min_qcov = min_qcov
        self.min_len_ratio = min_len_ratio
        self.min_aa = min_aa
        self.window = window
        self.workdir = workdir or tempfile.mkdtemp(prefix="orfref_")
        os.makedirs(self.workdir, exist_ok=True)
        self.log = log
        self.dedupe_subject = dedupe_subject
        self.protein_containment = protein_containment


def _orf_id(genome, start, end, strand):
    return "%s_%s_%d_%d" % (genome, strand, start, end)


# ---------------------------------------------------------------- DIAMOND
def _run_diamond(cfg, faa, out_tsv, chunk=80000):
    """流式分块跑 DIAMOND，返回 {qseqid: 最佳命中}。

    一次把几十万条 query 灌进去会把内存顶到十几 GB，必须分块。
    """
    fq = os.path.join(cfg.workdir, "_chunk.faa")
    fo = os.path.join(cfg.workdir, "_chunk.tsv")
    hits = {}

    def run_chunk():
        cmd = [cfg.diamond_bin, "blastp", "-q", fq, "-d", cfg.dmnd, "-o", fo,
               "--outfmt", "6", "qseqid", "sseqid", "pident", "length",
               "qlen", "slen", "evalue", "bitscore",
               "--evalue", "%.1e" % cfg.evalue,
               "--max-target-seqs", "1",
               "--threads", str(cfg.threads), "--quiet"]
        subprocess.run(cmd, check=True)
        for line in open(fo, encoding="utf-8", errors="replace"):
            f = line.rstrip().split("\t")
            if len(f) < 8:
                continue
            rec = {"sseqid": f[1], "pident": float(f[2]), "aln": int(f[3]),
                   "qcov": int(f[3]) / max(1, int(f[4])),
                   "scov": int(f[3]) / max(1, int(f[5])),
                   "evalue": float(f[6]), "bitscore": float(f[7]),
                   "len_ratio": int(f[4]) / max(1, int(f[5]))}
            cur = hits.get(f[0])
            if cur is None or rec["bitscore"] > cur["bitscore"]:
                hits[f[0]] = rec
        try:
            os.remove(fo)
        except OSError:
            pass

    with open(out_tsv, "w", encoding="utf-8") as out, \
            open(faa, encoding="utf-8") as src:
        out.write("")          # 建文件
        cq = open(fq, "w", encoding="utf-8")
        n = 0
        for line in src:
            if line.startswith(">"):
                # 必须在写新 header **之前**切换分块：否则块尾会留下一条
                # 只有 header、没有序列的记录，DIAMOND 直接报错退出。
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


# ---------------------------------------------------------------- 判定工具
def _covered(inner, outer):
    """inner 被 outer 覆盖的比例。"""
    ov = max(0, min(inner[1], outer[1]) - max(inner[0], outer[0]) + 1)
    return ov / max(1, inner[1] - inner[0] + 1)


def _protein_contained(seq, inner, outer, min_cov=0.9, min_id=0.9):
    """inner 的蛋白是否整段落在 outer 的蛋白里。

    多聚蛋白被切成多个成熟蛋白时，成熟蛋白坐标天然落在多聚蛋白内部；
    这类"候选"不是新基因，而是同一个基因的产物片段。
    """
    global _ALIGN_LOCAL
    pi = translate_orf(seq, inner[0], inner[1], inner[2])
    po = translate_orf(seq, outer[0], outer[1], outer[2])
    if not pi or not po or len(pi) > len(po) + 5:
        return False
    if po.find(pi) >= 0:
        return True
    try:
        if _ALIGN_LOCAL is None:
            from Bio.Align import PairwiseAligner, substitution_matrices
            a = PairwiseAligner()
            a.mode = "local"
            a.substitution_matrix = substitution_matrices.load("BLOSUM62")
            a.open_gap_score = -11
            a.extend_gap_score = -1
            _ALIGN_LOCAL = a
        aln = _ALIGN_LOCAL.align(pi, po)[0]
    except Exception:
        return False
    cov = aln.aligned[0][-1][1] - aln.aligned[0][0][0]
    if cov < min_cov * len(pi):
        return False
    idx = aln.indices
    return int((idx[0] == idx[1]).sum()) / max(1, cov) >= min_id


# ---------------------------------------------------------------- 补全
def complete(genomes, orfs, hits, cfg):
    """证据补全。返回 (新增 ORF 列表, {orf_id: 命中})。"""
    have = collections.defaultdict(list)
    for o in orfs:
        have[o["genome"]].append((int(o["start"]), int(o["end"]), o["strand"]))

    faa = os.path.join(cfg.workdir, "cand.faa")
    cand = {}
    with open(faa, "w", encoding="utf-8") as fh:
        for g, seq in genomes.items():
            existing = set(have.get(g, []))
            lst = []
            for (s, e, st) in enumerate_orfs(seq, min_aa=cfg.min_aa):
                if (s, e, st) in existing:
                    continue
                lst.append((s, e, st))
                fh.write(">%s\n%s\n" % (_orf_id(g, s, e, st),
                                        translate_orf(seq, s, e, st)))
            cand[g] = lst
    if not cand:
        return [], {}

    cand_hits = _run_diamond(cfg, faa, os.path.join(cfg.workdir, "cand.tsv"))

    base_hit = {}
    used_subj = set()
    for o in orfs:
        h = hits.get(o["orf_id"])
        if h:
            coord = (int(o["start"]), int(o["end"]), o["strand"])
            base_hit[coord] = h["sseqid"]
            used_subj.add(h["sseqid"])

    added, added_hits = [], {}
    for g, lst in cand.items():
        seq = genomes[g]
        ranked = []
        for coord in lst:
            h = cand_hits.get(_orf_id(g, coord[0], coord[1], coord[2]))
            if not h:
                continue
            if (h["pident"] < cfg.min_ident or h["qcov"] < cfg.min_qcov
                    or h["len_ratio"] < cfg.min_len_ratio):
                continue
            ranked.append((coord, h))
        ranked.sort(key=lambda x: -x[1]["bitscore"])

        kept = []
        for coord, h in ranked:
            if cfg.dedupe_subject and h["sseqid"] in used_subj:
                continue
            skip = False
            for ecoord in have.get(g, []):
                if ecoord[2] != coord[2]:
                    continue
                inner = _covered(coord, ecoord) >= 0.8
                outer = _covered(ecoord, coord) >= 0.8
                if not (inner or outer):
                    continue
                # 同读框且同参考蛋白 = 同一基因的起止变体
                if (coord[0] - ecoord[0]) % 3 == 0 and \
                        base_hit.get(ecoord) == h["sseqid"]:
                    skip = True
                    break
                # 同参考蛋白的包含关系 = 片段
                if base_hit.get(ecoord) == h["sseqid"]:
                    skip = True
                    break
                # 蛋白整段落在已有 ORF 里 = 多聚蛋白的切割产物。
                # 默认关闭：正确起点的候选蛋白天然是长 ORF 蛋白的后缀，
                # 开启会把"待纠正的正确起点"当片段全挡掉（实测 370->0）。
                if cfg.protein_containment and _protein_contained(seq, coord, ecoord):
                    skip = True
                    break
            if skip:
                continue
            for kcoord, ksubj in kept:
                if kcoord[2] == coord[2] and ksubj == h["sseqid"] and (
                        _covered(coord, kcoord) >= 0.8 or _covered(kcoord, coord) >= 0.8):
                    skip = True
                    break
            if skip:
                continue
            kept.append((coord, h["sseqid"]))
            used_subj.add(h["sseqid"])
            oid = _orf_id(g, coord[0], coord[1], coord[2])
            added.append({"orf_id": oid, "genome": g, "strand": coord[2],
                          "start": coord[0], "end": coord[1],
                          "length": (coord[1] - coord[0] + 1) // 3})
            added_hits[oid] = h

    cfg.log("orf_refine: candidates %d, added %d"
            % (sum(len(v) for v in cand.values()), len(added)))
    return added, added_hits


# ---------------------------------------------------------------- 起点纠正
def correct_starts(genomes, orfs, hits, cfg):
    """同源起点纠正：±window 内枚举同读框起始密码子，取与最佳参考比对得分最高者。"""
    if not cfg.refseq:
        return 0
    global _ALIGN_GLOBAL
    try:
        if _ALIGN_GLOBAL is None:
            from Bio.Align import PairwiseAligner, substitution_matrices
            a = PairwiseAligner()
            a.mode = "global"
            a.substitution_matrix = substitution_matrices.load("BLOSUM62")
            a.open_gap_score = -11
            a.extend_gap_score = -1
            _ALIGN_GLOBAL = a
    except Exception:
        cfg.log("orf_refine: Biopython missing, skip start correction")
        return 0

    n_changed = 0
    for o in orfs:
        h = hits.get(o["orf_id"])
        if not h:
            continue
        subj = cfg.refseq.get(h["sseqid"])
        seq = genomes.get(o["genome"])
        if not subj or not seq:
            continue
        s, e, st = int(o["start"]), int(o["end"]), o["strand"]
        if e - s + 1 < 60:
            continue

        if st == "+":
            lo = max(1, s - cfg.window)
            hi = min(e - 3, s + cfg.window)
            cands = [p for p in range(lo, hi + 1) if (e - p + 1) % 3 == 0]
        else:
            lo = max(s + 3, e - cfg.window)
            hi = min(len(seq), e + cfg.window)
            cands = [p for p in range(lo, hi + 1) if (p - s + 1) % 3 == 0]

        best = (None, -1e18)
        for p in cands:
            if st == "+":
                codon = seq[p - 1:p + 2].upper()
                if codon not in DEFAULT_STARTS:
                    continue
                prot = translate_orf(seq, p, e, "+")
                coord = (p, e, "+")
            else:
                codon = revcomp(seq[p - 3:p]).upper()
                if codon not in DEFAULT_STARTS:
                    continue
                prot = translate_orf(seq, s, p, "-")
                coord = (s, p, "-")
            if len(prot) < 20:
                continue
            try:
                sc = _ALIGN_GLOBAL.score(prot, subj) + (1.0 if codon == "ATG" else 0.0)
            except Exception:
                continue
            if sc > best[1]:
                best = (coord, sc)
        if best[0] and best[0] != (s, e, st):
            o["start"], o["end"] = best[0][0], best[0][1]
            o["length"] = (o["end"] - o["start"] + 1) // 3
            n_changed += 1

    if n_changed:
        cfg.log("orf_refine: start corrected %d ORFs" % n_changed)
    return n_changed


# ---------------------------------------------------------------- 入口
def refine(genomes, orfs, hits, cfg, complete_orfs=True, correct=True):
    """对一组 ORF 做补全 + 起点纠正。

    genomes: {genome_id: seq}
    orfs:    [{'orf_id','genome','strand','start','end','length'?}, ...]
             坐标是 orf_finder 口径（end 不含终止密码子）；字符串会被转 int。
    hits:    {orf_id: {'sseqid', 'pident', 'qcov', 'evalue', 'bitscore'}}
    返回 (orfs, hits, stats)。
    """
    stats = {"added": 0, "corrected": 0}
    for o in orfs:
        o["start"] = int(o["start"])
        o["end"] = int(o["end"])
        if not isinstance(o.get("length"), int):
            o["length"] = int(o.get("length") or 0)

    if complete_orfs and cfg.dmnd:
        added, added_hits = complete(genomes, orfs, hits, cfg)
        orfs = orfs + added
        hits = dict(hits)
        hits.update(added_hits)
        stats["added"] = len(added)
    if correct:
        stats["corrected"] = correct_starts(genomes, orfs, hits, cfg)
    return orfs, hits, stats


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


def _read_orf_tsv(path):
    out = []
    for r in csv.DictReader(open(path, encoding="utf-8"), delimiter="\t"):
        out.append({"orf_id": r["orf_id"], "genome": r["genome"],
                    "strand": r["strand"],
                    "start": int(r["start"]), "end": int(r["end"]),
                    "length": int(r.get("aa_len") or 0)})
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description="ORF 证据补全 + 同源起点纠正")
    ap.add_argument("--fasta", required=True, help="基因组 FASTA")
    ap.add_argument("--orf-tsv", default="", help="orf_finder 的 ORF 表；不给则从 FASTA 预测")
    ap.add_argument("--engine", choices=("rv", "orfipy", "builtin"), default="rv",
                    help="预测引擎：rv=pyrodigal-rv（默认）、orfipy、builtin")
    ap.add_argument("--dmnd", default="", help="参考蛋白 DIAMOND 库（补全需要）")
    ap.add_argument("--ref-faa", default="", help="参考蛋白 FASTA（起点纠正需要）")
    ap.add_argument("--diamond-bin", default="diamond")
    ap.add_argument("--out", required=True, help="输出 ORF 表（TSV）")
    ap.add_argument("--workdir", default="")
    ap.add_argument("--threads", type=int, default=8)
    ap.add_argument("--min-ident", type=float, default=40.0)
    ap.add_argument("--min-qcov", type=float, default=0.7)
    ap.add_argument("--min-len-ratio", type=float, default=0.85)
    ap.add_argument("--min-aa", type=int, default=30)
    ap.add_argument("--window", type=int, default=180)
    ap.add_argument("--no-complete", action="store_true")
    ap.add_argument("--no-correct", action="store_true")
    args = ap.parse_args(argv)

    genomes = _read_fasta(args.fasta)
    if args.orf_tsv:
        orfs = _read_orf_tsv(args.orf_tsv)
    elif args.engine in ("rv", "orfipy"):
        # 懒加载，避免 orf_refine <-> orf_finder 循环导入
        from orf_finder import predict as predict_orfipy, predict_rv
        orfs = []
        for g, seq in genomes.items():
            recs = (predict_rv(g, seq, 1, args.min_aa) if args.engine == "rv"
                    else predict_orfipy(g, seq, 1, DEFAULT_STARTS, args.min_aa))
            for r in recs:
                if r["aa_len"] < args.min_aa:
                    continue
                orfs.append({"orf_id": r["orf_id"], "genome": g,
                             "strand": r["strand"], "start": r["start"],
                             "end": r["end"], "length": r["aa_len"]})
    else:
        orfs = []
        for g, seq in genomes.items():
            for (s, e, st) in enumerate_orfs(seq, min_aa=args.min_aa):
                orfs.append({"orf_id": _orf_id(g, s, e, st), "genome": g,
                             "strand": st, "start": s, "end": e,
                             "length": (e - s + 1) // 3})

    cfg = RefineConfig(dmnd=args.dmnd or None,
                       refseq=_read_fasta(args.ref_faa) if args.ref_faa else {},
                       diamond_bin=args.diamond_bin, threads=args.threads,
                       min_ident=args.min_ident, min_qcov=args.min_qcov,
                       min_len_ratio=args.min_len_ratio, min_aa=args.min_aa,
                       window=args.window, workdir=args.workdir or None)

    hits = {}
    if cfg.dmnd:
        faa = os.path.join(cfg.workdir, "base.faa")
        with open(faa, "w", encoding="utf-8") as fh:
            for o in orfs:
                fh.write(">%s\n%s\n" % (o["orf_id"], translate_orf(
                    genomes[o["genome"]], o["start"], o["end"], o["strand"])))
        hits = _run_diamond(cfg, faa, os.path.join(cfg.workdir, "base.tsv"))

    n0 = len(orfs)
    orfs, hits, stats = refine(genomes, orfs, hits, cfg,
                               complete_orfs=not args.no_complete,
                               correct=not args.no_correct)
    with open(args.out, "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, delimiter="\t")
        w.writerow(["orf_id", "genome", "strand", "start", "end", "aa_len"])
        for o in orfs:
            w.writerow([o["orf_id"], o["genome"], o["strand"],
                        o["start"], o["end"], o["length"]])
    print("orf_refine: %d -> %d ORFs (added %d, corrected %d) -> %s"
          % (n0, len(orfs), stats["added"], stats["corrected"], args.out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
