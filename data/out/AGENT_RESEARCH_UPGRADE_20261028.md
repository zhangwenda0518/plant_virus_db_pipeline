# Agent / research upgrade — 2026-10-28

Live base: http://39.106.101.94/
Branch: fix/web-ai-db-connectivity (no commit made)

This pass turns the recommendations from the WebAgent/awesome-web-agents review
into working code.  The goal was to copy **mechanisms**, not the browser stack:

- bounded multi-step execution (WebAgent `react_agent` / WebWalker)
- a distilled research state with periodic sufficiency checks (WebResearcher / ReSum)
- goal-conditioned web evidence (WebAgent `visit`)
- outline → per-section retrieval → cited report (WebWeaver)
- formalization-driven, entity-intensive evaluation (WebShaper / WebLeaper)
- an auditable trace (ai_log + trace viewer)

## What is now live

### 1. Bounded multi-step research agent
- New task type `research` in `4.virus_primer/agent_api.py`.
- `research: <topic>` / “deep research” / 综述 / 调研 route to it; ordinary
  questions still go to `knowledge_query`.
- `POST /api/agent/plan` returns a 5-step plan; `POST /api/agent/run` requires
  `confirm: true` and executes at most `max_steps` (1–5) read-only steps:
  1. local knowledge base (`/query`)
  2. local structured species profile (taxonomy / hosts / vectors / structures)
  3. optional web evidence (Europe PMC / direct HTML)
  4. deterministic sufficiency check (≥2 items and ≥1 KB/DB anchor)
  5. deterministic Markdown synthesis with `[K*]/[D*]/[W*]` citations
- If evidence is insufficient the run ends with `termination=insufficient_evidence`
  and says what is missing; it does not fabricate an answer.
- `state` (goal, confirmed facts, open questions, source counts), `trace`
  (one row per step) and `evidence_ledger` are returned.
- New `GET /api/agent/trace/<plan_id>` returns the audit rows for one plan.

### 2. Structured species profile (no network)
- `4.virus_primer/species_profile.py` reads:
  - `docs/data/Plant_Virus_Ref.Info.tsv`
  - `8.plant-insect/virus_vector_host.tsv`
  - `15.uniprot_plant_virus_structures/structures_index.tsv`
- `_run_species_lookup` now returns taxonomy, hosts, vectors, transmission modes
  and PDB/AFDB/RVPSD counts in addition to primer counts.
- Name normalization treats hyphens as spaces and tolerates strain/parenthesis
  suffixes (`Barley stripe mosaic virus (BSMV)`, `Bean-pod mottle virus`).
- New `find_virus` task type answers “name a virus in family F transmitted by V
  with a structure record” via `find_viruses()`.

### 3. OneKP association lookup
- `4.virus_primer/onekp_profile.py` reads
  `13.onekp_virus/virus_host_full_analysis.csv` (118 records).
- `species_lookup` detects virus–host pairs in OneKP questions and returns
  `Known (host match)` / `Extended` / `Novel association`.
- Live example: “Is Agave yellow streak virus Jalisco 1–Agave tequilana a known
  or novel association in OneKP?” → `Known (host match)`.

### 4. Web evidence (keyless by default)
- `6.knowledge_rag/web_evidence.py`:
  - search: Europe PMC REST (no key) or Serper if `SERPER_KEY_ID` is set;
  - visit: direct HTML + deterministic term extraction, or Jina Reader if
    `JINA_API_KEYS` is set;
  - returns `rational / evidence / summary`, not an LLM-written page;
  - SSRF guard (scheme, credentials, loopback/private/link-local, redirect hops),
    2 MB/200k char caps, no secrets in output.
- Exposed to the agent at `POST /knowledge/web_evidence/search_and_visit`.
- Live test: Europe PMC search + one DOI full-text visit completed in ~7 s.

### 5. Deep research report mode
- New `GET /knowledge/research` page and `POST /knowledge/research/api`.
- Deterministic outline (3–5 sections), per-section BM25 retrieval, optional web
  evidence, numbered evidence ledger, Markdown/HTML report and CSV/Markdown
  download.
- No LLM writes the report; every paragraph is grounded in retrieved passages.
- DPV figure Markdown is stripped so the report reads as prose.
- Live test: “Barley stripe mosaic virus”, 3 sections, 12 citations, 1.2 s
  (web disabled); page + API 200.

### 6. Domain benchmark (155 questions)
- New `22.agent_benchmark/`:
  - `build_dataset.py` generates 155 questions from our own tables, seed 42:
    taxonomy 40, host/vector 30, structures 20, OneKP 25, multi-hop 20,
    unanswerable 20.
  - Each record carries `gold_answer`, `acceptable_answers`, `required_entities`,
    `formalization`, `source_files`.
  - `run_eval.py` calls `/knowledge/query` or `/api/agent/plan`+`/run` and
    reports accuracy, citations, steps, efficiency and p50/p95 latency.
- Full live run after the final fixes: **155/155 heuristic-correct**, overall
  p50 88 ms, average 4.77 steps; unanswerable cases 20/20 refused (knowledge
  route, ~5.8 s each).
- Report: `out/agent_benchmark_report.md`; raw: `out/agent_benchmark_results.json`.

### 7. Trace viewer + MCP
- New `/agent-log/` page (noindex) groups `ai_log.jsonl` entries by plan/run,
  shows timeline, status, duration, step, state digest and redacted raw JSON.
- `/workflow/` links to it.
- `19.api_gateway/mcp_server.py` now exposes 10 tools; the 4 new ones are:
  `agent_plan`, `agent_run`, `agent_research`, `agent_log`.
- `agent_research` sends `include_web` / `max_steps` in run params (the plan
  endpoint only accepts message/context).
- Live MCP smoke: `agent_research("Barley stripe mosaic virus taxonomy",
  include_web=False, max_steps=3)` returned a run with KB + DB facts.

### 8. Image path cleanup (found by the headless check)
- 140 gallery `thumb`/`full` values and 56 search-index `img` values used
  `docs/data/...`, which resolved to `/docs/data/...` and 404'd from `/` and
  `/photos/`.  Normalized to the relative `data/...` form, which resolves to
  `/data/...` on the hub and `/photos/data/...` on the gallery.
- `scripts/build_global_index.py` now normalizes future `pic_thumb` values.
- Headless Chromium: hub global search and `/photos/` load with **zero 404s**.

## Verification

```
python scripts/check_live.py          -> 22 passed, 0 failed (1.8 s)
python scripts/sync_numbers.py        -> 18 passed, 0 failed
python -m pytest 6.knowledge_rag/tests -> 84 passed
python 22.agent_benchmark/run_eval.py --limit 0 --mode auto --sleep 0.2
  -> 155/155 heuristic-correct
```

Live endpoints:
- `/api/agent/health` → planner `pvdb-agent-planner-v2`, tools include
  `research_pipeline`, `virus_search`.
- `/api/agent/trace/<plan_id>` → plan + research_step + run rows.
- `/knowledge/research` + `/knowledge/research/api` → 200.
- `/knowledge/web_evidence/search_and_visit` → Europe PMC results.
- `/agent-log/` and `/workflow/` → 200.

## Caveats (do not overclaim)

- **Heuristic correctness, not an LLM judge.** Counts and entity containment are
  deterministic; a wrong answer that happens to contain the gold string would
  pass. The benchmark is a structured-lookup benchmark, not open-domain reasoning.
- **Questions are generated from the same tables** the agent reads; this measures
  retrieval/joins, not external literature synthesis.
- Unanswerable cases currently go through `/knowledge/query` (LLM) and take
  ~5.8 s; the agent path is faster but was not used for that family.
- Web evidence is a fallback, not a replacement for the curated DB; Europe PMC
  lexical matching can return topic-adjacent but not virus-specific papers.
- The research report is deterministic and extractive; it is not a polished
  review article. An optional LLM polish step is a future addition.
- The agent plan store is in-process; the primer service is deliberately
  `-w 1 --threads 8`. Multiple worker processes would split plans across
  processes and cause `plan_not_found`.
- `/api/agent/*` has no authentication; nginx rate-limits it at 240 r/min with a
  60-request burst and a 2 MB body cap.
- `max_steps=3` can end with `termination=max_steps` before synthesis; the
  answer is still produced outside the counted trace.

## Rollback

- Agent: `/opt/plant_virus_db/_backup_agent_20261028_1645.tgz`
- Knowledge: `/opt/plant_virus_db/_backup_knowledge_20261028_1645.tgz`
- Agent UI/docs: `/opt/plant_virus_db/_backup_agentui_20261028_1645.tgz`
- MCP: `/opt/plant_virus_db/_backup_mcp_20261028_1645.tgz`
- nginx: `/opt/plant_virus_db/_backup_nginx_20261028_agent.tgz.conf`
- Primer service worker model backup: `primer-web.service.bak_20261028_agent`

## Files added/changed

- `4.virus_primer/agent_api.py` (research task, profile/OneKP/find_virus, trace)
- `4.virus_primer/agent_research.py` (bounded executor, state, sufficiency, synthesis)
- `4.virus_primer/species_profile.py` (new)
- `4.virus_primer/onekp_profile.py` (new)
- `6.knowledge_rag/web_evidence.py` (new)
- `6.knowledge_rag/research_api.py` (new)
- `6.knowledge_rag/api_server.py` (register research routes + link)
- `docs/lib/ai-assistant.js` (research plan card/result/trace)
- `docs/agent-log/index.html`, `docs/agent-log/agent-log.js` (new)
- `docs/workflow/index.html` (trace link)
- `19.api_gateway/mcp_server.py`, `19.api_gateway/README.md` (4 new MCP tools)
- `22.agent_benchmark/**` (new)
- `scripts/check_live.py` (22 probes), `scripts/site_pages.py` (sitemap)
- `plant-virus.conf` (`pvdb_agent` rate zone)

No git commit was made. All server changes have timestamped backups under
`/opt/plant_virus_db/`.
