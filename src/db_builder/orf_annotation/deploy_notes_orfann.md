# deploy notes — src/db_builder/orf_annotation (orfann web app)

**Nothing here was executed.** No ssh, no deployment, no system unit installed —
this file records what a deployment would look like so the next operator does
not have to reverse-engineer the app. Local-only validation is in
`NOTES_C.md`.

App facts a unit/proxy must match:

| item | value |
|---|---|
| entry point | `src/db_builder/orf_annotation/app.py` (Flask, no reloader, `threaded=True`) |
| default bind | `127.0.0.1:8160` (`ORFANN_HOST`, `ORFANN_PORT`) |
| health probe | `GET /healthz` → `{"status":"ok",…}` |
| write paths | `src/db_builder/orf_annotation/jobs/` (uploaded jobs), `static_data/` (lite ref), optional BLAST db dir |
| read-only inputs | `analysis/protein_annotation/*.tsv`, `analysis/hyp_protein/pv_all_cds.faa`, `tests/demo3/`, `validation/` |
| external tools | `blastp`, `makeblastdb` (BLAST+ 2.13 tested), optional `mmseqs` |
| python | 3.10+; Flask 3.x, jinja2; `markdown` optional (fallback renderer included); Biopython only for GenBank input |

## Curation write API (2026-11-23 review)

`POST /api/job/<id>/collect` and the four promote/reject endpoints are gated by
`ORFANN_ADMIN_TOKEN` (header `X-Admin-Token`, JSON field `admin_token`, or form
field `admin_token`). When the env var is unset the endpoints return 503 —
fail closed, because the `confirm=yes` check they relied on is attacker-
controlled in the same request. Production must set the token in the service
environment; curation clients must send it on every write call.

## systemd (commented — do not enable as-is)

```ini
# /etc/systemd/system/orfann.service
# [Unit]
# Description=src/db_builder/orf_annotation — plant-virus ORF prediction & annotation
# After=network.target
#
# [Service]
# Type=simple
# User=pvdb
# WorkingDirectory=/opt/plant_virus_db/plant_virus_db_pipeline
# Environment=ORFANN_HOST=127.0.0.1
# Environment=ORFANN_PORT=8160
# Environment=ORFANN_PREFIX=/orfann
# Environment=ORFANN_BLASTDB_DIR=/opt/plant_virus_db/cache/orfann_blast
# Environment=PROTEIN_ANN_PORT=8150
# Environment=PYTHONUNBUFFERED=1
# # BLAST+ is expected on PATH; otherwise set PATH here explicitly:
# # Environment=PATH=/usr/local/bin:/usr/bin:/bin
# ExecStart=/usr/bin/python3 -I src/db_builder/orf_annotation/app.py
# Restart=on-failure
# RestartSec=3
# # the app shells out to blastp; keep it in its own cgroup
# MemoryMax=2G
# PrivateTmp=true
#
# [Install]
# WantedBy=multi-user.target
```

Notes for whoever enables this:

* `-I` is required (BLAST/locale parity with local runs); the app inserts its
  own directory on `sys.path` because `-I` does not.
* On a POSIX host the BLAST db can live in `src/db_builder/orf_annotation/static_data/`
  (no non-ASCII path problem there). On Windows the LMDB builder refuses
  CJK paths, hence `ORFANN_BLASTDB_DIR`.
* `/healthz` returns `lite_ref.available=false` when no search backend is
  present — the app still serves ORF prediction. Do not gate the unit on it.
* Jobs accumulate under `jobs/` (kept: newest 60, pruned on each submit).

## nginx (commented — mount under /orfann/)

```nginx
# location = /orfann { return 301 /orfann/; }
#
# location /orfann/ {
#     proxy_pass         http://127.0.0.1:8160/;
#     proxy_http_version 1.1;
#     proxy_set_header   Host              $host;
#     proxy_set_header   X-Real-IP         $remote_addr;
#     proxy_set_header   X-Forwarded-For   $proxy_add_x_forwarded_for;
#     proxy_set_header   X-Forwarded-Proto $scheme;
#     proxy_set_header   X-Forwarded-Prefix /orfann;
#     proxy_read_timeout 900s;   # a 10 kb genome + lite BLASTP can take ~20 s
#     client_max_body_size 8m;   # matches MAX_UPLOAD_BYTES
# }
```

The app reads `X-Forwarded-Prefix` (or `ORFANN_PREFIX`) and prefixes every URL
it generates, including the `/api/map/…` calls the map chips make, so no
template edit is needed behind a sub-path.

## Cross-module link (optional)

`PROTEIN_ANN_BASE` makes the ORF card link to the matching Protein Card in
`src/db_builder/protein_annotation` (its `/protein/<accession|protein_id>` route). Locally:

```bash
PROTEIN_ANN_BASE=http://127.0.0.1:8150 python -I src/db_builder/orf_annotation/app.py
```

Without it the card still links to NCBI nucleotide/protein.

## Data refresh

* Demo table: `tests/demo3/run2` is the canonical demo and is served by default
  (set `ORFANN_DEMO_DIR` to point at a different run directory). When `run2` is
  absent the app falls back to the newest `run*/orfs_annotated.tsv` by mtime;
  changing the file mtime re-parses it without a restart.
* Lite reference: re-run `build_lite_ref.py`, then restart the app (the
  reference is loaded at import time; the BLAST db is rebuilt when it is older
  than `orfann_lite_ref.faa`).
