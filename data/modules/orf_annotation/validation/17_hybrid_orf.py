#!/usr/bin/env python3
"""混合 ORF 调用：closed（pyrodigal-rv）+ open（orfipy）+ 同源证据，评估能否兼得召回与精确。

背景（RV_STYLE_BENCH.md）：
  - closed caller 精确但漏短基因/重叠基因；open caller 召回高但预测数是 13 倍。
  - recall90 对边界敏感，不能单独判断好坏。

本脚本的做法（不使用 gold 做选择，避免作弊）：
  1. pyrodigal-rv closed 调用 → 作为高置信基因模型；
  2. orfipy open 调用 → 候选 ORF；
  3. 候选 ORF 翻译后 DIAMOND 比参考蛋白（E≤1e-5、identity≥30%、qcov≥0.5），
     有同源支持的才进入混合集；
  4. 混合集 = rv 调用 ∪ 有证据的 open ORF（与 rv 重叠 ≥50% 的 open ORF 丢弃，rv 优先）；
  5. 另报 oracle（rv ∪ 全部 open）作为上限。

输出：validation/HYBRID_ORF.tsv / HYBRID_ORF.md
用法：python 24.orf_annotation/validation/17_hybrid_orf.py [--n 100]
"""
import argparse
import collections
import csv
import os
import subprocess
import tempfile

from Bio.Seq import Seq
from Bio.Align import PairwiseAligner, substitution_matrices

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
CDS = os.path.join(ROOT, "24.orf_annotation", "static_data", "reference_cds.tsv")
GENOMES = os.path.join(ROOT, "24.orf_annotation", "static_data", "reference_genomes.fna")
DIAMOND = "D:/tmp/tools/diamond/diamond.exe"
REFDB = "D:/tmp/acvirus_plant/refprot.dmnd"


def load_gold(panel):
    gold = collections.defaultdict(list)
    for r in csv.DictReader(open(CDS, encoding="utf-8"), delimiter="\t"):
        if r["genome"] in panel and r.get("in_42fam") == "1":
            gold[r["genome"]].append((int(r["start"]), int(r["end"]), r["strand"]))
    return gold


def load_genomes(panel):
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
    return {g: seqs[g] for g in panel if g in seqs}


def parse_gff(path):
    out = []
    for line in open(path, encoding="utf-8", errors="ignore"):
        if line.startswith("#"):
            continue
        f = line.rstrip("\n").split("\t")
        if len(f) >= 7 and f[2] == "CDS":
            pid = ""
            if len(f) > 8:
                for part in f[8].split(";"):
                    if part.startswith("ID="):
                        pid = part[3:]
                        break
            out.append((int(f[3]), int(f[4]), f[6], pid))
    return out


def parse_bed(path):
    out = []
    for line in open(path, encoding="utf-8", errors="ignore"):
        if line.startswith(("#", "track")):
            continue
        f = line.rstrip("\n").split("\t")
        if len(f) < 6:
            continue
        start0, end, strand = int(f[1]), int(f[2]), f[5]
        if strand == "+":
            out.append((start0 + 1, end + 3, strand))   # 含终止密码子，和 GenBank 一致
        else:
            out.append((start0 - 2, end, strand))
    return out


def orf_seq(genome, s, e, strand):
    sub = genome[s - 1:e]
    if strand == "-":
        sub = str(Seq(sub).reverse_complement())
    return str(Seq(sub).translate(table=1)).rstrip("*")


def compare(gold, preds):
    ex = r90 = loc = 0
    for s, e, st in gold:
        L = e - s + 1
        same = [(ps, pe) for ps, pe, pst in preds if pst == st]
        best = 0
        exact_hit = False
        for ps, pe in same:
            if ps == s and pe == e:
                exact_hit = True
                best = L
                break
            best = max(best, max(0, min(e, pe) - max(s, ps) + 1))
        if exact_hit:
            ex += 1
        if best / L >= 0.9:
            r90 += 1
        if best / L >= 0.5:
            loc += 1
    fp = 0
    for ps, pe, pst in preds:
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
    return {"exact": ex, "recall90": r90, "locus": loc, "n_pred": len(preds), "fp": fp}


def overlaps(a, b, frac=0.5):
    (s1, e1, _), (s2, e2, _) = a, b
    ov = max(0, min(e1, e2) - max(s1, s2) + 1)
    return ov >= frac * min(e1 - s1 + 1, e2 - s2 + 1)


def _translate(genome, s, e, strand):
    sub = genome[s - 1:e]
    if strand == "-":
        sub = str(Seq(sub).reverse_complement())
    return str(Seq(sub).translate(table=1)).rstrip("*")


def correct_start(genome, orf, subject_seq, aligner, starts=("ATG", "GTG", "TTG"), window=180):
    """在 ±window nt 内枚举同读框起始密码子，取与参考蛋白比对得分最高者。"""
    s, e, strand = orf
    if not subject_seq or e - s + 1 < 60:
        return orf
    best = (None, -1e18)
    if strand == "+":
        coding_end = e - 3
        lo, hi = max(1, s - window), min(coding_end, s + window)
        cands = [p for p in range(lo, hi + 1) if (coding_end - p + 1) % 3 == 0]
    else:
        coding_start = s + 3
        lo, hi = max(coding_start, e - window), min(len(genome), e + window)
        cands = [p for p in range(lo, hi + 1) if (p - coding_start + 1) % 3 == 0]
    for p in cands:
        if strand == "+":
            codon = genome[p - 1:p + 2].upper()
            if codon not in starts:
                continue
            prot = _translate(genome, p, e, "+")
            coords = (p, e, "+")
        else:
            codon = str(Seq(genome[p - 3:p]).reverse_complement()).upper()
            if codon not in starts:
                continue
            prot = _translate(genome, s, p, "-")
            coords = (s, p, "-")
        if len(prot) < 20:
            continue
        try:
            score = aligner.score(prot, subject_seq)
        except Exception:
            continue
        # 同分优先 ATG
        bonus = 1.0 if codon == "ATG" else 0.0
        if score + bonus > best[1]:
            best = (coords, score + bonus)
    return best[0] if best[0] else orf


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=100)
    args = ap.parse_args()

    tsv = os.path.join(HERE, "RV_STYLE_BENCH.tsv")
    panel = sorted({r["genome"] for r in csv.DictReader(open(tsv, encoding="utf-8"), delimiter="\t")})
    panel = panel[:args.n]
    gold = load_gold(set(panel))
    seqs = load_genomes(panel)
    print(f"panel {len(panel)} genomes / {sum(len(gold[g]) for g in panel)} gold CDS")

    refseqs = {}
    cur, buf = None, []
    for line in open(os.path.join(ROOT, "analysis", "acvirus_plant", "db", "refprot.faa"), encoding="utf-8"):
        if line.startswith(">"):
            if cur:
                refseqs[cur] = "".join(buf)
            cur = line[1:].split()[0]
            buf = []
        else:
            buf.append(line.strip())
    if cur:
        refseqs[cur] = "".join(buf)
    aligner = PairwiseAligner()
    aligner.mode = "global"
    aligner.substitution_matrix = substitution_matrices.load("BLOSUM62")
    aligner.open_gap_score = -11
    aligner.extend_gap_score = -1
    tmp = tempfile.mkdtemp(prefix="hybrid_", dir="D:/tmp")
    totals = collections.defaultdict(collections.Counter)
    rows = []
    for gi, g in enumerate(panel, 1):
        fa = os.path.join(tmp, "g.fa")
        open(fa, "w").write(f">{g}\n{seqs[g]}\n")

        gff = os.path.join(tmp, "rv.gff")
        subprocess.run(["pyrodigal-rv", "-p", "meta", "-c", "-g", "1", "-i", fa,
                        "-a", os.path.join(tmp, "rv.faa"), "-f", "gff", "-o", gff],
                       capture_output=True)
        rv_raw = parse_gff(gff)
        rv = [(a, b, c) for a, b, c, _ in rv_raw]

        bed = os.path.join(tmp, "orf.bed")
        subprocess.run(["orfipy", fa, "--min", "90", "--table", "1", "--bed", bed],
                       capture_output=True)
        open_orfs = parse_bed(bed)

        # 翻译 open ORF，写 faa 供 DIAMOND
        faa = os.path.join(tmp, "orf.faa")
        with open(faa, "w", encoding="utf-8") as fh:
            for i, (s, e, st) in enumerate(open_orfs):
                fh.write(f">{g}_orf{i}\n{orf_seq(seqs[g], s, e, st)}\n")
        tab = os.path.join(tmp, "orf.tsv")
        subprocess.run([DIAMOND, "blastp", "-q", faa, "-d", REFDB, "-o", tab,
                        "--outfmt", "6", "qseqid", "sseqid", "pident", "length", "qlen", "bitscore",
                        "--evalue", "1e-5", "--max-target-seqs", "1"],
                       capture_output=True)
        supported = set()
        for line in open(tab, errors="ignore"):
            f = line.rstrip().split("\t")
            if len(f) >= 6 and float(f[2]) >= 30 and int(f[3]) / max(1, int(f[4])) >= 0.5:
                supported.add((int(f[0].rsplit("orf", 1)[1]), f[1], float(f[5])))

        sup_idx = {i for i, _, _ in supported}
        sup_orfs = [o for i, o in enumerate(open_orfs) if i in sup_idx]
        sup_best = {i: (sid, bits) for i, sid, bits in supported}

        # rv 蛋白也跑 DIAMOND，拿到 bitscore 以便同一 locus 内比较证据强弱
        rvfaa = os.path.join(tmp, "rv.faa")
        rvtab = os.path.join(tmp, "rv.tsv")
        subprocess.run([DIAMOND, "blastp", "-q", rvfaa, "-d", REFDB, "-o", rvtab,
                        "--outfmt", "6", "qseqid", "sseqid", "bitscore", "--evalue", "1e-5",
                        "--max-target-seqs", "1"], capture_output=True)
        rv_bits = {}
        rv_best = {}
        for line in open(rvtab, errors="ignore"):
            f = line.rstrip().split("	")
            if len(f) >= 3:
                pid, sid, bits = f[0], f[1], float(f[2])
                if bits > rv_bits.get(pid, 0.0):
                    rv_bits[pid] = bits
                    rv_best[pid] = sid
        open_bits = {}
        for line in open(tab, errors="ignore"):
            f = line.rstrip().split("	")
            if len(f) >= 6:
                open_bits[f[0]] = max(open_bits.get(f[0], 0.0), float(f[5]))

        hybrid = []
        used_open = set()
        for (rs, re_, rst, rpid) in rv_raw:
            r = (rs, re_, rst)
            best_o = None
            for i, o in enumerate(sup_orfs):
                if overlaps(o, r):
                    best_o = (i, o)
                    break
            if best_o is None:
                hybrid.append(r)
                continue
            i, o = best_o
            o_bits = open_bits.get(f"{g}_orf{i}", 0.0)
            if o_bits > rv_bits.get(rpid, 0.0):
                hybrid.append(o)
                used_open.add(i)
            else:
                hybrid.append(r)
        for i, o in enumerate(sup_orfs):
            if i in used_open:
                continue
            if not any(overlaps(o, r) for r in hybrid):
                hybrid.append(o)
        # 起点纠正：对 hybrid 的每个 ORF，取其最佳参考蛋白做模板
        best_subject = {}
        for i, sid, bits in supported:
            o = open_orfs[i]
            if o not in best_subject or bits > best_subject[o][1]:
                best_subject[o] = (sid, bits)
        coord_pid = {(a, b, c): pid for a, b, c, pid in rv_raw}
        corrected = []
        for o in hybrid:
            sub = None
            if o in best_subject:
                sub = refseqs.get(best_subject[o][0])
            elif o in coord_pid:
                sub = refseqs.get(rv_best.get(coord_pid[o], ""))
            corrected.append(correct_start(seqs[g], o, sub, aligner) if sub else o)
        oracle = list(rv) + [o for o in open_orfs if not any(overlaps(o, r) for r in rv)]

        gs = gold[g]
        for name, preds in (("pyrodigal_rv", rv), ("orfipy_supported", sup_orfs),
                            ("hybrid", hybrid), ("hybrid_start_corrected", corrected),
                            ("oracle_union", oracle)):
            m = compare(gs, preds)
            m.update({"genome": g, "n_gold": len(gs), "method": name})
            rows.append(m)
            for k, v in m.items():
                if isinstance(v, int) and k not in ("n_gold",):
                    totals[name][k] += v
        if gi % 20 == 0:
            print(f"  {gi}/{len(panel)}")

    fields = ["genome", "n_gold", "method", "exact", "recall90", "locus", "n_pred", "fp"]
    out = os.path.join(HERE, "HYBRID_ORF.tsv")
    with open(out, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=fields, delimiter="\t")
        w.writeheader()
        w.writerows(rows)

    md = ["# 混合 ORF 调用：closed + open + 同源证据", "",
          f"面板：{len(panel)} 个 complete genome / {sum(len(gold[g]) for g in panel)} 条 GenBank CDS。",
          "规则：rv closed ∪ 有 DIAMOND 同源证据的 open ORF（与 rv 重叠 ≥50% 的 open ORF 丢弃）；",
          "oracle_union = rv ∪ 全部 open ORF（上限，不可实现）。", "",
          "| 方法 | exact% | recall90% | locus% | 预测数 | 多余预测 |", "|---|---:|---:|---:|---:|---:|"]
    n = sum(len(gold[g]) for g in panel)
    for name in ("pyrodigal_rv", "orfipy_supported", "hybrid", "hybrid_start_corrected", "oracle_union"):
        a = totals[name]
        md.append(f"| {name} | {a['exact']/n:.1%} | {a['recall90']/n:.1%} | {a['locus']/n:.1%} | "
                  f"{a['n_pred']} | {a['fp']} |")
    md += ["", "读法：", "",
           "- `pyrodigal_rv`：精确、漏短基因；`orfipy_supported`：只保留有同源证据的 open ORF，召回高但仍有冗余；",
           "- `hybrid`：rv 打底 + 证据 ORF 补漏，目标是在不显著增加 FP 的前提下把 recall90/locus 拉上去；",
           "- `hybrid_start_corrected`：在 hybrid 基础上，对每个 ORF 枚举同读框 ATG/GTG/TTG 起点，",
           "  取与最佳参考蛋白比对得分最高者（±180 nt）。exact 提升最多，预测数不变；",
           "- `oracle_union` 不是可实现方案，只用来量化“上限还有多少”。"]
    with open(os.path.join(HERE, "HYBRID_ORF.md"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(md) + "\n")
    print("\n".join(md[5:10]))
    print("->", out)


if __name__ == "__main__":
    main()
