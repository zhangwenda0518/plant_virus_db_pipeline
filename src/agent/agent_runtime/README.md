# PVDB agent runtime (`src/agent/agent_runtime`)

Hosted, token-authenticated agent surface for the Plant Virus Database Platform:
a **76-tool** registry shared by a Streamable-HTTP **MCP server** (`/mcp`) and an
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
  quota (default 2 GiB) → HTTP 429 with `Retry-After`. Each token carries a
  **scope**: `read` (default; `tools/list` exposes only read-only tools and a
  side-effecting `tools/call` returns HTTP 403 `insufficient_scope`) or
  `write` (also allows `submit_analysis`, `submit_task`, `design_primers`,
  `classify_contigs`, …). Pre-scope tokens migrate to `read`.
- **Uniform envelope** on every tool: `{tool, data, provenance{source,
  snapshot{checked_on}, retrieved_at}, limits{returned_rows, truncated},
  notes}`; failures `{error:{code, message, help_url?}}`; MCP `isError=true`;
  `null` means unknown, never zero.
- **Tool egress/cost labels** (`tool_policy.py`): every tool carries
  `cost_class` (`free` / `network` / `compute` / `model`), `open_world` and a
  human-readable `egress` destination. MCP annotations expose `openWorldHint`;
  confirmation cards show the destination, class and a bounded parameter
  summary. External scholarly APIs (PubMed/OpenAlex/Crossref/…) are
  `network` + `open_world`; job tools are `compute`; `knowledge_query`
  (local RAG → DeepSeek) is `model`.
- **Reviewable answers**: `review.py` builds a deterministic `review` block
  (tools, dataset, filters/query parameters, snapshot, row counts, claim
  support) plus a `review` presentation card; numeric answers must quote
  backend-computed tool values.
- **Recoverable failures**: error envelopes carry `next_steps` (`recovery.py`);
  task `status` returns `next_actions`/`recoverable`, and `retry_analysis`
  resumes a live provider job or reruns stored input without losing the task.
- **Compaction with recovery paths** (`artifacts.py` + `compaction.py`):
  large tool results are persisted (owner-scoped `art_...` refs, default under
  `/var/lib/pvdb-agent/agent_artifacts` or `PVDB_AGENT_ARTIFACT_DIR`) and older
  consumed tool results are stubbed via micro-compact while the newest 3 stay
  verbatim; `payload=user` checkpoints reference a full transcript artifact;
  `read_persisted_result` pages artifacts back; the in-product loop also offers
  a harness `compact` pseudo-tool (opt-in `enable_compact_tool=True`).
- **Goal evaluator** (`goal.py`): an optional `goal` field on `/api/agent/chat`
  (`{"condition": "...", "max_blocks": 2}` or a string) adds a session-scoped
  completion condition; an independent tool-less evaluator judges the stop
  boundary (`allow` / `block` with reason fed back into the loop / `impossible`
  / `defer` when tasks are pending / `error`), bounded by `max_blocks`; outcomes are surfaced as
  `payload["goal"]` and session events. The main chat loop has no default step cap
  (`max_steps` is optional and only used internally by bounded subagents/workflows).
- **Feedback metrics**: `POST /api/agent/feedback` records explicit
  (`up`/`down` or 1–5) and implicit feedback counters (no free text/user ids);
  `/api/agent/metrics` exposes `feedback.total/positive_rate/by_reason`.
- **Data-egress consent** (`egress.py`, in-product chat): uploading files,
  attaching files to a chat turn or running deep analysis triggers a notice
  (`egress` block with model provider + local alternatives such as
  `/local-workbench.html`, `/tools/sdt/`, `/tools/phylo/`,
  `/tools/wasm-consensus/`, `/tools/walrus/`, `/docking/wasm/`). Policy via
  `PVDB_AGENT_EGRESS_CONSENT`: `enforce` (default; requires `egress_ack=true`,
  else HTTP 428 `egress_consent_required`), `warn` (notice only) or `off`.
- **LLM runtime adapters + middleware** (`llm_runtime.py`):
  `LlmRuntime.register_adapter(...)` maps `server` / `ofm` / `custom`
  providers to concrete clients; `RuntimeLlmClient` wraps callable +
  `stream_chat` with an onion middleware chain (`fn(request, call_next)`), so
  budget/redaction/retry/tracing extensions do not touch `AgentLoop`.
  Default trace middleware records `llm.call` / `llm.stream` spans; provider
  validation, IP pinning and retries stay inside the existing clients.
- **Prefix-frozen prompt assembly** (`prompt_sections.py` + `agent_loop.py`):
  stable sections (`base_rules`, `runtime_policy`, `approval_policy`,
  `public_identity`, `project_instructions`, `skill_catalog`) are rendered
  first in a byte-stable prefix; volatile sections (`memory`,
  `solution_memory`, lazy skill suggestions, state/evidence, style/language)
  follow in dynamic order. `assemble_system_prompt_parts()` / `payload
  ["prompt_freeze"]` expose `stable_prefix_sha256`, `dynamic_sha256`,
  `tool_schema_sha256` and section names for cache verification.
- **Event-log single projection** (`session_events.py`):
  all model-visible messages (system/goal/history/hook/task notifications/
  user/assistant/tool/internals) are logged as semantic events;
  `project_messages(events)` anchors on the last `request/header` snapshot and
  folds subsequent events to reconstruct the complete transcript including the
  final answer (`WorkspaceStore.project_conversation_messages`,
  `SessionEventLog.project`, `replay_agent_session.py --full-transcript`);
  legacy `derive_messages` keeps request-snapshot semantics for fixtures.
- **Lightweight durable turn inbox + conversation lock** (`agent_workspace.py`
  + `/api/agent/chat(/stream)`): `agent_turn_inbox` keyed by owner + optional
  `request_id` (body or `X-Request-Id`, 1-80 chars) with lease/stale takeover;
  duplicate requests replay the stored response (`X-Idempotent-Replay: 1`,
  stream replay emits a done event) without a second LLM call; same
  conversation requests serialize via `agent_conversation_locks`, cross
  conversation requests stay parallel; errors release the lock in
  `after_request`/worker finalization. Env: `PVDB_AGENT_TURN_INBOX` (default 1),
  `PVDB_AGENT_TURN_LOCK_WAIT_S` (30), `PVDB_AGENT_TURN_LEASE_S` (600).
- **Deliverable acceptance gate** (`acceptance.py`):
  deterministic `evaluate_acceptance()` checks non-empty answer, verification
  gaps/high-risk warnings/unsupported claims/unresolved conflicts, truncation
  advisory, and optional request contract `acceptance`
  (`require_tools`, `require_citations`, `min_citations`, `required_terms`,
  `forbid_phrases`, `min_answer_chars`, `forbid_truncated`); contract failures
  trigger the one bounded revision pass, and an unrepaired failure downgrades
  the answer (`answer_status=unverified`, `verification.checks.acceptance`)
  instead of surfacing it as accepted.
- **Async tasks**: `submit_analysis` returns `task_id` at once; optional
  `idempotency_key`; status/progress/stage; result with deliverable links;
  cancel; `bg_id` background placeholder; task DAG via `depends_on`/`blocked`
  with automatic release on dependency completion, worker `claim`
  (`claimed_by`/`claimed_at`), and `task_notification` delivery on the next
  chat turn (unseen completions/failures/cancellations/releases are injected
  as trusted server facts, marked delivered once shown).
- **Hooks / planning / snip** (`hooks.py`, `agent_loop.py`): generic
  `HookBus` lifecycle hooks (`user_prompt_submit`, `pre_tool_use`,
  `post_tool_use`, `stop`) with deployment deny rules
  (`PVDB_AGENT_DENY_TOOLS`) and optional static context
  (`PVDB_AGENT_HOOK_CONTEXT`); `todo_write` checklist pseudo-tool with
  validation + periodic reminders; message-count snip archive
  (`transcript_snip` artifact) alongside micro-compact/compact.
- **Lazy skills**: with `PVDB_AGENT_SKILL_TOOL=1` (default) and
  `PVDB_AGENT_SKILL_LAZY=1` (default), router-selected skills are suggested by
  name only and loaded on demand via the read-only `load_skill` tool; set
  `PVDB_AGENT_SKILL_LAZY=0` for eager pre-injection.
- **Typed owner memory + notes** (`memory_store.py`): four core kinds
  (`user`/`feedback`/`project`/`reference`) plus `persona`/`entity`, explicit
  extraction → admission → consolidation cycle, secret rejection, untrusted
  DATA prompt section, `/api/agent/memory` (GET/POST/DELETE, `action:extract`),
  and structured notes via `note_save` (internal write, write scope, no
  external mutation) / `note_search`.
- **Scheduled work** (`cron.py`): owner-scoped jobs with `every:<seconds>` or
  5-field UTC cron, `task` or `notification` actions, `due`/`run_due`,
  optional `CronScheduler` (`PVDB_AGENT_CRON_AUTOSTART=1`), `/api/agent/cron`
  (GET/POST/PATCH/DELETE, `{"action":"run_due"}`).
- **Workflow journal cache**: read-only workflow/agent steps are cached by a
  content hash of workflow+inputs+step+args in `agent_workflow_journal`
  (`cache_hits`, `cached_from_run_id`), and `/api/agent/workflows/run` accepts
  `resume_from_run_id` to continue a failed run from its completed prefix
  (mutating steps are never served from cache).
- **Context assembly** (`context_builder.py`): deterministic relevance +
  recency scoring with `reserve_ratio` and explicit `[State]` / `[Evidence]`
  prompt blocks (`PVDB_AGENT_CONTEXT_STATE_CHARS`,
  `PVDB_AGENT_CONTEXT_RESERVE_RATIO`); summary carries `context_builder`.
- **MCP Resources/Prompts**: read-only `pvdb://agent/guide`,
  `pvdb://agent/tools`, `pvdb://agent/snapshot` resources and four read-only
  prompts (`plant_virus_profile`, `dataset_compare`, `sequence_prescreen`,
  `literature_review`) alongside tools.
- **Signed audit receipts** (`receipts.py`): Ed25519 + canonical JSON
  (JCS-compatible) + per-owner sha256 hash chain in `agent_receipts`, storing
  digests/metadata only; approval receipts bind a tool+args digest to the
  recorded request/decision; `/api/agent/receipts?verify=1`. A receipt proves
  attribution/integrity/order and recorded approval state, not answer
  correctness or policy compliance. Disable with `PVDB_AGENT_RECEIPTS=0`.
- **Tracing** (`tracing.py`): local span recorder (`agent.turn`,
  `agent.tool`) with optional JSONL (`PVDB_AGENT_OTEL_JSONL`) and optional
  OpenTelemetry export when the SDK is installed (`PVDB_AGENT_OTEL=1`,
  `PVDB_AGENT_OTEL_ENDPOINT`; `Tracer.flush()/shutdown()`; verified with a local
  OTLP HTTP collector). Optional packages: `jcs` (RFC 8785 canonicalization),
  `opentelemetry-api`, `opentelemetry-sdk`, `opentelemetry-exporter-otlp-proto-http`.
- **Research binding + eval loop**: DeepResearch facts are bound to
  subtasks/report sections (`research_binder.py`, `binding_verification`,
  `note_refs` via NoteTool); offline regression summaries + online feedback
  metrics feed `scripts/agent_eval_loop.py`; RAG end-to-end
  faithfulness/citation-support/context-precision + light contextual
  compression live in `rag_metrics.py` + `scripts/eval_rag_end_to_end.py`.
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
| `read_persisted_result` | yes | Page back a large tool result saved during compaction (`art_...` ref, owner-scoped) |
| `note_save` | no | Create/update an owner-scoped structured note (project brief, deep-research source notes; internal write — requires write scope, no external mutation) |
| `note_search` | yes | Search this owner's saved structured notes by title/body/tags |
| `dataset_query` | yes | Filter/search/sort/page any dataset |
| `get_record` | yes | Fetch one record by primary key |
| `fetch_document` | yes | Fetch a non-paginated `/api/v1` JSON document |
| `global_search` | yes | Cross-module keyword search |
| `resolve_virus_name` | yes | Common name → ICTV canonical species name |
| `virus_profile` | yes | One-call cross-module virus profile |
| `onekp_association` | yes | OneKP virus-host association category for a virus (and optional host) |
| `agentic_retrieval` | yes | Iterative graded RAG retrieval (grade -> rewrite -> re-search -> merge) |
| `find_viruses_with_structures` | yes | Deterministic family/vector/host filter + structures_index.tsv counts in one call |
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
| `knowledge_search` | yes | Passage-level RAG search over ICTV, DPV, CountryRegs, Papers abstracts, ViroidDB and Antivirals with source/section/DOI/PMID provenance |
| `literature_fulltext` | yes | Search 6,525 PVDP AI-deep-read curated papers with full-text extracts (overview/methods/results/discussion, abstract, DOI/PMID, virus/host/vector) |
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
| `build_ncbi_submission` | no | Build GenBank submission package via ncbisub (upload/batch/job; chat attachments or built-in examples) |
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
| `retry_analysis` | no | Resume/retry a failed or cancelled task from stored input (re-attaches a live provider job; completed tasks are reused, not re-run) |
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
| `tokens.py` | SQLite tokens: create/list/revoke/verify (owner-scoped), read/write scope, daily byte quota, CLI |
| `tasks.py` | SQLite task store + single-thread worker (`TaskWorker`) with cancel checkpoints |
| `registry.py` | Tool definitions, JSON-schema validation subset, MCP/OpenAI views, dispatch, scope-filtered MCP views |
| `tool_policy.py` | Per-tool egress/cost classification (`cost_class`, `open_world`, `egress`) |
| `egress.py` | Model-egress notices for uploads/attachments/deep analysis + local alternatives |
| `pvdb_tools.py` | PVDB read tools (incl. aggregate/cohort/structures/similarity), analyze schema/plan/local-plan, `build_registry` (76 tools) |
| `task_service.py` | Multi-provider task lifecycle: analyze / taxablast / evolution / fold, idempotency, cancel, reply |
| `similarity.py` | Async TaxaBLAST similarity search (`sim_<32hex>`, paged hits, 7-day retention) |
| `mcp_http.py` | Streamable-HTTP MCP server + Bearer auth middleware (401/403/429, quota metering, scope filtering) |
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

## Agentic upgrades (parallel subagents, iterative RAG, MCP client)

- **`parallel_research`** (per-request read-only tool, alongside `literature_subagent`,
  `data_subagent`, `analysis_subagent`): runs the selected role subagents
  (`literature_review`, `data_analysis`, `sequence_analysis`) concurrently on one
  question, then merges/deduplicates citations and aggregates verification. Use it
  once for broad multi-hop questions instead of sequencing individual subagent calls.
- **`agentic_retrieval`** (read-only base tool): iterative graded RAG retrieval over
  the curated knowledge base. Each round searches, grades query-term coverage, and if
  evidence is insufficient rewrites the query and re-searches (up to `max_rounds`,
  default 2), merging/deduplicating passages. The AgentLoop also nudges once for
  `agentic_retrieval` when verification flags weak/unsupported knowledge claims after
  a `knowledge_search`/`knowledge_query` turn.
- **`PVDB_AGENT_MCP_SERVERS`** (optional, disabled by default): JSON list (or path to a
  JSON file) of external MCP Streamable-HTTP servers:
  `[{"name": "pubmed", "url": "https://host/mcp", "read_only": true, "token_env": "PUBMED_MCP_TOKEN", "timeout": 15}]`.
  Configured servers are discovered via JSON-RPC 2.0 (`initialize` -> `tools/list`) and
  their tools are attached per request as `mcp_<server>_<tool>` (read-only by default,
  fail-open when unreachable). This complements the hosted MCP server at `/mcp`.
