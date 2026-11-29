#!/usr/bin/env bash
# scripts/deploy_site.sh - deploy docs files listed in a manifest to production.
# Backup -> push (tar over ssh) -> per-file md5 readback verify.
# Usage: bash scripts/deploy_site.sh <manifest.txt>   (one docs/ relative path per line)
set -uo pipefail
HOST="${PVDB_SSH_HOST:-root@39.106.101.94}"
REPO="$(cd "$(dirname "$0")/.." && pwd)"
DOCS="$REPO/docs"
MANIFEST="$1"
if [ ! -f "$MANIFEST" ]; then echo "manifest missing: $MANIFEST"; exit 1; fi
STAMP=$(date +%Y%m%d_%H%M)
# 1) server-side backup of files that already exist (ignore the not-yet-existing ones)
tar -czf _deploy_push.tar.gz -T "$MANIFEST" 2>/dev/null || true
scp -q _deploy_push.tar.gz "$HOST:/tmp/pvdb_deploy.tar.gz"
ssh "$HOST" bash -s "$STAMP" < "$MANIFEST" <<'REMOTE'
STAMP="$1"
cd /opt/plant_virus_db/plant_virus_db_pipeline
while IFS= read -r f; do
  if [ -f "$f" ]; then echo "$f"; fi
done > /tmp/pvdb_manifest_existing.txt
tar --ignore-failed-read -czf "/opt/backups/manifest_backup_$STAMP.tar.gz" -T /tmp/pvdb_manifest_existing.txt
REMOTE
echo "[backup] manifest_backup_$STAMP.tar.gz"
# 2) push
ssh "$HOST" "cd /opt/plant_virus_db/plant_virus_db_pipeline && tar -xzf /tmp/pvdb_deploy.tar.gz"
echo "[push] $(wc -l < "$MANIFEST") files"
# 3) readback verify
FAIL=0
while IFS= read -r f; do
  if [ -f "$DOCS/$f" ]; then
    l=$(md5sum "$DOCS/$f" | cut -d" " -f1)
    r=$(ssh "$HOST" "md5sum /opt/plant_virus_db/plant_virus_db_pipeline/$f" 2>/dev/null | cut -d" " -f1)
    if [ "$l" != "$r" ]; then echo "[FAIL md5] $f"; FAIL=1; fi
  fi
done < "$MANIFEST"
rm -f _deploy_push.tar.gz
if [ "$FAIL" = "0" ]; then echo "[verify] all files readback OK"; fi
exit $FAIL
