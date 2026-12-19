# -*- coding: utf-8 -*-
"""Benchmark bge-m3 CPU throughput at different batch sizes / caps."""
from __future__ import annotations

import os
import sqlite3
import sys
import time
from pathlib import Path

import numpy as np

HOME = Path(os.path.expanduser("~"))
DB = HOME / "plant_virus_db_pipeline" / "kb_sag2.sqlite"
MODEL = str(HOME / "pvrag_baselines" / "models" / "bge-m3")
PREFIX_MAX, TEXT_MAX = 256, 2000


def ctx(t, s, x):
    p = (t or "").strip()
    if s:
        p += " — " + s.strip()
    return p[:PREFIX_MAX] + ": " + (x or "")[:TEXT_MAX]


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    con = sqlite3.connect(str(DB))
    rows = con.execute("SELECT title, section, text FROM passages ORDER BY rowid LIMIT 4000").fetchall()
    con.close()
    texts = [ctx(*r) for r in rows]
    from transformers import AutoTokenizer
    tok = AutoTokenizer.from_pretrained(MODEL)
    lens = np.array([len(x) for x in tok(texts, add_special_tokens=True)["input_ids"]])
    order = np.argsort(lens)
    buckets = {
        "short": [texts[i] for i in order[:32]],
        "median": [texts[i] for i in order[len(order) // 2 - 16:len(order) // 2 + 16]],
        "long": [texts[i] for i in order[-32:]],
    }
    import torch
    torch.set_num_threads(16)
    from sentence_transformers import SentenceTransformer
    model = SentenceTransformer(MODEL, device="cpu")
    model.max_seq_length = 1024
    for name, ts in buckets.items():
        for bs in (16, 32, 64):
            model.encode(ts[:bs], batch_size=bs, normalize_embeddings=True)  # warm
            t0 = time.time()
            model.encode(ts[:bs], batch_size=bs, normalize_embeddings=True)
            dt = time.time() - t0
            tl = int(np.sum([len(x) for x in tok(ts[:bs], add_special_tokens=True,
                                                truncation=True, max_length=1024)["input_ids"]]))
            print("%-7s bs=%-2d %2d texts %.2fs -> %.2f txt/s %.0f tok/s"
                  % (name, bs, len(ts[:bs]), dt, len(ts[:bs]) / dt, tl / dt), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
