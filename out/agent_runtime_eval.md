# PVDB agent runtime — tool-surface evaluation

> This is a **tool-surface coverage smoke test** (fixed read-only tool sequence, no LLM).
> It is **not** an LLM QA accuracy score; report it separately from `run_eval.py` results.

- Generated: 2026-12-17T19:33:22Z
- API base: `https://39.106.101.94/api/v1`
- Dataset: `D:\桌面\C-host_classify\plant_virus_db_pipeline\22.agent_benchmark\dataset.jsonl`
- Cases: **12** (limit=12)
- Tools per case: `global_search` → `resolve_virus_name` → `virus_profile`

## Overall

| Cases | Entity coverage | All entities found | Tool errors | p50 ms | p95 ms |
|---:|---:|---:|---:|---:|---:|
| 12 | 0.828 | 0.750 | 0 | 2006 | 44461 |

## By task type

| Task type | N | Entity coverage | All found | Errors | p50 ms |
|---|---:|---:|---:|---:|---:|
| `host_vector` | 2 | 1.000 | 1.000 | 0 | 26710 |
| `multi_hop` | 2 | 0.333 | 0.000 | 0 | 737 |
| `onekp_association` | 2 | 0.750 | 0.500 | 0 | 37261 |
| `structures` | 2 | 1.000 | 1.000 | 0 | 670 |
| `taxonomy` | 2 | 1.000 | 1.000 | 0 | 4826 |
| `unanswerable` | 2 | 1.000 | 1.000 | 0 | 3319 |

## Per-case details

| ID | Type | Subject | Entities found | Latency ms | Errors |
|---|---|---|---:|---:|---|
| `tax-001` | taxonomy | Asparagus virus 2 | 2/2 | 8992.0 | — |
| `hv-001` | host_vector | Arabis mosaic virus | 7/7 | 52852.2 | — |
| `str-001` | structures | Barley stripe mosaic virus | 1/1 | 750.7 | — |
| `okp-001` | onekp_association | Agave yellow streak virus Jalisco 1 | 2/2 | 37595.6 | — |
| `mh-001` | multi_hop | Alphaflexiviridae | 1/3 | 853.5 | — |
| `una-001` | unanswerable | Banmivirus imaginarius | 1/1 | 3159.0 | — |
| `tax-002` | taxonomy | Bean yellow mosaic virus | 2/2 | 660.3 | — |
| `hv-002` | host_vector | Bean golden mosaic virus | 4/4 | 568.9 | — |
| `str-002` | structures | Bean-pod mottle virus | 1/1 | 590.0 | — |
| `okp-002` | onekp_association | Aphis glycines virus 1 | 1/2 | 36926.5 | — |
| `mh-002` | multi_hop | Alphaflexiviridae | 1/3 | 620.0 | — |
| `una-002` | unanswerable | Betapartitivirus imaginarius | 1/1 | 3479.0 | — |

