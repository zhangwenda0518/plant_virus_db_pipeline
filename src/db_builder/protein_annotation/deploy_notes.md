# Deployment notes — src/db_builder/protein_annotation

**Status: proposals only.** This module does not edit `plant-virus.conf`, does not create
systemd units, and does not deploy anything. The snippets below are commented proposals for
the operator to review and apply manually.

## Service shape

- Flask app: `src/db_builder/protein_annotation/app.py`
- Default bind: `127.0.0.1:8150` (`PROTEIN_ANN_HOST`, `PROTEIN_ANN_PORT`)
- App-level routes are root-relative (`/`, `/families`, `/heatmap`, `/api/...`).
- When mounted under a sub-path, nginx should strip the prefix (`proxy_pass .../`) and send
  `X-Forwarded-Prefix: /protein_annotation`; the app then prefixes `url_for` links. The
  prefix header behaviour was verified locally with `X-Forwarded-Prefix`.
- `PROTEIN_ANN_PREFIX` can force a prefix without nginx (useful for debugging).

## Proposed nginx location block (COMMENTED — DO NOT APPLY AS-IS)

```nginx
# ── PROPOSED for plant-virus.conf — review before applying ──────────────────
# location /protein_annotation/ {
#     proxy_pass http://127.0.0.1:8150/;
#     proxy_http_version 1.1;
#     proxy_set_header Host $host;
#     proxy_set_header X-Real-IP $remote_addr;
#     proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
#     proxy_set_header X-Forwarded-Prefix /protein_annotation;
#     proxy_read_timeout 60s;
# }
#
# The trailing slash in proxy_pass strips /protein_annotation/ before the app;
# X-Forwarded-Prefix lets the app generate /protein_annotation/... links.
```

Alternative: serve the module at the site root (`location / { proxy_pass ...; }`) is NOT
recommended because the portal already owns `/`. Keep a dedicated prefix.

## Proposed systemd unit (COMMENTED — DO NOT CREATE AUTOMATICALLY)

```ini
# ── PROPOSED /etc/systemd/system/protein-annotation.service ─────────────────
# [Unit]
# Description=Plant Virus DB - protein function/domain annotation (src/db_builder/protein_annotation)
# After=network.target
#
# [Service]
# Type=simple
# User=root
# WorkingDirectory=/opt/plant_virus_db/plant_virus_db_pipeline/src/db_builder/protein_annotation
# Environment=PROTEIN_ANN_HOST=127.0.0.1
# Environment=PROTEIN_ANN_PORT=8150
# ExecStart=/usr/local/bin/gunicorn -w 2 --threads 4 \
#     -b 127.0.0.1:8150 app:app --timeout 120 --graceful-timeout 30 \
#     --access-logfile /var/log/protein-annotation-access.log \
#     --error-logfile /var/log/protein-annotation-error.log --log-level info
# Restart=always
# RestartSec=10
# StandardOutput=append:/var/log/protein-annotation.log
# StandardError=append:/var/log/protein-annotation.log
#
# [Install]
# WantedBy=multi-user.target
```

Direct development run (no gunicorn):

```bash
cd /opt/plant_virus_db/plant_virus_db_pipeline
PROTEIN_ANN_PORT=8150 python -I src/db_builder/protein_annotation/app.py
```

If gunicorn is used, `app.py` exposes a module-level Flask object named `app`
(`app:app`), and the working directory must be the module directory or the repository root
with `--chdir src/db_builder/protein_annotation`.

## Data prerequisites

Real tables must exist before the service is considered production-ready:

```
analysis/protein_annotation/cds_annot.tsv
analysis/protein_annotation/families.tsv
analysis/protein_annotation/heatmap.tsv
analysis/protein_annotation/synonyms.tsv
analysis/protein_annotation/conflicts.tsv
analysis/protein_annotation/sign2func.tsv
```

Missing tables are handled as follows:

- Missing `cds_annot.tsv` → module runs on `src/db_builder/protein_annotation/sample_data/` and shows a
  visible **SAMPLE DATA** banner. This is not production data.
- `cds_annot.tsv` present but `families.tsv` / `heatmap.tsv` / `sign2func.tsv` missing →
  the app derives equivalent tables from `cds_annot.tsv` in memory (no banner, real mode).
- `synonyms.tsv` / `conflicts.tsv` are optional; pages that use them degrade gracefully
  (the Protein Card does not depend on them).

Environment overrides (all optional, `PVDB_` prefix comes from the shared config loader):

```
PVDB_PROTEIN_ANN_CDS=/path/to/cds_annot.tsv
PVDB_PROTEIN_ANN_FAMILIES=/path/to/families.tsv
PVDB_PROTEIN_ANN_HEATMAP=/path/to/heatmap.tsv
PVDB_PROTEIN_ANN_SYNONYMS=/path/to/synonyms.tsv
PVDB_PROTEIN_ANN_CONFLICTS=/path/to/conflicts.tsv
PVDB_PROTEIN_ANN_SIGN2FUNC=/path/to/sign2func.tsv
PVDB_PROTEIN_ANN_DIR=/path/to/analysis/protein_annotation
```

## Assets and caching

- `/lib/plotly.min.js` is served from `src/web/site/lib/plotly.min.js` (about 3.6 MB).
- Mol* assets are served read-only from
  `src/tools/rvpsd_structures/webapp/vendor/pdbe-molstar-plugin-3.11.0.js` and its CSS.
  If that directory is absent, the structure section simply omits the embedded viewer;
  external links remain.
- The app sets `Cache-Control: no-store, no-cache, must-revalidate, max-age=0` on every
  response (including static assets), so nginx should not add a long `expires` for this prefix.
- A pickle cache is written to `src/db_builder/protein_annotation/.cache/protein_annotation.pkl` and is
  invalidated by source mtime changes or `CACHE_VERSION` bumps.

## Registration

`src/web/api_gateway/registry.py` contains six `protein_annotation.*` datasets and a
`MODULE_LABELS['protein_annotation']` entry. The generic gateway endpoints
(`/api/v1/protein_annotation/...`) will return data once the real TSVs exist; the module's own
API (`/api/protein`, `/api/families`, `/api/search`, `/api/heatmap`) is independent and works in
both real and sample mode.
