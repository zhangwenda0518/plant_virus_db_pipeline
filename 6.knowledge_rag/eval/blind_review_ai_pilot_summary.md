# AI-assisted blinded review pilot (NOT human validation)

**Status:** automated LLM reviewer pilot on the 150-question stratified sample; no human expert ratings were collected. This complements, not replaces, the protocol in `publication/webserver-study/Study_protocol.md`.

- Reviewers: R1, R2 (model: `deepseek-chat`, blinded A/B, no gold/labels/internal IDs)
- Sample: 150/594 archived pairs from the old/new configurations (not the new deployed RAG v2)
- Reviewer packet provided cited titles but not source excerpts; Support/Citation ratings therefore rely on title-level judgement and cannot independently verify claim-level grounding. Support is not a verified grounding metric.

## Scores by dimension (0/1/2; N/A excluded)

| Dimension | Baseline mean | Later mean | Δ later−baseline | R1 baseline → later | R2 baseline → later | Weighted κ (R1 vs R2) | Exact agreement |
|---|---:|---:|---:|---|---|---:|---:|
| Correctness | 1.867 | 1.887 | +0.020 | 1.887 → 1.900 | 1.847 → 1.873 | 0.859 | 0.967 |
| Completeness | 1.883 | 1.903 | +0.020 | 1.900 → 1.907 | 1.867 → 1.900 | 0.842 | 0.967 |
| Support | 1.660 | 1.647 | -0.013 | 1.773 → 1.733 | 1.547 → 1.560 | 0.5 | 0.763 |
| Citation | 1.730 | 1.717 | -0.013 | 1.800 → 1.773 | 1.660 → 1.660 | 0.589 | 0.837 |
| Uncertainty | 1.971 | 1.917 | -0.054 | 1.978 → 1.921 | 1.963 → 1.912 | 0.825 | 0.977 |

**Caveats:** AI reviewers are not human experts; same model family may share biases; these results are an automated pilot only and must not be reported as independent human validation. The comparison is retrospective on archived baseline vs later configurations, not the newly deployed RAG v2.
