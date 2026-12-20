# PVDB agent runtime (`src/web/api_gateway/agent_runtime`)

Hosted, token-authenticated agent surface for the Plant Virus Database Platform:
a **66-tool** registry shared by a Streamable-HTTP **MCP server** (`/mcp`) and an
in-product **LLM tool-calling loop** (`agent_loop.py`). It does not replace the
existing systems; it wraps them:

| Existing piece | Role in the agent stack |
|---|---|
| `src/web/api_gateway` `/api/v1` | read-only data tools (`api_catalog`, `dataset_query`, `get_record`, `virus_profile`, `get_sequence`, …) |
| `tools/analyze_jobs` (`/analyze/api/jobs`) | `submit_analysis` → `get_analysis_status` → `get_analysis_result` |
| `data/site/analysis_tools.json` | single source of truth for `list_analysis_tools` / `plan_local_analysis` |
| `src/tools/virus_primer/agent_api.py` | deterministic no-LLM planner (plan → confirm → run) kept as fallback/audit contract |
| `src/knowledge/rag` | DeepSeek endpoint; `DeepSeekClient` here reuses the same key/model env vars |

## Why this shape

Patterns borrowed from PhageAgent-MCP (reviewed 2026-12-18):

- **Personal tokens** `pvdb_ak_...`: secret shown once, SHA-256 stored,
  90-day expiry, revocable, listable without secrets, per-token daily byte
  quota (default 2 GiB) → HTTP 429 with `Retry-After`.
- **Uniform envelope** on every tool: `{tool, data, provenance{source,
  snapshot{checked_on}, retrieved_at}, limits{returned_rows, truncated},
  notes}`; failures `{error:{code, message, help_url?}}`; MCP `isError=true`;
  `null` means unknown, never zero.
- **Async tasks**: `submit_analysis` returns `task_id` at once; optional
  `idempotency_key`; status/progress/stage; result with deliverable links;
  cancel.
- **Docs ↔ tools CI guard**: `check_docs.py` fails when the README tool table
  (between `<!-- tools:begin -->` / `<!-- tools:end -->`) or any "N tools"
  phrase disagrees with the registry.

## Tools

<!-- tools:begin -->
| Tool | Read-only | What it does |
|---|---|---|
| `seqkit_stats` | yes | Aggregate record counts and lengths; all_stats=true adds quartiles, N50/L50, gaps, GC and applicable FASTQ quality metrics |
| `seqkit_validate` | yes | Check FASTA/FASTQ structure and quality lengths |
| `seqkit_file_info` | yes | Size and SHA-256 of analyzed UTF-8 text |
| `seqkit_report` | yes | Aggregate CSV and HTML reports; all_stats=true includes extended metrics |
| `openalex_search_works` | yes | Search scholarly works by topic |
| `openalex_get_work` | yes | Look up a work by DOI or OpenAlex W ID |
| `openalex_citations` | yes | Find papers citing a DOI or W ID |
| `openalex_references` | yes | Find references cited by a DOI or W ID |
| `openalex_search_authors` | yes | Search OpenAlex author identities |
| `openalex_get_author` | yes | Look up an OpenAlex A ID |
| `openalex_venue_info` | yes | Find journals by name, ISSN or S ID |
| `arxiv_search` | yes | Search arXiv preprint metadata |
| `arxiv_get_papers` | yes | Look up preprints by bare arXiv IDs |
| `crossref_get_work` | yes | Verify DOI metadata against Crossref |
| `europepmc_search` | yes | Search Europe PMC for DOI and PMID metadata |
| `pubmed_search` | yes | Search PubMed citations and return verified PMIDs |
| `pubmed_fetch` | yes | Get PubMed bibliographic metadata by a single PMID |
| `ols_terms` | yes | Find candidate ontology terms and IDs in EBI OLS |
| `ols_ontologies` | yes | Look up EBI OLS ontology metadata by short code such as PO |
| `pvdp_visual_evidence` | yes | Attributed symptom photos and descriptions by exact name |
| `pvdp_dictionary` | yes | Dataset fields, keys and counting units |
| `pvdp_output_guide` | yes | Expected workbench output files and columns, not job status |
| `pvdp_dashboard` | yes | Precomputed platform record counts by scope and series |
| `api_catalog` | yes | List datasets/doc endpoints; call first |
| `dataset_query` | yes | Filter/search/sort/page any dataset |
| `get_record` | yes | Fetch one record by primary key |
| `fetch_document` | yes | Fetch a non-paginated `/api/v1` JSON document |
| `global_search` | yes | Cross-module keyword search |
| `resolve_virus_name` | yes | Common name → ICTV canonical species name |
| `virus_profile` | yes | One-call cross-module virus profile |
| `get_sequence` | yes | FASTA/JSON residues for ≤20 accessions |
| `aggregate_dataset` | yes | Grouped counts by 1–3 columns with filters/q/limit |
| `cohort_report` | yes | Cohort size + sample rows + optional breakdowns |
| `get_structures` | yes | Structures section + dataset pointers for a virus |
| `suggest_names` | yes | Fuzzy name/term suggestions across the global index |
| `search_primers` | yes | Search the in-silico primer catalog (PCR/qPCR/LAMP/TILED) |
| `search_diseases` | yes | Search PVDB-D disease entities with evidence tiers |
| `get_control_measures` | yes | Search PVDB-M control & detection records |
| `get_molecular_phylogeny` | yes | ICTV molecular phylogeny metadata for one virus family |
| `sequence_stats` | yes | Local GC/AT/N%, ambiguous bases and six-frame ORF stats |
| `knowledge_query` | yes | Ask the curated plant-virus knowledge base (RAG answer + citations) |
| `docking_catalog` | yes | Browse docking receptor/ligand catalog (read-only) |
| `sra_query` | yes | Query local SRA virus-host/plant/insect surveillance summaries |
| `sra_summary` | yes | Overview statistics for the local SRA plant-virus surveillance module |
| `sra_candidates` | yes | Query SRA candidate plant/insect host detections by side/tier/family/q |
| `sra_triples` | yes | Query SRA virus-plant-insect co-occurrence triples and summaries |
| `sra_taxon_search` | yes | Search SRA host/virus taxa across plant/insect sides |
| `serratus_query` | yes | Query Serratus plant-virus discovery views: overview, candidates, hosts, family/OTU/novelty/contig tables |
| `serratus_sequence` | yes | Fetch a Serratus OTU/contig FASTA sequence |
| `design_primers` | no | Submit FASTA to the primer-design service (returns job_id/links) |
| `classify_contigs` | no | Submit FASTA contigs to Identify classification service |
| `similarity_search` | yes | Async BLAST vs VMR MSL41 reference (TaxaBLAST); search_id |
| `get_similarity_result` | yes | Paged hits/status of a similarity_search (7-day retention) |
| `list_analysis_tools` | yes | Analyze schema: tools, params, defaults, ranges |
| `plan_local_analysis` | yes | Curl/API plan for running a tool locally (nothing executed) |
| `submit_analysis` | no | Submit FASTA to `/analyze/api/jobs` (tool id + params) |
| `get_analysis_status` | yes | Task status/progress/stage + retry hint |
| `wait_for_analysis` | yes | Poll a task until terminal or timeout (≤60 s) |
| `get_analysis_events` | yes | Task lifecycle event log for this token |
| `get_analysis_result` | yes | Summary, manifest, deliverable links when complete |
| `export_task_result` | yes | Export a completed task: markdown / self-contained html report (inline SVG tree) / csv / tsv / json / svg |
| `cancel_analysis` | no | Mark a queued/working task cancelled |
| `list_analyses` | yes | This token's recent tasks (analyze/taxablast/evolution/fold) |
| `local_browser_tool` | no | Prepare a browser-local WASM tool job (SDT/Phylo/Consensus/WALRUS/Docking); confirm then run in browser workspace |
| `submit_task` | no | Submit taxablast / evolution / fold job (same task lifecycle) |
| `reply_analysis` | no | Follow-up run on the same stored input (stateless jobs) |
<!-- tools:end -->

## Run locally

```bash
cd src/web/api_gateway
python -m agent_runtime.tokens --db agent_tokens.db create --name claude-code
# prints the plaintext token once: pvdb_ak_...

# optional: point at a local API gateway / analyze service
export PVDB_API_URL=http://127.0.0.1:5010/api/v1
export PVDB_ANALYZE_URL=http://127.0.0.1:8073
python -m agent_runtime.server --port 5020 --admin-key dev-admin
```

Create tokens over HTTP (admin key) instead of the CLI:

```bash
curl -s -X POST http://127.0.0.1:5020/api/agent/v2/tokens \
  -H 'X-Admin-Key: dev-admin' -H 'Content-Type: application/json' \
  -d '{"name":"claude-code","ttl_days":90,"daily_gb":2}'
```

Client config (any Streamable-HTTP MCP client):

```json
{
  "mcpServers": {
    "pvdb": {
      "url": "https://HOST/mcp",
      "headers": { "Authorization": "Bearer ${PVDB_MCP_TOKEN}" }
    }
  }
}
```

```bash
curl -s http://127.0.0.1:5020/mcp \
  -H "Authorization: Bearer $PVDB_MCP_TOKEN" \
  -H 'Content-Type: application/json' \
  -H 'Accept: application/json, text/event-stream' \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/list","params":{}}'
```

## Python API

```python
from agent_runtime.pvdb_tools import ApiClient, build_registry
from agent_runtime.tasks import TaskStore
from agent_runtime.agent_loop import AgentLoop, DeepSeekClient
from agent_runtime.registry import CallContext

store = TaskStore("agent_tasks.db")
registry = build_registry(api=ApiClient(), task_store=store)
text, is_error = registry.call("api_catalog", {}, CallContext(token_id="tok_demo"))

# In-product agent: real LLM plans, registered tools execute
loop = AgentLoop(registry, DeepSeekClient())
out = loop.run("Tell me about Tomato yellow leaf curl virus")   # read-only tools auto-run
out = loop.run("Run end_to_end on this FASTA: >seq ...")          # stops for confirmation
```

## Files

| File | Role |
|---|---|
| `envelope.py` | Envelope/error builders, snapshot date, size cap + row trimming |
| `tokens.py` | SQLite tokens: create/list/revoke/verify (owner-scoped), daily byte quota, CLI |
| `tasks.py` | SQLite task store + single-thread worker (`TaskWorker`) with cancel checkpoints |
| `registry.py` | Tool definitions, JSON-schema validation subset, MCP/OpenAI views, dispatch |
| `pvdb_tools.py` | PVDB read tools (incl. aggregate/cohort/structures/similarity), analyze schema/plan/local-plan, `build_registry` (66 tools) |
| `task_service.py` | Multi-provider task lifecycle: analyze / taxablast / evolution / fold, idempotency, cancel, reply |
| `similarity.py` | Async TaxaBLAST similarity search (`sim_<32hex>`, paged hits, 7-day retention) |
| `mcp_http.py` | Streamable-HTTP MCP server + Bearer auth middleware (401/429, quota metering) |
| `server.py` | Combined Starlette app: `/mcp`, `/api/agent/v2/tokens` (SSO cookie or admin key), `/whoami`, `/health` |
| `agent_loop.py` | LLM tool-calling loop (read-only auto-run, mutating needs confirmation) |
| `audit.py` | JSONL audit row builder/writer for in-product agent turns (no message text/secrets) |
| `check_docs.py` | CI guard: README + `src/web/site/help/mcp.html` tool table/count ↔ registry |
| `pvdb-agent.service`, `nginx-agent.conf`, `DEPLOY.md` | systemd unit, nginx snippet, deployment steps |
| `distribution/` | MCP Registry `server.json`, Claude Code / Codex plugins, Hermes manifest |

## Tests

```bash
python -m pytest ../tests/test_agent_runtime.py ../tests/test_agent_runtime_phase23.py -q
python -m agent_runtime.check_docs          # README + src/web/site/help/mcp.html
```

## Production integration checklist

Phases 1–4 are implemented in this tree; deployment steps are in `DEPLOY.md`.

1. Copy/symlink this package under `src/web/api_gateway/` on the server; install
   `pvdb-agent.service` and run `python -m agent_runtime.server` on
   `127.0.0.1:5020` (provider URLs are CLI flags/env:
   `PVDB_API_URL`, `PVDB_ANALYZE_URL`, `PVDB_TAXABLAST_URL`,
   `PVDB_EVOLUTION_URL`, `PVDB_FOLD_URL`).
2. nginx: merge `nginx-agent.conf` (`/mcp`, `/mcp/`, `/api/agent/v2/`) into
   `plant-virus.conf`; keep `/health` internal; `proxy_buffering off`.
3. Token admin: signed-in platform accounts use the `pvdb_sso` cookie
   (`pvdb_sso.verify_session`, owner-scoped tokens). `X-Admin-Key` stays as an
   optional script/CI path (`PVDB_AGENT_ADMIN_KEY` in `/etc/pvdb-agent.env`).
4. `/help/mcp.html` is in `src/web/site/help/` (linked from `/help/` and `/help/api.html`)
   and is checked by `check_docs.py`. Add that check to CI.
5. In-product agent: `src/tools/virus_primer/agent_chat.py` registers
   `POST /api/agent/chat` in `step5_web_server.py`; `src/web/site/lib/ai-assistant.js`
   adds the **Agent** toggle + confirmation card; audit rows go to
   `PVDB_AGENT_CHAT_LOG` (default `agent_runtime/agent_chat_audit.jsonl`).
6. Provider adapters cover Analyze, TaxaBLAST, Evolution and folding; extend
   `task_service.py` / `TaskWorker` for future job families. `_submit_reply`
   semantics are documented on `reply_analysis` (stateless replay).

## SeqKit detailed statistics

The optional boolean all_stats follows [bio-mcp-seqkit](https://github.com/bio-mcp/bio-mcp-seqkit) and defaults to false. Both seqkit_stats and seqkit_report support it. Hosted MCP accepts complete text; Agent uses a 1-based current attachment number. Server paths are not accepted. GC is reported for DNA/RNA and quality fields only for FASTQ.
