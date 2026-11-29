# PlantVirusDB agent benchmark report

- Generated: 2026-10-28T08:34:20Z
- Target: `http://39.106.101.94`
- Mode: `knowledge`
- Dataset: `D:\桌面\C-host_classify\plant_virus_db_pipeline\22.agent_benchmark\dataset.jsonl`
- Dataset SHA-256: `7fcb5ba3b757a951a944125880dce97dc369594bf85eae3a8b2d0f3e1b7c7e9e`
- Cases run: **3** (limit=3)
- Requests: sequential, sleep 0.20s, timeout 180s

> This is a smoke run when the case count is small.  Treat per-type numbers with fewer than ~10 cases as illustrative, not as stable estimates.

## Aggregate metrics

| Task type | N | Accuracy | Avg citations | Citation rate | Faithful rate | Avg steps | Efficiency | p50 ms | p95 ms | Refusal acc |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `onekp_association` | 1 | 0.000 | 9.00 | 1.000 | 1.000 | 10.00 | 0.0000 | 6411 | 6411 | n/a |
| `multi_hop` | 1 | 0.000 | 16.00 | 1.000 | 1.000 | 11.00 | 0.0000 | 7248 | 7248 | n/a |
| `unanswerable` | 1 | 1.000 | 8.00 | 1.000 | 0.000 | 10.00 | 0.1000 | 5606 | 5606 | 1.000 |
| **overall** | **3** | **0.333** | **11.00** | **1.000** | **0.667** | **10.33** | **0.0333** | **6411** | **7165** | **1.000** |

### Route / termination counts

| Route or plan task type | Cases |
|---|---:|
| `kb` | 3 |

### Accuracy by difficulty

| Difficulty | N | Accuracy |
|---|---:|---:|
| `easy` | 1 | 0.000 |
| `hard` | 2 | 0.500 |

## Case outputs

| ID | Type | Correct | Gold | Answer excerpt | Citations | Steps | ms |
|---|---|---:|---|---|---:|---:|---:|
| `okp-001` | `onekp_association` | no | Known (host match) | **1) Direct answer — the requested classification is not present in the retrieved fragments.** None of the fragments [1]–[10] mention "Agave yellow streak virus Jalisco 1," nor do they describe a OneKP (1000 Plants) virus–host association analysis or any kn... | 9 | 10 | 6411 |
| `mh-001` | `multi_hop` | no | Shallot virus X | ## 1) Direct answer No virus in the family *Alphaflexiviridae* satisfies both conditions in the retrieved fragments. The *Alphaflexiviridae* members reported as transmitted by *Aceria tulipae* are the allexiviruses (e.g., Garlic virus C and D) [1], but none... | 16 | 11 | 7248 |
| `una-001` | `unanswerable` | yes | No evidence in the database; this virus is not recorded. | 1) **Direct answer —** The fragments do not contain a record for a virus named *Banmivirus imaginarius*, so its family placement cannot be confirmed from the retrieved material. The only relevant fragment is the ICTV *Betaflexiviridae* derivation-of-names s... | 8 | 10 | 5606 |

## What failed (first 2)

### 1. `okp-001` (onekp_association, easy)

- Question: In the OneKP virus-host association analysis, how is the association between Agave yellow streak virus Jalisco 1 and Agave tequilana classified (known, extended, or novel)?
- Gold: Known (host match)
- Reason: answer refused / no evidence for the association
- Answer excerpt: **1) Direct answer — the requested classification is not present in the retrieved fragments.** None of the fragments [1]–[10] mention "Agave yellow streak virus Jalisco 1," nor do they describe a OneKP (1000 Plants) virus–host association analysis or any known/extended/novel classification scheme. I cannot state how that association is classified without fabricating information. **2) Key details — what the fragments do and do not cover** - **Agave-infecting viruses documented in the fragments:** - *Agave virus T* (AgVT), a novel tepovirus (genus *Tepovirus*, family *Betaflexiviridae*), identified from transcriptome data of a stem sample of blue agave (*Agave tequilana*) [1][2]. Genome: th...

### 2. `mh-001` (multi_hop, hard)

- Question: Name a virus in the family Alphaflexiviridae that is transmitted by Aceria tulipae and has at least one structure record in the platform's structure index.
- Gold: Shallot virus X
- Reason: no valid multi-hop virus asserted
- Answer excerpt: ## 1) Direct answer No virus in the family *Alphaflexiviridae* satisfies both conditions in the retrieved fragments. The *Alphaflexiviridae* members reported as transmitted by *Aceria tulipae* are the allexiviruses (e.g., Garlic virus C and D) [1], but none of the structure records provided belong to an allexivirus — the structure fragments list a polyprotein (AWU67608.1), an NIa-VPg protein (NP_734271.1) and a coat protein (AAB05230.1) [10–14], none of which is identified as an *Alphaflexiviridae* product. The only *Aceria tulipae*-transmitted virus with a clear platform profile is Wheat streak mosaic virus, which belongs to *Potyviridae*, not *Alphaflexiviridae* [3][9]. ## 2) Key detail...

## Method and limitations

- **Correctness is heuristic, not an LLM judge.**  Taxonomy uses a case-insensitive word-boundary phrase match.  Host/vector uses entity containment (at least one host, one vector, and >=0.5 of all gold entities).  Structures accepts the exact total or the exact PDB/AFDB/RVPSD triple.  OneKP strips quoted option lists and uses category phrases with simple negation handling.  Multi-hop requires a gold-valid virus to be asserted; mentions inside a negative or uncertain conclusion are rejected.  Unanswerable accepts refusal/no-evidence language.  None of these checks proves that the answer's reasoning is correct.
- **Citation faithfulness is a weak heuristic.**  A citation counts as faithful when its title/source shares a content token with the required entities.  It does not verify that the cited passage actually supports the answer.  Agent runs only return a citation count, not citation rows, so faithfulness is `null` for those runs.
- **BM25/lexical retrieval differs from structured lookups.**  `/knowledge/query` retrieves text fragments and may call structured tools; a question that is trivial in the TSV can still fail because the fact is not in the indexed corpus.  Conversely, an answer can be correct from general knowledge without a faithful citation.
- **Some task types probe modules that may not be wired into `/knowledge/query`.**  In particular, the structure count asks for a PDB/AFDB/RVPSD breakdown that the deployed structure tool does not expose, and the OneKP association table has no dedicated tool.  Low accuracy on those rows is a finding about the stack, not a defect in the gold labels (all gold labels were re-verified against the source tables).
- **Smoke-run caveat.**  `--limit` selects the first N interleaved cases, so per-type N can be 1 or 2.  Do not treat those as stable estimates; run the full dataset for aggregate numbers.

## Files

- Results JSON: `D:\桌面\C-host_classify\plant_virus_db_pipeline\out\agent_benchmark_smoke_remaining.json`
- Report: `D:\桌面\C-host_classify\plant_virus_db_pipeline\out\agent_benchmark_smoke_remaining.md`
