#!/usr/bin/env bash
# scripts/refresh_gzip_static.sh — regenerate stale nginx gzip_static files.
#
# nginx serves `foo.js.gz` in preference to `foo.js` when gzip_static is on.
# Editing the source without regenerating the sibling .gz silently serves the
# old code to every browser (this is what kept the legacy VGV resolution guard
# and an old autofill build alive).  Run this after deploying JS/CSS/JSON:
#
#   bash scripts/refresh_gzip_static.sh          # check only
#   bash scripts/refresh_gzip_static.sh --fix    # regenerate stale .gz files
set -euo pipefail
HOST="${PVDB_SSH_HOST:-root@39.106.101.94}"
DOCS=/opt/plant_virus_db/plant_virus_db_pipeline/src/web/site
MODE="${1:-check}"

ssh "$HOST" "python3 - '$DOCS' '$MODE'" <<'PY'
import gzip, os, shutil, sys

root, mode = sys.argv[1], sys.argv[2]
stale = []
for dirpath, _dirs, files in os.walk(root):
    for name in files:
        if not name.endswith(".gz"):
            continue
        gz = os.path.join(dirpath, name)
        src = gz[:-3]
        if os.path.isfile(src) and os.path.getmtime(src) > os.path.getmtime(gz) + 1:
            stale.append((src, gz))

for src, gz in stale:
    print("stale:", os.path.relpath(src, root))
    if mode != "--fix":
        continue
    tmp = gz + ".tmp"
    with open(src, "rb") as fi, gzip.open(tmp, "wb", compresslevel=9) as fo:
        shutil.copyfileobj(fi, fo)
    os.chmod(tmp, 0o644)
    try:
        st = os.stat(gz)
        os.chown(tmp, st.st_uid, st.st_gid)
    except OSError:
        pass
    os.replace(tmp, gz)
    print("fixed:", os.path.relpath(src, root))

print("total stale:", len(stale))
sys.exit(1 if stale and mode != "--fix" else 0)
PY
