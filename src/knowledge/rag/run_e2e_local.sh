#!/bin/bash
# Phase 3: local e2e comparison — hybrid server vs production baseline.
set -u
cd "D:/桌面/C-host_classify/plant_virus_db_pipeline/src/knowledge/rag"
PY=python

until grep -q "PHASE2 DONE" "$TEMP/zh_phase.log" 2>/dev/null; do sleep 180; done
echo "PHASE2 SEEN $(date)"

# start local server (fresh code + warmup), wait for warmup
KNOWLEDGE_CHAT_DB="$TEMP/knowledge_chats_e2e.db" $PY api_server.py > "$TEMP/apisrv_e2e.log" 2>&1 &
SRV=$!
until grep -q "warmup done" "$TEMP/apisrv_e2e.log" 2>/dev/null; do
  sleep 10
  if ! kill -0 $SRV 2>/dev/null; then echo "SERVER DIED"; exit 1; fi
done
echo "SERVER READY $(date)"

echo "=== e2e local 120 questions ==="
E2E_QUERY_URL="http://127.0.0.1:5002/query" $PY eval_e2e_rag.py --limit 120 --workers 3   --out src/knowledge/rag/eval/e2e_rag_local_hybrid.jsonl 2>&1 | tail -20
kill $SRV 2>/dev/null
echo "PHASE3 DONE $(date)"
