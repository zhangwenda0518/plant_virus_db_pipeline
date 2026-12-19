# PVDB stratified 150-question human-review sampling kit

**Status: sampling kit only — no human ratings have been collected.** These files are reviewer-facing inputs for a planned independent expert review; do not describe them as collected human-validation results or use them as evidence that a human study was completed.

## Alignment with the existing study protocol

- `publication/webserver-study/Study_protocol.md` section B and `publication/webserver-study/expert.html` define a 150-question double-blind expert review: two independent domain experts each review the same 150 pairs (two responses per question; 300 response assessments per expert), scoring five dimensions — Correctness, Completeness, Support, Citation, Uncertainty — on **0/1/2** or **N/A** (stored as -1). The protocol's rubric is the authority for scoring, adjudication of disagreements/N/A, agreement/weighted Cohen's κ, and analysis.
- Existing `publication/webserver-study/private-pilot-v2/Expert-R1.html` and `Expert-R2.html` already package a 150-pair blind review built by `publication/webserver-study/study.py` using `random.sample(list(a), 150)` (unstratified) with a secret seed. This eval kit is a **deterministic source-stratified companion sampling kit**, not a replacement; do not modify `publication/webserver-study/*`, and do not merge this batch with the private-pilot-v2 batch.
- A different, older judge-reliability kit exists at `6.knowledge_rag/eval/human_validation/annotation_kit.tsv` (120 questions, 30 per source, single model answer without blind paired A/B). It is not this kit.

## Deterministic sampling design

- Frame: `6.knowledge_rag/eval/eval_dataset_v1_clean.jsonl` (n=594 paired questions; old/new archives SHA-256 verified).
- Seed: `20261217` (`random.Random(seed)`; stdlib-only, reproducible).
- Strata: unique `anchors[].source` value per question because `question_label` is `Other` for all 594 questions.
- Frame source counts: CountryRegs 183, DPV 127, ICTV 144, Papers 140.
- Proportional quotas via Hamilton/largest remainder for 150 sampled questions: CountryRegs 46, DPV 32, ICTV 37, Papers 35.
- Sample counts (150 unique IDs): CountryRegs 46, DPV 32, ICTV 37, Papers 35.
- Sampling algorithm: within each source, sort candidate question IDs lexicographically and sample without replacement with `random.Random(seed).sample(pool, quota)`; concatenate sources in `CountryRegs / DPV / ICTV / Papers` order; shuffle the 150 for case order; assign case IDs `HR-001`–`HR-150`.
- Blind A/B assignment: **75 cases have the baseline answer on side A** and **75 have the baseline answer on side B** (shuffled deterministically with the same RNG). The reviewer-facing JSONL never says which side is old/new.
- Input SHA-256: old run `6814c60d4fe692803ab6efe23db4bee63cf18114ea6dbbaadb4846bcf792762d`; new run `a2414133634d4b6af0396188c113dd99f87590bb07a246180ae29d6e0782eb6c`; clean questions `1f154ce937c9d690ce7c5c950d5599d17afd98e4f6daba679b27f8f2ae58bf48`.
- Reviewer JSONL SHA-256: `60da2aca8c57df7857f8616b3ced61b502cef6a4cd3ddb5382052c4b23160783`.

## Files

- `human_review_sample_150.jsonl`: 150 reviewer-facing JSON lines. Fields per line: `case_id`, `question`, `response_a` (`text`, `cited_titles`), `response_b` (`text`, `cited_titles`). No internal question IDs, source strata, gold/reference answers, archived grades (correctness/grounded/hallucination), judge reasons, config labels, or source excerpts are included.
- `human_review_sample_150_blind_key.json`: **internal only — do not share with raters.** Maps each `case_id` to the internal question ID, source stratum, `baseline_side`, and `later_side`; also records seed, quotas, hashes, and balance counts. Keep it separate from rater packages.
- This README.

## Scoring fields

Per case, score **both** responses independently before comparing them. Use the existing protocol rubric; score each dimension with `2` (fully meets), `1` (partly meets), `0` (does not meet), or `-1`/`N/A` (cannot assess; do not treat as 0). Five dimensions per response:

- `correctness`: key judgments agree with independently verified facts
- `completeness`: adequately covers the requested scope
- `support`: cited material substantiates the key claims after checking the original source
- `citation`: cited source can be identified and is relevant
- `uncertainty`: qualifications match the evidence

Suggested record shape for raters (mirroring `expert.html`):

```json
{
  "token": "<rater code>",
  "study": "<study id>",
  "final": true,
  "scores": {
    "HR-001": [[correctness_a, completeness_a, support_a, citation_a, uncertainty_a],
               [correctness_b, completeness_b, support_b, citation_b, uncertainty_b]]
  }
}
```

Each score must be an integer in `{-1, 0, 1, 2}`; `-1` means N/A. The two experts see the same 150 questions independently, hide configuration names/reference answers/prior scores/internal IDs from raters, and follow `Study_protocol.md` section B for disagreement/N/A adjudication and reporting. A title alone is not evidence of support; consult original sources where needed. For a two-expert deployment, separately shuffle question order and left/right positions per rater as specified in the protocol (or package with the existing `expert.html`/`study.py` mechanism); this JSONL provides one canonical blinded A/B presentation.

## Excluded from reviewer file / no answer leaks

The reviewer-facing JSONL contains only the fields needed for review: case ID, question, response A/B text, and A/B cited titles. It deliberately excludes reference answers (gold), archived correctness/grounded/hallucination labels, judge reasons, configuration names or old/new labels, source stratum labels, internal question IDs, and source excerpts. The separate blind key contains only the pairing/ID/source mapping and must not be shared with raters.

## Reproduce / verify

From the repository root:

```bash
python -I -X utf8 6.knowledge_rag/eval/build_human_review_kit.py
```

The script verifies archived input SHA-256 digests, validates 594 paired IDs/questions/gold, and deterministically rewrites the same three files. It does not modify archived evaluation files or `publication/webserver-study/*`.
