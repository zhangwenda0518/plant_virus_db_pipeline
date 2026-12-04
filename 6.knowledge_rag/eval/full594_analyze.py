# -*- coding: utf-8 -*-
"""Paired analysis for the full-594 production e2e run (workstream A).

Compares  e2e_rag_v1_full594_prod.jsonl  (new production retrieval config)
against  e2e_rag_v1_fusion_prod_594.jsonl (older cap2/k12 config) on the
same 594 ids, and emits a JSON blob + a markdown table block.

    python -I -X utf8 6.knowledge_rag/eval/full594_analyze.py
"""
from __future__ import annotations

import collections
import json
import math
import random
import re
import unicodedata
from pathlib import Path

HERE = Path(__file__).resolve().parent
NEW = HERE / "e2e_rag_v1_full594_prod.jsonl"
OLD = HERE / "e2e_rag_v1_fusion_prod_594.jsonl"
QFILE = HERE / "eval_dataset_v1_clean.jsonl"
SPANS = HERE / "gold_spans_594.jsonl"
OUT_JSON = HERE / "full594_stats.json"
OUT_MD = HERE / "full594_analysis.md"

SRC_ORDER = ["CountryRegs", "DPV", "ICTV", "Papers"]
REFUSAL_PATTERNS = [
    "the retrieved fragments do not",
    "no fragment",
    "relevant information was not found",
]


# ---------- helpers -------------------------------------------------------
def toks(s: str) -> list:
    s = unicodedata.normalize("NFKC", s or "").lower()
    s = re.sub(r"[^a-z0-9]+", " ", s)
    return s.split()


def norm(s: str) -> str:
    return " ".join(toks(s))


def load_jsonl(p: Path) -> list:
    out = []
    for line in p.read_text(encoding="utf-8").splitlines():
        if line.strip():
            try:
                out.append(json.loads(line))
            except Exception:
                pass
    return out


def pct(x: float) -> str:
    return "%.1f%%" % (100.0 * x)


def mcnemar_exact(b: int, c: int) -> float:
    """Two-sided exact binomial McNemar p-value on discordant pairs."""
    n = b + c
    if n == 0:
        return 1.0
    k = min(b, c)
    tail = sum(math.comb(n, i) for i in range(0, k + 1)) / (2 ** n)
    return min(1.0, 2.0 * tail)


def bootstrap_delta(pairs: list, reps: int = 10000, seed: int = 20261123):
    """Paired bootstrap 95% CI for delta correct rate (new - old)."""
    rng = random.Random(seed)
    n = len(pairs)
    if n == 0:
        return (0.0, 0.0, 0.0)
    obs = sum(y - x for x, y in pairs) / n
    deltas = []
    for _ in range(reps):
        s = 0
        for _ in range(n):
            x, y = pairs[rng.randrange(n)]
            s += y - x
        deltas.append(s / n)
    deltas.sort()
    return (obs, deltas[int(0.025 * reps)], deltas[int(0.975 * reps) - 1])


def pctl(vals: list, q: float) -> int:
    if not vals:
        return 0
    v = sorted(vals)
    i = min(len(v) - 1, int(len(v) * q))
    return v[i]


def is_refusal(ans: str) -> tuple:
    a = (ans or "").strip().lower()
    hits = [p for p in REFUSAL_PATTERNS if a.startswith(p)]
    return (bool(hits), hits)


# ---------- load ---------------------------------------------------------
new = {r["id"]: r for r in load_jsonl(NEW)}
old = {r["id"]: r for r in load_jsonl(OLD)}
rows = load_jsonl(QFILE)
spans = {r["id"]: [toks(s) for s in r.get("spans") or []] for r in load_jsonl(SPANS)}
qs = {}
for r in rows:
    src = ""
    for a in r.get("anchors") or []:
        if a.get("source"):
            src = a["source"]
            break
    qs[r["id"]] = {"src": src, "question": r["question"],
                   "anchors": [a for a in (r.get("anchors") or []) if a.get("title")]}

ids = [r["id"] for r in rows]
paired = [i for i in ids if i in new and i in old]
new_err = [i for i in new if "error" in new[i]]
old_err = [i for i in old if "error" in old[i]]


def c2(r):
    return int(r.get("correctness") or 0) == 2


def g1(r):
    return int(r.get("grounded") or 0) == 1


def h1(r):
    return int(r.get("hallucination") or 0) == 1


def rate(rs, fn):
    return (sum(1 for r in rs if fn(r)) / len(rs)) if rs else 0.0


# ---------- overall ------------------------------------------------------
def block(sel):
    n = len(sel)
    o = [old[i] for i in sel]
    w = [new[i] for i in sel]
    imp = [i for i in sel if not c2(old[i]) and c2(new[i])]
    reg = [i for i in sel if c2(old[i]) and not c2(new[i])]
    stay = [i for i in sel if c2(old[i]) and c2(new[i])]
    both_bad = [i for i in sel if not c2(old[i]) and not c2(new[i])]
    d, lo, hi = bootstrap_delta([(c2(old[i]), c2(new[i])) for i in sel])
    ref_new = [i for i in sel if is_refusal(new[i].get("answer", ""))[0]]
    ref_old = [i for i in sel if is_refusal(old[i].get("answer", ""))[0]]
    empty_new = [i for i in sel if len((new[i].get("answer") or "").strip()) < 50]
    lat_o = [old[i].get("latency_ms") or 0 for i in sel]
    lat_n = [new[i].get("latency_ms") or 0 for i in sel]
    bl = {
        "n": n,
        "old_correct": len(stay) + len(reg),
        "new_correct": len(stay) + len(imp),
        "old_correct_rate": rate(o, c2),
        "new_correct_rate": rate(w, c2),
        "delta": d,
        "ci95": [lo, hi],
        "improved": len(imp),
        "regressed": len(reg),
        "both_correct": len(stay),
        "both_wrong": len(both_bad),
        "mcnemar_p": mcnemar_exact(len(reg), len(imp)),
        "old_dist": dict(collections.Counter(int(r.get("correctness") or 0) for r in o)),
        "new_dist": dict(collections.Counter(int(r.get("correctness") or 0) for r in w)),
        "old_partial_rate": rate(o, lambda r: int(r.get("correctness") or 0) == 1),
        "new_partial_rate": rate(w, lambda r: int(r.get("correctness") or 0) == 1),
        "old_wrong_rate": rate(o, lambda r: int(r.get("correctness") or 0) == 0),
        "new_wrong_rate": rate(w, lambda r: int(r.get("correctness") or 0) == 0),
        "old_grounded_rate": rate(o, g1),
        "new_grounded_rate": rate(w, g1),
        "old_halluc_rate": rate(o, h1),
        "new_halluc_rate": rate(w, h1),
        "old_refusals": len(ref_old),
        "new_refusals": len(ref_new),
        "new_refusal_ids": ref_new[:20],
        "old_anchor_citation_rate": rate(o, lambda r: bool(r.get("anchor_hit_in_citations"))),
        "new_anchor_citation_rate": rate(w, lambda r: bool(r.get("anchor_hit_in_citations"))),
        "new_anchor_section_rate": rate(w, lambda r: bool(r.get("anchor_section_hit"))),
        "new_anchor_section_defined_n": len([i for i in sel if any(
            (a.get("section") or "").strip() for a in qs[i]["anchors"])]),
        "new_anchor_section_rate_defined": rate(
            [new[i] for i in sel if any((a.get("section") or "").strip()
                                        for a in qs[i]["anchors"])],
            lambda r: bool(r.get("anchor_section_hit"))),
        "old_lat_mean": int(sum(lat_o) / n) if n else 0,
        "new_lat_mean": int(sum(lat_n) / n) if n else 0,
        "old_lat_p50": pctl(lat_o, 0.5),
        "new_lat_p50": pctl(lat_n, 0.5),
        "old_lat_p90": pctl(lat_o, 0.9),
        "new_lat_p90": pctl(lat_n, 0.9),
        "new_empty": len(empty_new),
        "new_citation_valid": rate(w, lambda r: bool(r.get("citation_valid"))),
    }
    return bl


overall = block(paired)

# ---------- per source ---------------------------------------------------
per_src = {}
for s in SRC_ORDER:
    sel = [i for i in paired if qs[i]["src"] == s]
    if sel:
        per_src[s] = block(sel)

# ---------- gold-span coverage in NEW answers ----------------------------
cov = {"n_with_spans": 0, "mean_cov": 0.0, "full": 0.0, "by_src": {}}
cov_rows = []
for i in paired:
    sp = spans.get(i) or []
    if not sp:
        continue
    ans_tokens = set(toks(new[i].get("answer", "")))
    ans_str = " " + norm(new[i].get("answer", "")) + " "
    set_hit = sum(1 for st in sp if st and all(t in ans_tokens for t in st))
    sub_hit = sum(1 for st in sp if st and (" " + " ".join(st) + " ") in ans_str)
    cov_rows.append({
        "id": i, "src": qs[i]["src"], "n_spans": len(sp),
        "set_cov": set_hit / len(sp), "sub_cov": sub_hit / len(sp),
        "full_set": set_hit == len(sp), "full_sub": sub_hit == len(sp),
        "new_correct": c2(new[i]), "old_correct": c2(old[i]),
    })
if cov_rows:
    cov["n_with_spans"] = len(cov_rows)
    cov["mean_cov"] = sum(r["set_cov"] for r in cov_rows) / len(cov_rows)
    cov["full"] = sum(1 for r in cov_rows if r["full_set"]) / len(cov_rows)
    cov["mean_cov_substring"] = sum(r["sub_cov"] for r in cov_rows) / len(cov_rows)
    cov["full_substring"] = sum(1 for r in cov_rows if r["full_sub"]) / len(cov_rows)
    # same metric on the OLD answers, for reference only
    old_cov = []
    for i in paired:
        sp = spans.get(i) or []
        if not sp:
            continue
        at = set(toks(old[i].get("answer", "")))
        st = " " + norm(old[i].get("answer", "")) + " "
        sh = sum(1 for s in sp if s and all(t in at for t in s))
        bh = sum(1 for s in sp if s and (" " + " ".join(s) + " ") in st)
        old_cov.append((sh / len(sp), sh == len(sp), bh / len(sp), bh == len(sp)))
    if old_cov:
        cov["old_reference"] = {
            "n": len(old_cov),
            "mean_cov": sum(x[0] for x in old_cov) / len(old_cov),
            "full": sum(1 for x in old_cov if x[1]) / len(old_cov),
            "mean_cov_substring": sum(x[2] for x in old_cov) / len(old_cov),
            "full_substring": sum(1 for x in old_cov if x[3]) / len(old_cov),
        }
    for s in SRC_ORDER:
        rs = [r for r in cov_rows if r["src"] == s]
        if rs:
            cov["by_src"][s] = {
                "n": len(rs),
                "mean_cov": sum(r["set_cov"] for r in rs) / len(rs),
                "full": sum(1 for r in rs if r["full_set"]) / len(rs),
                "mean_cov_substring": sum(r["sub_cov"] for r in rs) / len(rs),
                "full_substring": sum(1 for r in rs if r["full_sub"]) / len(rs),
            }
    for lab, fn in (("new_correct", lambda r: r["new_correct"]),
                    ("new_wrong", lambda r: not r["new_correct"]),
                    ("old_correct", lambda r: r["old_correct"]),
                    ("old_wrong", lambda r: not r["old_correct"])):
        rs = [r for r in cov_rows if fn(r)]
        if rs:
            cov.setdefault("strat", {})[lab] = {
                "n": len(rs),
                "mean_cov": sum(r["set_cov"] for r in rs) / len(rs),
                "full": sum(1 for r in rs if r["full_set"]) / len(rs),
            }

# ---------- answer shape -------------------------------------------------
lens_new = [len((new[i].get("answer") or "")) for i in paired]
lens_old = [len((old[i].get("answer") or "")) for i in paired]
nsrc_new = [len(new[i].get("sources") or []) for i in paired]
shape = {
    "new_mean_answer_chars": int(sum(lens_new) / len(lens_new)) if lens_new else 0,
    "old_mean_answer_chars": int(sum(lens_old) / len(lens_old)) if lens_old else 0,
    "new_mean_sources": round(sum(nsrc_new) / len(nsrc_new), 2) if nsrc_new else 0,
    "new_routes": dict(collections.Counter(new[i].get("route") for i in paired)),
    "new_empty_ids": [i for i in paired if len((new[i].get("answer") or "").strip()) < 50][:20],
}

# ---------- anomalies ----------------------------------------------------
id_counts = collections.Counter(r["id"] for r in load_jsonl(NEW))
lat_all = [new[i].get("latency_ms") or 0 for i in paired]
ref_patterns = collections.Counter()
for i in paired:
    for p in is_refusal(new[i].get("answer", ""))[1]:
        ref_patterns[p] += 1
anom = {
    "new_file_duplicate_ids": [k for k, v in id_counts.items() if v > 1],
    "new_file_records": sum(id_counts.values()),
    "new_max_latency_ms": max(lat_all) if lat_all else 0,
    "new_latency_gt_60s": sum(1 for x in lat_all if x > 60000),
    "new_latency_gt_90s": sum(1 for x in lat_all if x > 90000),
    "new_refusal_patterns": dict(ref_patterns),
    "new_missing_from_fragments": sum(
        1 for i in paired if "missing from fragments" in (new[i].get("answer") or "").lower()),
    "old_missing_from_fragments": sum(
        1 for i in paired if "missing from fragments" in (old[i].get("answer") or "").lower()),
    "new_zero_source_records": [i for i in paired if not (new[i].get("sources") or [])][:10],
    "new_empty_ids_all": [i for i in paired if len((new[i].get("answer") or "").strip()) < 50],
    "new_error_ids": [i for i in paired if "error" in new[i]],
    "old_error_ids": [i for i in paired if "error" in old[i]],
    "new_short_200_ids": [i for i in paired
                          if len((new[i].get("answer") or "").strip()) < 200][:20],
}

# ---------- regressions that matter --------------------------------------
reg_ids = [i for i in paired if c2(old[i]) and not c2(new[i])]
imp_ids = [i for i in paired if not c2(old[i]) and c2(new[i])]
detail = []
for i in reg_ids:
    detail.append({
        "id": i, "src": qs[i]["src"], "dir": "regressed",
        "old": int(old[i].get("correctness") or 0),
        "new": int(new[i].get("correctness") or 0),
        "new_refusal": is_refusal(new[i].get("answer", ""))[0],
        "new_hit": bool(new[i].get("anchor_hit_in_citations")),
        "new_sec": bool(new[i].get("anchor_section_hit")),
        "reason": (new[i].get("reason") or "")[:200],
        "question": qs[i]["question"][:160],
    })
for i in imp_ids:
    detail.append({
        "id": i, "src": qs[i]["src"], "dir": "improved",
        "old": int(old[i].get("correctness") or 0),
        "new": int(new[i].get("correctness") or 0),
        "new_hit": bool(new[i].get("anchor_hit_in_citations")),
        "new_sec": bool(new[i].get("anchor_section_hit")),
        "question": qs[i]["question"][:160],
    })

out = {
    "new_file": str(NEW), "old_file": str(OLD),
    "n_new": len(new), "n_old": len(old), "n_paired": len(paired),
    "n_new_errors": len(new_err), "n_old_errors": len(old_err),
    "missing_in_new": [i for i in ids if i not in new][:20],
    "missing_in_old": [i for i in ids if i not in old][:20],
    "overall": overall,
    "per_src": per_src,
    "coverage": cov,
    "shape": shape,
    "anomalies": anom,
    "transitions": detail,
}
OUT_JSON.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")

# ---------- markdown ----------------------------------------------------
L = []
L.append("### 总体（配对 n=%d）" % overall["n"])
L.append("")
L.append("| 指标 | 旧配置 (cap2/k12) | 新配置 (top12/cap2+1/expand) | 变化 |")
L.append("|---|---|---|---|")
L.append("| correctness==2 | %d (%s) | %d (%s) | %+.1f pp |" % (
    overall["old_correct"], pct(overall["old_correct_rate"]),
    overall["new_correct"], pct(overall["new_correct_rate"]),
    100 * (overall["new_correct_rate"] - overall["old_correct_rate"])))
L.append("| partial (==1) | %s | %s | %+.1f pp |" % (
    pct(overall["old_partial_rate"]), pct(overall["new_partial_rate"]),
    100 * (overall["new_partial_rate"] - overall["old_partial_rate"])))
L.append("| wrong/refusal (==0) | %s | %s | %+.1f pp |" % (
    pct(overall["old_wrong_rate"]), pct(overall["new_wrong_rate"]),
    100 * (overall["new_wrong_rate"] - overall["old_wrong_rate"])))
L.append("| grounded==1 | %s | %s | — |" % (
    pct(overall["old_grounded_rate"]), pct(overall["new_grounded_rate"])))
L.append("| hallucination==1 | %s | %s | — |" % (
    pct(overall["old_halluc_rate"]), pct(overall["new_halluc_rate"])))
L.append("| 显式拒答（新） | %d | %d | — |" % (overall["old_refusals"], overall["new_refusals"]))
L.append("| anchor 命中引用 | %s | %s | %+.1f pp |" % (
    pct(overall["old_anchor_citation_rate"]), pct(overall["new_anchor_citation_rate"]),
    100 * (overall["new_anchor_citation_rate"] - overall["old_anchor_citation_rate"])))
L.append("| anchor section 命中（全 594） | n/a（旧run未记录） | %s | — |" % pct(overall["new_anchor_section_rate"]))
L.append("| anchor section 命中（仅有 section 的 %d 题） | n/a | %s | — |" % (
    overall["new_anchor_section_defined_n"], pct(overall["new_anchor_section_rate_defined"])))
L.append("| 延迟 p50 / p90 | %d / %d ms | %d / %d ms | — |" % (
    overall["old_lat_p50"], overall["old_lat_p90"],
    overall["new_lat_p50"], overall["new_lat_p90"]))
L.append("")
L.append("配对转移：both_correct=%d，improved=%d，regressed=%d，both_wrong=%d；"
         "McNemar 精确 p=%.3g；Δcorrect 95%% bootstrap CI [%+.1f, %+.1f] pp" % (
             overall["both_correct"], overall["improved"], overall["regressed"],
             overall["both_wrong"], overall["mcnemar_p"],
             100 * overall["ci95"][0], 100 * overall["ci95"][1]))
L.append("")
L.append("### 分来源")
L.append("")
L.append("| 来源 | n | 旧 correct | 新 correct | Δ pp | Δ 95% CI | improved | regressed | McNemar p |")
L.append("|---|---|---|---|---|---|---|---|---|")
for s in SRC_ORDER:
    if s in per_src:
        b = per_src[s]
        L.append("| %s | %d | %s | %s | %+.1f | [%+.1f, %+.1f] | %d | %d | %.3g |" % (
            s, b["n"], pct(b["old_correct_rate"]), pct(b["new_correct_rate"]),
            100 * (b["new_correct_rate"] - b["old_correct_rate"]),
            100 * b["ci95"][0], 100 * b["ci95"][1],
            b["improved"], b["regressed"], b["mcnemar_p"]))
L.append("")
L.append("| 来源 | anchor引用命中 | section命中 | p50 ms | grounded 新 | halluc 新 | 拒答 新 |")
L.append("|---|---|---|---|---|---|---|")
for s in SRC_ORDER:
    if s in per_src:
        b = per_src[s]
        sec_cell = (pct(b["new_anchor_section_rate_defined"])
                    if b["new_anchor_section_defined_n"] else "n/a（anchor 无 section）")
        L.append("| %s | %s | %s | %d | %s | %s | %d |" % (
            s, pct(b["new_anchor_citation_rate"]), sec_cell,
            b["new_lat_p50"], pct(b["new_grounded_rate"]), pct(b["new_halluc_rate"]),
            b["new_refusals"]))
L.append("")
L.append("### 金标 span 覆盖（新答案，token 匹配）")
L.append("")
L.append("覆盖率均值 %.3f，全 spans 覆盖 %s（子串口径均值 %.3f / 全覆 %s，n=%d）" % (
    cov["mean_cov"], pct(cov["full"]), cov.get("mean_cov_substring", 0),
    pct(cov.get("full_substring", 0)), cov["n_with_spans"]))
orv = cov.get("old_reference")
if orv:
    L.append("")
    L.append("旧答案同口径参考：均值 %.3f，全覆 %s（子串均值 %.3f / 全覆 %s，n=%d）——仅作参照，"
             "旧答案由旧检索配置产生，非配对统计对象。" % (
                 orv["mean_cov"], pct(orv["full"]), orv["mean_cov_substring"],
                 pct(orv["full_substring"]), orv["n"]))
L.append("")
L.append("| 来源 | n | 均值覆盖 | 全覆 | 子串均值 | 子串全覆 |")
L.append("|---|---|---|---|---|---|")
for s in SRC_ORDER:
    c = cov["by_src"].get(s)
    if c:
        L.append("| %s | %d | %.3f | %s | %.3f | %s |" % (
            s, c["n"], c["mean_cov"], pct(c["full"]),
            c["mean_cov_substring"], pct(c["full_substring"])))
if cov.get("strat"):
    L.append("")
    L.append("| 分层 | n | 均值覆盖 | 全覆 |")
    L.append("|---|---|---|---|")
    for k in ("new_correct", "new_wrong", "old_correct", "old_wrong"):
        if k in cov["strat"]:
            v = cov["strat"][k]
            L.append("| %s | %d | %.3f | %s |" % (k, v["n"], v["mean_cov"], pct(v["full"])))
L.append("")
L.append("### 形态")
L.append("")
L.append("新答案均长 %d 字符（旧 %d），平均引用源 %.2f 条，routes=%s，空答案 %d 条，"
         "citation_valid=%s" % (
             shape["new_mean_answer_chars"], shape["old_mean_answer_chars"],
             shape["new_mean_sources"], shape["new_routes"],
             len(shape["new_empty_ids"]), pct(overall["new_citation_valid"])))
L.append("")
L.append("### 异常检查")
L.append("")
L.append("- 输出文件记录数 %d，重复 id %d 个，error 记录 %d 条（旧 %d 条）" % (
    anom["new_file_records"], len(anom["new_file_duplicate_ids"]),
    len(anom["new_error_ids"]), len(anom["old_error_ids"])))
L.append("- 延迟 max %d ms；>60s %d 条；>90s %d 条" % (
    anom["new_max_latency_ms"], anom["new_latency_gt_60s"], anom["new_latency_gt_90s"]))
L.append("- 零引用源记录 %d 条；答案 <50 字符 %d 条；<200 字符 %d 条" % (
    len(anom["new_zero_source_records"]), len(anom["new_empty_ids_all"]),
    len(anom["new_short_200_ids"])))
L.append("- 拒答模式计数：%s" % json.dumps(anom["new_refusal_patterns"], ensure_ascii=False))
L.append("- 答案中出现 “Missing from fragments” 显式缺口说明：新 %d 条 / 旧 %d 条（属证据缺口标注，非拒答）" % (
    anom["new_missing_from_fragments"], anom["old_missing_from_fragments"]))
OUT_MD.write_text("\n".join(L) + "\n", encoding="utf-8")
print("\n".join(L))
print("\nwrote", OUT_JSON)
print("wrote", OUT_MD)
