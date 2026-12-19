# -*- coding: utf-8 -*-
"""Diagnostics: token-length percentiles + bge-m3 CPU encode throughput."""
from __future__ import annotations

import os
import sqlite3
import sys
import time
from pathlib import Path

import numpy as np

HOME = Path(os.path.expanduser("~"))
DB = Path(os.environ.get("KB_SAG2_DB", HOME / "plant_virus_db_pipeline" / "kb_sag2.sqlite"))
MODEL = os.environ.get("BGE_MODEL_DIR", str(HOME / "pvrag_baselines" / "models" / "bge-m3"))
PREFIX_MAX = 256
TEXT_MAX = 2000


def context_text(title, section, text):
    prefix = (title or "").strip()
    if section:
        prefix += " — " + section.strip()
    return prefix[:PREFIX_MAX] + ": " + (text or "")[:TEXT_MAX]


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    con = sqlite3.connect(str(DB))
    rows = con.execute("SELECT title, section, text FROM passages ORDER BY rowid").fetchall()
    con.close()
    rng = np.random.default_rng(0)
    idx = rng.choice(len(rows), size=min(3000, len(rows)), replace=False)
    sample = [context_text(rows[i][0], rows[i][1], rows[i][2]) for i in idx]

    from transformers import AutoTokenizer
    tok = AutoTokenizer.from_pretrained(MODEL)
    t0 = time.time()
    lens = np.array([len(x) for x in tok(sample, add_special_tokens=True)["input_ids"]])
    print("tokenize 3000 in", round(time.time() - t0, 1), "s")
    for q in (50, 75, 90, 95, 97, 99, 99.5, 100):
        print("  p%-4s %d" % (q, np.percentile(lens, q)))
    print("  mean %.0f  chars mean %.0f" % (lens.mean(), np.mean([len(s) for s in sample])))
    for cap in (512, 768, 1024, 1536, 2048):
        print("  <=%-5d %.1f%%" % (cap, 100.0 * (lens <= cap).mean()))

    import torch
    torch.set_num_threads(16)
    from sentence_transformers import SentenceTransformer
    t0 = time.time()
    model = SentenceTransformer(MODEL, device="cpu")
    print("model load", round(time.time() - t0, 1), "s")

    batches = []
    order = np.argsort(lens)[::-1]
    longest = [sample[i] for i in order[:32]]
    median = [sample[i] for i in np.argsort(np.abs(lens - np.median(lens)))[:32]]
    batches = [("longest32", longest), ("median32", median)]
    for name, texts in batches:
        for cap in (512, 1024, 1536):
            model.max_seq_length = cap
            t0 = time.time()
            model.encode(texts[:8], batch_size=8, normalize_embeddings=True, show_progress_bar=False)
            dt = time.time() - t0
            tl = int(np.sum([len(x) for x in tok(texts[:8], add_special_tokens=True,
                                                truncation=True, max_length=cap)["input_ids"]]))
            print("%s cap=%d: 8 texts in %.2fs -> %.2f txt/s, %.0f tok/s"
                  % (name, cap, dt, 8 / dt, tl / dt))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
