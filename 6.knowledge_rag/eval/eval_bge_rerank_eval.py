# -*- coding: utf-8 -*-
"""bge-reranker-v2-m3 reranking of BM25 top-50 candidates -> top-10.

    OMP_NUM_THREADS=16 python eval_bge_rerank_eval.py \
        --cands bm25_top50.jsonl --model BAAI/bge-reranker-v2-m3
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from eval_bge_common import score, write_bundle  # noqa: E402


def load_cands(path: Path) -> list:
    out = []
    with path.open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                out.append(json.loads(line))
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cands", default=str(HERE / "bm25_top50.jsonl"))
    ap.add_argument("--model", default="BAAI/bge-reranker-v2-m3")
    ap.add_argument("--pool", type=int, default=50)
    ap.add_argument("--k", type=int, default=10)
    ap.add_argument("--max-length", type=int, default=512)
    ap.add_argument("--batch", type=int, default=32)
    ap.add_argument("--tag", default="bgem3_rr")
    ap.add_argument("--out", default=str(HERE / "retrieval_bgem3_rr_k10.json"))
    args = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")

    rows = load_cands(Path(args.cands))
    print("queries:", len(rows), flush=True)

    import torch
    torch.set_num_threads(16)
    from sentence_transformers import CrossEncoder
    t0 = time.time()
    model = CrossEncoder(args.model, device="cpu", max_length=args.max_length)
    print("model loaded", round(time.time() - t0, 1), "s", flush=True)

    details = []
    t0 = time.time()
    for i, rec in enumerate(rows, 1):
        cands = (rec.get("bm25") or [])[:args.pool]
        if not cands:
            details.append({"id": rec["id"], "anchor_keys": rec["anchor_keys"], "ranked": []})
            continue
        pairs = [(rec["question"], (it.get("text") or "")[:1500]) for it in cands]
        # length-bucket the 50 pairs so padding inside each batch is minimal
        by_len = sorted(range(len(pairs)), key=lambda j: len(pairs[j][1]))
        sc = model.predict([pairs[j] for j in by_len], batch_size=args.batch,
                           show_progress_bar=False)
        scores = [0.0] * len(pairs)
        for pos, j in enumerate(by_len):
            scores[j] = float(sc[pos])
        order = sorted(range(len(cands)), key=lambda j: -scores[j])
        ranked = [cands[j] for j in order]
        details.append({"id": rec["id"], "anchor_keys": rec["anchor_keys"], "ranked": ranked})
        if i % 10 == 0:
            rate = i / max(time.time() - t0, 1e-6)
            print("  %d/%d  %.2f q/s  ETA %.1f min" % (i, len(rows), rate,
                  (len(rows) - i) / max(rate, 1e-6) / 60), flush=True)

    summary, det = score(details, args.k, lambda d: d["ranked"][:args.k], args.tag)
    print(json.dumps(summary, ensure_ascii=False), flush=True)
    write_bundle(args.out, [summary], {args.tag: det})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
