# Structure Prediction API (independent process)

Protein homology modeling split out of `docking-api`:

```
amino-acid sequence -> RCSB template search -> MODELLER 10.8 -> DOPE -> model.pdb
```

## Why

`docking-api` (port 8700) is a Vina/Open Babel service. Homology modeling uses a
different Python env (`/opt/miniconda3/envs/modeller`), different CPU/memory
profile, and different retention needs. Running it in the same process couples
the two tools: a long MODELLER job competes with docking, and restarting one
restarts the other.

Now:

| component | port | systemd | root |
|---|---|---|---|
| docking | 8700 | `docking-api` | `/opt/docking` |
| structure | 8702 | `structure-api` | `/opt/structure` |

Both are proxied by nginx: `/docking-api/` and `/structure-api/`.

## Files

```
app.py                  FastAPI app (jobs, queue, RCSB search, MODELLER)
homology_model.py       MODELLER subprocess (cif -> template.pdb -> model.pdb)
structure-api.service   systemd unit
nginx-structure-api.conf nginx snippet
```

## API

All routes are under `/structure-api/` on the public site (the prefix is stripped
by nginx, so the FastAPI routes below are unprefixed).

| method | path | purpose |
|---|---|---|
| POST | `/api/homology` | `{name, sequence}` -> `{job_id, queue_position, length}` |
| GET | `/api/job/{id}` | status + steps + `homology` metadata |
| GET | `/api/job/{id}/model.pdb` | built model |
| GET | `/api/job/{id}/seq.ali` | PIR alignment |
| GET | `/api/job/{id}/homology.log` | MODELLER log |
| GET | `/api/health` | liveness + MODELLER availability |

Ownership uses the platform `pvdb_guest` cookie / SSO, exactly like docking.
Logged-in accounts get 20 jobs/day (`PVDB_STRUCTURE_DAILY_JOBS`); guests are
unmetered. Results are kept for 3 days (`STRUCTURE_JOB_TTL_SEC`), cleaned hourly.

## Deploy / update

```bash
# 1) code
mkdir -p /opt/structure
scp src/tools/docking/structure_api/app.py \
    src/tools/docking/structure_api/homology_model.py root@HOST:/opt/structure/

# 2) systemd
scp src/tools/docking/structure_api/structure-api.service /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now structure-api
systemctl status structure-api --no-pager

# 3) nginx (only once)
#    paste nginx-structure-api.conf into the HTTPS server block
nginx -t && systemctl reload nginx

# 4) smoke test
curl -s https://HOST/structure-api/api/health
```

## Migrating old homology jobs

Online homology jobs used to live under `/opt/docking/jobs`. To keep job links
working, copy the homology directories (those containing `target.json` / `seq.fa`)
into `/opt/structure/jobs` with the same relative path:

```bash
cd /opt/docking/jobs
find . -mindepth 1 -maxdepth 2 -type d | while read -r d; do
  if [ -f "$d/seq.fa" ] || [ -f "$d/target.json" ]; then
    mkdir -p "/opt/structure/jobs/$d"
    cp -a "$d/." "/opt/structure/jobs/$d/"
  fi
done
chown -R root:root /opt/structure/jobs
```

The service loads `result.json` on startup, so completed models remain readable
after a restart. Running jobs are marked failed on load (the old worker is gone);
users resubmit.

## True subdomain

The service is already isolated at the process and port level. To expose it as
`structure.example.org`, add a server block with `server_name structure.example.org;`
and the same `location /` proxy to `127.0.0.1:8702`, then point DNS at the host
and issue a certificate. No application change is needed.
