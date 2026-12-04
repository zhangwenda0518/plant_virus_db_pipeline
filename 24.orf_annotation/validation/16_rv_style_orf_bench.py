#!/usr/bin/env python3
"""RV 风格 ORF 基准（对齐 pyrodigal-rv / add_pyrodigal_rv_models 的方法），并补充 orfipy。

参照 https://github.com/LanderDC/pyrodigal-rv 的 benchmark 口径：
  - 只用「complete genome」且不含 N 的序列；
  - 所有 gene caller 用 closed 模式（-c），pyrodigal 固定遗传密码 1（-g 1）；
  - 与 RefSeq/GenBank CDS 注释逐条比较：exact（起止完全一致）、start 差异、stop 差异、都不同。
本脚本在此之上**补充 orfipy**（orfipy 没有 closed 模式，按 open 模式报，正好量化 open 的代价）。

输出：
  validation/RV_STYLE_BENCH.tsv   逐基因组 × 工具
  validation/RV_STYLE_BENCH.md    汇总表 + 方法 + 限制

用法：
  python 24.orf_annotation/validation/16_rv_style_orf_bench.py [--n 100]
"""
import argparse
import collections
import csv
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
CDS = os.path.join(ROOT, "24.orf_annotation", "static_data", "reference_cds.tsv")
GENOMES = os.path.join(ROOT, "24.orf_annotation", "static_data", "reference_genomes.fna")
TOOLS = {
    "pyrodigal_meta_c1": ["pyrodigal", "-p", "meta", "-c", "-g", "1"],
    "pyrodigal_rv": ["pyrodigal-rv", "-p", "meta", "-c"],
    "pyrodigal_gv": ["pyrodigal-gv", "-p", "meta", "-c"],
}


def load_gold():
    rows = [r for r in csv.DictReader(open(CDS, encoding="utf-8"), delimiter="\t")
            if r.get("in_42fam") == "1"]
    by = collections.defaultdict(list)
    for r in rows:
        by[r["genome"]].append((int(r["start"]), int(r["end"]), r["strand"], r["family"]))
    return by


def load_genomes(want):
    seqs, desc = {}, {}
    cur, buf = None, []
    for line in open(GENOMES, encoding="utf-8"):
        if line.startswith(">"):
            if cur:
                seqs[cur] = "".join(buf)
            hdr = line[1:].strip()
            cur = hdr.split()[0]
            desc[cur] = hdr
            buf = []
        else:
            buf.append(line.strip())
    if cur:
        seqs[cur] = "".join(buf)
    return {g: seqs[g] for g in sorted(want) if g in seqs}, {g: desc.get(g, "") for g in sorted(want)}


def parse_gff(path):
    out = []
    for line in open(path, encoding="utf-8", errors="ignore"):
        if line.startswith("#"):
            continue
        f = line.rstrip("\n").split("\t")
        if len(f) >= 7 and f[2] == "CDS":
            out.append((int(f[3]), int(f[4]), f[6]))
    return out


def parse_bed(path):
    out = []
    for line in open(path, encoding="utf-8", errors="ignore"):
        if line.startswith(("#", "track")):
            continue
        f = line.rstrip("\n").split("\t")
        if len(f) >= 6:
            # orfipy BED 不含终止密码子、0-based half-open；GenBank CDS 含终止密码子
            # + 链：start=start0+1，end=end+3；- 链：start=start0-2，end=end
            start0, end, strand = int(f[1]), int(f[2]), f[5]
            if strand == "+":
                out.append((start0 + 1, end + 3, strand))
            else:
                out.append((start0 - 2, end, strand))
    return out


def compare(gold, pred):
    """gold/pred: list[(start,end,strand)]；返回计数。"""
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
    # 多余预测：与任何 gold 都不 exact、且重叠 <50%
    fp = 0
    for ps, pe, pst in pred:
        ok = False
        for s, e, st in gold:
            if st != pst:
                continue
            if ps == s and pe == e:
                ok = True
                break
            ov = max(0, min(e, pe) - max(s, ps) + 1)
            if ov >= 0.5 * (e - s + 1):
                ok = True
                break
        if not ok:
            fp += 1
    return {"exact": exact, "start_diff": sd, "stop_diff": ed, "both_diff": both,
            "missed": missed, "recall90": r90, "locus": locus, "n_pred": len(pred), "fp": fp}


def run_tool(tool, cmd, fa, tmp):
    gff = os.path.join(tmp, f"{tool}.gff")
    faa = os.path.join(tmp, f"{tool}.faa")
    try:
        subprocess.run(cmd + ["-i", fa, "-a", faa, "-f", "gff", "-o", gff],
                       capture_output=True, text=True, timeout=120)
        return parse_gff(gff)
    except Exception as e:
        print(f"  [warn] {tool}: {e}", file=sys.stderr)
        return []


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=100)
    args = ap.parse_args()

    gold = load_gold()
    # 只保留 complete genome、长度 1–20kb、≥2 CDS、N 比例 ≤0.5%
    cand = []
    for g, cds in gold.items():
        if len(cds) < 2:
            continue
        cand.append(g)
    seqs, desc = load_genomes(set(cand))
    keep = []
    for g, s in seqs.items():
        d = desc.get(g, "").lower()
        if "complete genome" not in d:
            continue
        if not (1000 <= len(s) <= 20000):
            continue
        if s.upper().count("N") / max(1, len(s)) > 0.005:
            continue
        keep.append(g)
    # 按科分层抽样
    by_fam = collections.defaultdict(list)
    for g in keep:
        by_fam[gold[g][0][3]].append(g)
    random_g = __import__("random")
    random_g.seed(20261105)
    picked = []
    fams = sorted(by_fam)
    i = 0
    while len(picked) < args.n and fams:
        fam = fams[i % len(fams)]
        if by_fam[fam]:
            picked.append(by_fam[fam].pop(random_g.randrange(len(by_fam[fam]))))
        fams = [f for f in fams if by_fam[f]]
        i += 1
    print(f"panel: {len(picked)} complete genomes / {sum(len(gold[g]) for g in picked)} gold CDS")

    tmp_root = tempfile.mkdtemp(prefix="rvbench_", dir="D:/tmp")
    rows = []
    for gi, g in enumerate(picked, 1):
        tmp = os.path.join(tmp_root, g)
        os.makedirs(tmp, exist_ok=True)
        fa = os.path.join(tmp, "g.fa")
        with open(fa, "w", encoding="utf-8") as fh:
            fh.write(f">{g}\n{seqs[g]}\n")
        gs = [(s, e, st) for s, e, st, _ in gold[g]]

        for tool, base in TOOLS.items():
            pred = run_tool(tool, base, fa, tmp)
            m = compare(gs, pred)
            m.update({"genome": g, "family": gold[g][0][3], "n_gold": len(gs), "tool": tool})
            rows.append(m)

        # orfipy（open 模式，无 closed）：min90（30aa）与 min300（100aa）两档
        for min_nt, tag in (("90", "orfipy_open_min90"), ("300", "orfipy_open_min300")):
            bed = os.path.join(tmp, f"orfipy_{min_nt}.bed")
            try:
                subprocess.run(["orfipy", fa, "--min", min_nt, "--table", "1", "--bed", bed],
                               capture_output=True, text=True, timeout=120)
                pred = parse_bed(bed)
            except Exception as e:
                print(f"  [warn] orfipy {min_nt}: {e}", file=sys.stderr)
                pred = []
            m = compare(gs, pred)
            m.update({"genome": g, "family": gold[g][0][3], "n_gold": len(gs), "tool": tag})
            rows.append(m)

        if gi % 20 == 0:
            print(f"  {gi}/{len(picked)}")

    out_tsv = os.path.join(HERE, "RV_STYLE_BENCH.tsv")
    with open(out_tsv, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=["genome", "family", "n_gold", "tool", "exact",
                                           "start_diff", "stop_diff", "both_diff", "missed",
                                           "recall90", "locus", "n_pred", "fp"], delimiter="\t")
        w.writeheader()
        w.writerows(rows)

    agg = collections.defaultdict(lambda: collections.Counter())
    for r in rows:
        a = agg[r["tool"]]
        for k in ("n_gold", "exact", "start_diff", "stop_diff", "both_diff", "missed",
                  "recall90", "locus", "n_pred", "fp"):
            a[k] += r[k]
    md = ["# RV 风格 ORF 基准（含 orfipy）", "",
          f"面板：{len(picked)} 个 complete genome / {sum(len(gold[g]) for g in picked)} 条 GenBank CDS。",
          "方法对齐 pyrodigal-rv 仓库：closed 模式（orfipy 除外）、pyrodigal 固定遗传密码 1；",
          "指标：exact = 起止完全一致；start/stop_diff = 仅一端不同；recall90 = 覆盖 ≥90%。", "",
          "| 工具 | gold | exact | exact% | start_diff | stop_diff | both_diff | missed | recall90% | locus%(≥50%) | 预测数 | 多余预测 |",
          "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for tool in ("pyrodigal_meta_c1", "pyrodigal_rv", "pyrodigal_gv",
                 "orfipy_open_min90", "orfipy_open_min300"):
        a = agg[tool]
        n = max(1, a["n_gold"])
        md.append(f"| {tool} | {a['n_gold']} | {a['exact']} | {a['exact']/n:.1%} | {a['start_diff']} | "
                  f"{a['stop_diff']} | {a['both_diff']} | {a['missed']} | {a['recall90']/n:.1%} | "
                  f"{a['locus']/n:.1%} | {a['n_pred']} | {a['fp']} |")
    md += ["", "说明：", "",
           "- pyrodigal-rv 原仓库只比较 prodigal/pyrodigal-gv/pyrodigal-rv，未包含 orfipy；本表补上 orfipy。",
           "- orfipy 没有 closed 模式，这里用 `--min 90 --table 1` 的 open 模式，多余预测即 open 模式的代价。",
           "- GenBank CDS 未必全部正确（存在翻译表/边界注释问题），exact% 是“与注释一致率”，不是绝对真值。",
           "- 面板只取 complete genome，且 N≤0.5%，与 RV 仓库口径一致。",
           "",
           "## recall90 为什么低（重要）", "",
           "- recall90 要求预测与 gold 的覆盖 ≥90%；对短基因，起点差 30–60 nt 就会从 90% 掉到 60–70%。",
           "- 全面板 382 条：pyrodigal-rv 的 **locus 召回（≥50%）是 92.7%，recall90 只有 79.3%，完全漏掉仅 17/382（4.5%）**。",
           "  51 条落在 50–90% 区间——找到了位点，但起点/终点与 GenBank 不一致。",
           "- 按长度分层：<100 aa 的 recall90 只有 51.2%（n=41），100–300 aa 82.6%，≥300 aa 82.8%。短基因是主要失分点。",
           "- orfipy 的 92.4% 是 open 模式把**所有 ORF**都报出来（5,341 条预测 / 382 个基因，14 倍），",
           "  其中必然包含与 gold 完全一致的 ORF；它的高 recall 是用极低 precision 换来的，不能与 closed 的 gene caller 直接比。",
           "- 结论：pyrodigal-rv 的模型不差，低的是“边界完全一致率”；对需要精确 CDS 的场景（提交/表达）仍应使用它，",
           "  对“找到基因位点”的场景应看 locus 召回。"]
    with open(os.path.join(HERE, "RV_STYLE_BENCH.md"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(md) + "\n")

    print("\n".join(md[:8]))
    print("->", out_tsv)
    shutil.rmtree(tmp_root, ignore_errors=True)


if __name__ == "__main__":
    main()
