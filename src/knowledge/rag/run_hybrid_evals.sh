#!/bin/bash
# Orchestrated eval run after the vector index build completes.
set -u
cd "D:/桌面/C-host_classify/plant_virus_db_pipeline"
PY=python

# wait for full index
until [ "$($PY -I -c "
import sqlite3
print(sqlite3.connect('D:/acdrun/kb_vec.sqlite').execute('select count(*) from vectors').fetchone()[0])
")" = "130454" ]; do sleep 120; done
echo "INDEX READY $(date)" 

echo "=== eval_hybrid EN 596 ==="
$PY -I src/knowledge/rag/eval_hybrid.py --k 10 --rerank 30 --tag hybrid 2>&1 | grep -E '"system"|recall_any|written' 
echo "=== eval_hybrid zh_backen 200 ==="
$PY -I src/knowledge/rag/eval_hybrid.py --k 10 --rerank 30 --tag hybrid_zh_backen \
   --questions src/knowledge/rag/eval/eval_zh_backen_v1.jsonl 2>&1 | grep -E '"system"|written'
echo "=== multihop hybrid ==="
$PY -I src/knowledge/rag/eval_multihop_hybrid.py --k 10 2>&1 | grep -E '"system"|written'
echo "ALL EVALS DONE $(date)"
