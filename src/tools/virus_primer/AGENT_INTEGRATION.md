# Controlled agent layer — integration notes

`agent_api.py` adds a **draft → confirm → run** layer to the site's AI assistant.
It is **not** an autonomous agent. The planner is deterministic (no LLM call),
the user must press **Run**, and only a fixed allow-list of local tools can
execute (primer DB, primer design, Identify, knowledge RAG, TaxaBLAST, TreeTime,
docking catalog/status, and read-only local profile/surveillance/Explore data).
Every plan and every run appends one JSONL audit line (with a fixed planner
prompt SHA-256) to `ai_log.jsonl`.

Files:

| File | Role |
|---|---|
| `src/tools/virus_primer/agent_api.py` | Flask routes, deterministic planner, allow-listed executors, JSONL audit log |
| `src/web/site/lib/ai-assistant.js` | Floating widget: **Task** toggle, plan card, explicit Run button |
| `src/tools/virus_primer/step5_web_server.py` | Deployed Flask app (`primer-web.service`); calls `register_agent_routes(app)` in its app factory |
| `src/tools/virus_primer/step5_web_server_PROD.py` | Production-parity variant kept for review; mirror any chat/agent changes here too |

---

## 1. Endpoints

All endpoints accept/return JSON. They are mounted on the primer Flask app
(`:5000`) so the existing nginx `/api/` proxy already reaches them.

### `POST /api/agent/plan`

Request:

```json
{"message": "Show best primers for Cucumber mosaic virus", "context": "primers", "conversation": []}
```

`conversation` is accepted for API symmetry but intentionally unused: the
planner is deterministic and does not call an LLM, and it does not resolve
pronouns ("do it", "use that one") from prior turns. Such messages route to
`unsupported` and should be asked in chat. `message` may be up to
`PVDB_AGENT_MAX_FASTA + 64 KiB` so API clients can paste a FASTA.
`page_url` is optional and is used by `virus_profile` / `surveillance_query`
so “this virus” resolves from `/viruspage/?name=…`, `/virus/<slug>/` or
`/taxa/#species/<slug>`.

Response (runnable example, trimmed):

```json
{
  "ok": true,
  "prompt_sha256": "6b8929cc8480515987df8eccd9268c536ee8bac42b6f40e2913748029da4c939",
  "planner_version": "pvdb-agent-planner-v5",
  "plan": {
    "plan_id": "f9b2ee8a43c04829a5304a90a11d5c69",
    "task_type": "species_lookup",
    "title": "Look up species / database records",
    "title_zh": "查询物种 / 数据库记录",
    "steps": ["Parse the requested species or database fact.", "..."],
    "steps_zh": ["解析请求中的物种或数据库事实。", "..."],
    "params": {"query": "Show best primers for Cucumber mosaic virus", "species": "Cucumber mosaic virus"},
    "requires_confirmation": true,
    "notes": "Page context: primers. Only the local primer database is queried ...",
    "notes_zh": "...",
    "prompt_sha256": "6b8929cc...",
    "created_at": "2026-10-28T07:15:42.000Z",
    "expires_at": "2026-10-28T07:45:42.000Z",
    "has_sequence": false,
    "sequence_length": 0
  }
}
```

Unsupported requests return `requires_confirmation: false` plus
`plan.message` / `plan.message_zh` telling the user to ask via `/api/chat`.
Unsupported plans are audited but **not stored**; running one returns 404.

Task types and deterministic routing (first match wins):

| Precedence | Intent | Example |
|---|---|---|
| 1 | `primer_design` | "design primers", "设计引物" |
| 2 | `taxablast` | "TaxaBLAST this FASTA", "BLAST against the ICTV reference" |
| 3 | `classify_contigs` | "classify my contigs", "what virus is in this sequence", "宏基因组" |
| 4 | `evolution` | "TreeTime tree", "molecular clock", "时间树/进化分析" |
| 5 | `job_status` | "check job status vgv_…", "任务状态" |
| 6 | `sra_query` | "SRA records for TYLCV", "SRA 监测" |
| 7 | `surveillance_query` | "latest outbreaks", "which countries regulate X", "检疫" |
| 8 | `virus_profile` | "virus profile", "AI summary", "病毒档案" |
| 9 | `explore_query` | "top countries by records", "按维度探索" |
| 10 | `docking_catalog` | "available docking receptors/ligands", "配体目录" |
| 11 | `species_lookup` | "best/list/show/find primers for X", "引物" lookup |
| 12 | `research` | "literature review / 综述 / 调研" |
| 13 | `dataset_export` | "export sequences by host/year", "导出 FASTA" |
| 14 | `find_virus` | "find a virus by family/vector/structure" |
| 15 | `species_lookup` | "how many primers/species/papers", site data facts |
| 16 | `knowledge_query` | "explain/what is/why/how ...", conceptual questions |
| 17 | `unsupported` | everything else |

### `POST /api/agent/run`

Request:

```json
{"plan_id": "f9b2...", "confirm": true, "params": {"sequence": ">contig1\nACGT..."}}
```

- `confirm` must be the JSON boolean `true`.
- `params` is optional; only the keys below are accepted. Any other key is
  rejected with 400 (`unsupported_params`) — this is what blocks URL injection.
- Plans are **single-use** and expire after `PVDB_AGENT_PLAN_TTL` (default 1800 s).
  Re-running returns 409; an expired plan returns 410; unknown returns 404.
  If execution itself fails (e.g. the design service is down), the plan is
  already consumed and the response carries `"plan_consumed": true`; draft a
  new plan to retry. Input-validation failures before execution (missing
  sequence, unsupported param key) do **not** consume the plan, so the widget
  can re-enable Run after the user fixes the input.
- The plan response never echoes a submitted FASTA: `params` omits
  `sequence`/`fasta` and exposes `has_sequence` + `sequence_length` instead.
  The full sequence is held only in the server-side plan entry until Run.

Allowed run params by task:

| task_type | allowed params |
|---|---|
| `species_lookup` | `species`, `host`, `query` |
| `primer_design` | `fasta`, `sequence`, `species` |
| `classify_contigs` | `fasta`, `sequence` |
| `taxablast` | `fasta`, `sequence`, `blast_task`, `max_target_seqs` |
| `evolution` | `fasta`, `sequence`, `accessions`, `treetime`, `title` |
| `virus_profile` | `species`, `query` |
| `surveillance_query` | `query`, `species`, `country`, `limit` |
| `explore_query` | `dimension`, `query`, `limit` |
| `job_status` | `job_id`, `service` |
| `docking_catalog` | `query`, `kind`, `limit` |
| `sra_query` | `query`, `species`, `rank`, `side`, `limit` |
| `knowledge_query` | `query` |

### 2026-12 new task types

| tool | execution | notes |
|---|---|---|
| TaxaBLAST (`taxablast`) | `POST 127.0.0.1:5031/api/jobs` (multipart FASTA) | returns `job_id`, `/taxablast/?job=<id>` page and ZIP download |
| TreeTime (`evolution`) | `POST 127.0.0.1:8072/submit` | 3–50 accessions or FASTA; `treetime:true`; returns `/tools/evolution/?jobID=<id>` |
| Virus profile (`virus_profile`) | local `data/site/virus_pages/<slug>.json` | AI Summary availability, diseases, quarantine, outbreaks, control |
| Surveillance (`surveillance_query`) | local `outbreak_context.json` + `virus_regulatory_status.json` | official events only for outbreaks; quarantine rows kept separate |
| Explore (`explore_query`) | local `data/site/explore/explore_index.json` | 10 dimensions; returns top rows + dimension URL |
| Job status (`job_status`) | fixed GET endpoints of TaxaBLAST / TreeTime / docking | read-only; no new job |
| Docking catalog (`docking_catalog`) | `GET 127.0.0.1:8700/api/catalog/{receptors,ligands}` | read-only; no docking job starts |
| SRA surveillance (`sra_query`) | `GET 127.0.0.1:5007/api/{virus,plant,insect}` | read-only virus–host runs / taxon summaries |

Browser-local tools (`/tools/wasm-consensus/`, `/tools/sdt/`,
`/tools/phylo/` and the WASM docking page) are intentionally **not** driven by
the server. The task planner routes them to chat/guide because executing them
requires a browser file picker and a client-side WASM runtime; no sequence is
uploaded. Add a task type only if a server-side API appears.

Response (success):

```json
{
  "ok": true,
  "plan_id": "f9b2...",
  "task_type": "primer_design",
  "tool": "primer_design_api",
  "status": "ok",
  "result": {"job_id": "abc123", "status": "submitted", "links": {"design": "/primers/design?job_id=abc123", "...": "..."}},
  "duration_ms": 42,
  "prompt_sha256": "6b8929cc..."
}
```

Failure response: `{"ok": false, "code": "...", "error": "...", "duration_ms": N}`
with HTTP 400 (bad input/confirmation), 404/409/410 (plan lifecycle),
413 (FASTA too large), or 502 (an allow-listed local service failed).

### `GET /api/agent/log?limit=50`

Returns the tail of the JSONL log (`limit` clamped to 1..500, newest last):

```json
{"ok": true, "log_path": ".../ai_log.jsonl", "count": 2, "entries": [ ... ]}
```

Restrict this endpoint to localhost in nginx (see §5); the widget never calls it.

### `GET /api/agent/health`

```json
{
  "status": "ok",
  "log_path": ".../ai_log.jsonl",
  "plans_in_memory": 0,
  "plan_ttl_seconds": 1800.0,
  "max_fasta_bytes": 1048576,
  "primer_db": ".../primer_database.db",
  "prompt_sha256": "6b8929cc...",
  "planner_version": "pvdb-agent-planner-v5",
  "allowed_tools": ["knowledge_api", "identify_api", "primer_db_sqlite", "primer_design_api"]
}
```

---

## 2. Allow-listed tools (the complete list)

| Tool | Fixed destination | What it does |
|---|---|---|
| `primer_db_sqlite` | `<module_dir>/primer_database.db` | Read-only `SELECT` (`mode=ro`) on `taxonomy`, `primers`, `validation`. Returns species/primer counts and links; no sequences are dumped. Falls back to `/primers/search` if the DB is absent. |
| `primer_design_api` | `POST http://127.0.0.1:5000/api/design/upload` | Multipart `fasta` upload; returns a design `job_id`. |
| `identify_api` | `POST http://127.0.0.1:5004/identify/classify` | Multipart `file` upload; returns a classification `job_id`. |
| `knowledge_api` | `POST http://127.0.0.1:5002/query`, fallback `/knowledge/query` | `{"query": ..., "top_k": 5}`; returns answer excerpt + citation count. The live `/knowledge/` service is the pv_rag FastAPI app (`/query`, returns `citations`); the Flask `src/knowledge/rag/api_server.py` variant returns `sources` and also exposes `/knowledge/query`. Both shapes are counted. |

No URL, command, SQL, API key, or arbitrary tool name is accepted from the
client. The knowledge fallback exists because the public `/knowledge/` proxy
maps to `POST /query` while some deployments expose `/knowledge/query`; both
are fixed localhost constants.

### Audit log (`ai_log.jsonl`)

One line per plan and per run (UTF-8, `ensure_ascii=False`):

| Field | Meaning |
|---|---|
| `ts` | UTC ISO-8601 timestamp |
| `request_id` | from `X-Request-ID` (sanitized) or a fresh UUID |
| `event` | `plan` or `run` |
| `task_type` | routed task type (null for malformed requests) |
| `plan_id` | plan identifier (when available) |
| `prompt_sha256` | SHA-256 of the fixed `PLANNER_PROMPT` contract |
| `planner_version` | `pvdb-agent-planner-v5` |
| `params_keys` | **key names only**, sorted (e.g. `["query","species"]`) |
| `tool` | allow-listed tool name, or null |
| `status` | `planned`, `unsupported`, `ok`, `error`, `rejected` |
| `error` | short error text or null |
| `duration_ms` | server-side handling time |
| `output_summary` | job id / match count / answer length / rejection reason |

**Never logged:** API keys, full FASTA, sequence text, request bodies, or
`params` values. This is enforced by building `params_keys` from keys only and
by summaries that contain counts/IDs.

---

## 3. Exact patch for `src/tools/virus_primer/step5_web_server_PROD.py`

> **Deployment target check.** `deploy_prod.sh` and the server's `wsgi.py`
> currently import `step5_web_server:create_app`
> (`/opt/plant_virus_db/primer_design_server/step5_web_server.py`), not the
> `_PROD` file. Apply the identical patch to whichever module the WSGI
> entrypoint imports, and copy `agent_api.py` next to it. Production runs
> Python 3.8; `agent_api.py` avoids 3.9+ syntax and is compatible.

Insert immediately after the `app.jinja_env.globals['_dimer_viz_html'] = ...`
line in `create_app()` (search for that anchor; do not rely on a line number —
another agent may still be editing this file), **before** the
`if DESIGN_SERVICE_AVAILABLE:` block:

```python
def create_app():
    """创建 Flask 应用"""
    app = Flask(__name__)
    app.teardown_appcontext(close_db)
    app.config['JSON_AS_ASCII'] = False
    app.jinja_env.globals['_dimer_viz_html'] = _dimer_viz_html

    # ── PlantVirusDB controlled agent layer: plan → confirm → run ──
    # agent_api.py lives next to this file; default audit log is
    # <this dir>/ai_log.jsonl (override with PVDB_AI_LOG).
    try:
        from agent_api import register_agent_routes
        register_agent_routes(app)
    except Exception as e:
        app.logger.warning("agent routes not registered: %s", e)
```

That is the complete change. Do not add routes anywhere else; all four are
registered by `register_agent_routes`.

### Why the import works (and when it does not)

`agent_api.py` is imported by bare module name. Python finds it when its
directory is on `sys.path`, which is true for:

- `python step5_web_server_PROD.py` (script directory is prepended), and
- gunicorn/wsgi started from the primer directory (`/opt/plant_virus_db/primer_design_server`),
  because `wsgi.py` and `agent_api.py` are siblings and gunicorn adds the CWD.

If the app is imported as a package from a different working directory, use
this variant instead (also pins the DB to the app's `DB_PATH`):

```python
    try:
        import sys as _agent_sys
        from pathlib import Path as _AgentPath
        _agent_dir = str(_AgentPath(__file__).resolve().parent)
        if _agent_dir not in _agent_sys.path:
            _agent_sys.path.insert(0, _agent_dir)
        from agent_api import register_agent_routes
        register_agent_routes(app, config={"primer_db": str(DB_PATH)})
    except Exception as e:
        app.logger.warning("agent routes not registered: %s", e)
```

`DB_PATH` is the module global: `main()` resolves `--db` before calling
`create_app()`, but under gunicorn it keeps the default
`Path("primer_database.db")` (relative to the worker CWD). The no-config patch
uses `<module_dir>/primer_database.db`, which is correct for the documented
deployment. If you use a custom DB path with gunicorn, set
`PVDB_PRIMER_DB=/abs/path/to/primer_database.db` or use the variant above.

---

## 4. Runtime requirements

### One process, multiple threads (important)

Plan drafts live in a process-local dict guarded by a lock. Two consequences:

1. **Do not run multiple gunicorn worker processes** for this app unless you
   accept that a plan created in worker A may be run in worker B and return
   `404 plan_not_found`. Use one worker with threads:
   `gunicorn -w 1 --threads 8 -b 127.0.0.1:5000 wsgi:app`.
2. The `primer_design` executor makes a nested HTTP call to
   `127.0.0.1:5000/api/design/upload`. With one sync worker and no threads that
   call would deadlock the worker; with `--threads` (gthread) a second thread
   serves it. The design upload only enqueues a job and returns quickly.

Check the current unit with:

```bash
systemctl show primer-web -p ExecStart
```

If it is `-w 1 --threads N` (N ≥ 2), no change is needed. If it uses multiple
workers, switch to the threaded single-worker form, or move the plan store to a
shared backend before scaling out (not implemented here).

### Log file permissions

Default `PVDB_AI_LOG=<primer dir>/ai_log.jsonl`. The gunicorn user must be able
to create/append it. If `/opt/...` is root-owned, point it at a writable path:

```bash
# /etc/systemd/system/primer-web.service.d/agent.conf
[Service]
Environment=PVDB_AI_LOG=/var/log/plant_virus_db/ai_log.jsonl
Environment=PVDB_AGENT_PLAN_TTL=1800
Environment=PVDB_AGENT_MAX_FASTA=1048576
```

Create the directory/file with the service user as owner and `0640`. The module
appends one line per request and does not rotate the file; add logrotate:

```text
/var/log/plant_virus_db/ai_log.jsonl {
    weekly
    rotate 12
    compress
    missingok
    notifempty
    copytruncate
}
```

### Environment variables

| Variable | Default | Meaning |
|---|---|---|
| `PVDB_AI_LOG` | `<module_dir>/ai_log.jsonl` | audit JSONL path |
| `PVDB_AGENT_PLAN_TTL` | `1800` | plan lifetime, seconds (1..86400) |
| `PVDB_AGENT_MAX_FASTA` | `1048576` | max FASTA bytes (1 KiB..50 MiB) |
| `PVDB_PRIMER_DB` | `<module_dir>/primer_database.db` | primer SQLite path (optional) |

---

## 5. Nginx (recommended, not applied by this change)

The endpoints have **no authentication** of their own. They are same-origin
site APIs, like `/api/chat`, and can enqueue CPU work (primer design, Identify),
so rate-limit them at the edge. The existing `/api/` prefix already proxies to
`:5000`; add exact-match blocks next to `location = /api/chat`:

```nginx
# add once in the http{} block
limit_req_zone $binary_remote_addr zone=pvdb_agent:10m rate=10r/m;

location = /api/agent/plan {
    limit_req zone=pvdb_agent burst=5 nodelay;
    limit_req_status 429;
    client_max_body_size 2m;
    proxy_pass http://127.0.0.1:5000;
    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_read_timeout 30s;
}
location = /api/agent/run {
    limit_req zone=pvdb_agent burst=3 nodelay;
    limit_req_status 429;
    client_max_body_size 2m;
    proxy_pass http://127.0.0.1:5000;
    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_read_timeout 60s;
}
# ops-only; the widget never reads these
location = /api/agent/log {
    allow 127.0.0.1; deny all;
    proxy_pass http://127.0.0.1:5000;
    proxy_set_header Host $host;
}
location = /api/agent/health {
    allow 127.0.0.1; deny all;
    proxy_pass http://127.0.0.1:5000;
    proxy_set_header Host $host;
}
```

`client_max_body_size 2m` is required because the run body can carry a 1 MiB
FASTA (nginx's default 1m would reject it). The knowledge run can take up to
20 s server-side; `proxy_read_timeout 60s` covers it.

**Security limitation:** anyone who can reach the site can draft plans and,
after confirmation, submit design/classification jobs. There is no user auth,
no CSRF token, and no per-user quota in this layer. The mitigations are the
edge rate limit above, the single-use/TTL plan gate, the 1 MiB FASTA cap, and
the fixed tool allow-list. Do not expose `/api/agent/log` or `/api/agent/health`
publicly (they reveal local paths).

---

## 6. Widget behaviour (`src/web/site/lib/ai-assistant.js`)

> **Cache-busting:** pages currently load the widget as
> `/lib/ai-assistant.js?v=2`. After deploying the new file, bump the query
> string (e.g. `?v=3`) on the pages that include it, or the browser may keep
> serving the cached old widget. The default chat behaviour is unchanged, so
> forgetting this only hides the Task button, it does not break chat.

- A small **Task** button sits in the panel header. Off by default; with it off
  the widget uses the exact same `/api/chat` request/response path as before
  (same payload, same conversation slice, same error handling).
- With it on, Send calls `POST /api/agent/plan` and renders a plan card:
  localized title, task badge, numbered steps, params summary, notes, and a
  **Run** button. For `primer_design` / `classify_contigs` without an attached
  FASTA, the card also shows a textarea; the pasted value is sent as
  `params.sequence` only when Run is pressed.
- **Nothing is auto-run.** Run sends `{plan_id, confirm: true}` and then shows
  the job id / matches / answer excerpt plus validated relative links.
- Unsupported plans show the server message and an **Ask in chat instead**
  button that switches task mode off and puts the original text back in the
  input (the user still presses Send).
- Errors are shown in the card; 409/410 disable Run permanently (plan consumed
  or expired). A 404 from the plan endpoint means the server patch is not
  deployed yet; the widget says so and chat keeps working.

---

## 7. Tests run for this change

```bash
python -m py_compile src/tools/virus_primer/agent_api.py
node --check src/web/site/lib/ai-assistant.js
```

Dummy-Flask integration test (no live services; `requests.post` mocked for
design/Identify/knowledge; temp SQLite + temp audit log):

- unsupported plan → `task_type=unsupported`, `requires_confirmation=false`, message points to `/api/chat`;
- species plan/run → matched `Cucumber mosaic virus`, primer counts `{PCR:1,qPCR:1}`, recommendations `{PASS:1,RECOMMENDED:1}`;
- run without `confirm:true` → 400; second run of the same plan → 409; expired plan → 410;
- `params: {"url": "http://evil"}` → 400 `unsupported_params`;
- primer design run → multipart field `fasta`, form `mode=PCR`, 5 pairs, 250–1000 bp; job id returned;
- Identify run → multipart field `file`; job id returned;
- knowledge run → `POST http://127.0.0.1:5002/query` with `{query, top_k}`; citation count returned;
- `ai_log.jsonl` contained plan + run lines with `prompt_sha256`, and **no FASTA sentinel / header**;
- `/api/agent/health` and `/api/agent/log` returned the expected summary/tail.

The exact test output is in the task report; logging is UTF-8 with
`ensure_ascii=False`, and `params_keys` never includes values.
