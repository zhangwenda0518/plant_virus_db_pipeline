#!/bin/bash
# Literature weekly update — API key sourced from /opt/plant_virus_db/.env (single source)
set -e
cd /opt/plant_virus_db/plant_virus_db_pipeline/src/knowledge/literature_tracker
# 2026-12-07: prevent overlapping weekly runs (AI digest can take >1h).
exec 9>/var/lock/pvdb_literature_update.lock
if ! flock -n 9; then
    echo "FATAL: previous literature update still running; this run exits." >&2
    exit 1
fi
export LLM_API_KEY=$(grep '^AI_API_KEY=' /opt/plant_virus_db/.env | cut -d= -f2 | tr -d '"' )
export LLM_BASE_URL=https://api.deepseek.com/v1
export LLM_MODEL=deepseek-chat
python3 pipeline.py auto --days 7
python3 pipeline.py digest-weekly --weeks-back 0
python3 digest.py monthly --start 1941-01 --no-ai
python3 build_data.py --ai-verified

# 2026-12-08: reload the RAG in-memory paper corpus after the weekly literature
# refresh. The literature API reloads papers.json by mtime automatically; the
# RAG KB loads it only at boot, so restart it here (BM25 leg). Dense vectors
# remain on their own rebuild schedule.
systemctl restart literature-tracker 2>/dev/null || true
systemctl restart knowledge-rag 2>/dev/null || true
