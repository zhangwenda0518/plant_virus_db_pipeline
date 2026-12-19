# -*- coding: utf-8 -*-
"""Offline R@10 check for the production ONNX-rerank configuration.

Runs the same `hybrid.hybrid_search` the API uses (BM25 top-N -> cross-encoder
rerank -> per-doc cap -> struct lookup/expand) over eval_dataset_v1.jsonl and
scores (source, title, section) against the anchors.  Used on 39.106 to verify
that the int8 ONNX reranker still recovers the documented ~0.9060 R@10.

    KNOWLEDGE_FUSION=0 KNOWLEDGE_RERANK_BACKEND=onnx \
    KNOWLEDGE_RERANK_CHARS=900 KNOWLEDGE_STRUCT_EXPAND=1 \
    python src/knowledge/rag/eval_onnx_prod.py --limit 100 --rerank 25 --bm25-k 50
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent.parent
sys.path.insert(0, str(ROOT / "src/knowledge/rag"))
EVAL = Path(__file__).resolve().parent / "eval" / "eval_dataset_v1.jsonl"


def norm(v):
    v = (v or "").strip()
    return "" if v == "-" else v


def key_of(it):
    return (it.get("source", ""), norm(it.get("title")), norm(it.get("section")))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--k", type=int, default=10)
    ap.add_argument("--rerank", type=int, default=25)
    ap.add_argument("--bm25-k", type=int, default=50)
    ap.add_argument("--limit", type=int, default=100)
    ap.add_argument("--baseline", action="store_true")
    args = ap.parse_args()

    rows = []
    with EVAL.open(encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            r = json.loads(line)
            if r.get("anchors") and r.get("question"):
                rows.append(r)
    if args.limit:
        rows = rows[:args.limit]

    from hybrid import hybrid_search
    from retriever import get_kb

    t0 = time.time()
    get_kb()
    print("kb_loaded_s=%.1f n=%d" % (time.time() - t0, len(rows)), flush=True)

    def score(name, rerank):
        hit = 0
        rr = 0.0
        per = defaultdict(lambda: [0, 0])
        t1 = time.time()
        for i, row in enumerate(rows, 1):
            results, _info = hybrid_search(
                row["question"], top_k=args.k, per_doc_limit=2,
                rerank=rerank, bm25_k=args.bm25_k)
            ak = {(a.get("source", ""), norm(a.get("title")), norm(a.get("section")))
                  for a in row.get("anchors") or []}
            src = next(iter(ak))[0] if ak else "?"
            per[src][0] += 1
            rank = None
            for j, it in enumerate(results[:args.k], 1):
                if key_of(it) in ak:
                    rank = j
                    break
            if rank:
                hit += 1
                rr += 1.0 / rank
                per[src][1] += 1
            if i % 20 == 0:
                print("  %s %d/%d hit=%d" % (name, i, len(rows), hit), flush=True)
        n = len(rows)
        print(json.dumps({
            "system": name, "n": n, "k": args.k, "rerank": rerank,
            "bm25_k": args.bm25_k,
            "recall_any": round(hit / n, 4), "mrr": round(rr / n, 4),
            "per_source": {s: {"n": v[0], "recall": round(v[1] / v[0], 4)}
                           for s, v in sorted(per.items())},
            "sec_per_query": round((time.time() - t1) / n, 2),
        }, ensure_ascii=False), flush=True)

    if args.baseline:
        score("bm25", 0)
    score("hybrid_onnx", args.rerank)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
