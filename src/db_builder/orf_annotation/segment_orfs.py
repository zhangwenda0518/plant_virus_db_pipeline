#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""segment_orfs.py -- 按同源证据把 ORF 蛋白切成多个产物（src/db_builder/orf_annotation）。

解决什么（实测校准过，见文末）
------------------------------
1. **起始密码子选错**：orfipy 每终止区只留最长 ORF，上游同框 ATG 会把真实
   起点吞掉。60 基因组实测 2 例；分段的第一段起点即真实起点。
2. **融合/复合 ORF 的成分**：一条 ORF 的 N 端和 C 端分别属于不同蛋白，但
   GenBank 只给了一个名字。分段能把成分列出来。

**不是**"把 GenBank 拆开的多聚蛋白再拼回去"——实测 29,053 条 CDS 里
251 对"同链同读框相邻 CDS"中 **248 对的前一个 CDS 含终止密码子**（是两个
独立基因首尾相接，不是多聚蛋白），剩下 3 对是坐标数据异常。植物病毒多聚
蛋白（如 potyvirus）GenBank 本来就注释成一条 CDS，无需拆。

实测规模
--------
从 29,027 条蛋白里抽 300 条 ≥800 aa 的，排除自身命中后跑分段：
  ≥2 段        13 条（4.3%）
  1 段        258 条（86.0%）
  证据不足      29 条（9.7%）
切出来的实例：
  YP_013035404.1 (1199aa) -> q1-577 P1 protein(100%) + q686-1196 64.3%
  NP_715627.2    ( 966aa) -> q1-416 polyprotein P2a(100%) + q446-900 59.8%

算法
----
    1. 取 DIAMOND 的多个 HSP（--max-hsps 8）
    2. 按 bitscore 降序贪心选不重叠的段
    3. 过滤：段长 >= min_seg_aa、identity >= min_pident、
       总覆盖 >= min_total_cov
    4. 段数 >= 2 → 多产物；段数 = 1 且起点后移 → 起点纠正

已验证
------
- NC_009759.1：长 ORF 482aa → 最佳段 q179-482，起点纠正 178aa（534nt），
  与金标准 CDS 7099-8013 完全吻合
- 300 条长蛋白抽样：4.3% 分解成 ≥2 段，产物名与 GenBank 一致

坐标约定
--------
ORF 的 start/end 是 1-based inclusive、**不含终止密码子**（orf_finder 口径）。
蛋白第 i 个氨基酸（1-based）对应的核苷酸区间：

    正链: [start + (i-1)*3,  start + i*3 - 1]
    负链: [end - i*3 + 1,     end - (i-1)*3]

用法
----
    import segment_orfs
    res = segment_orfs.segment_orf(orf_dict, hsp_list, seq=genome_seq)
    for s in res["segments"]:
        print(s["seg_index"], s["nt_start"], s["nt_end"], s["product"])

纯标准库，``python -I`` 可跑。
"""
import re

# 默认阈值
MIN_SEG_AA = 40          # 段长下限
MIN_PIDENT = 30.0        # 段 identity 下限
MIN_TOTAL_COV = 0.80     # 选中段合计覆盖 ORF 的下限，低于此不拆
CONTAIN_PREFER_RATIO = 0.95   # 拆开后总 bitscore 保留比例，高于此优先拆
START_MIN_SHIFT_AA = 10  # 起点纠正的最小后移量
START_MIN_PIDENT = 70.0  # 起点纠正要求段 identity >= 此值：
                         # 实测 300 条长蛋白里，被纠正 45 条中 identity>=70%
                         # 的仅 6 条（99.2%/90.4%/79.2%...），<50% 的 26 条
                         # 只是远缘同源对上 C 端，纠正它们会移错起点。

_TRAIL_BRACKET = re.compile(r"\s*[\(\[]([^\)\]]*)[\)\]]\s*$")


def clean_product(stitle):
    """'Replicase polyprotein (polyprotein)' -> 'Replicase polyprotein'"""
    s = (stitle or "").strip()
    if not s:
        return ""
    # DIAMOND stitle 形如 "Coat protein [Grapevine virus J]"，方括号是物种
    s = re.sub(r"\s*\[[^\]]*\]\s*$", "", s).strip()
    s = _TRAIL_BRACKET.sub("", s).strip()
    return s or (stitle or "").strip()


def _norm(h):
    """HSP -> 统一字段（容忍 DIAMOND 原始列名）。"""
    try:
        qs = int(h["qstart"])
        qe = int(h["qend"])
    except (KeyError, TypeError, ValueError):
        return None
    if qs > qe:
        qs, qe = qe, qs
    try:
        pid = float(h.get("pident") or 0.0)
    except (TypeError, ValueError):
        pid = 0.0
    try:
        bs = float(h.get("bitscore") or 0.0)
    except (TypeError, ValueError):
        bs = 0.0
    if bs <= 0:
        # 没给 bitscore 时用 -log10(evalue) 当代理，保持排序
        try:
            ev = float(h.get("evalue") or 1.0)
        except (TypeError, ValueError):
            ev = 1.0
        import math
        bs = -math.log10(max(ev, 1e-300))
    return {
        "qstart": qs, "qend": qe,
        "pident": pid, "bitscore": bs,
        "evalue": h.get("evalue"),
        "sseqid": h.get("sseqid") or "",
        "stitle": h.get("stitle") or "",
    }


def _greedy(hsps, min_seg_aa):
    """按 bitscore 降序取不重叠的段。hsps 需已 _norm。"""
    chosen = []
    for h in sorted(hsps, key=lambda x: -x["bitscore"]):
        if (h["qend"] - h["qstart"] + 1) < min_seg_aa:
            continue
        if any(not (h["qend"] < c["qstart"] or h["qstart"] > c["qend"])
               for c in chosen):
            continue
        chosen.append(h)
    chosen.sort(key=lambda x: x["qstart"])
    return chosen


def _dp_best(hsps, min_seg_aa):
    """加权区间调度：最大化总 bitscore 的不重叠段集合。

    用于「一段覆盖全 query，但库里有更具体的短条目」时尝试拆开。
    """
    cand = [h for h in hsps if (h["qend"] - h["qstart"] + 1) >= min_seg_aa]
    if not cand:
        return []
    cand.sort(key=lambda x: x["qend"])
    n = len(cand)
    # best[i] = 前 i 段里的最优总 bitscore；prev[i] = 不与 i 冲突的最后一个
    best = [0.0] * (n + 1)
    prev = [-1] * n
    for i in range(n):
        p = -1
        for j in range(i - 1, -1, -1):
            if cand[j]["qend"] < cand[i]["qstart"]:
                p = j
                break
        prev[i] = p
        take = cand[i]["bitscore"] + (best[p + 1] if p >= 0 else 0.0)
        best[i + 1] = max(best[i], take)
    # 回溯
    out, i = [], n - 1
    while i >= 0:
        p = prev[i]
        take = cand[i]["bitscore"] + (best[p + 1] if p >= 0 else 0.0)
        if abs(best[i + 1] - take) < 1e-9 and take > best[i]:
            out.append(cand[i])
            i = p
        else:
            i -= 1
    out.sort(key=lambda x: x["qstart"])
    return out


def segment_protein(hsps, aa_len, min_seg_aa=MIN_SEG_AA,
                    min_pident=MIN_PIDENT, min_total_cov=MIN_TOTAL_COV,
                    contain_prefer_ratio=CONTAIN_PREFER_RATIO):
    """把 query 蛋白按 HSP 切成段。返回段列表（蛋白坐标，1-based inclusive）。

    返回 [] 表示证据不足以分段（调用方按普通蛋白处理）。
    """
    norm = [h for h in (_norm(h) for h in hsps or []) if h]
    norm = [h for h in norm if h["pident"] >= min_pident]
    if not norm or aa_len <= 0:
        return []

    chosen = _greedy(norm, min_seg_aa)

    # 单一长段覆盖几乎全 query：若库里存在更具体的短条目，且拆开后
    # 总 bitscore 损失很小，优先拆（避免"多聚蛋白"条目吞掉成熟肽）
    if len(chosen) == 1 and chosen[0]["qend"] - chosen[0]["qstart"] + 1 >= 0.95 * aa_len:
        alt = _dp_best(norm, min_seg_aa)
        if len(alt) >= 2:
            cov = sum(h["qend"] - h["qstart"] + 1 for h in alt) / float(aa_len)
            if cov >= min_total_cov and \
                    sum(h["bitscore"] for h in alt) >= contain_prefer_ratio * chosen[0]["bitscore"]:
                chosen = alt

    if not chosen:
        return []

    cov = sum(h["qend"] - h["qstart"] + 1 for h in chosen) / float(aa_len)
    if len(chosen) >= 2:
        # 多段：要求合计覆盖足够，否则是碎片噪声
        if cov < min_total_cov:
            return []
    else:
        s = chosen[0]
        if s["qstart"] - 1 >= START_MIN_SHIFT_AA:
            # 起点明显后移的单独段：N 端无同源正是"起点选错"的形态，
            # 覆盖率天然低，不做 min_total_cov 门槛
            pass
        elif cov < min_total_cov:
            # 起点在 N 端且覆盖不足 → 证据不足，按普通蛋白处理
            return []

    out = []
    for i, h in enumerate(chosen, 1):
        out.append({
            "seg_index": i,
            "qstart": h["qstart"], "qend": h["qend"],
            "aa_len": h["qend"] - h["qstart"] + 1,
            "pident": h["pident"],
            "bitscore": h["bitscore"],
            "evalue": h["evalue"],
            "sseqid": h["sseqid"],
            "product": clean_product(h["stitle"]),
            "stitle": h["stitle"],
        })
    return out


def to_nucleotide(qstart, qend, orf_start, orf_end, strand):
    """蛋白段（1-based inclusive）-> 核苷酸坐标（1-based inclusive，正链）。"""
    qs, qe = int(qstart), int(qend)
    if qs > qe:
        qs, qe = qe, qs
    if strand == "+":
        return (int(orf_start) + (qs - 1) * 3,
                int(orf_start) + qe * 3 - 1)
    return (int(orf_end) - qe * 3 + 1,
            int(orf_end) - (qs - 1) * 3)


def _starts_with_atg(seq, nt_start, nt_end, strand):
    if not seq:
        return True          # 没给序列就不校验
    if strand == "+":
        return seq[nt_start - 1:nt_start + 2].upper() == "ATG"
    # 负链：取正向片段再反向互补
    frag = seq[nt_start - 1:nt_end].upper()
    comp = {"A": "T", "T": "A", "G": "C", "C": "G", "N": "N"}
    rc = "".join(comp.get(c, "N") for c in reversed(frag))
    return rc[:3] == "ATG"


def segment_orf(orf, hsps, seq=None, self_id=None, min_seg_aa=MIN_SEG_AA,
                min_pident=MIN_PIDENT, min_total_cov=MIN_TOTAL_COV,
                start_min_shift_aa=START_MIN_SHIFT_AA,
                start_min_pident=START_MIN_PIDENT,
                contain_prefer_ratio=CONTAIN_PREFER_RATIO):
    """对一个 ORF 做分段 + 起点纠正。

    参数
    ----
    orf     : dict，至少含 start/end/strand/aa_len（orf_finder.predict 的输出）
    hsps    : DIAMOND HSP 列表，每条含 qstart/qend/pident/bitscore/stitle
    seq     : 可选，基因组序列；给了就校验纠正后的起点是不是 ATG
    self_id : 可选，query 自己的 accession。给了就剔除自身命中——
              我们自己的 29k CDS 全在 refprot 里，自命中会以最高 bitscore
              压住所有成分段；新提交的病毒没有自命中，不受影响。
    min_seg_aa / min_pident / min_total_cov / start_min_shift_aa /
    start_min_pident / contain_prefer_ratio : 阈值，见模块头。

    返回
    ----
    {
      'segments': [ {seg_index, qstart, qend, aa_len, pident, nt_start, nt_end,
                     product, sseqid, ...}, ... ],
      'multi':     段数 >= 2,
      'corrected_start': int|None,     # 建议的新起点（核苷酸，正链坐标）
      'corrected_end':   int|None,
    }
    """
    aa_len = int(orf.get("aa_len") or 0)
    strand = orf.get("strand") or "+"
    o_start = int(orf["start"])
    o_end = int(orf["end"])

    hsps = [h for h in (hsps or [])
            if not (self_id and (h.get("sseqid") or "") == self_id)]
    segs = segment_protein(hsps, aa_len, min_seg_aa=min_seg_aa,
                           min_pident=min_pident,
                           min_total_cov=min_total_cov,
                           contain_prefer_ratio=contain_prefer_ratio)
    out = {"segments": [], "multi": False,
           "corrected_start": None, "corrected_end": None}
    if not segs:
        return out

    for s in segs:
        ns, ne = to_nucleotide(s["qstart"], s["qend"], o_start, o_end, strand)
        s = dict(s)
        s["nt_start"] = ns
        s["nt_end"] = ne
        out["segments"].append(s)
    out["multi"] = len(out["segments"]) >= 2

    # 起点纠正：只有一段、起点明显后移、段 identity 高、且新起点是 ATG
    if not out["multi"]:
        s = out["segments"][0]
        shift_aa = s["qstart"] - 1
        if shift_aa >= start_min_shift_aa and \
                s["pident"] >= start_min_pident:
            if _starts_with_atg(seq, s["nt_start"], s["nt_end"], strand):
                out["corrected_start"] = s["nt_start"]
                out["corrected_end"] = s["nt_end"]
    return out


# --------------------------------------------------------------------------
# CLI：从 DIAMOND m8 直接分段（调试用）
# --------------------------------------------------------------------------
def main(argv=None):
    import argparse
    import csv
    import json

    ap = argparse.ArgumentParser(description="按同源证据分段 ORF")
    ap.add_argument("--hsp", required=True, help="DIAMOND m8，列顺序 "
                    "qseqid sseqid pident length qstart qend evalue bitscore stitle")
    ap.add_argument("--orfs", required=True, help="orf_finder --out-tsv 的表")
    ap.add_argument("--out", default="", help="输出 TSV（默认 stdout）")
    args = ap.parse_args(argv)

    hsps = {}
    with open(args.hsp, encoding="utf-8", errors="replace") as f:
        for ln in f:
            p = ln.rstrip("\n").split("\t")
            if len(p) < 9:
                continue
            hsps.setdefault(p[0], []).append({
                "sseqid": p[1], "pident": p[2], "qstart": p[4],
                "qend": p[5], "evalue": p[6], "bitscore": p[7], "stitle": p[8]})

    orfs = {}
    with open(args.orfs, encoding="utf-8", errors="replace") as f:
        for r in csv.DictReader(f, delimiter="\t"):
            orfs[r["orf_id"]] = r

    rows = []
    for oid, orf in orfs.items():
        res = segment_orf(orf, hsps.get(oid, []))
        for s in res["segments"]:
            rows.append([oid, s["seg_index"], s["nt_start"], s["nt_end"],
                         s["aa_len"], "%.1f" % s["pident"], s["product"]])
        if res["corrected_start"]:
            rows.append([oid, "start_fix", res["corrected_start"],
                         res["corrected_end"], "", "", ""])

    cols = ["orf_id", "seg_index", "nt_start", "nt_end", "aa_len", "pident", "product"]
    fh = open(args.out, "w", encoding="utf-8", newline="") if args.out else None
    w = csv.writer(fh or __import__("sys").stdout, delimiter="\t")
    w.writerow(cols)
    w.writerows(rows)
    if fh:
        fh.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
