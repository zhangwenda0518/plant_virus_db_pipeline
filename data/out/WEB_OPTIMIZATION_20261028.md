# Web optimization — 2026-10-28

Live base: http://39.106.101.94/
Branch: fix/web-ai-db-connectivity (no commit made)

## What was fixed / added

### 1. REST API v1 restored
- Root cause: `19.api_gateway/` was never deployed and `api-gateway.service` did not exist; nginx proxied `/api/v1/` to a dead `127.0.0.1:5010`.
- Deployed the module, installed + enabled `api-gateway.service` (gunicorn 2 workers × 4 threads).
- Uploaded 8 missing dataset sources: species/segment canonical TSVs, PAmiRDB predictions/virus-host/stats/viral-miRNAs, proteome coverage/reps.
- Result: `/api/v1/health` 200, 48 datasets, 30 documents, 10 custom routes; all previously 404 datasets now 200.
- Added `scripts/check_live.py` (18 probes, exit 1 on failure) and `deploy/check_api_gateway.sh`.

### 2. One data snapshot
- Snapshot: 2026-10-27. `docs/data/DATA_VERSION` and `docs/lib/site-version.js` now 2026-10-27; `CLUSTER_COUNT=9183`, `RECORDS_PLANT=211378`, `SPECIES_COUNT=5171`.
- `docs/data/NUMBERS.md` is the single source; `scripts/sync_numbers.py` validates DATA_VERSION, site-version, platform_stats and writes `out/manuscript_numbers.tsv`.
- `scripts/build_global_index.py` now prefers `Unique_Pairs` (83,830) over raw `Total_Primers` (103,642), so monthly rebuilds no longer revert the KPI.
- `docs/data/site_stats.json` fallback aligned: species 5,171, primer_designs 83,830.
- Manuscript copy `.tmp_paper/paper_numbers_synced.docx`: 9,022→9,183 (×4), 2,975→3,183 (×3), 211,132→211,378 (×2); 8,465 historical value untouched. Change log: `.tmp_paper/NUMBER_CHANGES.md`.
- Note: the live full metadata file currently has 211,379 data rows; the 211,378 snapshot is one record behind (file updated at 20:47 after the 15:15 NUMBERS render). Next snapshot should use 211,379.

### 3. Navigation + sitemap
- `docs/lib/site-nav.js` adds Structures, Phylogeny, Workflow (17 links total, no duplicates).
- `docs/sitemap.xml` 35 → 44 URLs; generator updated (`scripts/site_pages.py`, `scripts/build_site_meta.py`).
- `scripts/check_site_quality.py` section B now uses `sitemap_entries()` (no false "extra URL").

### 4. Performance
| Route | Before | After |
|---|---|---|
| `/vector/` HTML | 9,582,372 B / 8.9–13.9 s | 56,690 B / ~0.04–0.19 s |
| `/vector/` first view | all 5 blobs inlined | ~146 KB gzip (summary + VH + nmap) |
| `/primers/` TTFB | 2.46 s every request | ~0.06–0.12 s warm; one 2.1 s cold per hour |
| `/api/v1/health` | 502 | 200 (~50 ms) |

- Vector: `/vector/data/{summary,vh,wur,merged,lit,nmap}` with ETag/Last-Modified/`max-age=600`; tabs fetch on activation.
- Primer: 1-hour in-process TTL cache + `GROUP BY primer_type`; dropped 83k-row Python count and Jinja loop.
- Primer service worker model changed `-w 2` → `-w 1 --threads 8` so the agent plan store is consistent across requests.

### 5. SEO / accessibility
- Added description + canonical to `/primers/`, `/knowledge/`, `/metabuli/`, `/literature/`, `/onekp/`, `/workflow/`, `/structures3d/` and `/structures3d/atlas/`.
- Added H1 to `/photos/`, `/eve/`, `/phylo/`, `/relations/`, `/structures3d/`; photos modal/gallery `alt`, `:focus-visible` outlines, caption contrast `#999`→`#666`, keyboard card activation.
- `/onekp/` Dash index_string now has lang/description/canonical; hero is one H1.

### 6. OneKP association layer
- New “Associations” tab: 118 records, 76 Novel / 35 Known / 7 Extended; filters by category/family/virus; sortable table; links to `/explorer/?profile=...`.
- Full CSV: `GET /onekp/associations.csv` (35,561 B). The previous single-output Dash download callback returned 500 under the installed Dash version; replaced with a plain server route + link.
- Source: `13.onekp_virus/virus_host_full_analysis.csv` (deployed).

### 7. MMPV workflow page
- New `/workflow/`: 13-stage pipeline, two tracks, evidence tiers.
- Known-virus tab submits contig FASTA to `/metabuli/classify` and polls status.
- Primer design tab submits FASTA to `/api/design/upload`; `/api/design/*` was missing on the live primer module, now registered via `design_web_routes.py` (verified a live job completes with 1 primer).
- Reads/unknown-virus track explains the Linux pipeline; browser does not pretend to run host removal/assembly.

### 8. Controlled agent (L4 draft)
- New `4.virus_primer/agent_api.py`: `POST /api/agent/plan`, `POST /api/agent/run` (confirm required), `GET /api/agent/log`, `GET /api/agent/health`.
- Allow-listed tools only: primer SQLite lookup, primer design API, Metabuli API, knowledge API.
- `ai_log.jsonl` records plan/run with prompt SHA-256, task type, tool, status, duration; no full FASTA or keys.
- `docs/lib/ai-assistant.js` adds a Task toggle + plan card + Run button; default chat unchanged.
- nginx `/api/agent/` rate-limited with `pvdb_llm` (burst 5); verified 429 after 6 rapid requests.

## Verification
- `python scripts/check_live.py` → 18/18 pass, 1.5 s.
- `python scripts/sync_numbers.py` → 18/18 pass.
- `python scripts/check_site_quality.py` → section B clean (remaining failures are pre-existing junk/favicon issues).
- Live: `/api/v1/health`, `/primers/`, `/vector/`, `/onekp/`, `/onekp/associations.csv`, `/workflow/`, `/knowledge/`, `/structures3d/`, `/metabuli/`, `/literature/` all 200.
- OneKP filter callback: “76 of 118” for Novel, “35 of 118” for Known.
- Knowledge META query “how many virus records are in the database?” → route meta, 0.057 s, no LLM.
- Primer design job `3df7e01e0778` completed with 1 primer.

## Rollback
- API gateway: `/opt/plant_virus_db/_backup_webopt_20261028_1535.tgz`, `/opt/plant_virus_db/_backup_primer_webopt_20261028_1535.tgz`, `/opt/plant_virus_db/_backup_nginx_20261028_1535.conf`.
- Primer: `/opt/plant_virus_db/primer_design_server/step5_web_server.py` (backup in the tarball; unit backup `primer-web.service.bak_20261028_agent`).
- Knowledge: `6.knowledge_rag/retriever.py.bak_20261028_seo`.
- Structures: `14.rvpsd_structures/webapp/index.html.bak_20261028_seo`.

## Integration fixes made after the parallel pass
- Knowledge RAG: the deployed `api_server.py` needed the matching newer `retriever.py`; the old server retriever lacked `classify_meta_query` and the service crash-looped. Deployed the matched retriever and restarted; META route now works (0.057 s).
- Primer service: `step5_web_server.py` (the module actually used by `wsgi:app`) was older than `_PROD` and had no design-route registration. Ported the cache/SEO changes and added `design_web_routes` + `agent_api` registration; `/api/design/*` now returns JSON instead of HTML 404.
- Primer worker model changed to `-w 1 --threads 8` so the in-memory agent plan store is consistent.
- OneKP: the single-output `dcc.Download` callback returned 500 under the installed Dash version; replaced with `GET /onekp/associations.csv` and a plain download link.
- Agent design result links corrected from `/primers/api/design/*` to `/api/design/*`.
- `/structures3d/` and `/structures3d/atlas/` received canonical + single H1; the atlas and main pages were deployed separately after a filename collision in the first copy.

## Still open (not in this pass)
- 211,378 vs 211,379 one-record snapshot drift.
- `/relations/` (~1.7 s) and `/genes/` (~1.0 s) still slow.
- No HTTPS/domain/HTTP2; canonical/sitemap still use the IP.
- `/api/v1` dataset catalog has 48 entries, but only the 8 fixed ones were verified individually; the rest were already working.
- Goji case-study page and raw-read MMPV execution remain unimplemented.
