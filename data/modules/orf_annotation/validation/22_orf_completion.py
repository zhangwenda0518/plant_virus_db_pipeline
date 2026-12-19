#!/usr/bin/env python3
"""证据补全：把 pyrodigal DP 结构上无法输出的嵌套/重叠 ORF 补回来。

诊断结论（BOUNDARY_DIAGNOSIS.md）：
  纠正后仍有 7,207 条 CDS 与 GenBank 不一致，其中 5,045 条（全库 24.5%）
  本身就是标准 ORF（ATG/GTG/TTG 起、终止密码子收、无内部终止），只是
  Prodigal 的路径模型不能同时输出互相包含的两条基因。Geminiviridae 一家
  就占 ~3,500 条（AC1/AC4、AC2/AC3 这类嵌套对）。

本脚本：
  1) orfipy 全库枚举完整 ORF（ATG/GTG/TTG → 终止，≥90 nt）；
  2) 全部候选一次性 DIAMOND 比参考蛋白；
  3) 只保留有同源证据、且不是"已有基因的同蛋白片段/变体"的候选；
  4) 与基线 / 基线+起点纠正 对比 exact、recall90、locus、预测数。

选择规则（不使用 gold，避免作弊）：
  - 命中阈值：e≤1e-5、identity≥MIN_ID、qcov≥MIN_QCOV；
  - 若候选被某条已有 ORF 覆盖 ≥80% 且两者最佳参考蛋白相同 → 视为片段/同蛋白
    变体，丢弃；
  - 若候选与已保留候选同参考蛋白且互相覆盖 ≥80% → 只保留 bitscore 高的；
  - 其余加入。

输出：validation/ORF_COMPLETION.tsv / ORF_COMPLETION.md
用法：python 24.orf_annotation/validation/22_orf_completion.py [--min-ident 35] [--min-qcov 0.6] [--limit N]
"""
import argparse
import collections
import csv
import os
import pickle
import subprocess
import tempfile
from multiprocessing import Pool

from Bio.Align import PairwiseAligner, substitution_matrices
from Bio.Seq import Seq

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
CDS = os.path.join(ROOT, "24.orf_annotation", "static_data", "reference_cds.tsv")
GENOMES = os.path.join(ROOT, "24.orf_annotation", "static_data", "reference_genomes.fna")
REFPROT = os.path.join(ROOT, "analysis", "acvirus_plant", "db", "refprot.faa")
DIAMOND = "D:/tmp/tools/diamond/diamond.exe"
REFDB = "D:/tmp/acvirus_plant/refprot.dmnd"
WORK = "D:/tmp/orfcomp"
WINDOW = 180

_SEQ = {}
_GOLD = {}
_FAM = {}
_REF = {}
_BASE = {}
_CAND = {}
_CH = {}
_CLU = {}
_ALIGN = None
_ALIGN_LOCAL = None
_PAR = {}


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


def write_fasta(d, path, wrap=60):
    with open(path, "w", encoding="utf-8") as fh:
        for k, v in d.items():
            fh.write(">%s\n" % k)
            for i in range(0, len(v), wrap):
                fh.write(v[i:i + wrap] + "\n")


def translate(seq, s, e, strand):
    sub = seq[s - 1:e]
    if strand == "-":
        sub = str(Seq(sub).reverse_complement())
    return str(Seq(sub).translate(table=1)).rstrip("*")


def parse_bed(path):
    out = collections.defaultdict(list)
    for line in open(path, encoding="utf-8", errors="ignore"):
        if line.startswith(("#", "track")):
            continue
        f = line.rstrip("\n").split("\t")
        if len(f) < 6:
            continue
        s0, e, st = int(f[1]), int(f[2]), f[5]
        if st == "+":
            out[f[0]].append((s0 + 1, e + 3, "+"))   # 含终止密码子
        else:
            out[f[0]].append((s0 - 2, e, "-"))
    return dict(out)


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


def covered_frac(inner, outer):
    s, e, _ = inner
    ps, pe, _ = outer
    ov = max(0, min(e, pe) - max(s, ps) + 1)
    return ov / max(1, e - s + 1)


def correct_one(seq, orf, subject):
    s, e, st = orf
    if not subject or e - s + 1 < 60:
        return orf
    best = (None, -1e18)
    if st == "+":
        ce = e - 3
        lo, hi = max(1, s - WINDOW), min(ce, s + WINDOW)
        cands = [p for p in range(lo, hi + 1) if (ce - p + 1) % 3 == 0]
    else:
        cs = s + 3
        lo, hi = max(cs, e - WINDOW), min(len(seq), e + WINDOW)
        cands = [p for p in range(lo, hi + 1) if (p - cs + 1) % 3 == 0]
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
            sc = _ALIGN.score(prot, subject)
        except Exception:
            continue
        sc += 1.0 if codon == "ATG" else 0.0
        if sc > best[1]:
            best = ((p, e, "+") if st == "+" else (s, p, "-"), sc)
    return best[0] if best[0] else orf


def build_subject_clusters(hits, refseq, threads):
    """参考蛋白两档聚类：90%（同蛋白不同登录号）与 30%（同蛋白家族，用于识别多聚蛋白的切割产物）。"""
    subjects = sorted({h[0] for h in hits.values() if h and h[0] in refseq})
    fa = os.path.join(WORK, "subj.faa")
    write_fasta({s: refseq[s] for s in subjects}, fa)
    out = os.path.join(WORK, "subj.tsv")
    subprocess.run([DIAMOND, "blastp", "-q", fa, "-d", REFDB, "-o", out,
                    "--outfmt", "6", "qseqid", "sseqid", "pident", "length",
                    "qlen", "slen", "--evalue", "1e-5", "--max-target-seqs", "200",
                    "--threads", str(threads)], check=True, capture_output=True)

    def cluster(min_id, min_cov):
        parent = {s: s for s in subjects}

        def find(x):
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        for line in open(out, errors="ignore"):
            f = line.rstrip().split("\t")
            if len(f) < 6 or f[0] not in parent or f[1] not in parent:
                continue
            if float(f[2]) >= min_id and \
                    int(f[3]) / max(1, min(int(f[4]), int(f[5]))) >= min_cov:
                a, b = find(f[0]), find(f[1])
                if a != b:
                    parent[a] = b
        return {s: find(s) for s in subjects}, len({find(s) for s in subjects})

    c90, n90 = cluster(90, 0.9)
    c30, n30 = cluster(30, 0.5)
    # frag[q] = 参考蛋白集合，q 的序列是它们的一段（多聚蛋白 → 成熟蛋白）
    frag = collections.defaultdict(set)
    for line in open(out, errors="ignore"):
        f = line.rstrip().split("	")
        if len(f) < 6:
            continue
        pident, length, qlen, slen = float(f[2]), int(f[3]), int(f[4]), int(f[5])
        if pident >= 90 and length / max(1, qlen) >= 0.9 and slen >= 1.5 * qlen:
            frag[f[0]].add(f[1])
    print("subject clusters: 90%% -> %d, 30%% -> %d, frag pairs -> %d (from %d)"
          % (n90, n30, sum(len(v) for v in frag.values()), len(subjects)))
    return {"c90": c90, "c30": c30, "frag": {k: v for k, v in frag.items()}}


def _contains_protein(seq, inner, outer, min_cov=0.9, min_id=0.9):
    """inner 的蛋白是否整段落在 outer 的蛋白里（≥90% 长度、≥90% identity）。"""
    pi = translate(seq, inner[0], inner[1], inner[2])
    po = translate(seq, outer[0], outer[1], outer[2])
    if not pi or not po or len(pi) > len(po) + 5:
        return False
    if po.find(pi) >= 0:          # 完全一致（快速路径）
        return True
    if len(pi) * (1 - min_cov) < 5 and len(po) < 50:
        return False
    try:
        aln = _ALIGN_LOCAL.align(pi, po)[0]
    except Exception:
        return False
    cov = aln.aligned[0][-1][1] - aln.aligned[0][0][0]
    if cov < min_cov * len(pi):
        return False
    idx = aln.indices
    matches = int((idx[0] == idx[1]).sum())
    return matches / max(1, cov) >= min_id


def init_worker():
    global _SEQ, _GOLD, _FAM, _REF, _BASE, _CAND, _CH, _ALIGN, _ALIGN_LOCAL, _PAR, _CLU
    a = PairwiseAligner()
    a.mode = "global"
    a.substitution_matrix = substitution_matrices.load("BLOSUM62")
    a.open_gap_score = -11
    a.extend_gap_score = -1
    _ALIGN = a
    l = PairwiseAligner()
    l.mode = "local"
    l.substitution_matrix = a.substitution_matrix
    l.open_gap_score = -11
    l.extend_gap_score = -1
    _ALIGN_LOCAL = l
    _SEQ = load_fasta(GENOMES)
    _REF = load_fasta(REFPROT)
    _PAR = pickle.load(open(os.path.join(WORK, "params.pkl"), "rb"))
    gold = collections.defaultdict(list)
    fam = {}
    for r in csv.DictReader(open(CDS, encoding="utf-8"), delimiter="\t"):
        if r.get("in_42fam") != "1":
            continue
        gold[r["genome"]].append((int(r["start"]), int(r["end"]), r["strand"]))
        fam[r["genome"]] = r["family"]
    _GOLD = dict(gold)
    _FAM = fam
    _BASE = pickle.load(open(os.path.join(WORK, "base_orfs.pkl"), "rb"))
    _CAND = pickle.load(open(os.path.join(WORK, "cand.pkl"), "rb"))
    _CH = pickle.load(open(os.path.join(WORK, "cand_hits.pkl"), "rb"))
    _CLU = pickle.load(open(os.path.join(WORK, "subj_cluster.pkl"), "rb"))

def work(genome):
    seq = _SEQ.get(genome)
    gold = _GOLD.get(genome)
    if not seq or not gold:
        return None
    base = [(o["s"], o["e"], o["st"]) for o in _BASE.get(genome, [])]
    if not base:
        return None
    base_hit = {}
    for o in _BASE.get(genome, []):
        h = _CH.get("BASE:" + o["pid"])
        if h:
            base_hit[(o["s"], o["e"], o["st"])] = h[0]

    # 基线 + 起点纠正
    base_corr = []
    for o in _BASE.get(genome, []):
        coord = (o["s"], o["e"], o["st"])
        h = _CH.get("BASE:" + o["pid"])
        sub = _REF.get(h[0]) if h else None
        base_corr.append(correct_one(seq, coord, sub) if sub else coord)

    # 候选过滤
    cands = []
    for c in _CAND.get(genome, []):
        h = _CH.get("CAND:%s:%d-%d%s" % (genome, c[0], c[1], c[2]))
        if not h:
            continue
        subj, bits, pid, qcov, lr = h
        if pid < _PAR["min_ident"] or qcov < _PAR["min_qcov"] or lr < _PAR["min_len_ratio"]:
            continue
        cands.append((c, subj, bits))
    cands.sort(key=lambda x: -x[2])

    added = []
    c90, c30 = _CLU["c90"], _CLU["c30"]
    used_subjects = {c90.get(v, v) for v in base_hit.values() if v}
    for c, subj, bits in cands:
        if c in base:
            continue
        if _PAR.get("dedupe_subject", 1) and c90.get(subj, subj) in used_subjects:
            continue          # 同一基因组里同一蛋白只编码一次：已有基因已占该蛋白簇
        skip = False
        for ecoord in base:
            if ecoord[2] != c[2]:
                continue
            # 同读框且高度包含 = 同一个基因的起始/终止变体，不是新基因
            same_frame = (c[0] - ecoord[0]) % 3 == 0
            if same_frame and (covered_frac(c, ecoord) >= 0.8 or
                               covered_frac(ecoord, c) >= 0.8):
                skip = True
                break
            if covered_frac(c, ecoord) >= 0.8 or covered_frac(ecoord, c) >= 0.8:
                esub = base_hit.get(ecoord)
                # 候选蛋白若已被某条已有 ORF 的蛋白"整段包含"，它只是同一个基因的
                # 片段（多聚蛋白的成熟蛋白产物），不是新基因
                if _contains_protein(seq, c, ecoord):
                    skip = True
                    break
                if esub:
                    # 候选的参考蛋白是容器参考蛋白的一段（多聚蛋白 → 成熟蛋白）
                    # → 它是切割产物，不是新基因
                    if esub in _CLU["frag"].get(subj, ()):
                        skip = True
                        break
                    if esub == subj:
                        skip = True
                        break
        if skip:
            continue
        for kcoord, ksubj, _ in added:
            if kcoord[2] != c[2]:
                continue
            if ksubj == subj and (covered_frac(c, kcoord) >= 0.8 or
                                  covered_frac(kcoord, c) >= 0.8):
                skip = True
                break
        if skip:
            continue
        added.append((c, subj, bits))
        used_subjects.add(c90.get(subj, subj))

    added_coords = [a[0] for a in added]
    added_corr = []
    for c, subj, _ in added:
        sub = _REF.get(subj)
        added_corr.append(correct_one(seq, c, sub) if sub else c)

    out = {"genome": genome, "family": _FAM.get(genome, ""), "n_gold": len(gold),
           "n_base": len(base), "n_added": len(added), "n_cand": len(_CAND.get(genome, []))}
    for name, preds in (("base", base),
                        ("base_corr", base_corr),
                        ("completion", base + added_coords),
                        ("completion_corr", base_corr + added_corr)):
        ex, r90, loc, fp = metrics(gold, preds)
        out[name + "_exact"] = ex
        out[name + "_recall90"] = r90
        out[name + "_locus"] = loc
        out[name + "_fp"] = fp
        out[name + "_n"] = len(preds)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--min-ident", type=float, default=40.0)
    ap.add_argument("--min-qcov", type=float, default=0.7)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--workers", type=int, default=16)
    ap.add_argument("--skip-orfipy", action="store_true")
    ap.add_argument("--reuse", action="store_true", help="复用已有候选与命中，只重跑筛选/评估")
    ap.add_argument("--dedupe-subject", type=int, default=1, help="同一基因组同一参考蛋白只保留一条")
    ap.add_argument("--rebuild-clusters", action="store_true", help="重建参考蛋白 90%% 聚类")
    ap.add_argument("--min-len-ratio", type=float, default=0.85,
                    help="候选长度/参考长度下限，过滤只覆盖参考一角的短片段")
    args = ap.parse_args()
    os.makedirs(WORK, exist_ok=True)

    seqs = load_fasta(GENOMES)
    base = pickle.load(open(os.path.join(HERE, "_all_orfs.pkl"), "rb"))
    old_hits = pickle.load(open(os.path.join(HERE, "_all_hits.pkl"), "rb"))
    gold = collections.defaultdict(list)
    for r in csv.DictReader(open(CDS, encoding="utf-8"), delimiter="\t"):
        if r.get("in_42fam") == "1":
            gold[r["genome"]].append(1)
    genomes = sorted(g for g in gold if g in seqs and g in base)
    if args.limit:
        genomes = genomes[:args.limit]
    print("genomes", len(genomes), "base ORFs", sum(len(base[g]) for g in genomes))

    if args.reuse and os.path.exists(os.path.join(WORK, "cand.pkl")):
        cand = pickle.load(open(os.path.join(WORK, "cand.pkl"), "rb"))
        hits = pickle.load(open(os.path.join(WORK, "cand_hits.pkl"), "rb"))
        n_cand = sum(len(v) for v in cand.values())
        print("reuse candidate ORFs", n_cand, "hits", len(hits))
    else:
        bed = os.path.join(WORK, "all.bed")
        if not (args.skip_orfipy and os.path.exists(bed)):
            fa = os.path.join(WORK, "all.fa")
            write_fasta({g: seqs[g] for g in genomes}, fa)
            outdir = os.path.join(WORK, "orfipy_out")
            subprocess.run(["orfipy", fa, "--start", "ATG,GTG,TTG", "--stop", "TAA,TAG,TGA",
                            "--min", "90", "--table", "1", "--strand", "b",
                            "--procs", "8", "--outdir", outdir, "--bed", bed],
                           check=True, capture_output=True)
            if not os.path.exists(bed):
                cand_bed = os.path.join(outdir, os.path.basename(bed))
                if os.path.exists(cand_bed):
                    bed = cand_bed
        cand = parse_bed(bed)
        n_cand = sum(len(v) for v in cand.values())
        print("orfipy candidate ORFs", n_cand, "genomes covered", len(cand))

        # 翻译候选 + 基线蛋白，一起跑 DIAMOND
        faa = os.path.join(WORK, "q.faa")
        with open(faa, "w", encoding="utf-8") as fh:
            for g in genomes:
                for i, (s, e, st) in enumerate(cand.get(g, [])):
                    p = translate(seqs[g], s, e, st)
                    if len(p) >= 20:
                        fh.write(">CAND:%s:%d-%d%s\n%s\n" % (g, s, e, st, p))
                for o in base.get(g, []):
                    if o["prot"]:
                        fh.write(">BASE:%s\n%s\n" % (o["pid"], o["prot"]))
        tab = os.path.join(WORK, "q.tsv")
        subprocess.run([DIAMOND, "blastp", "-q", faa, "-d", REFDB, "-o", tab,
                        "--outfmt", "6", "qseqid", "sseqid", "pident", "length",
                        "qlen", "slen", "bitscore", "--evalue", "1e-5",
                        "--max-target-seqs", "1", "--threads", str(args.workers)],
                       check=True, capture_output=True)
        hits = {}
        for line in open(tab, errors="ignore"):
            f = line.rstrip().split("\t")
            if len(f) < 7:
                continue
            qcov = int(f[3]) / max(1, int(f[4]))
            lr = int(f[4]) / max(1, int(f[5]))
            hits[f[0]] = (f[1], float(f[6]), float(f[2]), qcov, lr)
        print("hits", len(hits))
        pickle.dump(cand, open(os.path.join(WORK, "cand.pkl"), "wb"))
        pickle.dump(hits, open(os.path.join(WORK, "cand_hits.pkl"), "wb"))
    clu_path = os.path.join(WORK, "subj_cluster.pkl")
    if args.rebuild_clusters or not os.path.exists(clu_path):
        refseqs = load_fasta(REFPROT)
        clu = build_subject_clusters(hits, refseqs, args.workers)
        pickle.dump(clu, open(clu_path, "wb"))

    pickle.dump(base, open(os.path.join(WORK, "base_orfs.pkl"), "wb"))
    pickle.dump({"min_ident": args.min_ident, "min_qcov": args.min_qcov,
                 "min_len_ratio": args.min_len_ratio, "dedupe_subject": args.dedupe_subject},
                open(os.path.join(WORK, "params.pkl"), "wb"))

    with Pool(args.workers, initializer=init_worker) as pool:
        rows = [r for r in pool.imap_unordered(work, genomes, chunksize=10) if r]
    rows.sort(key=lambda r: (r["family"], r["genome"]))

    fields = ["genome", "family", "n_gold", "n_base", "n_cand", "n_added"] + \
             [k for k in rows[0] if k.endswith(("_exact", "_recall90", "_locus", "_fp", "_n"))
              and k not in ("n_gold",)]
    fields = ["genome", "family", "n_gold", "n_base", "n_cand", "n_added",
              "base_exact", "base_recall90", "base_locus", "base_fp", "base_n",
              "base_corr_exact", "base_corr_recall90", "base_corr_locus", "base_corr_fp", "base_corr_n",
              "completion_exact", "completion_recall90", "completion_locus", "completion_fp", "completion_n",
              "completion_corr_exact", "completion_corr_recall90", "completion_corr_locus",
              "completion_corr_fp", "completion_corr_n"]
    with open(os.path.join(HERE, "ORF_COMPLETION.tsv"), "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=fields, delimiter="\t", extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)

    n = sum(r["n_gold"] for r in rows)

    def s(k):
        return sum(r[k] for r in rows)

    variants = [("base", "基线 pyrodigal-rv"),
                ("base_corr", "+ 起点纠正"),
                ("completion", "+ 证据补全"),
                ("completion_corr", "+ 补全 + 起点纠正")]
    md = ["# 证据补全：把嵌套/重叠 ORF 补回来", "",
          "## 为什么", "",
          "Prodigal/pyrodigal 用动态规划求一条最优基因路径，节点不能重复使用，",
          "因此**结构上无法输出互相包含的两条基因**。植物病毒里这类嵌套极多",
          "（Geminiviridae 的 AC1/AC4、AC2/AC3，Solemoviridae 的 P1/P2 等）。", "",
          f"诊断：7,207 条不一致 CDS 中 5,045 条（24.5%）本身是标准 ORF，"
          f"只是从未被输出。", "",
          f"候选：orfipy 枚举 {n_cand} 条完整 ORF（ATG/GTG/TTG、≥90 nt）。", "",
          "## 保留规则（不使用 GenBank 注释做选择）", "",
          f"- 同源证据：E≤1e-5、identity≥{args.min_ident:.0f}%、qcov≥{args.min_qcov:.0%}、"
          f"候选长度/参考长度≥{args.min_len_ratio:.0%}；",
          "- 同读框、与已有 ORF 高度互相包含 → 同基因的起止变体，丢弃；",
          "- 与已有 ORF 的参考蛋白属同一 90% 簇（同蛋白不同登录号）→ 丢弃；",
          "- 候选的参考蛋白是容器参考蛋白的一段（多聚蛋白 → 成熟蛋白）→ 丢弃；",
          "- 候选蛋白整段落在已有 ORF 的蛋白里（≥90% 长度、≥90% identity）→ 丢弃。", "",
          "## 全库结果", "",
          "| 方案 | exact | recall90 | locus | 预测数 | 多余预测 |", "|---|---:|---:|---:|---:|---:|"]
    for key, label in variants:
        md.append(f"| {label} | {s(key+'_exact')/n:.1%} | {s(key+'_recall90')/n:.1%} | "
                  f"{s(key+'_locus')/n:.1%} | {s(key+'_n')} | {s(key+'_fp')} |")
    md.append(f"\n新增 ORF 合计 **{s('n_added')}** 条。")

    md += ["", "## 按科（completion_corr exact）", "",
           "| 科 | CDS | 基线 | 补全后 | Δpp | 新增 ORF |", "|---|---:|---:|---:|---:|---:|"]
    by = collections.defaultdict(list)
    for r in rows:
        by[r["family"]].append(r)
    fam_rows = []
    for f, rs in by.items():
        nn = sum(r["n_gold"] for r in rs)
        if nn < 50:
            continue
        b = sum(r["base_exact"] for r in rs) / nn
        c = sum(r["completion_corr_exact"] for r in rs) / nn
        fam_rows.append((c - b, f, len(rs), nn, b, c, sum(r["n_added"] for r in rs)))
    for d, f, ng, nn, b, c, na in sorted(fam_rows, reverse=True):
        md.append(f"| {f} | {nn} | {b:.1%} | {c:.1%} | {100*d:+.1f} | {na} |")

    with open(os.path.join(HERE, "ORF_COMPLETION.md"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(md) + "\n")
    print("\n".join(md[8:20]))


if __name__ == "__main__":
    main()
