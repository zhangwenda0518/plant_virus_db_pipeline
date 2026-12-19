#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Build a deterministic, source-stratified 150-question human-review kit.

This is a sampling kit ONLY: it produces blinded paired-response items for
independent expert review.  It does not collect ratings and must not be
reported as human-validation results.

It reads the verified archived full-594 files and writes under eval/:
  human_review_sample_150.jsonl             reviewer-facing 150 lines (blinded)
  human_review_sample_150_blind_key.json    internal-only A/B + ID/source key
  README_human_review.md                    sampling/scoring instructions

Alignment: publication/webserver-study/Study_protocol.md section B and
publication/webserver-study/expert.html define a 150-pair double-blind expert
review with two independent experts, five dimensions scored 0/1/2 or N/A.
The existing private-pilot-v2 Expert-R1/R2 HTML is an unstratified random
sample packaged by study.py; this stratified deterministic kit is a companion
sampling alternative under eval/ and does not modify or replace those files.

Stdlib-only; deterministic (seed 20261217).  Usage from repo root:
    python -I -X utf8 6.knowledge_rag/eval/build_human_review_kit.py
"""
from __future__ import annotations

import argparse
import hashlib
import json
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
}
DEFAULT_SEED = 20261217
SAMPLE_SIZE = 150
RUBRIC_DIMENSIONS = ["Correctness", "Completeness", "Support", "Citation", "Uncertainty"]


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


def load_jsonl_verified(path: Path, role: str):
    raw = path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    expected = EXPECTED_SHA256[path.name]
    if digest != expected:
        raise SystemExit(
            "SHA-256 mismatch for %s (%s): expected %s, got %s"
            % (role, path, expected, digest)
        )
    rows = []
    for lineno, line in enumerate(raw.decode("utf-8-sig").splitlines(), 1):
        if not line.strip():
            continue
        try:
            rows.append(json.loads(line))
        except Exception as exc:  # noqa: BLE001
            raise ValueError("%s:%d invalid JSON: %s" % (path, lineno, exc)) from exc
    out = {}
    for row in rows:
        rid = row.get("id")
        if not isinstance(rid, str) or not rid:
            raise ValueError("%s contains a record without string id" % path)
        if rid in out:
            raise ValueError("%s contains duplicate id: %s" % (path, rid))
        out[rid] = row
    return out, digest, len(raw), len(rows)


def largest_remainder_quotas(counts: dict, total: int):
    denominator = sum(counts.values())
    exact = {s: counts[s] * total / denominator for s in counts}
    quotas = {s: int(exact[s]) for s in counts}
    remaining = total - sum(quotas.values())
    order = sorted(counts, key=lambda s: (-(exact[s] - quotas[s]), s))
    for s in order[:remaining]:
        quotas[s] += 1
    return quotas


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--eval-dir", type=Path, default=HERE)
    parser.add_argument("--out-dir", type=Path, default=None)
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    args = parser.parse_args()
    eval_dir = args.eval_dir.resolve()
    out_dir = (args.out_dir or eval_dir).resolve()

    old, old_sha, old_bytes, old_n = load_jsonl_verified(
        eval_dir / "e2e_rag_v1_fusion_prod_594.jsonl", "old paired run"
    )
    new, new_sha, new_bytes, new_n = load_jsonl_verified(
        eval_dir / "e2e_rag_v1_full594_prod.jsonl", "new paired run"
    )
    clean, clean_sha, clean_bytes, clean_n = load_jsonl_verified(
        eval_dir / "eval_dataset_v1_clean.jsonl", "clean question set"
    )
    if not (old.keys() == new.keys() == clean.keys()):
        raise ValueError("Paired IDs do not match across archived files")
    if len(clean) != 594 or len(old) != 594 or len(new) != 594:
        raise ValueError("Expected 594 paired questions")
    ids = list(clean.keys())
    for rid in ids:
        a, b, g = old[rid], new[rid], clean[rid]
        if not (a.get("question") == b.get("question") == g.get("question")):
            raise ValueError("Question mismatch for %s" % rid)
        if not (a.get("gold") == b.get("gold") == g.get("answer")):
            raise ValueError("Reference-answer mismatch for %s" % rid)
        for label, rec in (("old", a), ("new", b)):
            if not isinstance(rec.get("answer"), str) or not rec["answer"].strip():
                raise ValueError("Missing %s answer text for %s" % (label, rid))
            if not isinstance(rec.get("cited_titles"), list):
                raise ValueError("Missing %s cited_titles for %s" % (label, rid))

    def derive_source(rid: str) -> str:
        g = clean[rid]
        seen = []
        for anchor in g.get("anchors") or []:
            s = anchor.get("source")
            if s and s not in seen:
                seen.append(s)
        if len(seen) != 1 or seen[0] not in SOURCE_ORDER:
            raise ValueError("Question %s has no unique known source: %r" % (rid, seen))
        return seen[0]

    source_by_id = {rid: derive_source(rid) for rid in ids}
    source_ids = {s: sorted(rid for rid in ids if source_by_id[rid] == s) for s in SOURCE_ORDER}
    source_counts = {s: len(source_ids[s]) for s in SOURCE_ORDER}
    quotas = largest_remainder_quotas(source_counts, SAMPLE_SIZE)
    if sum(quotas.values()) != SAMPLE_SIZE:
        raise ValueError("Quotas do not sum to %d" % SAMPLE_SIZE)

    rng = random.Random(args.seed)
    sampled = []
    for s in SOURCE_ORDER:
        pool = source_ids[s]
        chosen = rng.sample(pool, quotas[s])
        sampled.extend(chosen)
    if len(sampled) != SAMPLE_SIZE or len(set(sampled)) != SAMPLE_SIZE:
        raise ValueError("Sampled IDs are not 150 unique questions")
    rng.shuffle(sampled)

    # Balanced blind A/B: 75 cases have baseline on A, 75 have baseline on B.
    baseline_sides = ["A"] * (SAMPLE_SIZE // 2) + ["B"] * (SAMPLE_SIZE // 2)
    rng.shuffle(baseline_sides)

    sample_records = []
    key_cases = []
    sample_source_counts = {s: 0 for s in SOURCE_ORDER}
    for index, rid in enumerate(sampled, 1):
        case_id = "HR-%03d" % index
        source = source_by_id[rid]
        sample_source_counts[source] += 1
        baseline_side = baseline_sides[index - 1]
        later_side = "B" if baseline_side == "A" else "A"
        old_record, new_record = old[rid], new[rid]
        if baseline_side == "A":
            response_a = {
                "text": old_record["answer"],
                "cited_titles": old_record["cited_titles"],
            }
            response_b = {
                "text": new_record["answer"],
                "cited_titles": new_record["cited_titles"],
            }
        else:
            response_a = {
                "text": new_record["answer"],
                "cited_titles": new_record["cited_titles"],
            }
            response_b = {
                "text": old_record["answer"],
                "cited_titles": old_record["cited_titles"],
            }
        sample_records.append(
            {
                "case_id": case_id,
                "question": clean[rid]["question"],
                "response_a": response_a,
                "response_b": response_b,
            }
        )
        key_cases.append(
            {
                "case_id": case_id,
                "id": rid,
                "source": source,
                "baseline_side": baseline_side,
                "later_side": later_side,
            }
        )

    if any(sample_source_counts[s] != quotas[s] for s in SOURCE_ORDER):
        raise ValueError("Sample source counts do not match quotas")
    baseline_on_a = sum(1 for c in key_cases if c["baseline_side"] == "A")
    baseline_on_b = SAMPLE_SIZE - baseline_on_a
    if baseline_on_a != SAMPLE_SIZE // 2 or baseline_on_b != SAMPLE_SIZE // 2:
        raise ValueError("Blind A/B assignment is not balanced 75/75")

    sample_text = "".join(
        json.dumps(record, ensure_ascii=False) + "\n" for record in sample_records
    )
    sample_sha = hashlib.sha256(sample_text.encode("utf-8")).hexdigest()

    key = {
        "internal_only": True,
        "do_not_share_with_raters": True,
        "status": "sampling kit only; no human ratings have been collected",
        "protocol_alignment": (
            "publication/webserver-study/Study_protocol.md section B and expert.html: "
            "150 paired items, two independent experts, five dimensions (Correctness, "
            "Completeness, Support, Citation, Uncertainty) scored 0/1/2 or N/A, blinded "
            "to configuration names, reference answers, prior scores, and internal IDs."
        ),
        "sampling": {
            "frame_file": relpath(eval_dir / "eval_dataset_v1_clean.jsonl"),
            "frame_n": len(ids),
            "sample_size": SAMPLE_SIZE,
            "seed": args.seed,
            "method": (
                "Hamilton/largest-remainder quotas from frame source counts; within each "
                "source sorted IDs, random.Random(seed).sample(quota); combine in "
                "SOURCE_ORDER; shuffle for case order; balanced 75/75 blind A/B side "
                "assignment shuffled with same RNG."
            ),
            "source_order": list(SOURCE_ORDER),
            "source_counts_frame": source_counts,
            "source_quotas": quotas,
            "source_counts_sample": sample_source_counts,
            "baseline_on_A": baseline_on_a,
            "baseline_on_B": baseline_on_b,
            "later_on_A": baseline_on_b,
            "later_on_B": baseline_on_a,
        },
        "rubric_dimensions": RUBRIC_DIMENSIONS,
        "allowed_scores": {"2": "full", "1": "partial", "0": "none", "-1": "N/A (cannot assess)"},
        "excluded_from_reviewer_file": [
            "reference answer (gold)",
            "archived correctness / grounded / hallucination labels",
            "judge reason",
            "configuration names / old-new labels",
            "source stratum",
            "internal question ID",
            "source excerpts",
        ],
        "inputs": {
            "old_run": {"path": relpath(eval_dir / "e2e_rag_v1_fusion_prod_594.jsonl"), "sha256": old_sha, "bytes": old_bytes, "records": old_n},
            "new_run": {"path": relpath(eval_dir / "e2e_rag_v1_full594_prod.jsonl"), "sha256": new_sha, "bytes": new_bytes, "records": new_n},
            "clean_questions": {"path": relpath(eval_dir / "eval_dataset_v1_clean.jsonl"), "sha256": clean_sha, "bytes": clean_bytes, "records": clean_n},
        },
        "outputs": {
            "human_review_sample_150.jsonl": {"sha256": sample_sha, "lines": SAMPLE_SIZE},
        },
        "cases": key_cases,
    }
    key_text = json.dumps(key, ensure_ascii=False, indent=2, allow_nan=False) + "\n"

    readme = render_readme(args.seed, source_counts, quotas, sample_source_counts,
                           baseline_on_a, baseline_on_b, sample_sha,
                           old_sha, new_sha, clean_sha)
    atomic_write(out_dir / "human_review_sample_150.jsonl", sample_text)
    atomic_write(out_dir / "human_review_sample_150_blind_key.json", key_text)
    atomic_write(out_dir / "README_human_review.md", readme)
    print("wrote %s" % (out_dir / "human_review_sample_150.jsonl"))
    print("wrote %s" % (out_dir / "human_review_sample_150_blind_key.json"))
    print("wrote %s" % (out_dir / "README_human_review.md"))
    print("sample_sha256=%s source_counts=%s baseline_on_A=%d baseline_on_B=%d" % (
        sample_sha, json.dumps(sample_source_counts), baseline_on_a, baseline_on_b))


def render_readme(seed, source_counts, quotas, sample_counts, baseline_on_a,
                  baseline_on_b, sample_sha, old_sha, new_sha, clean_sha):
    lines = [
        "# PVDB stratified 150-question human-review sampling kit",
        "",
        "**Status: sampling kit only — no human ratings have been collected.** These files are reviewer-facing inputs for a planned independent expert review; do not describe them as collected human-validation results or use them as evidence that a human study was completed.",
        "",
        "## Alignment with the existing study protocol",
        "",
        "- `publication/webserver-study/Study_protocol.md` section B and `publication/webserver-study/expert.html` define a 150-question double-blind expert review: two independent domain experts each review the same 150 pairs (two responses per question; 300 response assessments per expert), scoring five dimensions — Correctness, Completeness, Support, Citation, Uncertainty — on **0/1/2** or **N/A** (stored as -1). The protocol's rubric is the authority for scoring, adjudication of disagreements/N/A, agreement/weighted Cohen's κ, and analysis.",
        "- Existing `publication/webserver-study/private-pilot-v2/Expert-R1.html` and `Expert-R2.html` already package a 150-pair blind review built by `publication/webserver-study/study.py` using `random.sample(list(a), 150)` (unstratified) with a secret seed. This eval kit is a **deterministic source-stratified companion sampling kit**, not a replacement; do not modify `publication/webserver-study/*`, and do not merge this batch with the private-pilot-v2 batch.",
        "- A different, older judge-reliability kit exists at `6.knowledge_rag/eval/human_validation/annotation_kit.tsv` (120 questions, 30 per source, single model answer without blind paired A/B). It is not this kit.",
        "",
        "## Deterministic sampling design",
        "",
        "- Frame: `6.knowledge_rag/eval/eval_dataset_v1_clean.jsonl` (n=594 paired questions; old/new archives SHA-256 verified).",
        "- Seed: `%d` (`random.Random(seed)`; stdlib-only, reproducible)." % seed,
        "- Strata: unique `anchors[].source` value per question because `question_label` is `Other` for all 594 questions.",
        "- Frame source counts: %s." % ", ".join("%s %d" % (s, source_counts[s]) for s in SOURCE_ORDER),
        "- Proportional quotas via Hamilton/largest remainder for 150 sampled questions: %s." % ", ".join("%s %d" % (s, quotas[s]) for s in SOURCE_ORDER),
        "- Sample counts (150 unique IDs): %s." % ", ".join("%s %d" % (s, sample_counts[s]) for s in SOURCE_ORDER),
        "- Sampling algorithm: within each source, sort candidate question IDs lexicographically and sample without replacement with `random.Random(seed).sample(pool, quota)`; concatenate sources in `%s` order; shuffle the 150 for case order; assign case IDs `HR-001`–`HR-%03d`." % (" / ".join(SOURCE_ORDER), SAMPLE_SIZE),
        "- Blind A/B assignment: **75 cases have the baseline answer on side A** and **75 have the baseline answer on side B** (shuffled deterministically with the same RNG). The reviewer-facing JSONL never says which side is old/new.",
        "- Input SHA-256: old run `%s`; new run `%s`; clean questions `%s`." % (old_sha, new_sha, clean_sha),
        "- Reviewer JSONL SHA-256: `%s`." % sample_sha,
        "",
        "## Files",
        "",
        "- `human_review_sample_150.jsonl`: 150 reviewer-facing JSON lines. Fields per line: `case_id`, `question`, `response_a` (`text`, `cited_titles`), `response_b` (`text`, `cited_titles`). No internal question IDs, source strata, gold/reference answers, archived grades (correctness/grounded/hallucination), judge reasons, config labels, or source excerpts are included.",
        "- `human_review_sample_150_blind_key.json`: **internal only — do not share with raters.** Maps each `case_id` to the internal question ID, source stratum, `baseline_side`, and `later_side`; also records seed, quotas, hashes, and balance counts. Keep it separate from rater packages.",
        "- This README.",
        "",
        "## Scoring fields",
        "",
        "Per case, score **both** responses independently before comparing them. Use the existing protocol rubric; score each dimension with `2` (fully meets), `1` (partly meets), `0` (does not meet), or `-1`/`N/A` (cannot assess; do not treat as 0). Five dimensions per response:",
        "",
        "- `correctness`: key judgments agree with independently verified facts",
        "- `completeness`: adequately covers the requested scope",
        "- `support`: cited material substantiates the key claims after checking the original source",
        "- `citation`: cited source can be identified and is relevant",
        "- `uncertainty`: qualifications match the evidence",
        "",
        "Suggested record shape for raters (mirroring `expert.html`):",
        "",
        "```json",
        "{",
        "  \"token\": \"<rater code>\",",
        "  \"study\": \"<study id>\",",
        "  \"final\": true,",
        "  \"scores\": {",
        "    \"HR-001\": [[correctness_a, completeness_a, support_a, citation_a, uncertainty_a],",
        "               [correctness_b, completeness_b, support_b, citation_b, uncertainty_b]]",
        "  }",
        "}",
        "```",
        "",
        "Each score must be an integer in `{-1, 0, 1, 2}`; `-1` means N/A. The two experts see the same 150 questions independently, hide configuration names/reference answers/prior scores/internal IDs from raters, and follow `Study_protocol.md` section B for disagreement/N/A adjudication and reporting. A title alone is not evidence of support; consult original sources where needed. For a two-expert deployment, separately shuffle question order and left/right positions per rater as specified in the protocol (or package with the existing `expert.html`/`study.py` mechanism); this JSONL provides one canonical blinded A/B presentation.",
        "",
        "## Excluded from reviewer file / no answer leaks",
        "",
        "The reviewer-facing JSONL contains only the fields needed for review: case ID, question, response A/B text, and A/B cited titles. It deliberately excludes reference answers (gold), archived correctness/grounded/hallucination labels, judge reasons, configuration names or old/new labels, source stratum labels, internal question IDs, and source excerpts. The separate blind key contains only the pairing/ID/source mapping and must not be shared with raters.",
        "",
        "## Reproduce / verify",
        "",
        "From the repository root:",
        "",
        "```bash",
        "python -I -X utf8 6.knowledge_rag/eval/build_human_review_kit.py",
        "```",
        "",
        "The script verifies archived input SHA-256 digests, validates 594 paired IDs/questions/gold, and deterministically rewrites the same three files. It does not modify archived evaluation files or `publication/webserver-study/*`.",
        "",
    ]
    return "\n".join(lines)


if __name__ == "__main__":
    main()
