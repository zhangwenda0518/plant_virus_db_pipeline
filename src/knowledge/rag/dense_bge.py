# -*- coding: utf-8 -*-
"""Production dense leg: bge-m3 vectors over the whole KB (fp16 sqlite sidecar).

Loads once (matrix + passage metadata + query encoder) and answers cosine
queries. Rebuilt by eval_bge_build_index.py (130,454 passages, dim 1024).

    from dense_bge import search
    hits = search("TYLCV host range", top_k=25)
"""
from __future__ import annotations

import os
import sqlite3
import threading
from pathlib import Path

import numpy as np

DB = Path(os.environ.get("KB_SAG2_DB",
                         str(Path.home() / "plant_virus_db_pipeline/kb_sag2.sqlite")))
VEC_DB = Path(os.environ.get("KB_BGE_VEC_DB",
                             "/tmp/bgem3_vec.sqlite"))
MODEL_DIR = os.environ.get("KB_BGE_MODEL_DIR", "/tmp/bge_m3")
_lock = threading.Lock()
_state = None
_model = None


def _load() -> dict:
    global _state
    with _lock:
        if _state is not None:
            return _state
        vcon = sqlite3.connect(str(VEC_DB))
        model_id = vcon.execute("SELECT value FROM meta WHERE key='model'").fetchone()[0]
        dim = int(vcon.execute("SELECT value FROM meta WHERE key='dim'").fetchone()[0])
        vrows = vcon.execute(
            "SELECT passage_rowid, vec FROM vectors ORDER BY passage_rowid").fetchall()
        vcon.close()
        rowids = np.array([r[0] for r in vrows], dtype=np.int64)
        mat = np.frombuffer(b"".join(r[1] for r in vrows), dtype=np.float16)
        mat = mat.reshape(len(vrows), dim).astype(np.float32)
        norms = np.linalg.norm(mat, axis=1, keepdims=True)
        norms[norms == 0] = 1.0
        mat /= norms

        con = sqlite3.connect(str(DB))
        meta = {}
        for rid, src, ttl, sec, txt in con.execute(
                "SELECT rowid, source, title, section, text FROM passages"):
            meta[rid] = {"source": src, "title": ttl, "section": sec or "",
                         "text": (txt or "")[:1800]}
        con.close()

        _state = {"model_id": model_id, "dim": dim, "mat": mat,
                  "rowids": rowids, "meta": meta}
        return _state


def _get_model():
    global _model
    if _model is None:
        from sentence_transformers import SentenceTransformer
        _model = SentenceTransformer(MODEL_DIR, device="cpu")
    return _model


def search(query: str, top_k: int = 25) -> list:
    st = _load()
    model = _get_model()
    qv = model.encode([query], normalize_embeddings=True)[0].astype(np.float32)
    scores = st["mat"] @ qv
    order = np.argsort(-scores)[:top_k]
    out = []
    for i in order:
        rid = int(st["rowids"][i])
        m = st["meta"].get(rid)
        if m is None:
            continue
        out.append({"rowid": rid, "source": m["source"], "title": m["title"],
                    "section": m["section"], "text": m["text"][:1800],
                    "score": float(scores[i])})
    return out


def warm() -> bool:
    _load()
    _get_model()
    return True
