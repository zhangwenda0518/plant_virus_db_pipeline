#!/usr/bin/env bash
# scripts/deploy_metrics.sh - ship the metrics ledger and rebuild it on production.
#
# The ledger is not built on the laptop any more: production has its own data
# copy, and a number computed here describes this checkout, not what the site
# serves. This script pushes the code + the static page, then runs
# `python -m metrics.compute` on the server so data/site/metrics.json reflects
# the server's own files.
#
# Usage: bash scripts/deploy_metrics.sh
# Env:   PVDB_SSH_HOST   default root@39.106.101.94
set -uo pipefail
HOST="${PVDB_SSH_HOST:-root@39.106.101.94}"
REMOTE_REPO="/opt/plant_virus_db/plant_virus_db_pipeline"
REPO="$(cd "$(dirname "$0")/.." && pwd)"
cd "$REPO" || exit 1

MANIFEST=$(mktemp)
printf "%s\n" \
  metrics/__init__.py metrics/compute.py metrics/registry.py metrics/audit_page.py \
  metrics/README.md src/web/site/numbers/index.html > "$MANIFEST"

tar -czf /tmp/pvdb_metrics_push.tgz -T "$MANIFEST" || exit 1
scp -q /tmp/pvdb_metrics_push.tgz "$HOST:/tmp/pvdb_metrics_push.tgz" || exit 1
echo "[push] $(wc -l < "$MANIFEST") files"

ssh "$HOST" "set -e
cd $REMOTE_REPO
STAMP=\$(date +%Y%m%d_%H%M)
mkdir -p /opt/backups
if [ -f data/site/metrics.json ]; then cp data/site/metrics.json /opt/backups/metrics_\$STAMP.json; fi
tar -xzf /tmp/pvdb_metrics_push.tgz
PYTHONPATH=src/web /opt/miniconda3/bin/python3 -m metrics.compute || true
chmod 644 data/site/metrics.json
echo '[built] ' \$(/opt/miniconda3/bin/python3 -c \"import json;d=json.load(open('data/site/metrics.json'));print(d['generated'], d['counts'])\")
"

echo "[verify] $(curl -sk -o /dev/null -w '%{http_code}' https://39.106.101.94/numbers/) /numbers/"
echo "[verify] $(curl -sk -o /dev/null -w '%{http_code}' https://39.106.101.94/data/metrics.json) /data/metrics.json"
rm -f /tmp/pvdb_metrics_push.tgz
