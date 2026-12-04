# -*- coding: utf-8 -*-
"""Evaluate plain bge-m3 dense retrieval (cosine top-10) on eval_dataset_v1.

Reads the fp16 sidecar built by eval_bge_build_index.py, encodes the 596 raw
queries (no prefix), and writes the harness-schema JSON.

    OMP_NUM_THREADS=16 python eval_bge_dense_eval.py
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from eval_bge_common import apply_doc_cap, anchor_keys, load_rows, score, write_bundle  # noqa: E402

HOME = Path(os.path.expanduser("~"))
DB = Path(os.environ.get("KB_SAG2_DB", HOME / "plant_virus_db_pipeline" / "kb_sag2.sqlite"))
VEC_DB = Path(os.environ.get("KB_BGE_VEC_DB", HOME / "pvrag_baselines" / "bgem3_vec.sqlite"))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--questions", default=str(HERE / "eval_dataset_v1.jsonl"))
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--k", type=int, default=10)
    ap.add_argument("--pool", type=int, default=100, help="rank depth used before doc-cap")
    ap.add_argument("--out", default=str(HERE / "retrieval_bgem3_k10.json"))
    ap.add_argument("--tag", default="bgem3_dense")
    ap.add_argument("--model", default=None, help="local model dir override")
    ap.add_argument("--batch", type=int, default=16)
    args = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")

    rows = load_rows(args.questions, args.limit)
    print("questions:", len(rows), flush=True)

    vcon = sqlite3.connect(str(VEC_DB))
    model_id = vcon.execute("SELECT value FROM meta WHERE key='model'").fetchone()[0]
    dim = int(vcon.execute("SELECT value FROM meta WHERE key='dim'").fetchone()[0])
    vrows = vcon.execute("SELECT passage_rowid, vec FROM vectors ORDER BY passage_rowid").fetchall()
    vcon.close()
    print("vectors:", len(vrows), "dim:", dim, "model:", model_id, flush=True)

    rowids = np.array([r[0] for r in vrows], dtype=np.int64)
    mat = np.frombuffer(b"".join(r[1] for r in vrows), dtype=np.float16)
    mat = mat.reshape(len(vrows), dim).astype(np.float32)
    norms = np.linalg.norm(mat, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    mat /= norms
    print("matrix", mat.shape, round(mat.nbytes / 1e9, 2), "GB", flush=True)

    con = sqlite3.connect(str(DB))
    meta = {r[0]: (r[1], r[2], r[3] or "") for r in con.execute(
        "SELECT rowid, source, title, section FROM passages")}
    con.close()

    import torch
    torch.set_num_threads(16)
    from sentence_transformers import SentenceTransformer
    model = SentenceTransformer(args.model or model_id, device="cpu")
    qs = [r["question"] for r in rows]
    t0 = time.time()
    qv = model.encode(qs, batch_size=args.batch, normalize_embeddings=True,
                      show_progress_bar=False)
    print("query encode", round(time.time() - t0, 1), "s", flush=True)

    details = []
    for row, vec in zip(rows, qv):
        scores = mat @ vec.astype(np.float32)
        top = np.argsort(-scores)[:max(args.pool, args.k)]
        ranked = []
        for i in top:
            rid = int(rowids[i])
            s, t, sec = meta.get(rid, ("", "", ""))
            ranked.append({"source": s, "title": t, "section": sec,
                           "score": float(scores[i])})
        details.append({"id": row["id"], "anchor_keys": sorted(anchor_keys(row)),
                        "ranked": ranked})
    print("scored", len(details), flush=True)

    summaries, all_details = [], {}
    for name, pick in (
        (args.tag, lambda d: apply_doc_cap(d["ranked"], args.k)),
        (args.tag + "_nocap", lambda d: d["ranked"][:args.k]),
    ):
        summary, det = score(details, args.k, pick, name)
        summaries.append(summary)
        all_details[name] = det
        print(json.dumps(summary, ensure_ascii=False), flush=True)
    write_bundle(args.out, summaries, all_details)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
