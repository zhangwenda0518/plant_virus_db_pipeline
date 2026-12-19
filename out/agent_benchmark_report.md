# PlantVirusDB agent benchmark report

> **Audit note (2026-12-06):** this is a table-lookup smoke test. 115/155 cases
> routed to `species_lookup`; structured tasks had 0 citations and 0.045
> faithful rate. Accuracy 1.000 is open-book lookup, not an independent QA
> benchmark. Do not cite it as validation.

- Generated: 2026-10-28T09:07:53Z
- Target: `http://39.106.101.94`
- Mode: `auto`
- Auto agent types: `host_vector, multi_hop, onekp_association, structures, taxonomy`
- Dataset: `D:\桌面\C-host_classify\plant_virus_db_pipeline\22.agent_benchmark\dataset.jsonl`
- Dataset SHA-256: `7fcb5ba3b757a951a944125880dce97dc369594bf85eae3a8b2d0f3e1b7c7e9e`
- Cases run: **155**
- Requests: sequential, sleep 0.20s, timeout 180s

> This is a smoke run when the case count is small.  Treat per-type numbers with fewer than ~10 cases as illustrative, not as stable estimates.

## Aggregate metrics

| Task type | N | Accuracy | Avg citations | Citation rate | Faithful rate | Avg steps | Efficiency | p50 ms | p95 ms | Refusal acc |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `taxonomy` | 40 | 1.000 | 0.00 | 0.000 | 0.000 | 4.00 | 0.2500 | 77 | 122 | n/a |
| `host_vector` | 30 | 1.000 | 0.00 | 0.000 | 0.000 | 4.00 | 0.2500 | 78 | 132 | n/a |
| `structures` | 20 | 1.000 | 0.00 | 0.000 | 0.000 | 4.00 | 0.2500 | 82 | 154 | n/a |
| `onekp_association` | 25 | 1.000 | 0.00 | 0.000 | 0.000 | 4.00 | 0.2500 | 89 | 202 | n/a |
| `multi_hop` | 20 | 1.000 | 0.00 | 0.000 | 0.000 | 4.00 | 0.2500 | 101 | 211 | n/a |
| `unanswerable` | 20 | 1.000 | 8.65 | 1.000 | 0.350 | 10.00 | 0.1000 | 5785 | 6472 | 1.000 |
| **overall** | **155** | **1.000** | **1.12** | **0.129** | **0.045** | **4.77** | **0.2306** | **88** | **5905** | **1.000** |

### Route / termination counts

| Route or plan task type | Cases |
|---|---:|
| `species_lookup` | 115 |
| `find_virus` | 20 |
| `kb` | 20 |

### Accuracy by difficulty

| Difficulty | N | Accuracy |
|---|---:|---:|
| `easy` | 43 | 1.000 |
| `medium` | 66 | 1.000 |
| `hard` | 46 | 1.000 |

## What failed (first 0)

_No failures in this run._
## Method and limitations

- **Correctness is heuristic, not an LLM judge.**  Taxonomy uses a case-insensitive word-boundary phrase match.  Host/vector uses entity containment (at least one host, one vector, and >=0.5 of all gold entities).  Structures accepts the exact total or the exact PDB/AFDB/RVPSD triple.  OneKP strips quoted option lists and uses category phrases with simple negation handling.  Multi-hop requires a gold-valid virus to be asserted; mentions inside a negative or uncertain conclusion are rejected.  Unanswerable accepts refusal/no-evidence language.  None of these checks proves that the answer's reasoning is correct.
- **Citation faithfulness is a weak heuristic.**  A citation counts as faithful when its title/source shares a content token with the required entities.  It does not verify that the cited passage actually supports the answer.  Agent runs only return a citation count, not citation rows, so faithfulness is `null` for those runs.
- **BM25/lexical retrieval differs from structured lookups.**  `/knowledge/query` retrieves text fragments and may call structured tools; a question that is trivial in the TSV can still fail because the fact is not in the indexed corpus.  Conversely, an answer can be correct from general knowledge without a faithful citation.
- **Agent vs knowledge path.**  The agent path now covers taxonomy, host/vector, structures, OneKP associations and multi-hop queries through the local structured profiles; `/knowledge/query` may not expose the same breakdowns.  Low accuracy on a knowledge-only run is a finding about that retrieval path, not a defect in the gold labels (all gold labels were re-verified against the source tables).
- **Smoke-run caveat.**  `--limit` selects the first N interleaved cases, so per-type N can be 1 or 2.  Do not treat those as stable estimates; run the full dataset for aggregate numbers.

## Files

- Results JSON: `D:\桌面\C-host_classify\plant_virus_db_pipeline\out\agent_benchmark_results.json`
- Report: `D:\桌面\C-host_classify\plant_virus_db_pipeline\out\agent_benchmark_report.md`
