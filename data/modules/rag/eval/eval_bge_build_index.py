# -*- coding: utf-8 -*-
"""Build the bge-m3 dense index over the kb_sag2 passages table (resumable).

Mirrors 6.knowledge_rag/build_vector_index.py: prefix = "{title} — {section}"
(<=256 chars), text <=2000 chars, fp16 vectors in sqlite. New sidecar file only.

    OMP_NUM_THREADS=16 python eval_bge_build_index.py [--model BAAI/bge-m3]
"""
from __future__ import annotations

import argparse
import os
import sqlite3
import sys
import time
from pathlib import Path

HOME = Path(os.path.expanduser("~"))
DB = Path(os.environ.get("KB_SAG2_DB", HOME / "plant_virus_db_pipeline" / "kb_sag2.sqlite"))
VEC_DB = Path(os.environ.get("KB_BGE_VEC_DB", HOME / "pvrag_baselines" / "bgem3_vec.sqlite"))
MODEL_DEFAULT = "BAAI/bge-m3"
PREFIX_MAX = 256
TEXT_MAX = 2000
MAX_TOKENS = 1024  # p100 token length of the corpus sample is 963


def context_text(title: str, section: str, text: str) -> str:
    prefix = (title or "").strip()
    if section:
        prefix += " — " + section.strip()
    prefix = prefix[:PREFIX_MAX]
    return prefix + ": " + (text or "")[:TEXT_MAX]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default=MODEL_DEFAULT)
    ap.add_argument("--batch", type=int, default=32)
    ap.add_argument("--commit-every", type=int, default=10)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--shard", type=int, default=0)
    ap.add_argument("--shards", type=int, default=1)
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")

    con = sqlite3.connect(str(DB))
    rows = con.execute("SELECT rowid, source, title, section, text FROM passages ORDER BY rowid").fetchall()
    con.close()
    if args.limit:
        rows = rows[:args.limit]
    total = len(rows)
    print("passages:", total, flush=True)

    if args.force and VEC_DB.exists():
        VEC_DB.unlink()
    VEC_DB.parent.mkdir(parents=True, exist_ok=True)
    vcon = sqlite3.connect(str(VEC_DB), timeout=180)
    vcon.execute("PRAGMA journal_mode=WAL")
    vcon.execute("PRAGMA busy_timeout=180000")
    vcon.execute("CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT)")
    vcon.execute("CREATE TABLE IF NOT EXISTS vectors(passage_rowid INTEGER PRIMARY KEY, vec BLOB)")
    built = vcon.execute("SELECT value FROM meta WHERE key='model'").fetchone()
    if built and built[0] != args.model:
        print("ERROR: index built with", built[0], flush=True)
        return 1
    if built is None:
        vcon.execute("INSERT OR IGNORE INTO meta(key,value) VALUES('model',?)", (args.model,))
    vcon.execute("INSERT OR REPLACE INTO meta(key,value) VALUES('prefix_max',?)", (str(PREFIX_MAX),))
    vcon.execute("INSERT OR REPLACE INTO meta(key,value) VALUES('text_max',?)", (str(TEXT_MAX),))
    vcon.commit()
    done = {r[0] for r in vcon.execute("SELECT passage_rowid FROM vectors")}
    todo = [r for r in rows if r[0] not in done]
    if args.shards > 1:
        todo = [r for r in todo if r[0] % args.shards == args.shard]
        print("shard %d/%d owns %d rows" % (args.shard, args.shards, len(todo)), flush=True)
    print("already embedded:", len(done), "to embed:", len(todo), flush=True)
    if not todo:
        vcon.close()
        print("index complete")
        return 0

    import torch
    torch.set_num_threads(int(os.environ.get("TORCH_THREADS", "16")))
    from sentence_transformers import SentenceTransformer
    t0 = time.time()
    model = SentenceTransformer(args.model, device="cpu")
    model.max_seq_length = MAX_TOKENS
    dim = model.get_sentence_embedding_dimension()
    vcon.execute("INSERT OR REPLACE INTO meta(key,value) VALUES('dim',?)", (str(dim),))
    vcon.commit()
    print("dim", dim, "loaded in", round(time.time() - t0, 1), "s", flush=True)

    # Length bucketing: pack similar-length passages into one batch so CPU
    # padding is minimal (random batches pad to the longest member).
    t0 = time.time()
    lens = []
    for i in range(0, len(todo), 512):
        chunk = todo[i:i + 512]
        texts = [context_text(r[2], r[3], r[4]) for r in chunk]
        ids = model.tokenizer(texts, add_special_tokens=True, truncation=True,
                              max_length=MAX_TOKENS)["input_ids"]
        lens.extend(len(x) for x in ids)
    order = sorted(range(len(todo)), key=lambda i: lens[i])
    todo = [todo[i] for i in order]
    lens = [lens[i] for i in order]
    print("bucketized %d passages in %.1fs, mean tokens %.0f"
          % (len(todo), time.time() - t0, sum(lens) / max(len(lens), 1)), flush=True)

    t0 = time.time()
    n_done = 0
    tok_done = 0
    buf = []
    for start in range(0, len(todo), args.batch):
        chunk = todo[start:start + args.batch]
        texts = [context_text(r[2], r[3], r[4]) for r in chunk]
        vecs = model.encode(texts, batch_size=args.batch, normalize_embeddings=True,
                            show_progress_bar=False)
        buf.extend((r[0], vecs[i].astype("float16").tobytes()) for i, r in enumerate(chunk))
        n_done += len(chunk)
        tok_done += sum(lens[start:start + len(chunk)])
        if start // args.batch % args.commit_every == args.commit_every - 1 or n_done == len(todo):
            vcon.executemany("INSERT OR REPLACE INTO vectors(passage_rowid, vec) VALUES(?,?)", buf)
            vcon.commit()
            buf.clear()
        if n_done % 1000 < args.batch:
            el = max(time.time() - t0, 1e-6)
            rate = n_done / el
            eta = (len(todo) - n_done) / max(rate, 1e-6) / 3600
            print("  %d/%d  %.1f txt/s  %.0f tok/s  ETA %.2f h"
                  % (n_done, len(todo), rate, tok_done / el, eta), flush=True)
    vcon.close()
    print("DONE in", round((time.time() - t0) / 60, 1), "min", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
