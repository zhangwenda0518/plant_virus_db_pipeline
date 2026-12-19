#!/bin/bash
# Phase 2: multilingual index + Chinese direct-query evals (after phase 1 evals).
set -u
cd "D:/桌面/C-host_classify/plant_virus_db_pipeline"
PY=python

# wait for phase 1 evals to finish
until grep -q "ALL EVALS DONE" "$TEMP/hybrid_evals.log" 2>/dev/null; do sleep 180; done
echo "PHASE1 DONE $(date)"

echo "=== build multilingual index ==="
KB_VEC_DB="D:/acdrun/kb_vec_ml.sqlite" $PY -I src/knowledge/rag/build_vector_index.py \
  --model sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2 2>&1 | tail -3

echo "=== zh direct eval (dense multilingual + zh BM25) ==="
KB_VEC_DB="D:/acdrun/kb_vec_ml.sqlite" $PY -I src/knowledge/rag/eval_hybrid.py --k 10 --rerank 30 \
  --questions src/knowledge/rag/eval/eval_zh_v1.jsonl --tag hybrid_zh_direct 2>&1 | grep -E '"system"|written'
echo "PHASE2 DONE $(date)"
