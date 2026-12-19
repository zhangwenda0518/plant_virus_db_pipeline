# Evidence ledger for the internal proposal and manuscript draft

Every quantitative claim in the working draft must resolve to a checked source. This ledger records the sources used for the current draft and prevents candidate data or prospective studies from being presented as completed evidence.

| Claim used in draft | Value | Source used | Scope and limitation |
|---|---:|---|---|
| Archived paired QA evaluation | 594 questions; 432/594 to 474/594; 68 improved, 26 regressed; +7.07 percentage points; McNemar p = 1.73e-5 | `publication/webserver-review/metrics.json`; recomputation script `publication/webserver-review/recheck.py` | Internal automated comparison of two configurations; not independent expert accuracy |
| Archived retrieval evaluation | 558 top-ten hits among 596 queries | `publication/webserver-review/metrics.json` | Archived corpus; not a live rerun or cross-version comparison |
| Agent functional test | 155 cases | `publication/webserver-review/Assessment.md` and project test records | Functional smoke test, not a reasoning benchmark |
| Public English-page checks | 43 routes | `publication/submission/preflight-web-expanded-20261220.json` | Read-only, unauthenticated page loads; excludes form submission, private-job storage and deletion |
| Independent expert evaluation | 0/2 returns | Private study status in `publication/webserver-study` | Prospective; must not be described as completed |
| Independent user study | 0/28 returns | Private study status in `publication/webserver-study` | Prospective; must not be described as completed |
| Candidate database edition | HOLD | RC2 release review records | Identifier and mapping/audit discrepancies remain; not a released snapshot |

## Rule for the final manuscript

1. Recompute the evidence table from the exact archived files after the final software and data editions are selected.
2. Cite the fixed data edition for every count and every analysis that depends on the database.
3. Keep live-service counts separate from fixed-snapshot counts and state units and dates.
4. Report independent evaluation only after real returns are received and analysed under the registered protocol.
5. Do not cite a software or data DOI until the corresponding archived record exists and resolves.

