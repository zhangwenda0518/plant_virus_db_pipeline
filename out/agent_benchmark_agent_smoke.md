# PlantVirusDB agent benchmark report

- Generated: 2026-10-28T08:35:48Z
- Target: `http://39.106.101.94`
- Mode: `agent`
- Dataset: `D:\桌面\C-host_classify\plant_virus_db_pipeline\22.agent_benchmark\dataset.jsonl`
- Dataset SHA-256: `7fcb5ba3b757a951a944125880dce97dc369594bf85eae3a8b2d0f3e1b7c7e9e`
- Cases run: **1** (limit=1)
- Requests: sequential, sleep 0.20s, timeout 180s

> This is a smoke run when the case count is small.  Treat per-type numbers with fewer than ~10 cases as illustrative, not as stable estimates.

## Aggregate metrics

| Task type | N | Accuracy | Avg citations | Citation rate | Faithful rate | Avg steps | Efficiency | p50 ms | p95 ms | Refusal acc |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `taxonomy` | 1 | 0.000 | 0.00 | 0.000 | 0.000 | 4.00 | 0.0000 | 466 | 466 | n/a |
| **overall** | **1** | **0.000** | **0.00** | **0.000** | **0.000** | **4.00** | **0.0000** | **466** | **466** | **n/a** |

### Route / termination counts

| Route or plan task type | Cases |
|---|---:|
| `species_lookup` | 1 |

### Accuracy by difficulty

| Difficulty | N | Accuracy |
|---|---:|---:|
| `easy` | 1 | 0.000 |

## Case outputs

| ID | Type | Correct | Gold | Answer excerpt | Citations | Steps | ms |
|---|---|---:|---|---|---:|---:|---:|
| `tax-001` | `taxonomy` | no | Bromoviridae | {"available": true, "database": "/opt/plant_virus_db/primer_design_server/primer_database.db", "stats": {"species": 4789, "primers": 83830, "primer_types": {"DEGENERATE": 2615, "PCR": 18089, "TILED": 49165, "qPCR": 13961}, "recommendations": {"NOT_RECOMMEND... | 0 | 4 | 466 |

## What failed (first 1)

### 1. `tax-001` (taxonomy, easy)

- Question: Which family does Asparagus virus 2 belong to?
- Gold: Bromoviridae
- Reason: gold taxon not found in answer
- Answer excerpt: {"available": true, "database": "/opt/plant_virus_db/primer_design_server/primer_database.db", "stats": {"species": 4789, "primers": 83830, "primer_types": {"DEGENERATE": 2615, "PCR": 18089, "TILED": 49165, "qPCR": 13961}, "recommendations": {"NOT_RECOMMENDED": 1594, "RECOMMENDED": 66891, "USABLE": 15345}, "families": 50}, "pointer": "/primers/search"}

## Method and limitations

- **Correctness is heuristic, not an LLM judge.**  Taxonomy uses a case-insensitive word-boundary phrase match.  Host/vector uses entity containment (at least one host, one vector, and >=0.5 of all gold entities).  Structures accepts the exact total or the exact PDB/AFDB/RVPSD triple.  OneKP strips quoted option lists and uses category phrases with simple negation handling.  Multi-hop requires a gold-valid virus to be asserted; mentions inside a negative or uncertain conclusion are rejected.  Unanswerable accepts refusal/no-evidence language.  None of these checks proves that the answer's reasoning is correct.
- **Citation faithfulness is a weak heuristic.**  A citation counts as faithful when its title/source shares a content token with the required entities.  It does not verify that the cited passage actually supports the answer.  Agent runs only return a citation count, not citation rows, so faithfulness is `null` for those runs.
- **BM25/lexical retrieval differs from structured lookups.**  `/knowledge/query` retrieves text fragments and may call structured tools; a question that is trivial in the TSV can still fail because the fact is not in the indexed corpus.  Conversely, an answer can be correct from general knowledge without a faithful citation.
- **Some task types probe modules that may not be wired into `/knowledge/query`.**  In particular, the structure count asks for a PDB/AFDB/RVPSD breakdown that the deployed structure tool does not expose, and the OneKP association table has no dedicated tool.  Low accuracy on those rows is a finding about the stack, not a defect in the gold labels (all gold labels were re-verified against the source tables).
- **Smoke-run caveat.**  `--limit` selects the first N interleaved cases, so per-type N can be 1 or 2.  Do not treat those as stable estimates; run the full dataset for aggregate numbers.

## Files

- Results JSON: `D:\桌面\C-host_classify\plant_virus_db_pipeline\out\agent_benchmark_agent_smoke.json`
- Report: `D:\桌面\C-host_classify\plant_virus_db_pipeline\out\agent_benchmark_agent_smoke.md`
