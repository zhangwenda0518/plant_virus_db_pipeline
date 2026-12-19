# Full-594 post-upgrade evaluation (v2) vs archived baseline and v1

**Scope.** Read-only comparison of archived JSONL runs; v2 was produced by `eval_e2e_rag.py --out full594_prod_v2` after deploying structured retrieval + answer prompt changes. Same script/default judge prompt as the archived runs (single LLM judge pass; internal, not human validation).

## v1 (previous production) → v2 (post-upgrade)

| Scope | n | v1 full | v2 full | Δ pp [bootstrap 95% CI] | exact McNemar p | improved/regressed |
|---|---:|---|---:|---|---:|---:|
| Overall | 594 | 474/594 (79.8%) | 552/594 (92.9%) | +13.13 [+10.1, +16.2] | 3.85e-18 | 85/7 |
| CountryRegs | 183 | 136/183 (74.3%) | 161/183 (88.0%) | +13.66 [+8.2, +19.7] | 4.65e-06 | 28/3 |
| DPV | 127 | 93/127 (73.2%) | 117/127 (92.1%) | +18.90 [+11.8, +26.8] | 3.03e-06 | 26/2 |
| ICTV | 144 | 119/144 (82.6%) | 138/144 (95.8%) | +13.19 [+6.9, +19.4] | 6.6e-05 | 21/2 |
| Papers | 140 | 126/140 (90.0%) | 136/140 (97.1%) | +7.14 [+3.6, +11.4] | 0.00195 | 10/0 |

## v2 vs archived old baseline (k12/cap2)

| Scope | n | old full | v2 full | Δ pp [CI] | p | improved/regressed |
|---|---:|---|---:|---|---:|---:|
| Overall | 594 | 432/594 (72.7%) | 552/594 (92.9%) | +20.20 [+17.0, +23.6] | 6.48e-32 | 124/4 |
| CountryRegs | 183 | 130/183 (71.0%) | 161/183 (88.0%) | +16.94 [+11.5, +22.9] | 3.67e-08 | 33/2 |
| DPV | 127 | 78/127 (61.4%) | 117/127 (92.1%) | +30.71 [+22.8, +39.4] | 3.82e-11 | 40/1 |
| ICTV | 144 | 93/144 (64.6%) | 138/144 (95.8%) | +31.25 [+23.6, +38.9] | 6.82e-13 | 46/1 |
| Papers | 140 | 131/140 (93.6%) | 136/140 (97.1%) | +3.57 [+0.7, +7.1] | 0.0625 | 5/0 |

## Score distributions, latency, evidence flags

| Run | n | score 0/1/2 | mean score | latency p50 / p90 / mean (ms) | anchor title hit | section hit | grounded=1 | hallucination=1 | errors |
|---|---:|---|---:|---|---:|---:|---:|---:|---:|
| archived old | 594 | 120/42/432 | 1.525 | 11093 / 15489 / 11477.3 | 0.958 | 0.000 | 0.902 | 0.071 | 0 |
| archived v1 | 594 | 86/34/474 | 1.653 | 10677 / 14220 / 10838.0 | 0.953 | 0.566 | 0.963 | 0.032 | 0 |
| new v2 | 594 | 26/16/552 | 1.886 | 6641 / 14029 / 8067.1 | 0.965 | 0.591 | 0.963 | 0.034 | 0 |

## Caveats

- 79.8%-style full-credit rates are internal automated 0/1/2 rubric rates, not accuracy; questions/reference answers were model-generated and grading is a single archived LLM judge pass of the same model family.
- The v2 run invoked the live production `/knowledge/query` endpoint after deploying the retrieval/prompt changes; single run, not repeated, and judge noise is not quantified.
- Per-source strata are exploratory (no multiplicity claims).
