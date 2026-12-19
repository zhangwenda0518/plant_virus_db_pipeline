# -*- coding: utf-8 -*-
"""Build a dense vector index over the whole knowledge base.

Embeds every passage with a contextual prefix ("{title} — {section}: {text}") —
the zero-LLM-cost variant of Anthropic contextual retrieval — and stores float16
vectors in a SQLite sidecar (kb_vec.sqlite), one row per passage. Supports
resume and model fingerprinting: the index records which model built it and is
rebuilt automatically when the model changes.

    python src/knowledge/rag/build_vector_index.py [--model BAAI/bge-m3] [--force]
"""
from __future__ import annotations

import argparse
import os
import sqlite3
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent.parent
DB = Path(os.environ.get("KB_SAG2_DB", "D:/acdrun/kb_sag2.sqlite"))
VEC_DB = Path(os.environ.get("KB_VEC_DB", "D:/acdrun/kb_vec.sqlite"))
MODEL_DEFAULT = "BAAI/bge-m3"
PREFIX_MAX = 256   # chars of title/section prefix used as embedding context
TEXT_MAX = 2000    # chars of passage text fed to the encoder
BATCH = 64
REPORT_EVERY = 2000


def context_text(title: str, section: str, text: str) -> str:
    prefix = (title or "").strip()
    if section:
        prefix += " — " + section.strip()
    prefix = prefix[:PREFIX_MAX]
    return prefix + ": " + (text or "")[:TEXT_MAX]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default=MODEL_DEFAULT)
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--limit", type=int, default=0, help="embed only first N passages (test)")
    args = ap.parse_args()
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

    from sentence_transformers import SentenceTransformer

    con = sqlite3.connect(DB)
    rows = con.execute(
        "SELECT rowid, source, title, section, text FROM passages ORDER BY rowid"
    ).fetchall()
    con.close()
    if args.limit:
        rows = rows[:args.limit]
    total = len(rows)
    print("passages:", total, flush=True)

    VEC_DB.parent.mkdir(parents=True, exist_ok=True)
    if VEC_DB.exists() and args.force:
        VEC_DB.unlink()

    vcon = sqlite3.connect(VEC_DB)
    vcon.execute("CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT)")
    vcon.execute("""CREATE TABLE IF NOT EXISTS vectors(
        passage_rowid INTEGER PRIMARY KEY, vec BLOB)""")
    built = vcon.execute("SELECT value FROM meta WHERE key='model'").fetchone()
    done = {r[0] for r in vcon.execute("SELECT passage_rowid FROM vectors")}
    if built and built[0] != args.model and not args.force:
        vcon.close()
        print("index was built with", built[0], "- delete it or pass --force")
        return 1
    if built is None:
        vcon.execute("INSERT INTO meta(key,value) VALUES('model',?)", (args.model,))
        vcon.commit()
    print("already embedded:", len(done), flush=True)

    todo = [(r[0], r) for r in rows if r[0] not in done]
    print("to embed:", len(todo), flush=True)
    if not todo:
        vcon.close()
        print("index complete")
        return 0

    model = SentenceTransformer(args.model, device="cpu")
    dim = model.get_sentence_embedding_dimension()
    vcon.execute("INSERT OR REPLACE INTO meta(key,value) VALUES('dim',?)", (str(dim),))
    vcon.commit()

    t0 = time.time()
    n_done = 0
    for start in range(0, len(todo), BATCH):
        chunk = todo[start:start + BATCH]
        texts = [context_text(r[1][2], r[1][3], r[1][4]) for r in chunk]
        vecs = model.encode(texts, batch_size=min(BATCH, 32), normalize_embeddings=True)
        vcon.executemany(
            "INSERT OR REPLACE INTO vectors(passage_rowid, vec) VALUES(?,?)",
            [(r[0], vecs[i].astype("float16").tobytes()) for i, r in enumerate(chunk)])
        vcon.commit()
        n_done += len(chunk)
        if n_done % REPORT_EVERY < BATCH:
            rate = n_done / max(time.time() - t0, 1e-6)
            eta = (len(todo) - n_done) / max(rate, 1e-6) / 60
            print("  %d/%d  %.0f/s  ETA %.1f min" % (n_done, len(todo), rate, eta), flush=True)
    vcon.close()
    print("done in", round((time.time() - t0) / 60, 1), "min", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
