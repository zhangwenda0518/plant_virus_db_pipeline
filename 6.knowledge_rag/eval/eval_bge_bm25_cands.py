# -*- coding: utf-8 -*-
"""Cache BM25 top-50 candidates for the reranker baseline.

Uses the same PlantVirusKnowledgeBase as the existing eval pipeline.

    OMP_NUM_THREADS=16 python eval_bge_bm25_cands.py
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
HOME = Path(os.path.expanduser("~"))
KB_DIR = Path(os.environ.get("KB_RAG_DIR", HOME / "plant_virus_db_pipeline" / "6.knowledge_rag"))
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(KB_DIR))
from eval_bge_common import apply_doc_cap, anchor_keys, load_rows, score  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--questions", default=str(HERE / "eval_dataset_v1.jsonl"))
    ap.add_argument("--top", type=int, default=50)
    ap.add_argument("--out", default=str(HERE / "bm25_top50.jsonl"))
    args = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    rows = load_rows(args.questions)
    print("questions:", len(rows), flush=True)

    from retriever import PlantVirusKnowledgeBase
    kb = PlantVirusKnowledgeBase()
    kb.load_all()
    print("kb stats:", kb.stats(), flush=True)

    details = []
    t0 = time.time()
    with Path(args.out).open("w", encoding="utf-8") as f:
        for i, row in enumerate(rows, 1):
            hits = kb.search(row["question"], top_k=args.top, per_doc_limit=args.top)
            rec = {"id": row["id"], "question": row["question"],
                   "anchor_keys": sorted(anchor_keys(row)), "bm25": hits}
            details.append(rec)
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            if i % 25 == 0:
                print("  %d/%d  %.1fs" % (i, len(rows), time.time() - t0), flush=True)
    print("cached in", round(time.time() - t0, 1), "s ->", args.out, flush=True)

    for name, pick in (
        ("bm25_cap2_top10_sanity", lambda d: apply_doc_cap(d["bm25"], 10)),
        ("bm25_nocap_top10_sanity", lambda d: d["bm25"][:10]),
    ):
        summary, _ = score(details, 10, pick, name)
        print(json.dumps(summary, ensure_ascii=False), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
