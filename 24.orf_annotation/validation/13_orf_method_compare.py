# -*- coding: utf-8 -*-
"""13_orf_method_compare.py -- ORF 预测方法横评

在同一批金标准基因组上比较：
  ours_atg           当前生产配置 (orf_finder, table 11, ATG, min 100aa)
  ours_atg_gtg_ttg   orf_finder CLI 默认 (ATG,GTG,TTG)
  ours_t1_atg        table 1 + ATG (更严)
  prodigal_single    pyrodigal 单基因组模式 (= prodigal -p single)
  prodigal_meta      pyrodigal 宏基因组模式 (= prodigal -p meta)
  pyrodigal_rv       pyrodigal-rv ViralGeneFinder
  pyrodigal_gv       pyrodigal-gv ViralGeneFinder
  orfipy             orfipy 默认

指标：
  recall90   金标准 CDS 被某个 ORF 覆盖 >=90% (同链) 的比例
  exact      ORF 边界与金标准 CDS 完全一致(±3nt)的比例
  n_orfs     输出的 ORF 总数
  fp_rate    与任何金标准 CDS 重叠 <50% 的 ORF 占比 (假阳性代理指标)

用法: python -I validation/13_orf_method_compare.py
"""
import csv
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
MOD = os.path.dirname(HERE)
sys.path.insert(0, MOD)

import orf_finder  # noqa: E402


def read_fasta(path):
    recs, name, buf = [], None, []
    for line in open(path, encoding="utf-8", errors="replace"):
        line = line.rstrip("\n")
        if line.startswith(">"):
            if name is not None:
                recs.append((name, "".join(buf).upper()))
            name, buf = line[1:].split()[0], []
        elif name is not None:
            buf.append(line.strip())
    if name is not None:
        recs.append((name, "".join(buf).upper()))
    return recs


def load_gold():
    """gold_cds.tsv -> {genome: [(start,end,strand,nt_len)]}, 只取单段 CDS"""
    gold = {}
    for r in csv.DictReader(open(os.path.join(HERE, "gold_cds.tsv"),
                                 encoding="utf-8", errors="replace"), delimiter="\t"):
        if r["n_segments"] != "1":
            continue
        seg = r["segments"]
        a, b = seg.split("-")
        gold.setdefault(r["genome"], []).append(
            (int(a), int(b), r["strand"], int(r["nt_len"])))
    return gold


# ---------------------------------------------------------------- methods
def run_ours(seq, table, starts, min_aa=100, collapse=False):
    orfs = orf_finder.predict("g", seq, table, set(starts), min_aa,
                              require_start=True, allow_partial=True,
                              collapse_nested=collapse)
    return [(o["start"], o["end"], o["strand"]) for o in orfs]


def run_pyrodigal(seq, meta):
    import pyrodigal
    f = pyrodigal.GeneFinder(meta=meta)
    genes = f.find_genes(seq)
    out = []
    for g in genes:
        if g.strand == 1:
            out.append((int(g.begin), int(g.end), "+"))
        else:
            out.append((int(g.begin), int(g.end), "-"))
    return out


def run_pyrodigal_viral(seq, modname):
    """病毒专用基因查找器。

    注意：Prodigal 单基因组模式需要 >=20 kb 训练集，植物病毒基因组只有
    3-9 kb，直接调用会抛 'cannot find genes without having trained in
    single mode'。本版本 pyrodigal-rv 0.1.0 的 metagenomic_bins 参数同样
    不生效，只有 meta=True 可用 —— 这正是它的设计前提（预训练模型）。
    """
    import importlib
    m = importlib.import_module(modname)
    f = m.ViralGeneFinder(meta=True)
    genes = f.find_genes(seq)
    out = []
    for g in genes:
        s = getattr(g, "strand", 1)
        out.append((int(g.begin), int(g.end), "+" if s == 1 else "-"))
    return out


def run_orfipy(seq):
    with tempfile.TemporaryDirectory() as td:
        fa = os.path.join(td, "in.fa")
        bed = os.path.join(td, "out.bed")
        with open(fa, "w") as f:
            f.write(">g\n" + seq + "\n")
        cmd = [sys.executable, "-I", "-m", "orfipy", fa,
               "--outdir", td, "--bed", bed, "--min", "300",
               "--start", "ATG", "--include-stop"]
        subprocess.run(cmd, check=False, capture_output=True, timeout=300)
        rows = []
        if os.path.exists(bed):
            for ln in open(bed):
                p = ln.split("\t")
                if len(p) < 6:
                    continue
                s, e = int(p[1]) + 1, int(p[2])
                st = "+" if p[5].strip().startswith("+") else "-"
                rows.append((s, e, st))
        return rows


# ---------------------------------------------------------------- metrics
def overlaps(a, b, min_frac=0.5):
    """a,b = (start,end); 判断较小者的重叠比例"""
    s = max(a[0], b[0]); e = min(a[1], b[1])
    ov = max(0, e - s + 1)
    if ov == 0:
        return False
    shorter = min(a[1] - a[0] + 1, b[1] - b[0] + 1)
    return ov / shorter >= min_frac


def score(orfs, gold):
    """orfs: [(s,e,strand)], gold: [(s,e,strand,nt_len)]"""
    rec = exact = 0
    for gs, ge, gst, glen in gold:
        hit = False
        for s, e, st in orfs:
            if st != gst:
                continue
            ov = max(0, min(e, ge) - max(s, gs) + 1)
            if ov / glen >= 0.90:
                hit = True
                if abs(s - gs) <= 3 and abs(e - ge) <= 3:
                    exact += 1
                break
        if hit:
            rec += 1
    fp = 0
    for s, e, st in orfs:
        if not any(overlaps((s, e), (gs, ge), 0.5) and st == gst
                   for gs, ge, gst, _ in gold):
            fp += 1
    n = max(1, len(gold))
    return dict(recall90=rec / n, exact=exact / n, n_orfs=len(orfs),
                fp_rate=(fp / len(orfs) if orfs else 0.0))


METHODS = [
    ("ours_atg",          lambda s: run_ours(s, 11, ["ATG"])),
    ("ours_atg_collapse", lambda s: run_ours(s, 11, ["ATG"], collapse=True)),
    ("ours_atg_gtg_ttg",  lambda s: run_ours(s, 11, ["ATG", "GTG", "TTG"])),
    ("ours_t1_atg",       lambda s: run_ours(s, 1, ["ATG"])),
    ("ours_50aa_collapse", lambda s: run_ours(s, 11, ["ATG"], min_aa=50, collapse=True)),
    ("pyrodigal_single",  lambda s: run_pyrodigal(s, False)),
    ("prodigal_meta",     lambda s: run_pyrodigal(s, True)),
    ("pyrodigal_rv",      lambda s: run_pyrodigal_viral(s, "pyrodigal_rv")),
    ("pyrodigal_gv",      lambda s: run_pyrodigal_viral(s, "pyrodigal_gv")),
    ("orfipy",            run_orfipy),
]


def main():
    genomes = read_fasta(os.path.join(HERE, "gold_genomes.fna"))
    gold = load_gold()
    genomes = [(n, s) for n, s in genomes if n in gold]
    print(f"基因组 {len(genomes)}  金标准 CDS {sum(len(gold[n]) for n,_ in genomes)}")
    print()

    acc = {m: [] for m, _ in METHODS}
    per = []
    for name, seq in genomes:
        g = gold[name]
        row = {"genome": name, "n_gold": len(g)}
        for mname, fn in METHODS:
            try:
                orfs = fn(seq)
                sc = score(orfs, g)
            except Exception as e:
                sc = dict(recall90=0.0, exact=0.0, n_orfs=0, fp_rate=0.0,
                          error=str(e)[:80])
            acc[mname].append(sc)
            row[mname] = sc
        per.append(row)

    def mean(vals, k):
        xs = [v[k] for v in vals if not v.get("error")]
        return sum(xs) / len(xs) if xs else 0.0

    print(f"{'方法':<20} {'召回90':>8} {'精确边界':>9} {'ORF总数':>9} {'假阳性率':>9}")
    print("-" * 62)
    rows = []
    for mname, _ in METHODS:
        v = acc[mname]
        err = sum(1 for x in v if x.get("error"))
        r = mean(v, "recall90"); e = mean(v, "exact")
        n = sum(x["n_orfs"] for x in v) / len(v); f = mean(v, "fp_rate")
        flag = f"  ({err} 失败)" if err else ""
        print(f"{mname:<20} {r*100:7.1f}% {e*100:8.1f}% {n:9.1f} {f*100:8.1f}%{flag}")
        rows.append(dict(method=mname, recall90=r, exact=e, mean_orfs=n, fp_rate=f,
                         n_failed=err))
    json.dump(dict(per_genome=per, summary=rows),
              open(os.path.join(HERE, "orf_method_compare.json"), "w"),
              ensure_ascii=False, indent=1)
    print()
    print("写入 validation/orf_method_compare.json")


if __name__ == "__main__":
    main()
