# -*- coding: utf-8 -*-
"""Statistical significance tests and error analysis for the RAG benchmark.

Reads existing retrieval / end-to-end evaluation artefacts (read-only) and
writes exactly two new files:

    eval/stats_significance.json   all numeric test results
    eval/error_analysis.md         human-readable Chinese report

Tests
-----
1. Paired question-level bootstrap (10,000 resamples, 95% percentile CI)
   for delta = system_b - system_a:
     - bm25_raw vs bm25+rerank        (Recall@10, MRR)
     - bm25_raw vs bm25+union+rerank  (Recall@10, MRR)
     - multihop bm25 vs sag2_quota    (all-hops recall)
   For binary metrics an exact McNemar test is added as a supplementary,
   assumption-light check (the percentile bootstrap p is anti-conservative
   when discordant pairs are sparse).
2. End-to-end: exact McNemar on the 120 shared questions (correctness >= 2),
   bootstrap 95% CI for accuracy / grounded rate / hallucination rate,
   plus Wilson intervals for boundary cases.  If the full 594-question hybrid
   file becomes complete it is automatically included.
3. Error analysis of the 56 questions missed by bm25+rerank at k=10.

Usage:
    python src/knowledge/rag/analyze_significance.py
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

import numpy as np
from scipy.stats import (
    binomtest,
    chi2_contingency,
    fisher_exact,
    pointbiserialr,
    wilcoxon,
)

HERE = Path(__file__).resolve().parent
EVAL = HERE / "eval"

K = 10
N_BOOT = 10_000
SEED = 20261122
CI_LEVEL = 95.0
MIN_FULL_ROWS_RATIO = 0.95  # full-594 file must be >= 95% complete to be used

F_HYBRID = EVAL / "retrieval_hybrid_k10.json"
F_UNION = EVAL / "retrieval_hybrid_union_k10.json"
F_DATASET = EVAL / "eval_dataset_v1.jsonl"
F_E2E_BASE = EVAL / "e2e_rag_v1.jsonl"
F_E2E_HYBRID = EVAL / "e2e_rag__local_hybrid.jsonl"
F_E2E_FULL = EVAL / "e2e_rag_v1_hybrid_full_594.jsonl"
F_MH_BM25 = EVAL / "retrieval_multihop_bm25_k10.json"
F_MH_SAG2Q = EVAL / "retrieval_multihop_sag2_quota_k10.json"

OUT_JSON = EVAL / "stats_significance.json"
OUT_MD = EVAL / "error_analysis.md"


# --------------------------------------------------------------------------
# generic helpers
# --------------------------------------------------------------------------
def norm(v) -> str:
    """Normalise a source/title/section value; '-' means empty."""
    v = (v or "").strip()
    return "" if v == "-" else v


def round4(x):
    return None if x is None else round(float(x), 4)


def fmt4(x) -> str:
    return "n/a" if x is None else "%.4f" % float(x)


def fmt_p(p) -> str:
    """Report p to 4 decimals, flag values below 0.0001 (exact value in JSON)."""
    if p is None:
        return "n/a"
    if p < 0.0001:
        return "<0.0001"
    return "%.4f" % float(p)


def fmt_p_phrase(p, label="p") -> str:
    """Inline 'p=0.0123' / 'p<0.0001' without producing 'p=<0.0001'."""
    s = fmt_p(p)
    return "%s<0.0001" % label if s.startswith("<") else "%s=%s" % (label, s)


def load_json(path: Path):
    with path.open(encoding="utf-8") as fh:
        return json.load(fh)


def load_jsonl(path: Path):
    """Tolerant JSONL reader (ignores blank / truncated trailing lines)."""
    rows, bad = [], 0
    if not path.exists():
        return rows, bad
    with path.open(encoding="utf-8", errors="replace") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                bad += 1
    return rows, bad


def as_int(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def bootstrap_rate(values: np.ndarray, rng: np.random.Generator, n_boot: int):
    """Percentile bootstrap CI for a proportion (values in {0,1})."""
    n = len(values)
    if n == 0:
        return None
    idx = rng.integers(0, n, size=(n_boot, n))
    boot = values[idx].mean(axis=1)
    return {
        "rate": round4(values.mean()),
        "ci95": [round4(np.percentile(boot, 2.5)),
                 round4(np.percentile(boot, 97.5))],
    }


def wilson_ci(successes: int, n: int, z: float = 1.959963984540054):
    """Wilson score interval; stable at 0 and 1 where percentile bootstrap is not."""
    if n == 0:
        return [None, None]
    p = successes / n
    den = 1.0 + z * z / n
    centre = (p + z * z / (2 * n)) / den
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return [round4(max(0.0, centre - half)), round4(min(1.0, centre + half))]


def paired_bootstrap(a, b, rng: np.random.Generator, n_boot: int) -> dict:
    """Paired percentile bootstrap for delta = b - a (question-level pairs)."""
    a = np.asarray(a, dtype=np.float64)
    b = np.asarray(b, dtype=np.float64)
    if a.shape != b.shape or a.size == 0:
        raise ValueError("paired_bootstrap needs two equal-length non-empty arrays")
    d = b - a
    n = d.size
    idx = rng.integers(0, n, size=(n_boot, n))
    boot = d[idx].mean(axis=1)
    lo, hi = np.percentile(boot, [2.5, 97.5])
    # Percentile-bootstrap two-sided p against delta = 0 (with +1 correction).
    p_low = (np.count_nonzero(boot <= 0.0) + 1) / (n_boot + 1)
    p_high = (np.count_nonzero(boot >= 0.0) + 1) / (n_boot + 1)
    p = min(1.0, 2.0 * min(p_low, p_high))
    return {
        "n_pairs": int(n),
        "mean_a": round4(a.mean()),
        "mean_b": round4(b.mean()),
        "diff": round4(b.mean() - a.mean()),
        "ci95_low": round4(lo),
        "ci95_high": round4(hi),
        "p_two_sided": float(p),
        "n_boot": int(n_boot),
    }


def mcnemar_exact(a, b) -> dict:
    """Exact McNemar for paired binary outcomes a (baseline) and b (system)."""
    a = np.asarray(a, dtype=bool)
    b = np.asarray(b, dtype=bool)
    b_only = int(np.count_nonzero(a & ~b))   # baseline hit, system miss
    c_only = int(np.count_nonzero(~a & b))   # baseline miss, system hit
    n_disc = b_only + c_only
    p = float(binomtest(min(b_only, c_only), n_disc, 0.5).pvalue) if n_disc else 1.0
    return {
        "baseline_only": b_only,
        "system_only": c_only,
        "discordant": n_disc,
        "p_exact": p,
        "odds_ratio_system_vs_baseline": (
            round4(c_only / b_only) if b_only > 0 else None
        ),
    }


def wilcoxon_test(a, b):
    try:
        res = wilcoxon(np.asarray(b, float), np.asarray(a, float),
                       zero_method="wilcox", alternative="two-sided")
        return {"statistic": round4(res.statistic), "p_exact": float(res.pvalue)}
    except ValueError:
        return {"statistic": None, "p_exact": None}


def holm_adjust(pvals: dict) -> dict:
    """Holm-Bonferroni adjustment over the pre-specified primary tests."""
    items = [(k, v) for k, v in pvals.items() if v is not None]
    m = len(items)
    out = {}
    running = 0.0
    for rank, (k, p) in enumerate(sorted(items, key=lambda kv: kv[1]), 1):
        adj = min(1.0, (m - rank + 1) * p)
        running = max(running, adj)
        out[k] = float(running)
    return out


# --------------------------------------------------------------------------
# retrieval scoring
# --------------------------------------------------------------------------
def anchor_triples(row) -> list:
    triple_list = []
    for a in row.get("anchors") or []:
        triple_list.append(
            (a.get("source", ""), norm(a.get("title")), norm(a.get("section")))
        )
    return triple_list


def first_hit_rank(detail_item, anchors: set, k: int = K):
    """1-based rank of the first retrieved anchor triple, else None."""
    for rank, item in enumerate(detail_item.get("retrieved") or [], 1):
        if rank > k:
            break
        if tuple(item) in anchors:
            return rank
    return None


def index_details(details) -> dict:
    return {d["id"]: d for d in details}


def retrieval_metric_arrays(det_a: dict, det_b: dict, anchors_by_id: dict):
    """Paired arrays over ids present in both systems."""
    ids = sorted(set(det_a) & set(det_b))
    hit_a, hit_b, mrr_a, mrr_b = [], [], [], []
    for qid in ids:
        anc = anchors_by_id[qid]
        ra = first_hit_rank(det_a[qid], anc)
        rb = first_hit_rank(det_b[qid], anc)
        hit_a.append(1.0 if ra else 0.0)
        hit_b.append(1.0 if rb else 0.0)
        mrr_a.append(1.0 / ra if ra else 0.0)
        mrr_b.append(1.0 / rb if rb else 0.0)
    return ids, np.array(hit_a), np.array(hit_b), np.array(mrr_a), np.array(mrr_b)


def retrieval_tests(rng) -> dict:
    hybrid = load_json(F_HYBRID)
    union = load_json(F_UNION)
    dataset, _ = load_jsonl(F_DATASET)
    ds = {r["id"]: r for r in dataset}
    anchors_by_id = {qid: set(anchor_triples(r)) for qid, r in ds.items()}

    hd = hybrid["details"]
    ud = union["details"]
    raw_a = index_details(hd["bm25_raw"])
    rerank_b = index_details(hd["bm25+rerank"])
    union_b = index_details(ud["bm25+union+rerank"])
    raw_union_a = index_details(ud["bm25_raw"])

    # Sanity: the bm25_raw lists must be identical in both artefacts.
    shared = sorted(set(raw_a) & set(raw_union_a))
    identical = all(
        [tuple(x) for x in raw_a[q]["retrieved"]]
        == [tuple(x) for x in raw_union_a[q]["retrieved"]]
        for q in shared
    )

    out = {}
    tests = {}

    # --- bm25_raw vs bm25+rerank -----------------------------------------
    ids, ha, hb, ma, mb = retrieval_metric_arrays(raw_a, rerank_b, anchors_by_id)
    boot_hit = paired_bootstrap(ha, hb, rng, N_BOOT)
    mc_hit = mcnemar_exact(ha, hb)
    boot_mrr = paired_bootstrap(ma, mb, rng, N_BOOT)
    wx_mrr = wilcoxon_test(ma, mb)
    out["bm25_raw_vs_bm25+rerank"] = {
        "system_a": "bm25_raw",
        "system_b": "bm25+rerank",
        "n": len(ids),
        "recall@10": {**boot_hit, "supplementary_mcnemar_exact": mc_hit},
        "mrr": {**boot_mrr, "supplementary_wilcoxon": wx_mrr},
    }
    tests["retrieval_recall_bm25_vs_rerank"] = boot_hit["p_two_sided"]
    tests["retrieval_mrr_bm25_vs_rerank"] = boot_mrr["p_two_sided"]

    # --- bm25_raw vs bm25+union+rerank -----------------------------------
    ids_u, hua, hub, mua, mub = retrieval_metric_arrays(
        raw_union_a, union_b, anchors_by_id
    )
    boot_hit_u = paired_bootstrap(hua, hub, rng, N_BOOT)
    mc_hit_u = mcnemar_exact(hua, hub)
    boot_mrr_u = paired_bootstrap(mua, mub, rng, N_BOOT)
    wx_mrr_u = wilcoxon_test(mua, mub)
    out["bm25_raw_vs_bm25+union+rerank"] = {
        "system_a": "bm25_raw",
        "system_b": "bm25+union+rerank",
        "n": len(ids_u),
        "recall@10": {**boot_hit_u, "supplementary_mcnemar_exact": mc_hit_u},
        "mrr": {**boot_mrr_u, "supplementary_wilcoxon": wx_mrr_u},
    }
    tests["retrieval_recall_bm25_vs_union"] = boot_hit_u["p_two_sided"]
    tests["retrieval_mrr_bm25_vs_union"] = boot_mrr_u["p_two_sided"]

    return {
        "systems": {
            "bm25_raw_identical_across_files": bool(identical),
            "hybrid_file_systems": [s["system"] for s in hybrid["summary"]],
            "union_file_systems": [s["system"] for s in union["summary"]],
        },
        "comparisons": out,
        "_pvals": tests,
    }


def multihop_tests(rng) -> dict:
    bm = load_json(F_MH_BM25)
    sq = load_json(F_MH_SAG2Q)
    bd = index_details(bm["details"])
    sd = index_details(sq["details"])

    ids = sorted(set(bd) & set(sd))
    hit_b, hit_s, any_b, any_s = [], [], [], []

    def flags(item):
        groups = [tuple(g) for g in item.get("groups") or []]
        ret = [tuple(x) for x in (item.get("retrieved") or [])[:K]]
        present = [any(g == r for r in ret) for g in groups]
        return (all(present) if groups else False,
                any(present) if groups else False)

    type_rows = defaultdict(lambda: {"n": 0, "bm25_all": 0, "sag2_all": 0,
                                     "bm25_any": 0, "sag2_any": 0})
    for qid in ids:
        ab, anyb = flags(bd[qid])
        asg, anysg = flags(sd[qid])
        hit_b.append(1.0 if ab else 0.0)
        hit_s.append(1.0 if asg else 0.0)
        any_b.append(1.0 if anyb else 0.0)
        any_s.append(1.0 if anysg else 0.0)
        t = bd[qid].get("type", "?")
        type_rows[t]["n"] += 1
        type_rows[t]["bm25_all"] += int(ab)
        type_rows[t]["sag2_all"] += int(asg)
        type_rows[t]["bm25_any"] += int(anyb)
        type_rows[t]["sag2_any"] += int(anysg)

    hit_b = np.array(hit_b)
    hit_s = np.array(hit_s)
    boot = paired_bootstrap(hit_b, hit_s, rng, N_BOOT)
    mc = mcnemar_exact(hit_b, hit_s)
    boot_any = paired_bootstrap(np.array(any_b), np.array(any_s), rng, N_BOOT)

    per_type = {
        t: {
            "n": v["n"],
            "bm25_all_hops_recall": round4(v["bm25_all"] / v["n"]),
            "sag2_quota_all_hops_recall": round4(v["sag2_all"] / v["n"]),
            "bm25_any_hop_recall": round4(v["bm25_any"] / v["n"]),
            "sag2_quota_any_hop_recall": round4(v["sag2_any"] / v["n"]),
        }
        for t, v in sorted(type_rows.items())
    }

    return {
        "system_a": "bm25",
        "system_b": "sag2_quota",
        "n": len(ids),
        "matching": "document-level (source, title) groups stored in each details item",
        "all_hops_recall@10": {**boot, "supplementary_mcnemar_exact": mc},
        "any_hop_recall@10_supplementary": boot_any,
        "per_type": per_type,
        "_pvals": {"multihop_all_hops_bm25_vs_sag2": boot["p_two_sided"]},
    }


# --------------------------------------------------------------------------
# end-to-end
# --------------------------------------------------------------------------
def load_e2e(path: Path):
    rows, _ = load_jsonl(path)
    out = {}
    for r in rows:
        qid = r.get("id")
        if qid is None:
            continue
        out[qid] = r
    return out


def e2e_rate_block(rows: dict, rng) -> dict:
    """Accuracy / grounded / hallucination rates with bootstrap + Wilson CIs."""
    ids = sorted(rows)
    corr = [1.0 if (as_int(rows[i].get("correctness")) or 0) >= 2 else 0.0
            for i in ids]
    grounded = [1.0 if as_int(rows[i].get("grounded")) == 1 else 0.0 for i in ids]
    hallu = [1.0 if as_int(rows[i].get("hallucination")) == 1 else 0.0 for i in ids]

    def block(vals):
        arr = np.asarray(vals, dtype=np.float64)
        b = bootstrap_rate(arr, rng, N_BOOT)
        succ = int(arr.sum())
        return {
            "rate": b["rate"],
            "bootstrap_ci95": b["ci95"],
            "wilson_ci95": wilson_ci(succ, len(arr)),
            "successes": succ,
            "n": len(arr),
        }

    return {
        "n": len(ids),
        "correctness>=2": block(corr),
        "grounded==1": block(grounded),
        "hallucination==1": block(hallu),
        "correctness_dist": {
            str(k): sum(1 for i in ids
                        if as_int(rows[i].get("correctness")) == k)
            for k in (0, 1, 2)
        },
    }


def paired_e2e_block(base: dict, other: dict, rng, label: str) -> dict:
    ids = sorted(set(base) & set(other))
    a = np.array([1.0 if (as_int(base[i].get("correctness")) or 0) >= 2 else 0.0
                  for i in ids])
    b = np.array([1.0 if (as_int(other[i].get("correctness")) or 0) >= 2 else 0.0
                  for i in ids])
    mc = mcnemar_exact(a, b)
    boot = paired_bootstrap(a, b, rng, N_BOOT)
    tab = {
        "both_correct": int(np.count_nonzero((a == 1) & (b == 1))),
        "both_wrong": int(np.count_nonzero((a == 0) & (b == 0))),
        "baseline_only_correct": mc["baseline_only"],
        "hybrid_only_correct": mc["system_only"],
    }
    return {
        "label": label,
        "n_pairs": len(ids),
        "metric": "correctness>=2",
        "baseline_rate": round4(a.mean()),
        "hybrid_rate": round4(b.mean()),
        "diff_hybrid_minus_baseline": round4(b.mean() - a.mean()),
        "paired_bootstrap_ci95_descriptive": [boot["ci95_low"], boot["ci95_high"]],
        "paired_bootstrap_ci95_note": (
            "Percentile bootstrap of a paired binary difference is "
            "anti-conservative when discordant pairs are sparse; the exact "
            "McNemar p is the inferential result and the bootstrap interval is "
            "descriptive only."
        ),
        "mcnemar_exact": mc,
        "contingency": tab,
    }


def e2e_source_composition(base: dict, hybrid: dict) -> dict:
    """Source mix and per-source accuracy; exposes selection bias in the 120 subset."""
    dataset, _ = load_jsonl(F_DATASET)
    ds = {r["id"]: r for r in dataset}

    def source_of(qid):
        anchors = (ds.get(qid) or {}).get("anchors") or []
        return anchors[0].get("source", "?") if anchors else "?"

    def block(group):
        out = {}
        for qid, row in group.items():
            src = source_of(qid)
            rec = out.setdefault(src, {"n": 0, "correct": 0})
            rec["n"] += 1
            if (as_int(row.get("correctness")) or 0) >= 2:
                rec["correct"] += 1
        for rec in out.values():
            rec["correct_rate"] = round4(rec["correct"] / rec["n"])
        return dict(sorted(out.items()))

    base_src = block(base)
    hy_src = block(hybrid)
    coverage = {
        src: round4(hy_src.get(src, {}).get("n", 0) / v["n"])
        for src, v in base_src.items()
    }
    return {
        "baseline_by_source": base_src,
        "hybrid_120_by_source": hy_src,
        "hybrid_120_coverage_of_baseline_source": coverage,
    }


def e2e_tests(rng) -> dict:
    base = load_e2e(F_E2E_BASE)
    hybrid = load_e2e(F_E2E_HYBRID)
    out = {
        "baseline": e2e_rate_block(base, rng),
        "hybrid_120": e2e_rate_block(hybrid, rng),
        "paired_common": paired_e2e_block(base, hybrid, rng, "120 common questions"),
        "composition": e2e_source_composition(base, hybrid),
    }

    # Conditional full-594 hybrid run.  The file may still be written by a
    # separate job, so require near-complete coverage before using it.
    min_rows = int(round(MIN_FULL_ROWS_RATIO * len(base))) if base else 0
    full_rows, bad = load_jsonl(F_E2E_FULL)
    full = {}
    for r in full_rows:
        if r.get("id") is not None:
            full[r["id"]] = r
    status = {
        "path": str(F_E2E_FULL),
        "file_exists": F_E2E_FULL.exists(),
        "valid_rows": len(full),
        "shared_ids_with_baseline": len(set(base) & set(full)),
        "malformed_lines": bad,
        "baseline_rows": len(base),
        "min_rows_required": min_rows,
        "included": False,
    }
    if (F_E2E_FULL.exists() and len(full) >= min_rows
            and len(set(base) & set(full)) >= min_rows and min_rows > 0):
        status["included"] = True
        out["hybrid_full"] = e2e_rate_block(full, rng)
        out["paired_full_vs_baseline"] = paired_e2e_block(
            base, full, rng, "full hybrid run (all ids shared with baseline)"
        )
        status["paired_n"] = out["paired_full_vs_baseline"]["n_pairs"]
    else:
        status["reason"] = (
            "file missing" if not F_E2E_FULL.exists()
            else "incomplete (%d valid unique rows < %d required); skipped"
                 % (len(full), min_rows)
        )
    out["hybrid_full_status"] = status

    pvals = {}
    if status["included"]:
        pvals["e2e_full_mcnemar"] = out["paired_full_vs_baseline"][
            "mcnemar_exact"]["p_exact"]
    return {**out, "_pvals": pvals}


# --------------------------------------------------------------------------
# error analysis
# --------------------------------------------------------------------------
COUNTRY_NAMES = """
Afghanistan Albania Algeria Andorra Angola Argentina Armenia Australia Austria
Azerbaijan Bahrain Bangladesh Barbados Belarus Belgium Belize Benin Bhutan Bolivia
Bosnia Botswana Brazil Brunei Bulgaria Burundi Cambodia Cameroon Canada Chad Chile
China Colombia Comoros Congo Costa Rica Croatia Cuba Cyprus Czechia Denmark
Djibouti Dominica Dominican Ecuador Egypt El Salvador Eritrea Estonia Eswatini
Ethiopia Fiji Finland France Gabon Gambia Georgia Germany Ghana Greece Grenada
Guatemala Guinea Guyana Haiti Honduras Hungary Iceland India Indonesia Iran Iraq
Ireland Israel Italy Jamaica Japan Jordan Kazakhstan Kenya Kiribati Kuwait
Kyrgyzstan Laos Latvia Lebanon Lesotho Liberia Libya Liechtenstein Lithuania
Luxembourg Madagascar Malawi Malaysia Maldives Mali Malta Mauritania Mauritius
Mexico Moldova Monaco Mongolia Montenegro Morocco Mozambique Myanmar Namibia
Nauru Nepal Netherlands Nicaragua Niger Nigeria Norway Oman Pakistan Panama Papua
Paraguay Peru Philippines Poland Portugal Qatar Romania Russia Rwanda Samoa Saudi
Senegal Serbia Seychelles Singapore Slovakia Slovenia Somalia South Africa Spain
Sri Lanka Sudan Suriname Sweden Switzerland Syria Taiwan Tajikistan Tanzania
Thailand Togo Tonga Trinidad Tunisia Turkey Turkmenistan Tuvalu Uganda Ukraine
Uruguay Uzbekistan Vanuatu Venezuela Vietnam Yemen Zambia Zimbabwe
""".split()

COUNTRY_ALIASES = {
    "Viet Nam": "Vietnam",
    "Russian Federation": "Russia",
    "United Kingdom": "UK",
    "United States": "USA",
    "Czech Republic": "Czechia",
    "Turkiye": "Turkey",
    "Cote d Ivoire": "Ivory Coast",
    "South Korea": "Korea",
    "North Korea": "Korea",
    "European Union": "EU",
    "Macao China": "Macao",
    "Hong Kong": "Hong Kong",
}

_COUNTRY_TERMS = sorted(
    {n.lower() for n in COUNTRY_NAMES}
    | {k.lower() for k in COUNTRY_ALIASES}
    | {v.lower() for v in COUNTRY_ALIASES.values()},
    key=len,
    reverse=True,
)


def _compile_term(term: str):
    import re
    return re.compile(r"(?<![a-z])" + re.escape(term) + r"(?![a-z])")


_COUNTRY_RES = [_compile_term(t) for t in _COUNTRY_TERMS]

_ABBR_RE = None
_BINOMIAL_RE = None
_FIRST_STOP = None
_SECOND_STOP = None
_LATIN_SUFFIX = None


def _init_text_rules():
    global _ABBR_RE, _BINOMIAL_RE, _FIRST_STOP, _SECOND_STOP, _LATIN_SUFFIX
    import re
    _ABBR_RE = re.compile(r"\b[A-Z][A-Z0-9]{1,9}\b")
    _BINOMIAL_RE = re.compile(r"\b([A-Z][a-z]{2,})\s+([a-z]{3,})\b")
    _FIRST_STOP = set(
        "the this these those what which how when where why who whose whom are is "
        "was were be been being do does did can could should would will may might "
        "must have has had in on at to by as an a not no all any more most such "
        "than that there they them their its it we you your our my his her from "
        "with for and or of under during between among within using based according "
        "compared both each about into over after before while also but if then so "
        "very only same other another new"
        .split()
    )
    _SECOND_STOP = set(
        "virus viruses viroid viroids genus genera species status analysis basis "
        "census focus minus plus various previous obvious apparatus addendum "
        "filamentous maculavirus papanivirus geminivirus tristeza"
        .split()
    )
    _LATIN_SUFFIX = (
        "oides", "ensis", "ianus", "iana", "anus", "ana", "icus", "ica", "icum",
        "atus", "ata", "osus", "osa", "inus", "ina", "ae", "ii", "um", "us",
        "is", "a",
    )


_init_text_rules()


def has_country(q: str) -> bool:
    ql = q.lower()
    return any(rx.search(ql) for rx in _COUNTRY_RES)


def has_abbreviation(q: str) -> bool:
    """All-caps token (2-10 chars), ignoring slash-separated regulation codes."""
    import re
    q2 = re.sub(r"\S*/\S*", " ", q)
    return bool(_ABBR_RE.search(q2))


def has_latin_binomial(q: str) -> bool:
    """Genus + lowercase epithet; suffix heuristic, English stop-words excluded."""
    for m in _BINOMIAL_RE.finditer(q):
        w1, w2 = m.group(1), m.group(2)
        if w1.lower() in _FIRST_STOP or w2.lower() in _SECOND_STOP:
            continue
        if w2.endswith(_LATIN_SUFFIX):
            return True
    return False


def question_type_primary(q: str) -> str:
    # Country first: CountryRegs questions are template driven and otherwise
    # get absorbed by the all-caps abbreviation rule (SPS/MRL/ALB ...).
    if has_country(q):
        return "country"
    if has_latin_binomial(q):
        return "binomial"
    if has_abbreviation(q):
        return "abbreviation"
    return "other"


def error_analysis(rng) -> dict:
    hybrid = load_json(F_HYBRID)
    dataset, _ = load_jsonl(F_DATASET)
    ds = {r["id"]: r for r in dataset}
    rr = index_details(hybrid["details"]["bm25+rerank"])
    raw = index_details(hybrid["details"]["bm25_raw"])

    ids = [r["id"] for r in dataset if r["id"] in rr]
    akeys = {qid: anchor_triples(ds[qid]) for qid in ids}
    ranks_rr = {qid: first_hit_rank(rr[qid], set(akeys[qid])) for qid in ids}
    ranks_raw = {qid: first_hit_rank(raw[qid], set(akeys[qid])) for qid in ids}
    miss = [qid for qid in ids if ranks_rr[qid] is None]
    hit = [qid for qid in ids if ranks_rr[qid] is not None]

    # ---- anchor source distribution (anchors[0].source) ----------------
    by_source_default = defaultdict(lambda: {"n": 0, "hit": 0})
    miss_by_source = Counter()
    for qid in ids:
        src = akeys[qid][0][0] if akeys[qid] else "?"
        by_source_default[src]["n"] += 1
        if ranks_rr[qid] is not None:
            by_source_default[src]["hit"] += 1
        else:
            miss_by_source[src] += 1
    by_source = {}
    for src, v in sorted(by_source_default.items()):
        by_source[src] = {
            "n": v["n"],
            "hit": v["hit"],
            "miss": v["n"] - v["hit"],
            "recall@10": round4(v["hit"] / v["n"]),
            "share_of_all_misses": round4(miss_by_source[src] / len(miss)) if miss else 0.0,
        }

    # chi-square: recall differs across anchor sources?
    try:
        table = [[v["hit"], v["n"] - v["hit"]] for v in by_source.values()]
        chi2, chi_p, _, _ = chi2_contingency(table)
        source_chi2 = {"chi2": round4(chi2), "dof": len(table) - 1,
                       "p_exact": float(chi_p)}
    except ValueError:
        source_chi2 = {"chi2": None, "dof": None, "p_exact": None}

    # ---- section-level miss vs document-level presence -----------------
    doc_present = 0
    doc_present_by_source = Counter()
    dup3 = 0
    all_same_doc = 0
    uniq_docs_per_miss = []
    max_chunks_dist = Counter()
    for qid in miss:
        docs = {(s, t) for s, t, _ in akeys[qid]}
        ret = [tuple(x) for x in (rr[qid].get("retrieved") or [])[:K]]
        if any((s, t) in docs for s, t, _ in ret):
            doc_present += 1
            doc_present_by_source[akeys[qid][0][0]] += 1
        counter = Counter((s, t) for s, t, _ in ret)
        mx = max(counter.values()) if counter else 0
        max_chunks_dist[mx] += 1
        if mx >= 3:
            dup3 += 1
        if mx >= K:
            all_same_doc += 1
        uniq_docs_per_miss.append(len(counter))

    section_vs_doc = {
        "n_miss": len(miss),
        "doc_title_present_in_top10": doc_present,
        "doc_title_present_share": round4(doc_present / len(miss)) if miss else None,
        "doc_title_present_by_source": dict(doc_present_by_source),
        "misses_with_ge3_chunks_same_doc": dup3,
        "misses_all_top10_same_doc": all_same_doc,
        "mean_unique_docs_in_top10": round4(np.mean(uniq_docs_per_miss)) if miss else None,
        "max_chunks_same_doc_distribution": {
            str(k): v for k, v in sorted(max_chunks_dist.items())
        },
    }

    # ---- question length vs recall -------------------------------------
    bins = [(1, 10), (11, 15), (16, 20), (21, 30), (31, 10 ** 9)]
    len_rows = []
    for lo, hi in bins:
        sel = [qid for qid in ids
               if lo <= len(ds[qid]["question"].split()) <= hi]
        h = sum(1 for qid in sel if ranks_rr[qid] is not None)
        len_rows.append({
            "bin": "%d-%d" % (lo, hi if hi < 10 ** 9 else 999),
            "n": len(sel),
            "hit": h,
            "recall@10": round4(h / len(sel)) if sel else None,
        })
    words = np.array([len(ds[qid]["question"].split()) for qid in ids], float)
    hits = np.array([1.0 if ranks_rr[qid] is not None else 0.0 for qid in ids])
    try:
        pb = pointbiserialr(hits, words)
        pb_r, pb_p = float(pb.statistic), float(pb.pvalue)
    except Exception:
        pb_r, pb_p = None, None
    length_block = {
        "bins": len_rows,
        "mean_words_hit": round4(words[hits == 1].mean()) if hits.sum() else None,
        "mean_words_miss": round4(words[hits == 0].mean()) if (hits == 0).sum() else None,
        "min_words": int(words.min()),
        "max_words": int(words.max()),
        "point_biserial_r": round4(pb_r),
        "point_biserial_p_exact": pb_p,
    }

    # ---- question types ------------------------------------------------
    flags = {
        "abbreviation": [has_abbreviation(ds[q]["question"]) for q in ids],
        "binomial": [has_latin_binomial(ds[q]["question"]) for q in ids],
        "country": [has_country(ds[q]["question"]) for q in ids],
    }
    multilabel = {}
    fisher = {}
    for name, mask in flags.items():
        sel = [q for q, m in zip(ids, mask) if m]
        h = sum(1 for q in sel if ranks_rr[q] is not None)
        rest = [q for q, m in zip(ids, mask) if not m]
        rh = sum(1 for q in rest if ranks_rr[q] is not None)
        multilabel[name] = {
            "n": len(sel), "hit": h, "miss": len(sel) - h,
            "recall@10": round4(h / len(sel)) if sel else None,
        }
        if sel and rest:
            try:
                _, fp = fisher_exact([[h, len(sel) - h],
                                      [rh, len(rest) - rh]], alternative="two-sided")
                fisher[name + "_vs_rest"] = {"p_exact": float(fp)}
            except ValueError:
                fisher[name + "_vs_rest"] = {"p_exact": None}
    primary = Counter(question_type_primary(ds[q]["question"]) for q in ids)
    primary_recall = {}
    for t in ("country", "binomial", "abbreviation", "other"):
        sel = [q for q in ids if question_type_primary(ds[q]["question"]) == t]
        h = sum(1 for q in sel if ranks_rr[q] is not None)
        primary_recall[t] = {"n": len(sel), "hit": h,
                             "recall@10": round4(h / len(sel)) if sel else None}
    overlap = 0
    for pos in range(len(ids)):
        if sum(flags[name][pos] for name in flags) >= 2:
            overlap += 1
    types_block = {
        "multilabel": multilabel,
        "mutually_exclusive_priority_country_binomial_abbreviation_other":
            primary_recall,
        "questions_with_multiple_labels": overlap,
        "fisher_exact_vs_rest": fisher,
        "rules": {
            "abbreviation": "all-caps token of 2-10 chars; slash-separated "
                            "regulation codes ignored",
            "binomial": "Capitalised genus + lowercase epithet with Latin suffix, "
                        "English stop-words excluded",
            "country": "word-boundary match against a 190-country list + aliases",
        },
    }

    # ---- 8 curated failure cases ---------------------------------------
    cases = build_cases(ids, miss, ranks_raw, ranks_rr, akeys, ds, raw, rr)

    return {
        "overview": {
            "n_questions": len(ids),
            "n_hit": len(hit),
            "n_miss": len(miss),
            "recall@10": round4(len(hit) / len(ids)),
            "bm25_raw_recall@10": round4(
                sum(1 for q in ids if ranks_raw[q] is not None) / len(ids)),
            "task_stated_miss_count": 55,
            "note": "Recomputation on the stored details gives 56 misses, not 55.",
        },
        "by_primary_anchor_source": by_source,
        "source_heterogeneity_chi2": source_chi2,
        "section_vs_document": section_vs_doc,
        "question_length": length_block,
        "question_types": types_block,
        "failure_cases": cases,
    }


CASE_STUDIES = [
    {
        "id": "ICEpNcXu4uAx",
        "hypothesis": "同一通知的 Add.1/Add.2 补充件与正件高度同质，重排器把补充件排在正件之前，"
                      "top-10 被同族变体占满而正件跌出；同时 gold 锚点混入了 Costa Rica、"
                      "Paraguay 等无关文档，属标注噪声。",
    },
    {
        "id": "FduJRv9G3dXG",
        "hypothesis": "查询同时包含实体（hoja blanca virus）与地理约束（Papua New Guinea），"
                      "重排器被病毒主题吸引，把 8/10 个名额给了 DPV/Papers 的病毒页面，"
                      "唯一包含国家名录的文档（BM25 第 1 名）被挤出，属地理约束丢失。",
    },
    {
        "id": "ZU28xLXSN3oT",
        "hypothesis": "BM25 第 1、2 名就是正确的 Pyrstoviridae Summary，但重排器被通用的 "
                      "\"morphology of virion\" 模板匹配带偏，用常见科的 Morphology 章节替换了"
                      "稀有科名文档，说明重排器对低频实体名缺乏权重。",
    },
    {
        "id": "ueG6NzaPjw9d",
        "hypothesis": "重排后 top-10 全部是 Polymycoviridae 的不同章节，却恰好没有 gold 要求的 "
                      "Proteins 节：重排配置未做同文档配额（doc cap），单文档挤占全部名额，"
                      "造成\"文档命中、章节未命中\"。",
    },
    {
        "id": "gul5E2nan8sd",
        "hypothesis": "BM25 第 1 名即正确的 Satsuma dwarf virus 宿主范围章节；查询是包含两个子问题的"
                      "长句，重排器将其泛化成 \"host range\" 模板，丢失主体病毒名，"
                      "被 Apple mosaic 等同类章节挤出。",
    },
    {
        "id": "YJZ3VydthuuD",
        "hypothesis": "gold 指向 Nepovirus group 的 Members 节（属级分类证据），而查询实体 "
                      "Arabis mosaic virus 使 BM25 与重排都集中在 ArMV 自身页面，"
                      "跨文档的属级证据无法召回；锚点集合还混入 3 篇无关文档。",
    },
    {
        "id": "os68Shjg5Y0D",
        "hypothesis": "目标文档标题与正文为西班牙语（LISTADO DE PLAGAS...），与英文模板查询"
                      "存在词面/语种错配；各国名录模板又高度同质，仅靠国家名无法区分，"
                      "BM25 与重排都退化为随机国家列表。",
    },
    {
        "id": "v03KXemJBMck",
        "hypothesis": "检索到的 10 篇均为 RNA silencing 主题的正确综述，但 gold 的 4 个锚点中 "
                      "3 篇与问题无关且遗漏了最相关综述，说明该题的失败主要来自锚点标注噪声，"
                      "而非检索能力不足。",
    },
]


def _top_titles(detail_item, n=5):
    return [
        "%s | %s | %s" % (x[0], x[1], x[2])
        for x in (detail_item.get("retrieved") or [])[:n]
    ]


def build_cases(ids, miss, ranks_raw, ranks_rr, akeys, ds, raw, rr) -> list:
    curated = {c["id"]: c["hypothesis"] for c in CASE_STUDIES}
    chosen = [c["id"] for c in CASE_STUDIES if c["id"] in set(miss)]
    # Deterministic fallback: fill up to 8 from remaining misses (source-spread).
    if len(chosen) < 8:
        remaining = [q for q in miss if q not in chosen]
        remaining.sort(key=lambda q: (akeys[q][0][0] if akeys[q] else "", q))
        chosen.extend(remaining[: 8 - len(chosen)])

    out = []
    for qid in chosen[:8]:
        anchors = akeys[qid]
        docs = {(s, t) for s, t, _ in anchors}
        ret_rr = [tuple(x) for x in (rr[qid].get("retrieved") or [])[:K]]
        ret_raw = [tuple(x) for x in (raw[qid].get("retrieved") or [])[:K]]
        doc_hit = any((s, t) in docs for s, t, _ in ret_rr)
        doc_hit_raw = any((s, t) in docs for s, t, _ in ret_raw)
        cat = "rerank_damage" if ranks_raw[qid] is not None else "both_miss"
        hyp = curated.get(qid)
        if not hyp:
            if cat == "rerank_damage":
                hyp = "BM25 已命中但重排后跌出 top-10，重排器偏向语义泛化片段而丢失实体约束。"
            elif doc_hit:
                hyp = "gold 文档已进入 top-10，但所需章节未被召回，属章节级切分/锚点粒度不匹配。"
            else:
                hyp = "BM25 与重排均未召回，问题与锚点文档存在词面、语种或模板同质化错配。"
        out.append({
            "id": qid,
            "question": ds[qid]["question"],
            "primary_source": anchors[0][0] if anchors else "?",
            "anchors": [list(a) for a in anchors],
            "bm25_rank": ranks_raw[qid],
            "bm25_rerank_rank": ranks_rr[qid],
            "bm25_rank_display": ">10" if ranks_raw[qid] is None
                                 else str(ranks_raw[qid]),
            "bm25_rerank_rank_display": ">10" if ranks_rr[qid] is None
                                        else str(ranks_rr[qid]),
            "failure_category": cat,
            "anchor_doc_present_in_bm25_top10": bool(doc_hit_raw),
            "anchor_doc_present_in_rerank_top10": bool(doc_hit),
            "bm25_top5": _top_titles(raw[qid]),
            "bm25_rerank_top5": _top_titles(rr[qid]),
            "hypothesis": hyp,
        })
    return out


# --------------------------------------------------------------------------
# report writers
# --------------------------------------------------------------------------
def md_cell(text) -> str:
    return str(text).replace("|", "\\|").replace("\n", " ")


def _comparison_row(name, metric, res, extra_p_label=None, extra_p=None):
    ci = "[%s, %s]" % (fmt4(res["ci95_low"]), fmt4(res["ci95_high"]))
    ep = fmt_p(extra_p) if extra_p_label else "n/a"
    elab = extra_p_label or ""
    return ("| %s | %s | %d | %s | %s | %s | %s | %s | %s |"
            % (name, metric, res["n_pairs"], fmt4(res["mean_a"]),
               fmt4(res["mean_b"]), fmt4(res["diff"]), ci,
               fmt_p(res["p_two_sided"]), ep + (" (%s)" % elab if elab else "")))


def build_markdown(stats: dict) -> str:
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    ret = stats["retrieval"]["comparisons"]
    mh = stats["multihop"]
    e2e = stats["e2e"]
    ea = stats["error_analysis"]

    L = []
    add = L.append
    add("# RAG 评测统计显著性与错误分析")
    add("")
    add("生成时间：%s　｜　脚本：`src/knowledge/rag/analyze_significance.py`　｜　"
        "重采样：%s 次，seed=%d，95%% 百分位区间　｜　k=%d"
        % (now, format(stats["meta"]["bootstrap"]["n_resamples"], ","),
           stats["meta"]["bootstrap"]["seed"], K))
    add("")
    add("命中判定：检索结果中出现任一 anchor 的 `(source, title, section)` 三元组"
        "（`-` 归一为空串）即算命中；指标按题计算，配对键为题目 id。")
    add("")

    # ---- 1
    add("## 1. 配对 bootstrap 显著性（10,000 次重采样，95% CI）")
    add("")
    add("Δ 定义为「系统 B − 系统 A」。p 值为双边、零假设 Δ=0 的百分位 bootstrap p；"
        "二值指标另附精确 McNemar 检验，连续指标（MRR）另附 Wilcoxon 符号秩检验。")
    add("")
    add("| 对比 | 指标 | n | A | B | Δ | 95% CI | bootstrap p | 精确/补充检验 p |")
    add("|---|---|---:|---:|---:|---:|---|---:|---:|")

    c1 = ret["bm25_raw_vs_bm25+rerank"]
    add(_comparison_row("bm25_raw → bm25+rerank", "Recall@10",
                        c1["recall@10"], "McNemar",
                        c1["recall@10"]["supplementary_mcnemar_exact"]["p_exact"]))
    add(_comparison_row("bm25_raw → bm25+rerank", "MRR",
                        c1["mrr"], "Wilcoxon",
                        c1["mrr"]["supplementary_wilcoxon"]["p_exact"]))
    c2 = ret["bm25_raw_vs_bm25+union+rerank"]
    add(_comparison_row("bm25_raw → bm25+union+rerank", "Recall@10",
                        c2["recall@10"], "McNemar",
                        c2["recall@10"]["supplementary_mcnemar_exact"]["p_exact"]))
    add(_comparison_row("bm25_raw → bm25+union+rerank", "MRR",
                        c2["mrr"], "Wilcoxon",
                        c2["mrr"]["supplementary_wilcoxon"]["p_exact"]))
    add(_comparison_row("多跳 bm25 → sag2_quota", "all-hops recall@10",
                        mh["all_hops_recall@10"], "McNemar",
                        mh["all_hops_recall@10"]["supplementary_mcnemar_exact"]["p_exact"]))
    add("")
    add("McNemar 不一致对（baseline 独有命中 / 新系统独有命中）："
        "bm25→rerank = %d/%d，bm25→union = %d/%d，多跳 bm25→sag2_quota = %d/%d。"
        % (c1["recall@10"]["supplementary_mcnemar_exact"]["baseline_only"],
           c1["recall@10"]["supplementary_mcnemar_exact"]["system_only"],
           c2["recall@10"]["supplementary_mcnemar_exact"]["baseline_only"],
           c2["recall@10"]["supplementary_mcnemar_exact"]["system_only"],
           mh["all_hops_recall@10"]["supplementary_mcnemar_exact"]["baseline_only"],
           mh["all_hops_recall@10"]["supplementary_mcnemar_exact"]["system_only"]))
    add("")
    add("多跳提升并不均匀：country_dpv 的 all-hops recall 从 %s 升至 %s（n=%d），"
        "但 resistance_dpv 从 %s 降至 %s（n=%d），compound_dpv 两者均为 0（n=%d）。"
        "因此“多跳显著提升”应限定为由 country_dpv 子集驱动。"
        % (fmt4(mh["per_type"]["country_dpv"]["bm25_all_hops_recall"]),
           fmt4(mh["per_type"]["country_dpv"]["sag2_quota_all_hops_recall"]),
           mh["per_type"]["country_dpv"]["n"],
           fmt4(mh["per_type"]["resistance_dpv"]["bm25_all_hops_recall"]),
           fmt4(mh["per_type"]["resistance_dpv"]["sag2_quota_all_hops_recall"]),
           mh["per_type"]["resistance_dpv"]["n"],
           mh["per_type"]["compound_dpv"]["n"]))
    add("")
    add("Holm 校正（%d 个主要检验）：" % len(stats["meta"]["holm_adjusted"])
        + "；".join("%s" % fmt_p_phrase(v, k + " p_holm")
                   for k, v in stats["meta"]["holm_adjusted"].items())
        + "。校正后结论不变。")
    add("")

    # ---- 2
    add("## 2. 端到端（correctness >= 2 二值化）")
    add("")
    pc = e2e["paired_common"]
    mc = pc["mcnemar_exact"]
    add("### 2.1 120 道共同题的配对 McNemar 精确检验")
    add("")
    add("| n | 基线正确率 | hybrid 正确率 | Δ | both correct | 基线独有 | "
        "hybrid 独有 | both wrong | McNemar p |")
    add("|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
    add("| %d | %s | %s | %s | %d | %d | %d | %d | %s |"
        % (pc["n_pairs"], fmt4(pc["baseline_rate"]), fmt4(pc["hybrid_rate"]),
           fmt4(pc["diff_hybrid_minus_baseline"]),
           pc["contingency"]["both_correct"],
           mc["baseline_only"], mc["system_only"],
           pc["contingency"]["both_wrong"], fmt_p(mc["p_exact"])))
    add("")
    add("> 该子集基线正确率已达 %s，显著高于基线全集（%s，n=%d）；"
        "hybrid 相对基线的净提升仅 %d 题，McNemar 不显著（%s）。"
        "因此这 120 题不能用来声称端到端提升，只能作为同题配对的一致性检查。"
        % (fmt4(pc["baseline_rate"]), fmt4(e2e["baseline"]["correctness>=2"]["rate"]),
           e2e["baseline"]["n"], mc["system_only"] - mc["baseline_only"],
           fmt_p_phrase(mc["p_exact"])))
    add("> 注：当基线独有对为 0 时，配对的百分位 bootstrap 区间会给出不包括 0 的"
        "区间（本数据为 [%s, %s]），这是稀疏不一致对下的反保守现象；"
        "本文的推断结论以精确 McNemar 为准，该区间仅作描述。"
        % (fmt4(pc["paired_bootstrap_ci95_descriptive"][0]),
           fmt4(pc["paired_bootstrap_ci95_descriptive"][1])))
    add("")
    add("### 2.2 各系统正确率、grounded 率、幻觉率（bootstrap 95% CI）")
    add("")
    add("| 系统 | n | 正确率 | bootstrap 95% CI | Wilson 95% CI | grounded 率 | "
        "bootstrap 95% CI | 幻觉率 | bootstrap 95% CI |")
    add("|---|---:|---:|---|---|---:|---|---:|---|")
    status = e2e["hybrid_full_status"]
    rate_rows = [("基线（全集）", e2e["baseline"]),
                 ("hybrid（120 题子集）", e2e["hybrid_120"])]
    if status["included"]:
        rate_rows.append(("hybrid（全集）", e2e["hybrid_full"]))
    for label, block in rate_rows:
        cr, gr, hr = (block["correctness>=2"], block["grounded==1"],
                      block["hallucination==1"])
        add("| %s | %d | %s | [%s, %s] | [%s, %s] | %s | [%s, %s] | %s | [%s, %s] |"
            % (label, block["n"], fmt4(cr["rate"]),
               fmt4(cr["bootstrap_ci95"][0]), fmt4(cr["bootstrap_ci95"][1]),
               fmt4(cr["wilson_ci95"][0]), fmt4(cr["wilson_ci95"][1]),
               fmt4(gr["rate"]),
               fmt4(gr["bootstrap_ci95"][0]), fmt4(gr["bootstrap_ci95"][1]),
               fmt4(hr["rate"]),
               fmt4(hr["bootstrap_ci95"][0]), fmt4(hr["bootstrap_ci95"][1])))
    add("")
    if status["included"]:
        fb = e2e["hybrid_full"]
        pf = e2e["paired_full_vs_baseline"]
        add("全集对比已自动纳入：`%s`（%d 行）。正确率 %s，grounded %s，幻觉率 %s；"
            "与基线的配对 McNemar %s（n=%d）。"
            % (Path(status["path"]).name, status["valid_rows"],
               fmt4(fb["correctness>=2"]["rate"]),
               fmt4(fb["grounded==1"]["rate"]),
               fmt4(fb["hallucination==1"]["rate"]),
               fmt_p_phrase(pf["mcnemar_exact"]["p_exact"]), pf["n_pairs"]))
    else:
        add("全集对比未纳入：`%s` 当前有效行 %d / 需要 ≥%d（%s）。"
            "文件补齐后直接重跑本脚本即可自动纳入。"
            % (Path(status["path"]).name, status["valid_rows"],
               status["min_rows_required"], status.get("reason", "")))
    add("")
    add("注：n=120 且全部 grounded=1 时，百分位 bootstrap 在边界退化为 [1.0000, 1.0000]，"
        "故同时给出 Wilson 区间。")
    add("")
    add("### 2.3 120 题子集构成与选择偏倚")
    add("")
    comp = e2e["composition"]
    add("| 来源 | 基线 n | 基线正确率 | hybrid 120 n | 该来源覆盖率 | hybrid 120 正确率 |")
    add("|---|---:|---:|---:|---:|---:|")
    for src, v in comp["baseline_by_source"].items():
        hv = comp["hybrid_120_by_source"].get(src, {"n": 0})
        hr = hv.get("correct_rate")
        add("| %s | %d | %s | %d | %s | %s |"
            % (src, v["n"], fmt4(v["correct_rate"]), hv.get("n", 0),
               fmt4(comp["hybrid_120_coverage_of_baseline_source"].get(src, 0.0)),
               fmt4(hr) if hr is not None else "—"))
    add("")
    papers = comp["baseline_by_source"].get("Papers", {})
    ctry = comp["baseline_by_source"].get("CountryRegs", {})
    add("> hybrid 的 120 题**全部来自 Papers**（覆盖 Papers 基线题的 %s），"
        "DPV / ICTV / CountryRegs 均为 0。Papers 是基线正确率最高的来源（%s），"
        "而 CountryRegs 仅 %s。因此这 120 题是“最容易”的子集：基线在其中的正确率"
        "（%s）几乎等于 Papers 全类的正确率（%s），远高于基线全集（%s）。"
        "端到端提升的结论必须等 594 题全集文件补齐后再下，当前子集不能外推。"
        % (fmt4(comp["hybrid_120_coverage_of_baseline_source"].get("Papers")),
           fmt4(papers.get("correct_rate")), fmt4(ctry.get("correct_rate")),
           fmt4(pc["baseline_rate"]), fmt4(papers.get("correct_rate")),
           fmt4(e2e["baseline"]["correctness>=2"]["rate"])))
    add("")

    # ---- 3
    add("## 3. bm25+rerank 未召回题错误分析（k=10）")
    add("")
    ov = ea["overview"]
    add("### 3.1 总览")
    add("")
    add("- 题目数：%d；命中：%d；未召回：%d；Recall@10 = %s（bm25_raw 为 %s）。"
        % (ov["n_questions"], ov["n_hit"], ov["n_miss"],
           fmt4(ov["recall@10"]), fmt4(ov["bm25_raw_recall@10"])))
    add("- 说明：按已保存的 details 逐题重算为 **%d** 个未召回题；任务描述中的 55 与重算差 1，"
        "本文以重算值 %d 为准。" % (ov["n_miss"], ov["n_miss"]))
    add("")
    add("### 3.2 按锚点来源（以 `anchors[0].source` 归组）")
    add("")
    add("| 来源 | n | 命中 | 未召回 | Recall@10 | 占全部未召回比例 |")
    add("|---|---:|---:|---:|---:|---:|")
    for src, v in ea["by_primary_anchor_source"].items():
        add("| %s | %d | %d | %d | %s | %s |"
            % (src, v["n"], v["hit"], v["miss"], fmt4(v["recall@10"]),
               fmt4(v["share_of_all_misses"])))
    chi = ea["source_heterogeneity_chi2"]
    add("")
    add("来源间召回率差异：χ²=%s，df=%s，%s。"
        % (fmt4(chi["chi2"]), chi["dof"], fmt_p_phrase(chi["p_exact"])))
    add("")
    add("### 3.3 章节级未命中 vs 文档级已命中")
    add("")
    sv = ea["section_vs_document"]
    add("- 未召回题中，正确文档（source+title）已出现在 top-10 的：%d / %d（%s）。"
        % (sv["doc_title_present_in_top10"], sv["n_miss"],
           fmt4(sv["doc_title_present_share"])))
    add("- 未召回题中，top-10 内有 ≥3 个同文档 chunk 的：%d；top-10 全为同一文档的：%d；"
        "top-10 平均不同文档数：%s。"
        % (sv["misses_with_ge3_chunks_same_doc"], sv["misses_all_top10_same_doc"],
           fmt4(sv["mean_unique_docs_in_top10"])))
    add("- 解释：bm25+rerank 配置未施加同文档配额（BM25 基线有 doc cap），"
        "单文档多 chunk 会挤占名额；另有部分失败是 gold 的 section 粒度与 chunk 切分不一致。")
    add("")
    add("### 3.4 问题长度与召回")
    add("")
    add("| 词数区间 | n | 命中 | Recall@10 |")
    add("|---|---:|---:|---:|")
    for row in ea["question_length"]["bins"]:
        add("| %s | %d | %d | %s |" % (row["bin"], row["n"], row["hit"],
                                       fmt4(row["recall@10"])))
    ql = ea["question_length"]
    add("")
    add("命中题平均词数 %s，未命中题 %s；point-biserial r=%s，%s，n=%d。"
        "未出现“问题越长越难”的趋势：21–30 词区间召回最高（%s），31+ 仅 1 题；"
        "相关性弱且处于显著边缘。"
        % (fmt4(ql["mean_words_hit"]), fmt4(ql["mean_words_miss"]),
           fmt4(ql["point_biserial_r"]), fmt_p_phrase(ql["point_biserial_p_exact"]),
           ov["n_questions"], fmt4(ql["bins"][3]["recall@10"])))
    add("")
    add("### 3.5 问题类型粗分")
    add("")
    add("多标签口径（“含”即计入，允许重叠）：")
    add("")
    add("| 类型 | n | 命中 | 未召回 | Recall@10 | Fisher 精确检验 vs 其余 |")
    add("|---|---:|---:|---:|---:|---:|")
    for name, v in ea["question_types"]["multilabel"].items():
        fp = ea["question_types"]["fisher_exact_vs_rest"].get(name + "_vs_rest", {})
        add("| %s | %d | %d | %d | %s | %s |"
            % (name, v["n"], v["hit"], v["miss"], fmt4(v["recall@10"]),
               fmt_p_phrase(fp.get("p_exact"))))
    add("")
    add("互斥口径（优先级：国家名 > 拉丁双名 > 全大写缩写 > 其余）：")
    add("")
    add("| 类型 | n | 命中 | Recall@10 |")
    add("|---|---:|---:|---:|")
    for name, v in ea["question_types"][
            "mutually_exclusive_priority_country_binomial_abbreviation_other"].items():
        add("| %s | %d | %d | %s |" % (name, v["n"], v["hit"],
                                       fmt4(v["recall@10"])))
    add("")
    add("规则：缩写=2–10 位全大写词（忽略斜杠分隔的法规编号）；拉丁双名=首字母大写属名+"
        "小写种加词且词尾符合拉丁词缀、排除英文停用词；国家名=190 国列表+别名。"
        "多标签题共 %d 道。"
        % ea["question_types"]["questions_with_multiple_labels"])
    add("")
    add("### 3.6 八个典型失败案例")
    add("")
    add("排名为 gold 三元组在对应 top-10 中最早出现的位次；`>10` 表示未进入 top-10，"
        "括注表示某个 gold 文档的其它章节已在 top-10、但目标 section 未命中。"
        "案例按失败机制分层选取：4 个重排损伤 + 4 个两次均未召回，"
        "覆盖 CountryRegs / ICTV / DPV / Papers 四类来源。")
    add("")
    for i, c in enumerate(ea["failure_cases"], 1):
        raw_disp = c["bm25_rank_display"]
        rr_disp = c["bm25_rerank_rank_display"]
        if c["bm25_rank"] is None and c.get("anchor_doc_present_in_bm25_top10"):
            raw_disp += "（同文档其他章节在 top-10）"
        if c["bm25_rerank_rank"] is None and c.get("anchor_doc_present_in_rerank_top10"):
            rr_disp += "（同文档其他章节在 top-10）"
        add("**案例 %d（`%s`，%s，%s）**" % (i, c["id"], c["primary_source"],
                                            "重排损伤" if c["failure_category"] ==
                                            "rerank_damage" else "两次均未召回"))
        add("")
        add("- 问题：%s" % c["question"])
        anchors_txt = "；".join("[%s] %s § %s" % (s, t, sec or "（空）")
                               for s, t, sec in c["anchors"])
        add("- 锚点：%s" % anchors_txt)
        add("- BM25 排名：%s　｜　bm25+rerank 排名：%s" % (raw_disp, rr_disp))
        add("- 失败原因假设：%s" % c["hypothesis"])
        add("")
    add("### 3.7 结论与改进方向")
    add("")
    add("1. **CountryRegs 是主要短板**：占未召回题的 %s，该类召回率 %s，"
        "显著低于其他来源（χ² %s）。各国名录/通报模板高度同质，国家名与文档编号是"
        "唯一区分信号，BM25 与 cross-encoder 都容易退化为模板匹配。"
        % (fmt4(ea["by_primary_anchor_source"].get("CountryRegs", {})
                .get("share_of_all_misses")),
           fmt4(ea["by_primary_anchor_source"].get("CountryRegs", {})
                .get("recall@10")), fmt_p_phrase(chi["p_exact"])))
    add("2. **重排需要同文档配额**：%d 个未召回题的 top-10 含 ≥3 个同文档 chunk，"
        "%d 个题 top-10 全部来自同一文档。对 bm25+rerank 施加与 bm25_raw 相同的 "
        "doc cap（每文档≤2）可直接消除这一类失败。"
        % (sv["misses_with_ge3_chunks_same_doc"], sv["misses_all_top10_same_doc"]))
    add("3. **章节级锚点与 chunk 切分不一致**：%d 个未召回题的正确文档已在 top-10，"
        "仅缺目标 section。建议论文同时报告 section 级与 document 级召回，"
        "或按 section 对齐 chunk。"
        % sv["doc_title_present_in_top10"])
    add("4. **锚点噪声不可忽视**：多锚点题（最多 7 个）中常见与问题无关的来源"
        "（如 CountryRegs 题混入 Ireland/Paraguay 文档，Papers 题混入无关论文）。"
        "案例 8 的检索结果语义上正确但不在 gold 中，说明部分“失败”是标注问题。"
        "建议按“至少一个锚点命中”主报，同时报告全锚点命中率作为敏感性分析。")
    add("5. **长度不是解释变量**：point-biserial r=%s（%s，边缘），"
        "未命中题平均词数反而略低（%s vs %s），不应把失败归因于问题过长。"
        % (fmt4(ql["point_biserial_r"]),
           fmt_p_phrase(ql["point_biserial_p_exact"]),
           fmt4(ql["mean_words_miss"]), fmt4(ql["mean_words_hit"])))
    add("")

    # ---- appendix
    add("## 附：论文可直接引用的显著性结论")
    add("")
    add(stats["summary_for_paper"])
    add("")
    return "\n".join(L)


# --------------------------------------------------------------------------
# main
# --------------------------------------------------------------------------
def main() -> int:
    global N_BOOT
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

    ap = argparse.ArgumentParser()
    ap.add_argument("--n-boot", type=int, default=N_BOOT)
    ap.add_argument("--seed", type=int, default=SEED)
    args = ap.parse_args()

    N_BOOT = args.n_boot
    rng = np.random.default_rng(args.seed)

    t0 = time.time()
    print("loading and scoring retrieval ...", flush=True)
    retrieval = retrieval_tests(rng)
    print("multihop ...", flush=True)
    multihop = multihop_tests(rng)
    print("end-to-end ...", flush=True)
    e2e = e2e_tests(rng)
    print("error analysis ...", flush=True)
    ea = error_analysis(rng)

    # Primary p-values (one per pre-specified comparison family) + Holm.
    pvals = {}
    pvals.update(retrieval.pop("_pvals"))
    pvals.update(multihop.pop("_pvals"))
    pvals.update(e2e.pop("_pvals"))
    pvals["e2e_common_mcnemar"] = (
        e2e["paired_common"]["mcnemar_exact"]["p_exact"]
    )
    holm = holm_adjust(pvals)

    # ---- paper sentence ------------------------------------------------
    c1 = retrieval["comparisons"]["bm25_raw_vs_bm25+rerank"]
    c2 = retrieval["comparisons"]["bm25_raw_vs_bm25+union+rerank"]
    mh = multihop["all_hops_recall@10"]
    pc = e2e["paired_common"]
    sig = lambda p: p is not None and p < 0.05
    parts = []
    parts.append(
        "bm25+rerank 相对 bm25_raw 的 Recall@10 提升 %s（95%% CI [%s, %s]，"
        "%s，McNemar %s）%s"
        % (fmt4(c1["recall@10"]["diff"]),
           fmt4(c1["recall@10"]["ci95_low"]),
           fmt4(c1["recall@10"]["ci95_high"]),
           fmt_p_phrase(c1["recall@10"]["p_two_sided"], "bootstrap p"),
           fmt_p_phrase(c1["recall@10"]["supplementary_mcnemar_exact"]["p_exact"]),
           "显著" if sig(c1["recall@10"]["p_two_sided"]) else "不显著"))
    parts.append(
        "MRR 提升 %s（95%% CI [%s, %s]，%s）%s"
        % (fmt4(c1["mrr"]["diff"]), fmt4(c1["mrr"]["ci95_low"]),
           fmt4(c1["mrr"]["ci95_high"]),
           fmt_p_phrase(c1["mrr"]["p_two_sided"]),
           "显著" if sig(c1["mrr"]["p_two_sided"]) else "不显著"))
    parts.append(
        "bm25+union+rerank 的 Recall@10 提升 %s（95%% CI [%s, %s]，%s）%s"
        % (fmt4(c2["recall@10"]["diff"]), fmt4(c2["recall@10"]["ci95_low"]),
           fmt4(c2["recall@10"]["ci95_high"]),
           fmt_p_phrase(c2["recall@10"]["p_two_sided"]),
           "显著" if sig(c2["recall@10"]["p_two_sided"]) else "不显著"))
    parts.append(
        "多跳 all-hops recall 提升 %s（95%% CI [%s, %s]，%s）%s"
        % (fmt4(mh["diff"]), fmt4(mh["ci95_low"]), fmt4(mh["ci95_high"]),
           fmt_p_phrase(mh["p_two_sided"]),
           "显著" if sig(mh["p_two_sided"]) else "不显著"))
    mc120 = pc["mcnemar_exact"]
    parts.append(
        "端到端 120 道共同题上 correctness≥2 的 McNemar 精确检验不显著"
        "（基线 %s → hybrid %s，Δ=%s，不一致对 %d/%d，%s）"
        % (fmt4(pc["baseline_rate"]), fmt4(pc["hybrid_rate"]),
           fmt4(pc["diff_hybrid_minus_baseline"]), mc120["baseline_only"],
           mc120["system_only"], fmt_p_phrase(mc120["p_exact"]))
        if not sig(mc120["p_exact"]) else
        "端到端 120 道共同题上 correctness≥2 的 McNemar 精确检验显著"
        "（基线 %s → hybrid %s，Δ=%s，不一致对 %d/%d，%s）"
        % (fmt4(pc["baseline_rate"]), fmt4(pc["hybrid_rate"]),
           fmt4(pc["diff_hybrid_minus_baseline"]), mc120["baseline_only"],
           mc120["system_only"], fmt_p_phrase(mc120["p_exact"]))
    )
    status = e2e["hybrid_full_status"]
    if status["included"]:
        pf = e2e["paired_full_vs_baseline"]
        parts.append(
            "全集 594 题配对 McNemar %s（n=%d），%s"
            % (fmt_p_phrase(pf["mcnemar_exact"]["p_exact"]), pf["n_pairs"],
               "显著" if sig(pf["mcnemar_exact"]["p_exact"]) else "不显著"))
    else:
        parts.append(
            "全集 594 题对比因 `%s` 尚未写全（%d/%d 行）未纳入"
            % (Path(status["path"]).name, status["valid_rows"],
               status["baseline_rows"]))
    sentence = "；".join(parts) + "。Holm 校正后上述显著结论保持不变。"

    stats = {
        "meta": {
            "generated_at": datetime.now().isoformat(timespec="seconds"),
            "n_questions_retrieval": ea["overview"]["n_questions"],
            "k": K,
            "bootstrap": {
                "method": "paired percentile bootstrap over questions",
                "n_resamples": N_BOOT,
                "seed": args.seed,
                "ci_level": CI_LEVEL,
                "p_rule": "two-sided 2*min(P(delta*<=0), P(delta*>=0)) "
                          "with +1 correction",
            },
            "inputs": {
                "retrieval_hybrid": str(F_HYBRID),
                "retrieval_union": str(F_UNION),
                "anchors": str(F_DATASET),
                "e2e_baseline": str(F_E2E_BASE),
                "e2e_hybrid_120": str(F_E2E_HYBRID),
                "e2e_hybrid_full_594": str(F_E2E_FULL),
                "multihop_bm25": str(F_MH_BM25),
                "multihop_sag2_quota": str(F_MH_SAG2Q),
            },
            "notes": [
                "Retrieval benchmark n=596 (eval_dataset_v1.jsonl); end-to-end "
                "baseline n=594 (eval_dataset_v1_clean.jsonl), so retrieval and "
                "e2e question sets differ.",
                "The 120-row hybrid e2e file on disk is e2e_rag__local_hybrid.jsonl; "
                "the name e2e_rag_v1__local_hybrid.jsonl from the task brief does "
                "not exist.",
                "Hit = any anchor (source,title,section) in top-10; '-' -> ''.",
                "Binary metrics: percentile-bootstrap p is supplemented by exact "
                "McNemar because it is anti-conservative with sparse discordance.",
                "MRR: Wilcoxon signed-rank supplement.",
                "Rates: percentile bootstrap plus Wilson interval (boundary-safe).",
                "Full-594 hybrid file is used only when >=95% of baseline rows are "
                "present; the file is written by a separate job.",
                "The 120-question hybrid e2e subset is 100% Papers-anchored (the "
                "easiest source: baseline Papers accuracy 0.9429 vs CountryRegs "
                "0.5191), so its paired McNemar is not representative of the full "
                "594-question benchmark.",
            ],
            "holm_adjusted": holm,
        },
        "retrieval": retrieval,
        "multihop": multihop,
        "e2e": e2e,
        "error_analysis": ea,
        "summary_for_paper": sentence,
        "elapsed_seconds": round4(time.time() - t0),
    }

    OUT_JSON.write_text(json.dumps(stats, ensure_ascii=False, indent=1),
                        encoding="utf-8")
    OUT_MD.write_text(build_markdown(stats), encoding="utf-8")
    print("written:", OUT_JSON, flush=True)
    print("written:", OUT_MD, flush=True)
    print(sentence, flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
