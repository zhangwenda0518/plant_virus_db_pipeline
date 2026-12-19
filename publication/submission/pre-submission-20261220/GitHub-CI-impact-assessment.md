# GitHub Actions impact assessment — 20 December 2026

**Assessed public commit:** `638891a9255bd63e5d88beff7922dc36c82bda5c` (`main` at review time).

| Workflow | Run | Result | Relevance to the submission materials |
|---|---:|---|---|
| Documentation links | 50493929229 | success | Supports repository guide-link integrity |
| i18n-check | 50493929216 | success | Supports the language-separation checks already reported |
| Reporting package | 50493929233 | success | Supports report packaging checks |
| pages build and deployment | 50493927634 | success | GitHub Pages deployment completed |
| Python Package using Conda | 50493929189 | failure | Blocks calling the current repository state a fully green software release |
| data-integrity | 50493929165 | failure | Blocks treating the current repository data baseline as release-ready |

## Observed failure scope

The data-integrity run reports that `species_crosswalk.tsv` contains 5,058 data rows while the checked-in baseline expects 5,098. It also reports 16 crosswalk species absent from `global_search_index.json` and not listed in the frozen missing-species baseline, and the same 5,058-versus-5,098 discrepancy in `coverage_summary.json`. These are version/baseline facts to reconcile; they are not evidence by themselves of data loss, and the numbers must not be reported as a new snapshot until reconciled.

The Conda workflow fails while pytest collects `tests/test_virus_evidence_prompt.py`: importing `src/tools/virus_explorer/app.py` raises `SystemExit(1)` in the CI checkout because its required runtime data file is unavailable there. This is a test-environment/collection blocker and prevents the workflow from producing a full passing test result.

## Impact on submission

- **Not blocking:** preparing and editing the Proposal, manuscript prose, comparison table, Data Availability draft, supplementary plan and draft figures.
- **Blocking formal claims:** do not describe the current repository state as having a green full-platform test suite, a completed full software release, or a released fixed data edition.
- **Before final submission:** either make the release-tagged workflow green or explicitly scope integration tests and publish exact release assets/checksums and known limitations in the supplement. Resolve the crosswalk/index/baseline discrepancy through an explicit versioned audit rather than changing expected counts merely to make tests pass.
- **For the journal Web Server Issue:** the live server is evaluated directly, while a reproducible public repository and clear software/data availability strengthen the submission. Current CI failures would be a credibility risk if the paper claims a complete tested release.
