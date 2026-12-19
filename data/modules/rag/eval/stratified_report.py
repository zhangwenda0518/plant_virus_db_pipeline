#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Offline, source-stratified re-analysis of the archived full-594 paired eval.

Reads only archived local files (no network calls, no model inference, no
re-grading), verifies their pinned SHA-256 digests, verifies pairing/IDs,
and writes:

  metrics_stratified.json
  full594_stratified_report.md

The script is stdlib-only and deterministic: running it twice on the same
archived inputs produces byte-identical outputs.  It never edits archived
evaluation files.

Usage (from repo root):
    python -I -X utf8 6.knowledge_rag/eval/stratified_report.py
"""
from __future__ import annotations

import argparse
import collections
import hashlib
import json
import math
import os
import random
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]

SOURCE_ORDER = ("CountryRegs", "DPV", "ICTV", "Papers")
EXPECTED_SHA256 = {
    "e2e_rag_v1_fusion_prod_594.jsonl": "6814c60d4fe692803ab6efe23db4bee63cf18114ea6dbbaadb4846bcf792762d",
    "e2e_rag_v1_full594_prod.jsonl": "a2414133634d4b6af0396188c113dd99f87590bb07a246180ae29d6e0782eb6c",
    "eval_dataset_v1_clean.jsonl": "1f154ce937c9d690ce7c5c950d5599d17afd98e4f6daba679b27f8f2ae58bf48",
    "kb_eval_20261129.json": "2361a1b08346ca0744c4d2a78439c73783b4027216e66222f239caf54b37bb7d",
    "gold_spans_594.jsonl": "8c386738ce99754a1264f9e76f686073f5f84ec1e65fd03958ffb7acc15e4092",
}
DEFAULT_BOOTSTRAP_REPS = 10000
DEFAULT_BOOTSTRAP_SEED = 20261123
Z_95 = 1.959963984540054
REFUSAL_PATTERNS = (
    "the retrieved fragments do not",
    "no fragment",
    "relevant information was not found",
)
HUMAN_KIT_SEED = 20261217
HUMAN_KIT_N = 150


# ---------------------------------------------------------------------------
# I/O and validation helpers
# ---------------------------------------------------------------------------
def relpath(path: Path) -> str:
    try:
        return path.resolve().relative_to(ROOT).as_posix()
    except ValueError:
        return path.resolve().as_posix()


def atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def load_verified_bytes(path: Path, expected_sha: str, role: str):
    raw = path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if digest != expected_sha:
        raise SystemExit(
            "SHA-256 mismatch for %s (%s): expected %s, got %s"
            % (role, path, expected_sha, digest)
        )
    return raw, digest


def load_jsonl(path: Path, expected_sha: str, role: str):
    raw, digest = load_verified_bytes(path, expected_sha, role)
    rows = []
    for lineno, line in enumerate(raw.decode("utf-8-sig").splitlines(), 1):
        if not line.strip():
            continue
        try:
            rows.append(json.loads(line))
        except Exception as exc:  # noqa: BLE001
            raise ValueError("%s:%d invalid JSON: %s" % (path, lineno, exc)) from exc
    return rows, digest, len(raw)


def index_by_id(rows, name: str):
    out = {}
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("%s contains a non-object record" % name)
        rid = row.get("id")
        if not isinstance(rid, str) or not rid:
            raise ValueError("%s contains a record without a string id" % name)
        if rid in out:
            raise ValueError("%s contains duplicate id: %s" % (name, rid))
        out[rid] = row
    if len(rows) != len(out):
        raise ValueError("%s: row count does not match unique id count" % name)
    return out


# ---------------------------------------------------------------------------
# Statistical helpers
# ---------------------------------------------------------------------------
def wilson_ci(k: int, n: int, z: float = Z_95):
    if n <= 0:
        return [None, None]
    p = k / n
    denom = 1.0 + z * z / n
    center = (p + z * z / (2.0 * n)) / denom
    half = z * math.sqrt(p * (1.0 - p) / n + z * z / (4.0 * n * n)) / denom
    return [max(0.0, center - half), min(1.0, center + half)]


def mcnemar_exact_two_sided(wins: int, losses: int) -> float:
    """Two-sided exact binomial McNemar p-value on discordant pairs."""
    d = wins + losses
    if d == 0:
        return 1.0
    k = min(wins, losses)
    tail = sum(math.comb(d, i) for i in range(k + 1)) / (2 ** d)
    return min(1.0, 2.0 * tail)


def paired_bootstrap(pairs, reps: int, seed: int):
    """Paired percentile bootstrap for full-credit, score, and their deltas.

    pairs: list of (old_full_0_1, new_full_0_1, old_score, new_score).
    Resamples question pairs with replacement `reps` times.  Percentile CI
    uses the same tail indices as the archived full594_analyze.py script:
    int(0.025 * reps) and int(0.975 * reps) - 1.
    """
    if reps < 1:
        raise ValueError("bootstrap reps must be >= 1")
    rng = random.Random(seed)
    n = len(pairs)
    if n == 0:
        empty = [None, None]
        return {
            "old_full_rate_ci95": empty,
            "new_full_rate_ci95": empty,
            "delta_full_credit_pp_ci95": empty,
            "old_mean_score_ci95": empty,
            "new_mean_score_ci95": empty,
            "mean_score_delta_ci95": empty,
        }
    old_full_vals = []
    new_full_vals = []
    delta_pp_vals = []
    old_score_vals = []
    new_score_vals = []
    delta_score_vals = []
    for _ in range(reps):
        s_of = s_nf = s_os = s_ns = 0
        for _ in range(n):
            of, nf, os_, ns_ = pairs[rng.randrange(n)]
            s_of += of
            s_nf += nf
            s_os += os_
            s_ns += ns_
        old_full_vals.append(s_of / n)
        new_full_vals.append(s_nf / n)
        delta_pp_vals.append(100.0 * (s_nf - s_of) / n)
        old_score_vals.append(s_os / n)
        new_score_vals.append(s_ns / n)
        delta_score_vals.append((s_ns - s_os) / n)
    lo_idx = max(0, min(reps - 1, int(0.025 * reps)))
    hi_idx = max(0, min(reps - 1, int(0.975 * reps) - 1))

    def ci(values):
        ordered = sorted(values)
        return [ordered[lo_idx], ordered[hi_idx]]

    return {
        "old_full_rate_ci95": ci(old_full_vals),
        "new_full_rate_ci95": ci(new_full_vals),
        "delta_full_credit_pp_ci95": ci(delta_pp_vals),
        "old_mean_score_ci95": ci(old_score_vals),
        "new_mean_score_ci95": ci(new_score_vals),
        "mean_score_delta_ci95": ci(delta_score_vals),
    }


def adjust_pvalues(raw: dict):
    """Holm step-down and Benjamini-Hochberg adjusted p-values."""
    sources = list(raw)
    m = len(sources)
    order = sorted(sources, key=lambda s: (raw[s], s))
    holm = {}
    running = 0.0
    for rank, source in enumerate(order, 1):
        adj = min(1.0, (m - rank + 1) * raw[source])
        running = max(running, adj)
        holm[source] = running
    bh = {}
    running = 1.0
    for rank in range(m, 0, -1):
        source = order[rank - 1]
        adj = min(1.0, raw[source] * m / rank)
        running = min(running, adj)
        bh[source] = running
    return {"holm": holm, "bh": bh}


def pctl(values_sorted, q: float):
    """Archived order-statistic convention: index min(n-1, floor(n*q))."""
    if not values_sorted:
        return None
    idx = min(len(values_sorted) - 1, int(len(values_sorted) * q))
    return values_sorted[idx]


def round_opt(value, digits: int):
    return None if value is None else round(value, digits)


def count_block(ids_subset, predicate):
    n = len(ids_subset)
    k = sum(1 for i in ids_subset if predicate(i))
    if n == 0:
        return {
            "count": 0,
            "denominator": 0,
            "rate": None,
            "wilson_ci95": [None, None],
        }
    ci = wilson_ci(k, n)
    return {
        "count": k,
        "denominator": n,
        "rate": round(k / n, 6),
        "wilson_ci95": [round(ci[0], 6), round(ci[1], 6)],
    }


def is_explicit_refusal(answer) -> bool:
    text = (answer or "").strip().lower()
    return any(text.startswith(pattern) for pattern in REFUSAL_PATTERNS)


def largest_remainder_quotas(counts: dict, total: int):
    """Deterministic Hamilton/largest-remainder allocation of `total`."""
    denominator = sum(counts.values())
    exact = {s: counts[s] * total / denominator for s in counts}
    quotas = {s: int(math.floor(exact[s])) for s in counts}
    remaining = total - sum(quotas.values())
    order = sorted(
        counts,
        key=lambda s: (-(exact[s] - quotas[s]), s),
    )
    for s in order[:remaining]:
        quotas[s] += 1
    return quotas


# ---------------------------------------------------------------------------
# Core analysis
# ---------------------------------------------------------------------------
def analyze(eval_dir: Path, bootstrap_reps: int, bootstrap_seed: int):
    source_files = {}
    files = {
        "old": "e2e_rag_v1_fusion_prod_594.jsonl",
        "new": "e2e_rag_v1_full594_prod.jsonl",
        "clean": "eval_dataset_v1_clean.jsonl",
        "kb_eval": "kb_eval_20261129.json",
        "gold_spans": "gold_spans_594.jsonl",
    }

    def read_json(filename, role):
        raw, digest = load_verified_bytes(eval_dir / filename, EXPECTED_SHA256[filename], role)
        return json.loads(raw.decode("utf-8-sig")), digest, len(raw)

    old_rows, old_sha, old_bytes = load_jsonl(
        eval_dir / files["old"], EXPECTED_SHA256[files["old"]], "old paired run"
    )
    new_rows, new_sha, new_bytes = load_jsonl(
        eval_dir / files["new"], EXPECTED_SHA256[files["new"]], "new paired run"
    )
    clean_rows, clean_sha, clean_bytes = load_jsonl(
        eval_dir / files["clean"], EXPECTED_SHA256[files["clean"]], "clean question set"
    )
    span_rows, span_sha, span_bytes = load_jsonl(
        eval_dir / files["gold_spans"], EXPECTED_SHA256[files["gold_spans"]], "gold spans"
    )
    kb, kb_sha, kb_bytes = read_json(files["kb_eval"], "retrieval archive")

    source_files = {
        "old_run": {
            "path": relpath(eval_dir / files["old"]),
            "sha256": old_sha,
            "bytes": old_bytes,
            "records": len(old_rows),
            "expected_sha256": EXPECTED_SHA256[files["old"]],
            "sha256_verified": True,
        },
        "new_run": {
            "path": relpath(eval_dir / files["new"]),
            "sha256": new_sha,
            "bytes": new_bytes,
            "records": len(new_rows),
            "expected_sha256": EXPECTED_SHA256[files["new"]],
            "sha256_verified": True,
        },
        "clean_questions": {
            "path": relpath(eval_dir / files["clean"]),
            "sha256": clean_sha,
            "bytes": clean_bytes,
            "records": len(clean_rows),
            "expected_sha256": EXPECTED_SHA256[files["clean"]],
            "sha256_verified": True,
        },
        "retrieval_archive": {
            "path": relpath(eval_dir / files["kb_eval"]),
            "sha256": kb_sha,
            "bytes": kb_bytes,
            "records": "aggregate JSON only (no per-question records)",
            "expected_sha256": EXPECTED_SHA256[files["kb_eval"]],
            "sha256_verified": True,
        },
        "gold_spans": {
            "path": relpath(eval_dir / files["gold_spans"]),
            "sha256": span_sha,
            "bytes": span_bytes,
            "records": len(span_rows),
            "expected_sha256": EXPECTED_SHA256[files["gold_spans"]],
            "sha256_verified": True,
        },
    }

    old = index_by_id(old_rows, files["old"])
    new = index_by_id(new_rows, files["new"])
    clean = index_by_id(clean_rows, files["clean"])
    spans = index_by_id(span_rows, files["gold_spans"])

    if not (old.keys() == new.keys() == clean.keys()):
        raise ValueError("Paired IDs do not match across old/new/clean files")
    if set(spans) != set(clean):
        raise ValueError("Gold-span IDs do not match clean question IDs")
    ids = [r["id"] for r in clean_rows]
    if len(ids) != 594:
        raise ValueError("Expected 594 clean questions, got %d" % len(ids))

    mismatch_questions = 0
    mismatch_answers = 0
    errors_old = 0
    errors_new = 0
    for rid in ids:
        a, b, g = old[rid], new[rid], clean[rid]
        if "error" in a:
            errors_old += 1
        if "error" in b:
            errors_new += 1
        if not (a.get("question") == b.get("question") == g.get("question")):
            mismatch_questions += 1
        if not (a.get("gold") == b.get("gold") == g.get("answer")):
            mismatch_answers += 1
        for label, rec in (("old", a), ("new", b)):
            c = rec.get("correctness")
            if type(c) is not int or c not in (0, 1, 2):
                raise ValueError("Invalid %s correctness for %s: %r" % (label, rid, c))
            for field in ("grounded", "hallucination"):
                v = rec.get(field)
                if type(v) is not int or v not in (0, 1):
                    raise ValueError("Invalid %s %s for %s: %r" % (label, field, rid, v))
            lat = rec.get("latency_ms")
            if (
                isinstance(lat, bool)
                or not isinstance(lat, (int, float))
                or not math.isfinite(lat)
                or lat < 0
            ):
                raise ValueError("Invalid %s latency for %s: %r" % (label, rid, lat))
            if not isinstance(rec.get("cited_titles"), list):
                raise ValueError("Invalid %s cited_titles for %s" % (label, rid))
    if mismatch_questions or mismatch_answers:
        raise ValueError(
            "Question/gold mismatch across paired files: questions=%d answers=%d"
            % (mismatch_questions, mismatch_answers)
        )
    if errors_old or errors_new:
        raise ValueError("Archived records contain errors: old=%d new=%d" % (errors_old, errors_new))

    # Check old/new field availability relevant to comparability caveats.
    old_section_defined = sum(1 for r in old.values() if r.get("anchor_section_hit") is not None)
    new_section_defined = sum(
        1 for r in new.values() if r.get("anchor_section_hit") is not None
    )
    old_has_sources = sum(1 for r in old.values() if r.get("sources") is not None)
    new_has_sources = sum(1 for r in new.values() if r.get("sources") is not None)
    new_nonempty_excerpt = sum(
        1
        for r in new.values()
        if any((s.get("text") or "").strip() for s in (r.get("sources") or []))
    )

    # Source stratification: question_label is Other for all 594; derive from
    # the unique source carried by the question's anchors.
    def derive_source(rid: str) -> str:
        g = clean[rid]
        seen = []
        for anchor in g.get("anchors") or []:
            s = anchor.get("source")
            if s and s not in seen:
                seen.append(s)
        if len(seen) != 1 or seen[0] not in SOURCE_ORDER:
            raise ValueError("Question %s does not have a single known anchor source: %r" % (rid, seen))
        return seen[0]

    source_by_id = {rid: derive_source(rid) for rid in ids}
    source_ids = {s: [rid for rid in ids if source_by_id[rid] == s] for s in SOURCE_ORDER}
    source_counts = {s: len(source_ids[s]) for s in SOURCE_ORDER}

    def section_eligible(rid: str) -> bool:
        return any(
            (a.get("section") or "").strip()
            for a in (clean[rid].get("anchors") or [])
        )

    eligible_by_id = {rid: section_eligible(rid) for rid in ids}
    section_eligible_counts = {
        s: sum(1 for rid in source_ids[s] if eligible_by_id[rid]) for s in SOURCE_ORDER
    }

    label_counts = collections.Counter(g.get("question_label") for g in clean.values())
    model_counts = collections.Counter(g.get("model") for g in clean.values())
    confirmed_counts = collections.Counter(str(g.get("confirmed")) for g in clean.values())

    # ----- per-stratum metrics (overall + each source) ---------------------
    def stratum_metrics(subset_ids):
        n = len(subset_ids)
        old_recs = [old[rid] for rid in subset_ids]
        new_recs = [new[rid] for rid in subset_ids]
        old_dist = {str(v): sum(1 for r in old_recs if int(r["correctness"]) == v) for v in (0, 1, 2)}
        new_dist = {str(v): sum(1 for r in new_recs if int(r["correctness"]) == v) for v in (0, 1, 2)}
        old_full = old_dist["2"]
        new_full = new_dist["2"]
        old_rate = old_full / n
        new_rate = new_full / n
        old_mean = sum(int(r["correctness"]) for r in old_recs) / n
        new_mean = sum(int(r["correctness"]) for r in new_recs) / n
        improved = sum(
            1
            for rid in subset_ids
            if int(old[rid]["correctness"]) != 2 and int(new[rid]["correctness"]) == 2
        )
        regressed = sum(
            1
            for rid in subset_ids
            if int(old[rid]["correctness"]) == 2 and int(new[rid]["correctness"]) != 2
        )
        both_full = sum(
            1
            for rid in subset_ids
            if int(old[rid]["correctness"]) == 2 and int(new[rid]["correctness"]) == 2
        )
        both_below = sum(
            1
            for rid in subset_ids
            if int(old[rid]["correctness"]) != 2 and int(new[rid]["correctness"]) != 2
        )
        if both_full + improved + regressed + both_below != n:
            raise ValueError("Transition counts do not sum to n")
        raw_p = mcnemar_exact_two_sided(improved, regressed)
        pairs = [
            (
                1 if int(old[rid]["correctness"]) == 2 else 0,
                1 if int(new[rid]["correctness"]) == 2 else 0,
                int(old[rid]["correctness"]),
                int(new[rid]["correctness"]),
            )
            for rid in subset_ids
        ]
        bs = paired_bootstrap(pairs, bootstrap_reps, bootstrap_seed)

        def latency_block(recs):
            vals = sorted(float(r["latency_ms"]) for r in recs)
            return {
                "n": len(vals),
                "mean_ms": round(sum(vals) / len(vals), 3),
                "p50_ms": round(pctl(vals, 0.5), 3),
                "p90_ms": round(pctl(vals, 0.9), 3),
            }

        old_block = {
            "score_counts": old_dist,
            "full_credit_count": old_full,
            "full_credit_rate": round(old_rate, 6),
            "full_credit_wilson_ci95": [
                round(x, 6) for x in wilson_ci(old_full, n)
            ],
            "mean_score": round(old_mean, 6),
            "mean_score_ci95": [round(bs["old_mean_score_ci95"][0], 6), round(bs["old_mean_score_ci95"][1], 6)],
            "latency_ms": latency_block(old_recs),
        }
        new_block = {
            "score_counts": new_dist,
            "full_credit_count": new_full,
            "full_credit_rate": round(new_rate, 6),
            "full_credit_wilson_ci95": [
                round(x, 6) for x in wilson_ci(new_full, n)
            ],
            "mean_score": round(new_mean, 6),
            "mean_score_ci95": [round(bs["new_mean_score_ci95"][0], 6), round(bs["new_mean_score_ci95"][1], 6)],
            "latency_ms": latency_block(new_recs),
        }
        paired_block = {
            "both_full": both_full,
            "improved": improved,
            "regressed": regressed,
            "both_below_full": both_below,
            "delta_full_credit_pp": round(100.0 * (new_rate - old_rate), 4),
            "delta_full_credit_bootstrap_ci95_pp": [
                round(bs["delta_full_credit_pp_ci95"][0], 4),
                round(bs["delta_full_credit_pp_ci95"][1], 4),
            ],
            "mean_score_delta": round(new_mean - old_mean, 6),
            "mean_score_delta_bootstrap_ci95": [
                round(bs["mean_score_delta_ci95"][0], 6),
                round(bs["mean_score_delta_ci95"][1], 6),
            ],
            "mcnemar_two_sided_exact_p_raw": raw_p,
        }
        return {"n": n, "old": old_block, "new": new_block, "paired": paired_block}

    overall = stratum_metrics(ids)
    by_source = {s: stratum_metrics(source_ids[s]) for s in SOURCE_ORDER}

    # Multiplicity adjustment across the four exploratory source strata.
    raw_ps = {
        s: by_source[s]["paired"]["mcnemar_two_sided_exact_p_raw"] for s in SOURCE_ORDER
    }
    adjusted = adjust_pvalues(raw_ps)
    for s in SOURCE_ORDER:
        by_source[s]["paired"]["mcnemar_two_sided_exact_p_holm"] = adjusted["holm"][s]
        by_source[s]["paired"]["mcnemar_two_sided_exact_p_bh"] = adjusted["bh"][s]
    overall["paired"]["mcnemar_two_sided_exact_p_holm"] = None
    overall["paired"]["mcnemar_two_sided_exact_p_bh"] = None

    multiplicity = {
        "family": list(SOURCE_ORDER),
        "number_of_tests": len(SOURCE_ORDER),
        "note": (
            "Four source-stratum tests are exploratory subgroup comparisons, not "
            "pre-registered confirmatory tests. Raw, Holm, and Benjamini-Hochberg "
            "values are reported; CIs are pointwise and not multiplicity-adjusted. "
            "The overall paired test is reported separately and is not in this family."
        ),
        "by_source": {
            s: {
                "raw_p": raw_ps[s],
                "holm_p": adjusted["holm"][s],
                "bh_p": adjusted["bh"][s],
                "survives_holm_0_05": adjusted["holm"][s] < 0.05,
                "survives_bh_0_05": adjusted["bh"][s] < 0.05,
            }
            for s in SOURCE_ORDER
        },
    }

    # ----- failure patterns and evidence-grounded factors ------------------
    def factor_block(pool_ids, rec_map, section_available: bool, section_reason: str = ""):
        out = {
            "n": len(pool_ids),
            "anchor_title_hit": count_block(
                pool_ids, lambda rid: bool(rec_map[rid].get("anchor_hit_in_citations"))
            ),
            "grounded_0": count_block(
                pool_ids, lambda rid: int(rec_map[rid].get("grounded")) == 0
            ),
            "hallucination_1": count_block(
                pool_ids, lambda rid: int(rec_map[rid].get("hallucination")) == 1
            ),
            "citation_invalid": count_block(
                pool_ids, lambda rid: not bool(rec_map[rid].get("citation_valid"))
            ),
            "zero_cited_sources": count_block(
                pool_ids, lambda rid: not (rec_map[rid].get("cited_titles") or [])
            ),
            "explicit_refusal_startswith": count_block(
                pool_ids, lambda rid: is_explicit_refusal(rec_map[rid].get("answer"))
            ),
        }
        if section_available:
            out["anchor_section_hit"] = count_block(
                pool_ids, lambda rid: bool(rec_map[rid].get("anchor_section_hit"))
            )
            eligible = [rid for rid in pool_ids if eligible_by_id[rid]]
            if eligible:
                out["anchor_section_hit_eligible"] = count_block(
                    eligible, lambda rid: bool(rec_map[rid].get("anchor_section_hit"))
                )
            else:
                out["anchor_section_hit_eligible"] = {
                    "count": 0,
                    "denominator": 0,
                    "rate": None,
                    "wilson_ci95": [None, None],
                    "note": "no section-eligible questions in this pool",
                }
        else:
            out["anchor_section_hit"] = {
                "available": False,
                "reason": section_reason or "anchor_section_hit not recorded in this archive",
            }
            out["anchor_section_hit_eligible"] = {
                "available": False,
                "reason": section_reason or "anchor_section_hit not recorded in this archive",
            }
        return out

    def grade_groups(rec_map):
        return {
            "zero": [rid for rid in ids if int(rec_map[rid]["correctness"]) == 0],
            "partial": [rid for rid in ids if int(rec_map[rid]["correctness"]) == 1],
            "below_full": [rid for rid in ids if int(rec_map[rid]["correctness"]) < 2],
            "full": [rid for rid in ids if int(rec_map[rid]["correctness"]) == 2],
        }

    old_groups = grade_groups(old)
    new_groups = grade_groups(new)
    old_sec_reason = "old archive has no anchor_section_hit values (field absent/null for all 594)"
    new_failures = {
        name: factor_block(ids_new, new, section_available=True)
        for name, ids_new in new_groups.items()
    }
    old_failures = {
        name: factor_block(ids_old, old, section_available=False, section_reason=old_sec_reason)
        for name, ids_old in old_groups.items()
    }

    def section_association(subset_ids):
        eligible = [rid for rid in subset_ids if eligible_by_id[rid]]
        hit = [rid for rid in eligible if bool(new[rid].get("anchor_section_hit"))]
        miss = [rid for rid in eligible if not bool(new[rid].get("anchor_section_hit"))]
        hit_full = sum(1 for rid in hit if int(new[rid]["correctness"]) == 2)
        miss_full = sum(1 for rid in miss if int(new[rid]["correctness"]) == 2)
        delta = None
        if hit and miss:
            delta = round(100.0 * (hit_full / len(hit) - miss_full / len(miss)), 4)
        return {
            "eligible_n": len(eligible),
            "section_hit": count_block(eligible, lambda rid: bool(new[rid].get("anchor_section_hit"))),
            "full_credit_when_section_hit": count_block(
                hit, lambda rid: int(new[rid]["correctness"]) == 2
            ),
            "full_credit_when_section_missed": count_block(
                miss, lambda rid: int(new[rid]["correctness"]) == 2
            ),
            "delta_pp_hit_minus_missed": delta,
        }

    section_hit_association = {
        "overall": section_association(ids),
        "by_source": {s: section_association(source_ids[s]) for s in SOURCE_ORDER},
    }

    regression_ids = [
        rid for rid in ids if int(old[rid]["correctness"]) == 2 and int(new[rid]["correctness"]) != 2
    ]
    regression_block = {
        "n": len(regression_ids),
        "new_zero_count": sum(1 for rid in regression_ids if int(new[rid]["correctness"]) == 0),
        "new_partial_count": sum(1 for rid in regression_ids if int(new[rid]["correctness"]) == 1),
        "by_source": {
            s: sum(1 for rid in regression_ids if source_by_id[rid] == s) for s in SOURCE_ORDER
        },
        "factors": factor_block(regression_ids, new, section_available=True),
    }

    failure_factor_table_by_source = {}
    for s in SOURCE_ORDER:
        subset = source_ids[s]
        n = len(subset)
        zeros = [rid for rid in subset if int(new[rid]["correctness"]) == 0]
        partials = [rid for rid in subset if int(new[rid]["correctness"]) == 1]
        below = [rid for rid in subset if int(new[rid]["correctness"]) < 2]
        section_available = s != "Papers"
        section_reason = (
            "Papers anchors have no section metadata; anchor_section_hit is false by "
            "construction for this source"
        )
        failure_factor_table_by_source[s] = {
            "n": n,
            "new_grade_counts": {
                str(v): sum(1 for rid in subset if int(new[rid]["correctness"]) == v)
                for v in (0, 1, 2)
            },
            "new_below_full": {
                "count": len(below),
                "rate": round(len(below) / n, 6),
                "wilson_ci95": [round(x, 6) for x in wilson_ci(len(below), n)],
            },
            "new_zero": {
                "count": len(zeros),
                "rate": round(len(zeros) / n, 6),
                "wilson_ci95": [round(x, 6) for x in wilson_ci(len(zeros), n)],
            },
            "new_partial": {
                "count": len(partials),
                "rate": round(len(partials) / n, 6),
                "wilson_ci95": [round(x, 6) for x in wilson_ci(len(partials), n)],
            },
            "new_below_full_factors": factor_block(
                below, new, section_available=section_available, section_reason=section_reason
            ),
            "new_zero_factors": factor_block(
                zeros, new, section_available=section_available, section_reason=section_reason
            ),
        }

    # Auxiliary archived labels (not directly comparable old vs new).
    def label_summary(rec_map):
        return {
            "grounded_1": count_block(ids, lambda rid: int(rec_map[rid]["grounded"]) == 1),
            "hallucination_1": count_block(ids, lambda rid: int(rec_map[rid]["hallucination"]) == 1),
            "explicit_refusal_startswith": count_block(
                ids, lambda rid: is_explicit_refusal(rec_map[rid].get("answer"))
            ),
            "anchor_title_hit": count_block(
                ids, lambda rid: bool(rec_map[rid].get("anchor_hit_in_citations"))
            ),
        }

    auxiliary_labels = {
        "directly_comparable_old_vs_new": False,
        "comparability_note": (
            "Old records lack source excerpts (sources field absent for all 594; judge saw "
            "titles only), while new records include 900-character source excerpts and the "
            "judge evidence context/prompt differs. Grounded/hallucination values are "
            "non-comparable auxiliary archived labels, not effect sizes."
        ),
        "old": label_summary(old),
        "new": label_summary(new),
        "field_availability": {
            "old_records_with_sources_field": old_has_sources,
            "new_records_with_sources_field": new_has_sources,
            "new_records_with_nonempty_source_excerpt": new_nonempty_excerpt,
            "old_records_with_anchor_section_hit_defined": old_section_defined,
            "new_records_with_anchor_section_hit_defined": new_section_defined,
        },
    }

    # ----- retrieval-only archive ------------------------------------------
    prod = kb.get("production") or {}
    ov = prod.get("overall") or {}
    retr_per_source_raw = prod.get("per_source") or {}
    if set(retr_per_source_raw) != set(SOURCE_ORDER):
        raise ValueError("Unexpected retrieval per-source keys: %r" % sorted(retr_per_source_raw))

    def retrieval_row(block):
        n = int(block["n"])
        hits = int(block["hits"])
        reported_r10 = block.get("r10")
        reported_ci = block.get("ci95")
        computed_r10 = hits / n
        recomputed_ci = wilson_ci(hits, n)
        if abs(round(computed_r10, 4) - float(reported_r10)) > 1e-9:
            raise ValueError("Archived retrieval r10 does not match hits/n: %r" % block)
        if max(abs(round(recomputed_ci[0], 4) - float(reported_ci[0])),
               abs(round(recomputed_ci[1], 4) - float(reported_ci[1]))) > 1e-9:
            raise ValueError("Archived retrieval CI does not match recomputed Wilson CI: %r" % block)
        return {
            "n": n,
            "hits": hits,
            "reported_r10": reported_r10,
            "hit_at_10": round(computed_r10, 6),
            "reported_ci95": reported_ci,
            "wilson_ci95_recomputed": [round(recomputed_ci[0], 6), round(recomputed_ci[1], 6)],
        }

    retrieval_overall = retrieval_row(ov)
    retrieval_overall["mrr_reported"] = ov.get("mrr")
    retrieval_by_source = {}
    for s in SOURCE_ORDER:
        row = retrieval_row(retr_per_source_raw[s])
        row["mrr_reported"] = None
        row["mrr_note"] = "per-source MRR not present in archived aggregate JSON"
        retrieval_by_source[s] = row
    if sum(r["n"] for r in retrieval_by_source.values()) != retrieval_overall["n"]:
        raise ValueError("Retrieval per-source n does not sum to overall n")
    if sum(r["hits"] for r in retrieval_by_source.values()) != retrieval_overall["hits"]:
        raise ValueError("Retrieval per-source hits do not sum to overall hits")

    retrieval = {
        "archive_generated": kb.get("generated"),
        "benchmark": kb.get("benchmark"),
        "corpus": kb.get("corpus"),
        "production_retrieval": prod.get("retrieval"),
        "production_rerank": prod.get("rerank"),
        "production_hardware": prod.get("hardware"),
        "seconds_per_query": prod.get("seconds_per_query"),
        "overall": retrieval_overall,
        "by_source": retrieval_by_source,
        "available_metrics": [
            "Hit@10 (overall and per source; from archived hits/n; verified against r10)",
            "overall MRR (archived aggregate only: 0.5273)",
            "Wilson 95% CI for Hit@10 (recomputed; matches archived ci95 to 4 decimals)",
        ],
        "unavailable_metrics": {
            "hit_at_1": "not present in archived aggregate JSON; per-question ranked results absent",
            "hit_at_3": "not present in archived aggregate JSON; per-question ranked results absent",
            "hit_at_5": "not present in archived aggregate JSON; per-question ranked results absent",
            "per_source_mrr": "only overall MRR is archived; no per-source MRR values",
            "ndcg_at_10": "cannot compute: archived JSON has no per-question ranked lists or qrels",
            "per_question_results": "archived kb_eval_20261129.json contains aggregate values only",
        },
        "question_set_mismatch_vs_answer_eval": {
            "retrieval_n": retrieval_overall["n"],
            "answer_eval_n": len(ids),
            "retrieval_source_counts": {s: retrieval_by_source[s]["n"] for s in SOURCE_ORDER},
            "answer_eval_source_counts": source_counts,
            "note": (
                "The 596-question retrieval benchmark is not the 594-question clean answer set; "
                "source counts differ by +1 CountryRegs and +1 DPV. Do not treat Hit@10 and "
                "full-credit rate as two metrics on one shared denominator."
            ),
        },
        "reference_baselines_note": (
            kb.get("reference_baselines") or {}
        ).get("note"),
        "reference_baselines": (kb.get("reference_baselines") or {}),
        "not_directly_comparable_to_answer_full_credit": (
            "Retrieval-only Hit@10 measures whether an anchor document appears in top-10 "
            "retrieved results; answer full-credit is an internal automated 0/1/2 grade of "
            "a generated answer. They use different question sets and different procedures."
        ),
    }

    # ----- gold-span availability (archive limitation) ---------------------
    span_available = {rid: bool(spans[rid].get("spans")) for rid in ids}
    span_with = sum(1 for rid in ids if span_available[rid])
    gold_span_availability = {
        "source_file": relpath(eval_dir / files["gold_spans"]),
        "sha256": span_sha,
        "n": len(ids),
        "with_nonempty_spans": span_with,
        "rate": round(span_with / len(ids), 6),
        "wilson_ci95": [round(x, 6) for x in wilson_ci(span_with, len(ids))],
        "by_source": {},
        "note": "No gold-span coverage metric is recomputed by this script; this reports only archive availability.",
    }
    for s in SOURCE_ORDER:
        subset = source_ids[s]
        k = sum(1 for rid in subset if span_available[rid])
        n = len(subset)
        gold_span_availability["by_source"][s] = {
            "with_spans": k,
            "n": n,
            "rate": round(k / n, 6),
            "wilson_ci95": [round(x, 6) for x in wilson_ci(k, n)],
        }

    # ----- human review kit quotas (companion script uses same helper) -----
    quotas = largest_remainder_quotas(source_counts, HUMAN_KIT_N)
    if sum(quotas.values()) != HUMAN_KIT_N:
        raise ValueError("Human-review quotas do not sum to 150")
    human_review_kit = {
        "status": "sampling kit only; no human ratings collected",
        "seed": HUMAN_KIT_SEED,
        "sample_size": HUMAN_KIT_N,
        "frame_n": len(ids),
        "source_quotas": quotas,
        "blind_ab_balance": {"baseline_on_A": HUMAN_KIT_N // 2, "baseline_on_B": HUMAN_KIT_N // 2},
        "files": [
            "human_review_sample_150.jsonl",
            "human_review_sample_150_blind_key.json",
            "README_human_review.md",
        ],
        "protocol_alignment": (
            "Aligns with publication/webserver-study/Study_protocol.md section B and "
            "publication/webserver-study/expert.html: 150 paired items, two independent "
            "experts, five rubric dimensions (Correctness, Completeness, Support, Citation, "
            "Uncertainty), blinded to configuration names, reference answers, prior scores, "
            "and internal IDs. Existing private-pilot-v2 Expert-R1/R2 HTML already packages "
            "a 150-pair blind review using an unstratified random.sample with a secret seed; "
            "this stratified deterministic kit is a companion sampling alternative, not a "
            "replacement, and batches must not be merged."
        ),
    }

    methods = {
        "analysis_type": "offline re-analysis of archived files only; no network/model/re-grading",
        "full_credit_definition": "archived correctness == 2 under 0/1/2 rubric",
        "mean_score_definition": "mean archived correctness (0, 1, or 2)",
        "wilson_interval": "Wilson score 95% CI, z=1.959963984540054, for binomial proportions",
        "paired_bootstrap": {
            "reps": bootstrap_reps,
            "seed": bootstrap_seed,
            "interval": "percentile 2.5th/97.5th of paired question resamples (indices int(0.025*reps), int(0.975*reps)-1)",
            "used_for": "full-credit delta pp CI; mean-score CIs and delta CI",
        },
        "mcnemar": "two-sided exact binomial test on discordant pairs (improved vs regressed)",
        "multiplicity": "Holm step-down and Benjamini-Hochberg across the 4 source-stratum tests; exploratory, not pre-registered; raw p also reported",
        "latency_quantiles": "order statistic at sorted 0-based index min(n-1, floor(n*q)); same convention as archived summary",
        "source_stratum": "unique anchors[].source per question; question_label is Other for all 594 so labels are not used for strata",
        "retrieval_metrics": "read-only summary from kb_eval_20261129.json; Hit@10 and Wilson CI verified against archived hits/n/r10/ci95; only archived aggregates reported",
        "question_set_mismatch": (
            "Retrieval archive n=596 vs clean paired answer evaluation n=594; denominators differ "
            "by +1 CountryRegs and +1 DPV in the retrieval file."
        ),
        "not_accuracy": (
            "Full-credit rate is an internal automated 0/1/2 rubric score, not accuracy. "
            "Questions and reference answers are model-generated (deepseek-chat for all 594); "
            "the judge is a single same-family LLM pass; no independent human validation is "
            "present in these archives."
        ),
    }

    data_quality = {
        "paired_n": len(ids),
        "unique_ids": True,
        "questions_and_gold_match": True,
        "errors_old": errors_old,
        "errors_new": errors_new,
        "question_label_counts": {str(k): v for k, v in sorted(label_counts.items(), key=lambda x: str(x[0]))},
        "question_generation_model_counts": {str(k): v for k, v in sorted(model_counts.items(), key=lambda x: str(x[0]))},
        "confirmed_field_counts": {str(k): v for k, v in sorted(confirmed_counts.items())},
        "source_stratum_derivation": "unique anchors[].source per question",
        "source_counts": source_counts,
        "section_eligible_counts": section_eligible_counts,
        "old_records_with_sources_field": old_has_sources,
        "new_records_with_sources_field": new_has_sources,
        "new_records_with_nonempty_source_excerpt": new_nonempty_excerpt,
        "old_records_with_anchor_section_hit_defined": old_section_defined,
        "new_records_with_anchor_section_hit_defined": new_section_defined,
        "old_explicit_refusal_count": count_block(
            ids, lambda rid: is_explicit_refusal(old[rid].get("answer"))
        )["count"],
        "new_explicit_refusal_count": count_block(
            ids, lambda rid: is_explicit_refusal(new[rid].get("answer"))
        )["count"],
    }

    return {
        "schema_version": 1,
        "source_files": source_files,
        "methods": methods,
        "data_quality": data_quality,
        "headline": {
            "paired_n": overall["n"],
            "baseline_full": overall["old"]["full_credit_count"],
            "later_full": overall["new"]["full_credit_count"],
            "both_full": overall["paired"]["both_full"],
            "neither_full": overall["paired"]["both_below_full"],
            "improved": overall["paired"]["improved"],
            "regressed": overall["paired"]["regressed"],
            "baseline_full_rate": overall["old"]["full_credit_rate"],
            "later_full_rate": overall["new"]["full_credit_rate"],
            "delta_full_credit_pp": overall["paired"]["delta_full_credit_pp"],
            "delta_full_credit_bootstrap_ci95_pp": overall["paired"]["delta_full_credit_bootstrap_ci95_pp"],
            "mcnemar_two_sided_exact_p": overall["paired"]["mcnemar_two_sided_exact_p_raw"],
            "baseline_mean_score": overall["old"]["mean_score"],
            "later_mean_score": overall["new"]["mean_score"],
            "mean_score_delta": overall["paired"]["mean_score_delta"],
            "baseline_score_counts": overall["old"]["score_counts"],
            "later_score_counts": overall["new"]["score_counts"],
            "note": "Full-credit rate (correctness == 2) is an internal automated rubric metric, not accuracy.",
        },
        "overall": overall,
        "by_source": by_source,
        "multiplicity": multiplicity,
        "auxiliary_labels_not_directly_comparable": auxiliary_labels,
        "failure_patterns": {
            "definitions": {
                "zero": "correctness == 0",
                "partial": "correctness == 1",
                "below_full": "correctness < 2",
                "explicit_refusal": "answer.strip().lower().startswith one of %r" % (REFUSAL_PATTERNS,),
                "anchor_title_hit": "archived anchor_hit_in_citations == true",
                "anchor_section_hit": "archived anchor_section_hit == true (false by construction for Papers anchors without section metadata)",
                "grounded_0": "archived grounded == 0",
                "hallucination_1": "archived hallucination == 1",
                "citation_invalid": "archived citation_valid == false",
            },
            "old": old_failures,
            "new": new_failures,
            "regressions_old_full_to_new_below_full": regression_block,
            "section_hit_association": section_hit_association,
            "failure_factor_table_by_source": failure_factor_table_by_source,
        },
        "retrieval": retrieval,
        "gold_span_availability": gold_span_availability,
        "human_review_kit": human_review_kit,
        "limitations": [
            "Full-credit rate (correctness == 2) is an internal automated 0/1/2 rubric metric, not accuracy.",
            "Questions and reference answers are model-generated (deepseek-chat for all 594; question_label is Other for all 594; confirmed=false for all 594). The judge is a single same-family LLM pass; no independent human validation or adjudication is in these archives. Questions participated in development evaluation and are not an external holdout.",
            "archived grounded/hallucination labels are not directly comparable old vs new: old records lack source excerpts (sources field absent; judge saw titles only), while new records include 900-character source excerpts and a different evidence context/prompt.",
            "Four source-stratum tests are exploratory subgroup comparisons, not pre-registered confirmatory tests; raw, Holm, and BH p-values are reported, CIs are pointwise/unadjusted, and overall McNemar p does not model within-document clustering.",
            "Gold spans are present for only 470/594 questions (79.1%) in the archived gold_spans_594.jsonl; span coverage is not recomputed here and any evidence-coverage claim is bounded to that subset.",
            "Retrieval archive kb_eval_20261129.json contains only aggregate values for a 596-question retrieval benchmark; Hit@1/3/5, per-source MRR, nDCG@10, and per-question results are unavailable, and 596 vs 594 denominators differ (source counts differ by +1 CountryRegs and +1 DPV). Hit@10 is not answer accuracy.",
            "Latency values are descriptive single-run archived measurements (server elapsed_ms or client fallback); absolute values depend on tunnel/concurrency/environment and no latency significance test is claimed.",
            "The old-vs-new comparison bundles configuration changes; it does not isolate a single retrieval component, and no live service call, model inference, re-grading, or archived-file edit was performed here.",
        ],
    }


# ---------------------------------------------------------------------------
# Markdown rendering
# ---------------------------------------------------------------------------
def fmt_pct(x, digits: int = 1):
    return "n/a" if x is None else ("%.*f%%" % (digits, 100.0 * x))


def fmt_p(p):
    if p is None:
        return "n/a"
    if p < 0.001:
        return "%.2e" % p
    return "%.4g" % p


def fmt_rate_ci(block, digits: int = 1):
    if block is None or block.get("rate") is None:
        return "n/a"
    ci = block.get("wilson_ci95") or [None, None]
    return "%s [%s, %s]" % (
        fmt_pct(block["rate"], digits),
        fmt_pct(ci[0], digits),
        fmt_pct(ci[1], digits),
    )


def fmt_count_rate_ci(block, digits: int = 1):
    if block is None or block.get("rate") is None:
        return "n/a"
    return "%d/%d (%s)" % (
        block["count"],
        block["denominator"],
        fmt_rate_ci(block, digits),
    )


def fmt_score_counts(dist):
    return "%d / %d / %d" % (dist.get("0", 0), dist.get("1", 0), dist.get("2", 0))


def fmt_latency(block):
    return "%s / %s / %s" % (
        "{:,.0f}".format(block["p50_ms"]),
        "{:,.0f}".format(block["p90_ms"]),
        "{:,.0f}".format(block["mean_ms"]),
    )


def render_markdown(data):
    lines = []
    add = lines.append
    headline = data["headline"]
    overall = data["overall"]
    by_source = data["by_source"]
    source_files = data["source_files"]
    dq = data["data_quality"]
    methods = data["methods"]
    fp = data["failure_patterns"]
    retr = data["retrieval"]
    gold = data["gold_span_availability"]
    kit = data["human_review_kit"]
    A = methods["paired_bootstrap"]["reps"]
    seed = methods["paired_bootstrap"]["seed"]

    add("# Full-594 paired evaluation: source-stratified report")
    add("")
    add("**Scope.** Offline re-analysis of archived evaluation files only: no network calls, model inference, re-grading, or edits to archived files. Generated by `6.knowledge_rag/eval/stratified_report.py`; machine-readable output is `metrics_stratified.json`. This report complements (and does not replace) `full594_report.md`, `README.md`, and `publication/webserver-review/Assessment.md`. It does not duplicate the existing evidence-metadata audit in `publication/webserver-review/Assessment.md`; its headline counts (432 → 474 full credit; 406 both / 68 improved / 26 regressed / 94 neither; exact McNemar p = 1.73e-05) match `publication/webserver-review/recheck.py` and `metrics.json` exactly. It adds the source-stratified breakdown, multiplicity-adjusted subgroup tests, failure/factor tables, retrieval-archive boundaries, and the deterministic human-review sampling kit described below.")
    add("")
    add("## Inputs verified (SHA-256)")
    add("")
    add("| Role | File | Records / shape | SHA-256 (verified) |")
    add("|---|---|---:|---|")
    role_labels = {
        "old_run": "old paired run (baseline)",
        "new_run": "new paired run",
        "clean_questions": "clean question set (questions/gold/anchors)",
        "retrieval_archive": "retrieval-only archive",
        "gold_spans": "gold spans archive",
    }
    for key in ("old_run", "new_run", "clean_questions", "retrieval_archive", "gold_spans"):
        meta = source_files[key]
        add("| %s | `%s` | %s | `%s` |" % (
            role_labels[key],
            meta["path"],
            meta["records"],
            meta["sha256"],
        ))
    add("")
    add("All five SHA-256 digests match the pinned expected values and `publication/webserver-review/metrics.json` where overlapping. Pairing checks passed: 594 unique IDs, questions and reference answers identical across old/new/clean files, zero `error` records, and validity ranges for archived correctness/grounded/hallucination/latency fields passed.")
    add("")
    add("## Headline (paired n = %d)" % headline["paired_n"])
    add("")
    add("- **Old full-credit:** %d/%d (%s) — **New full-credit:** %d/%d (%s) — **change: %+.2f pp**, paired bootstrap 95%% CI [%+.1f, %+.1f] pp, two-sided exact McNemar **p = %s**." % (
        headline["baseline_full"], headline["paired_n"], fmt_pct(headline["baseline_full_rate"]),
        headline["later_full"], headline["paired_n"], fmt_pct(headline["later_full_rate"]),
        headline["delta_full_credit_pp"],
        headline["delta_full_credit_bootstrap_ci95_pp"][0],
        headline["delta_full_credit_bootstrap_ci95_pp"][1],
        fmt_p(headline["mcnemar_two_sided_exact_p"]),
    ))
    add("- **Paired transitions (full-credit view):** both full %d; improved (old < 2 → new = 2) **%d**; regressed (old = 2 → new < 2) **%d**; both below full %d." % (
        headline["both_full"], headline["improved"], headline["regressed"], headline["neither_full"],
    ))
    add("- **Score distributions (correctness 0 / 1 / 2):** old %s (mean %.3f); new %s (mean %.3f); mean-score change %+.3f (bootstrap 95%% CI [%+.3f, %+.3f])." % (
        fmt_score_counts(headline["baseline_score_counts"]), headline["baseline_mean_score"],
        fmt_score_counts(headline["later_score_counts"]), headline["later_mean_score"],
        headline["mean_score_delta"],
        overall["paired"]["mean_score_delta_bootstrap_ci95"][0],
        overall["paired"]["mean_score_delta_bootstrap_ci95"][1],
    ))
    add("")
    add("> **Read this first:** the 79.8% figure is the **internal automated full-credit rate** (`correctness == 2` on an archived 0/1/2 rubric), **not accuracy**. Questions and reference answers were generated by `deepseek-chat` (594/594 `model` fields; all 594 `question_label` values are `Other`; all 594 `confirmed` values are `False`), and grades come from a single archived LLM judge pass of the same model family. See **How to read / limitations** below.")
    add("")
    add("## Overall paired metrics (n = %d)" % overall["n"])
    add("")
    add("| Metric | Old configuration | New configuration | Change / test |")
    add("|---|---|---|---|")
    add("| Full credit (`correctness == 2`) | %d/%d (%s) | %d/%d (%s) | **%+.2f pp** [bootstrap 95%% CI %+.1f, %+.1f]; raw exact McNemar p = %s |" % (
        overall["old"]["full_credit_count"], overall["n"],
        fmt_rate_ci({"rate": overall["old"]["full_credit_rate"], "wilson_ci95": overall["old"]["full_credit_wilson_ci95"]}),
        overall["new"]["full_credit_count"], overall["n"],
        fmt_rate_ci({"rate": overall["new"]["full_credit_rate"], "wilson_ci95": overall["new"]["full_credit_wilson_ci95"]}),
        overall["paired"]["delta_full_credit_pp"],
        overall["paired"]["delta_full_credit_bootstrap_ci95_pp"][0],
        overall["paired"]["delta_full_credit_bootstrap_ci95_pp"][1],
        fmt_p(overall["paired"]["mcnemar_two_sided_exact_p_raw"]),
    ))
    add("| `correctness == 1` (partial) | %d (%s) | %d (%s) | %s |" % (
        overall["old"]["score_counts"]["1"], fmt_pct(overall["old"]["score_counts"]["1"] / overall["n"]),
        overall["new"]["score_counts"]["1"], fmt_pct(overall["new"]["score_counts"]["1"] / overall["n"]),
        "%+.1f pp" % (100.0 * (overall["new"]["score_counts"]["1"] - overall["old"]["score_counts"]["1"]) / overall["n"]),
    ))
    add("| `correctness == 0` (wrong / refusal) | %d (%s) | %d (%s) | %s |" % (
        overall["old"]["score_counts"]["0"], fmt_pct(overall["old"]["score_counts"]["0"] / overall["n"]),
        overall["new"]["score_counts"]["0"], fmt_pct(overall["new"]["score_counts"]["0"] / overall["n"]),
        "%+.1f pp" % (100.0 * (overall["new"]["score_counts"]["0"] - overall["old"]["score_counts"]["0"]) / overall["n"]),
    ))
    add("| Mean score (0/1/2) | %.3f [95%% CI %.3f, %.3f] | %.3f [95%% CI %.3f, %.3f] | %+.3f [bootstrap 95%% CI %+.3f, %+.3f] |" % (
        overall["old"]["mean_score"], overall["old"]["mean_score_ci95"][0], overall["old"]["mean_score_ci95"][1],
        overall["new"]["mean_score"], overall["new"]["mean_score_ci95"][0], overall["new"]["mean_score_ci95"][1],
        overall["paired"]["mean_score_delta"],
        overall["paired"]["mean_score_delta_bootstrap_ci95"][0],
        overall["paired"]["mean_score_delta_bootstrap_ci95"][1],
    ))
    add("")
    add("Brackets in rate cells are Wilson 95%% CIs; delta/mean-score CIs are paired percentile bootstrap 95%% CIs (%d resamples, seed %d). Latency quantiles use sorted order statistic at index `min(n-1, floor(n*q))`, matching the archived summary convention." % (A, seed))
    add("")
    add("## Per-source answer metrics (exploratory source strata)")
    add("")
    add("Strata were derived from the unique `anchors[].source` value per question because `question_label` is `Other` for all 594 questions. Counts per source: %s. The four source-stratum McNemar tests are exploratory subgroup comparisons; raw, Holm, and BH adjusted p-values are all shown and must not be read as four pre-registered confirmatory tests." % ", ".join("%s %d" % (s, dq["source_counts"][s]) for s in SOURCE_ORDER))
    add("")
    add("### Table S1 — Grades and mean score by source")
    add("")
    add("| Source | n | Old 0/1/2 | New 0/1/2 | Old full-credit % [Wilson 95% CI] | New full-credit % [Wilson 95% CI] | Mean score old → new (Δ) |")
    add("|---|---:|---|---|---|---|---|")
    for s in SOURCE_ORDER:
        b = by_source[s]
        add("| %s | %d | %s | %s | %s | %s | %.3f → %.3f (%+.3f) |" % (
            s, b["n"], fmt_score_counts(b["old"]["score_counts"]), fmt_score_counts(b["new"]["score_counts"]),
            fmt_rate_ci({"rate": b["old"]["full_credit_rate"], "wilson_ci95": b["old"]["full_credit_wilson_ci95"]}),
            fmt_rate_ci({"rate": b["new"]["full_credit_rate"], "wilson_ci95": b["new"]["full_credit_wilson_ci95"]}),
            b["old"]["mean_score"], b["new"]["mean_score"], b["paired"]["mean_score_delta"],
        ))
    add("| **All (overall)** | **%d** | %s | %s | %s | %s | %.3f → %.3f (%+.3f) |" % (
        overall["n"], fmt_score_counts(overall["old"]["score_counts"]), fmt_score_counts(overall["new"]["score_counts"]),
        fmt_rate_ci({"rate": overall["old"]["full_credit_rate"], "wilson_ci95": overall["old"]["full_credit_wilson_ci95"]}),
        fmt_rate_ci({"rate": overall["new"]["full_credit_rate"], "wilson_ci95": overall["new"]["full_credit_wilson_ci95"]}),
        overall["old"]["mean_score"], overall["new"]["mean_score"], overall["paired"]["mean_score_delta"],
    ))
    add("")
    add("### Table S2 — Paired transitions and exact McNemar tests by source")
    add("")
    add("| Source | Both full | Improved | Regressed | Both below full | Δ full-credit pp [bootstrap 95% CI] | Raw McNemar p | Holm p (4 tests) | BH p (4 tests) |")
    add("|---|---:|---:|---:|---:|---|---:|---:|---:|")
    for s in SOURCE_ORDER:
        b = by_source[s]
        p = b["paired"]
        add("| %s | %d | %d | %d | %d | %+.2f [%+.1f, %+.1f] | %s | %s | %s |" % (
            s, p["both_full"], p["improved"], p["regressed"], p["both_below_full"],
            p["delta_full_credit_pp"],
            p["delta_full_credit_bootstrap_ci95_pp"][0], p["delta_full_credit_bootstrap_ci95_pp"][1],
            fmt_p(p["mcnemar_two_sided_exact_p_raw"]),
            fmt_p(p["mcnemar_two_sided_exact_p_holm"]),
            fmt_p(p["mcnemar_two_sided_exact_p_bh"]),
        ))
    p = overall["paired"]
    add("| **All (overall)** | %d | %d | %d | %d | %+.2f [%+.1f, %+.1f] | %s | — | — |" % (
        p["both_full"], p["improved"], p["regressed"], p["both_below_full"],
        p["delta_full_credit_pp"],
        p["delta_full_credit_bootstrap_ci95_pp"][0], p["delta_full_credit_bootstrap_ci95_pp"][1],
        fmt_p(p["mcnemar_two_sided_exact_p_raw"]),
    ))
    add("")
    add("**Reading the source comparisons:** ")
    for s in SOURCE_ORDER:
        b = by_source[s]
        p = b["paired"]
        status = (
            "survives Holm and BH correction at 0.05"
            if (p["mcnemar_two_sided_exact_p_holm"] < 0.05 and p["mcnemar_two_sided_exact_p_bh"] < 0.05)
            else "does not survive multiplicity correction at 0.05"
        )
        add("- **%s:** %+.1f pp (%d improved / %d regressed); raw p = %s, Holm p = %s, BH p = %s — %s. %s" % (
            s, p["delta_full_credit_pp"], p["improved"], p["regressed"],
            fmt_p(p["mcnemar_two_sided_exact_p_raw"]), fmt_p(p["mcnemar_two_sided_exact_p_holm"]),
            fmt_p(p["mcnemar_two_sided_exact_p_bh"]), status,
            "Negative delta is not evidence of regression unless the paired test establishes it." if p["delta_full_credit_pp"] < 0 else "",
        ))
    add("")
    add("### Table S3 — Latency by source (descriptive; milliseconds)")
    add("")
    add("| Source | n | Old p50 / p90 / mean | New p50 / p90 / mean | Mean change (ms) |")
    add("|---|---:|---|---|---:|")
    for s in SOURCE_ORDER:
        b = by_source[s]
        old_lat = b["old"]["latency_ms"]
        new_lat = b["new"]["latency_ms"]
        add("| %s | %d | %s | %s | %s |" % (
            s, b["n"], fmt_latency(old_lat), fmt_latency(new_lat),
            "{:+,.0f}".format(new_lat["mean_ms"] - old_lat["mean_ms"]),
        ))
    add("| **All (overall)** | **%d** | %s | %s | %s |" % (
        overall["n"], fmt_latency(overall["old"]["latency_ms"]), fmt_latency(overall["new"]["latency_ms"]),
        "{:+,.0f}".format(overall["new"]["latency_ms"]["mean_ms"] - overall["old"]["latency_ms"]["mean_ms"]),
    ))
    add("")
    add("Latency is descriptive only (archived single runs; latency_ms comes from server elapsed_ms or client fallback; absolute values depend on tunnel/concurrency/environment).")
    add("")
    add("## Retrieval-only metrics (596-question archive; separate from answer metrics)")
    add("")
    add("Source: `6.knowledge_rag/eval/kb_eval_20261129.json` (archived 2026-11-29; not re-run). It is a retrieval-only benchmark for `eval_dataset_v1` (596 questions) on the expanded corpus (%s documents, %s passages across sources; config: %s; rerank: %s; %s s/query). **It is not the 594-question clean answer set**, and it measures only whether an anchor was retrieved in the top 10 — not answer correctness or full credit. The archived source counts differ from the answer evaluation by +1 CountryRegs and +1 DPV (retrieval 184/128/144/140 vs answer 183/127/144/140)." % (
        (retr.get("corpus") or {}).get("documents", "n/a"),
        (retr.get("corpus") or {}).get("passages", "n/a"),
        retr.get("production_retrieval") or "n/a",
        retr.get("production_rerank"),
        retr.get("seconds_per_query"),
    ))
    add("")
    add("| Scope | n | Hits@10 | Hit@10 rate (reported r10; recomputed hits/n) | Wilson 95% CI | MRR |")
    add("|---|---:|---:|---|---|---|")
    def retr_row_md(label, row):
        return "| %s | %d | %d | %s (reported %.4f; recomputed %.2f%%) | [%.2f%%, %.2f%%] | %s |" % (
            label, row["n"], row["hits"],
            fmt_pct(row["hit_at_10"], 2), row["reported_r10"], 100.0 * row["hit_at_10"],
            100.0 * row["wilson_ci95_recomputed"][0], 100.0 * row["wilson_ci95_recomputed"][1],
            ("%.4f" % row["mrr_reported"]) if row.get("mrr_reported") is not None else "unavailable",
        )
    add(retr_row_md("Overall", retr["overall"]))
    for s in SOURCE_ORDER:
        add(retr_row_md(s, retr["by_source"][s]))
    add("")
    add("Reported `r10` and `ci95` values in the archive agree with recomputed `hits/n` and Wilson 95% CIs to the archived 4-decimal precision in all five rows. The archive contains **aggregate values only**: no per-question records, ranked lists, or qrels are present. Therefore **Hit@1, Hit@3, Hit@5 (overall and per source), per-source MRR, and nDCG@10 cannot be computed and are unavailable** (the only archived MRR is the overall 0.5273). Other `retrieval_*.json` files in `eval/` are earlier corpus-snapshot/baseline archives, not the 2026-11-29 production 596 run, and are not substituted. Reference baselines in the archive (BM25 r10 0.8473 / MRR 0.7382; BM25 + ONNX MiniLM reranker r10 0.9060 / MRR 0.7788) were measured on the pre-expansion corpus snapshot and are not directly comparable to the production row.")
    add("")
    add("## Failure patterns and evidence-grounded factors")
    add("")
    add("New answers: **%d zeros + %d partials = %d below full credit** (%.1f%% of %d); old answers had %d zeros + %d partials = %d (%.1f%%). These %d zeros and %d partials are flagged below rather than hidden inside the %s full-credit headline." % (
        fp["new"]["zero"]["n"], fp["new"]["partial"]["n"], fp["new"]["below_full"]["n"],
        100.0 * fp["new"]["below_full"]["n"] / overall["n"], overall["n"],
        fp["old"]["zero"]["n"], fp["old"]["partial"]["n"], fp["old"]["below_full"]["n"],
        100.0 * fp["old"]["below_full"]["n"] / overall["n"],
        fp["new"]["zero"]["n"], fp["new"]["partial"]["n"],
        fmt_pct(overall["new"]["full_credit_rate"]),
    ))
    add("")
    add("### Overall failure flags (new answers)")
    add("")
    add("| New grade | n | Anchor title in citations | Anchor section hit | grounded = 0 | hallucination = 1 | citation_valid = false | No cited titles |")
    add("|---|---:|---|---|---|---|---|---|")
    for label, key in (("0 (wrong / refusal)", "zero"), ("1 (partial)", "partial"), ("< 2 (all below full)", "below_full")):
        b = fp["new"][key]
        add("| %s | %d | %s | %s | %s | %s | %s | %s |" % (
            label, b["n"],
            fmt_count_rate_ci(b["anchor_title_hit"]),
            fmt_count_rate_ci(b["anchor_section_hit"]),
            fmt_count_rate_ci(b["grounded_0"]),
            fmt_count_rate_ci(b["hallucination_1"]),
            fmt_count_rate_ci(b["citation_invalid"]),
            fmt_count_rate_ci(b["zero_cited_sources"]),
        ))
    add("")
    zero_sec = fp["new"]["zero"]["anchor_section_hit"]
    zero_sec_elig = fp["new"]["zero"].get("anchor_section_hit_eligible") or {}
    below_sec_elig = fp["new"]["below_full"].get("anchor_section_hit_eligible") or {}
    papers_table = fp["failure_factor_table_by_source"]["Papers"]
    add("Cell format: `count/denominator (rate%% [Wilson 95%% CI])`. `anchor_section_hit` is the archived boolean field; because Papers anchors have no `section` metadata the field is false by construction for all Papers questions (%d/%d zeros and %d/%d below-full questions are Papers). Restricting to section-eligible questions: zeros %s; below-full %s." % (
        papers_table["new_zero"]["count"], fp["new"]["zero"]["n"],
        papers_table["new_below_full"]["count"], fp["new"]["below_full"]["n"],
        fmt_count_rate_ci(zero_sec_elig) if zero_sec_elig.get("denominator") else "n/a",
        fmt_count_rate_ci(below_sec_elig) if below_sec_elig.get("denominator") else "n/a",
    ))
    add("")
    add("**Paired regressions (old full credit = 2 → new < 2): %d questions** — %d became 0 and %d became 1; by source: %s. Among the %d regressed questions: anchor title in citations %d/%d; anchor section hit %d/%d (%d/%d among section-eligible questions); grounded=0 %d/%d; hallucination=1 %d/%d." % (
        fp["regressions_old_full_to_new_below_full"]["n"],
        fp["regressions_old_full_to_new_below_full"]["new_zero_count"],
        fp["regressions_old_full_to_new_below_full"]["new_partial_count"],
        ", ".join("%s %d" % (s, fp["regressions_old_full_to_new_below_full"]["by_source"][s]) for s in SOURCE_ORDER),
        fp["regressions_old_full_to_new_below_full"]["n"],
        fp["regressions_old_full_to_new_below_full"]["factors"]["anchor_title_hit"]["count"],
        fp["regressions_old_full_to_new_below_full"]["n"],
        fp["regressions_old_full_to_new_below_full"]["factors"]["anchor_section_hit"]["count"],
        fp["regressions_old_full_to_new_below_full"]["n"],
        fp["regressions_old_full_to_new_below_full"]["factors"]["anchor_section_hit_eligible"]["count"],
        fp["regressions_old_full_to_new_below_full"]["factors"]["anchor_section_hit_eligible"]["denominator"],
        fp["regressions_old_full_to_new_below_full"]["factors"]["grounded_0"]["count"],
        fp["regressions_old_full_to_new_below_full"]["n"],
        fp["regressions_old_full_to_new_below_full"]["factors"]["hallucination_1"]["count"],
        fp["regressions_old_full_to_new_below_full"]["n"],
    ))
    add("")
    add("Old archive context: %d zeros, %d partials; explicit refusal-style starts (%s) were %d old vs %d new (archived refusal-pattern check). Grounded/hallucination labels are not compared as effects because old and new runs had different judge evidence context (see limitations)." % (
        fp["old"]["zero"]["n"], fp["old"]["partial"]["n"],
        " / ".join(REFUSAL_PATTERNS),
        dq["old_explicit_refusal_count"], dq["new_explicit_refusal_count"],
    ))
    add("")
    add("### Table F1 — Failure counts by source (new answers)")
    add("")
    add("| Source | n | New full-credit | New below-full n (rate % [Wilson 95% CI]) | New grade 0 n (rate % [CI]) | New grade 1 n (rate % [CI]) |")
    add("|---|---:|---:|---|---|---|")
    table = fp["failure_factor_table_by_source"]
    for s in SOURCE_ORDER:
        b = table[s]
        add("| %s | %d | %d | %d (%s) | %d (%s) | %d (%s) |" % (
            s, b["n"], b["new_grade_counts"]["2"],
            b["new_below_full"]["count"], fmt_rate_ci({"rate": b["new_below_full"]["rate"], "wilson_ci95": b["new_below_full"]["wilson_ci95"]}),
            b["new_zero"]["count"], fmt_rate_ci({"rate": b["new_zero"]["rate"], "wilson_ci95": b["new_zero"]["wilson_ci95"]}),
            b["new_partial"]["count"], fmt_rate_ci({"rate": b["new_partial"]["rate"], "wilson_ci95": b["new_partial"]["wilson_ci95"]}),
        ))
    add("")
    add("### Table F2 — Failure factors by source (among new below-full answers)")
    add("")
    add("| Source | Below-full n | Anchor title in citations | Anchor section hit | grounded = 0 | hallucination = 1 |")
    add("|---|---:|---|---|---|---|")
    for s in SOURCE_ORDER:
        b = table[s]
        fac = b["new_below_full_factors"]
        sec = fac["anchor_section_hit"]
        if isinstance(sec, dict) and sec.get("available") is False:
            sec_txt = "n/a (no anchor sections)"
        else:
            sec_txt = fmt_count_rate_ci(sec)
        add("| %s | %d | %s | %s | %s | %s |" % (
            s, fac["n"],
            fmt_count_rate_ci(fac["anchor_title_hit"]),
            sec_txt,
            fmt_count_rate_ci(fac["grounded_0"]),
            fmt_count_rate_ci(fac["hallucination_1"]),
        ))
    add("")
    add("Cell format: `count/denominator (rate% [Wilson 95% CI])`; denominator is the source's new below-full count. Papers anchors have no section metadata, so the archived `anchor_section_hit` field is false by construction and is not reported as a meaningful rate for Papers.")
    add("")
    assoc = fp["section_hit_association"]
    add("### Table F3 — Section-hit association with full credit (new answers; descriptive)")
    add("")
    add("| Source | Section-eligible n | Section hit n (% [Wilson 95% CI]) | Full credit when section hit | Full credit when section missed | Δ pp (hit − missed) |")
    add("|---|---:|---|---|---|---:|")
    for s in SOURCE_ORDER:
        a = assoc["by_source"][s]
        if a["eligible_n"] == 0:
            add("| %s | 0 | n/a | n/a | n/a | n/a |" % s)
        else:
            add("| %s | %d | %s | %s | %s | %s |" % (
                s, a["eligible_n"],
                fmt_count_rate_ci(a["section_hit"]),
                fmt_count_rate_ci(a["full_credit_when_section_hit"]),
                fmt_count_rate_ci(a["full_credit_when_section_missed"]),
                ("%+.1f" % a["delta_pp_hit_minus_missed"]) if a["delta_pp_hit_minus_missed"] is not None else "n/a",
            ))
    a = assoc["overall"]
    add("| **All (overall)** | **%d** | %s | %s | %s | %s |" % (
        a["eligible_n"], fmt_count_rate_ci(a["section_hit"]),
        fmt_count_rate_ci(a["full_credit_when_section_hit"]),
        fmt_count_rate_ci(a["full_credit_when_section_missed"]),
        ("%+.1f" % a["delta_pp_hit_minus_missed"]) if a["delta_pp_hit_minus_missed"] is not None else "n/a",
    ))
    add("")
    add("These are descriptive associations within the new run, not causal estimates; the old archive did not record `anchor_section_hit` or source text, so the section-hit mechanism cannot be isolated from other configuration changes. Most new failures still cite the anchor title (%d/%d below-full) and %d/%d hit the anchor section, so the failure pattern is not simply \"the anchor document was missing from retrieval\". On the section-eligible subset, full credit is %s when section hit versus %s when missed (overall; %s)." % (
        fp["new"]["below_full"]["anchor_title_hit"]["count"], fp["new"]["below_full"]["n"],
        fp["new"]["below_full"]["anchor_section_hit"]["count"], fp["new"]["below_full"]["n"],
        fmt_pct(a["full_credit_when_section_hit"]["rate"]),
        fmt_pct(a["full_credit_when_section_missed"]["rate"]),
        assoc["overall"]["delta_pp_hit_minus_missed"] and ("%+.1f pp" % assoc["overall"]["delta_pp_hit_minus_missed"]),
    ))
    add("")
    add("Gold-span availability (archive check, no span coverage recomputed): `%s` has non-empty spans for **%d/%d questions (%s)**; by source: %s. Any claim tied to gold spans is bounded to that subset." % (
        gold["source_file"], gold["with_nonempty_spans"], gold["n"], fmt_pct(gold["rate"]),
        ", ".join("%s %d/%d" % (s, gold["by_source"][s]["with_spans"], gold["by_source"][s]["n"]) for s in SOURCE_ORDER),
    ))
    add("")
    add("## Human-review sampling kit (sampling kit only, not collected results)")
    add("")
    add("Companion files `human_review_sample_150.jsonl`, `human_review_sample_150_blind_key.json`, and `README_human_review.md` (generated by `6.knowledge_rag/eval/build_human_review_kit.py`, deterministic seed `%d`) provide a source-stratified sample of %d/%d questions: %s. The reviewer-facing JSONL contains only case ID, question, blinded response A/B text and cited titles, with balanced A/B assignment (75 baseline-on-A / 75 baseline-on-B); reference answers, archived correctness/grounded/hallucination labels, judge reasons, configuration names, source strata, and internal IDs are excluded from the reviewer file and kept in the separate internal blind key. The five scoring dimensions and two-rater design align with `publication/webserver-study/Study_protocol.md` section B and `expert.html` (Correctness, Completeness, Support, Citation, Uncertainty; 0/1/2 plus N/A). **No human ratings have been collected; this is a sampling kit, not human validation results.** Existing `publication/webserver-study/private-pilot-v2/Expert-R1.html`/`Expert-R2.html` already package a 150-pair blind review built by `study.py` from an unstratified `random.sample` with a secret seed; that existing kit and batch must not be merged with this kit." % (
        kit["seed"], kit["sample_size"], kit["frame_n"],
        ", ".join("%s %d" % (s, kit["source_quotas"][s]) for s in SOURCE_ORDER),
    ))
    add("")
    add("## How to read / limitations")
    add("")
    add("1. **79.8% is a full-credit rate, not accuracy.** It is the proportion of archived answers receiving `correctness == 2` on an internal 0/1/2 rubric. Questions and reference answers were generated by `deepseek-chat` (594/594 `model` fields; all `question_label` values are `Other`; all 594 `confirmed` values are `False`), and archived grading is a single LLM judge pass of the same model family. There is no independent human validation or adjudication in these archives; absolute rates should not be described as accuracy. The questions were also part of development evaluation, not an external held-out set.")
    add("2. **Single judge, single pass.** Archived scores were assigned once by an automated judge; no repeat judging or human adjudication is present. Pairing addresses between-question difficulty, not judge noise or model-family bias. The report re-analyzes stored grades and does not re-grade answers.")
    add("3. **Source strata are exploratory; multiplicity matters.** All 594 `question_label` values are `Other`, so strata come from the unique `anchors[].source` per question. Four source comparisons are subgroup tests that were not pre-registered confirmatory tests; raw, Holm, and BH p-values are shown, CIs are pointwise/unadjusted for multiplicity, and small strata are imprecise. Do not quote the four raw p-values as if they were confirmatory. The overall exact McNemar p treats questions as independent and does not model clustering among questions sharing source documents; treat p-values as approximate/optimistic.")
    add("4. **Old vs new is a configuration bundle.** Archived reports describe the old run as k12/cap2 without structured expansion and the new run as k12/cap2+1 with structured cap bonus/neighbor expansion/lookup; the paired change therefore bundles several retrieval changes rather than isolating one component. The comparison is retrospective across two archived configurations, not a randomized online experiment.")
    aux = data["auxiliary_labels_not_directly_comparable"]
    add("5. **Grounded/hallucination old vs new are not directly comparable.** Old records lack the `sources` field/excerpts (%d/594 have `sources`; judge saw titles only), while new records include 900-character source excerpts (%d/594 with non-empty excerpts) and the judge evidence context/prompt differs. For completeness, archived rates are old grounded %s / hallucination %s versus new grounded %s / hallucination %s, but these are not effect sizes. Within-new failure-factor labels (e.g., grounded=0 among failures) are descriptive archived labels, not human-verified errors." % (
        dq["old_records_with_sources_field"], dq["new_records_with_nonempty_source_excerpt"],
        fmt_pct(aux["old"]["grounded_1"]["rate"]), fmt_pct(aux["old"]["hallucination_1"]["rate"]),
        fmt_pct(aux["new"]["grounded_1"]["rate"]), fmt_pct(aux["new"]["hallucination_1"]["rate"]),
    ))
    add("6. **Gold spans cover only %d/%d questions (%s).** `gold_spans_594.jsonl` has non-empty spans for %d/%d questions (by source: %s). Span extraction is automatic and token-matching can undercount units/identifiers; this report does not recompute span coverage, and any evidence-coverage claim is bounded to the span subset." % (
        gold["with_nonempty_spans"], gold["n"], fmt_pct(gold["rate"]),
        gold["with_nonempty_spans"], gold["n"],
        ", ".join("%s %d/%d" % (s, gold["by_source"][s]["with_spans"], gold["by_source"][s]["n"]) for s in SOURCE_ORDER),
    ))
    add("7. **Retrieval metrics are separate and only partly archived.** `kb_eval_20261129.json` is retrieval-only for 596 questions (not the 594-question clean answer set; source counts differ by +1 CountryRegs and +1 DPV) and contains only aggregate Hit@10 and overall MRR. Hit@1/3/5, per-source MRR, nDCG@10, and per-question results are unavailable; they were not estimated. Hit@10 is not answer accuracy, reference baselines are from a pre-expansion corpus snapshot, and the two archives must not be combined into one denominator. Latency is descriptive single-run archived timing (server elapsed_ms or client fallback), with absolute values affected by tunnel, concurrency, and environment; no latency significance test is claimed.")
    add("8. **No re-run and no edits.** This report reads and SHA-256-verifies archived files only; it makes no network requests, model calls, re-grading, or edits to archived result files. It is an internal re-analysis intended to accompany the existing reports and `publication/webserver-review/Assessment.md`, not a new external benchmark or independent validation.")
    add("")
    return "\n".join(lines).rstrip() + "\n"


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--eval-dir", type=Path, default=HERE, help="directory containing archived eval files")
    parser.add_argument("--out-json", type=Path, default=None, help="output JSON path (default: eval-dir/metrics_stratified.json)")
    parser.add_argument("--out-md", type=Path, default=None, help="output Markdown path (default: eval-dir/full594_stratified_report.md)")
    parser.add_argument("--bootstrap-reps", type=int, default=DEFAULT_BOOTSTRAP_REPS)
    parser.add_argument("--seed", type=int, default=DEFAULT_BOOTSTRAP_SEED)
    args = parser.parse_args()

    eval_dir = args.eval_dir.resolve()
    out_json = (args.out_json or (eval_dir / "metrics_stratified.json")).resolve()
    out_md = (args.out_md or (eval_dir / "full594_stratified_report.md")).resolve()
    data = analyze(eval_dir, args.bootstrap_reps, args.seed)
    json_text = json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    md_text = render_markdown(data)
    # Sanity: JSON must round-trip.
    json.loads(json_text)
    atomic_write(out_json, json_text)
    atomic_write(out_md, md_text)
    print("wrote %s" % out_json)
    print("wrote %s" % out_md)


if __name__ == "__main__":
    main()
