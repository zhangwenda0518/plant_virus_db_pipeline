"""Dense vector search over kb_vec.sqlite (companion of kb_sag2.sqlite)."""

from __future__ import annotations

import os
import sqlite3
import threading
import numpy as np
from pathlib import Path

DB = Path(os.environ.get("KB_SAG2_DB", "D:/acdrun/kb_sag2.sqlite"))
VEC_DB = Path(os.environ.get("KB_VEC_DB", "D:/acdrun/kb_vec.sqlite"))

_lock = threading.Lock()
_state = None
_model = None

def _load() -> dict:
    """Load model id, vectors and passage metadata once (thread-safe)."""
    global _state
    with _lock:
        if _state is not None:
            return _state
        vcon = sqlite3.connect(VEC_DB)
        model_id = vcon.execute("SELECT value FROM meta WHERE key='model'").fetchone()
        dim = vcon.execute("SELECT value FROM meta WHERE key='dim'").fetchone()
        vcon.close()
        model_id = model_id[0] if model_id else ""
        dim = int(dim[0]) if dim else 0
        if not model_id or not dim:
            raise RuntimeError("vector index missing/empty: %s" % VEC_DB)
        con = sqlite3.connect(DB)
        rows = con.execute(
            "SELECT rowid, source, title, section, text FROM passages ORDER BY rowid"
        ).fetchall()
        con.close()
        vcon = sqlite3.connect(VEC_DB)
        vrows = vcon.execute(
            "SELECT passage_rowid, vec FROM vectors ORDER BY passage_rowid").fetchall()
        vcon.close()
        rowids = np.array([r[0] for r in vrows], dtype=np.int64)
        mat = np.frombuffer(b"".join(r[1] for r in vrows), dtype=np.float16
                            ).reshape(len(vrows), dim).astype(np.float32)
        norms = np.linalg.norm(mat, axis=1, keepdims=True)
        norms[norms == 0] = 1.0
        mat /= norms
        meta = {r[0]: {"source": r[1], "title": r[2], "section": r[3] or "",
                       "text": r[4] or ""} for r in rows}
        _state = {"model_id": model_id, "dim": dim, "mat": mat,
                  "rowids": rowids, "meta": meta}
        return _state


def _get_model(model_id: str):
    from sentence_transformers import SentenceTransformer
    return SentenceTransformer(model_id, device="cpu")


def dense_search(query: str, top_k: int = 20) -> list:
    """Return [{rowid, source, title, section, text, score}] by cosine."""
    global _model
    st = _load()
    if _model is None:
        with _lock:
            if _model is None:
                _model = _get_model(st["model_id"])
    qv = _model.encode([query], normalize_embeddings=True)[0].astype(np.float32)
    scores = st["mat"] @ qv
    order = np.argsort(-scores)[:top_k]
    out = []
    for i in order:
        rid = int(st["rowids"][i])
        m = st["meta"].get(rid)
        if m is None:
            continue
        out.append({"rowid": rid, "source": m["source"], "title": m["title"],
                    "section": m["section"], "text": m["text"],
                    "score": float(scores[i])})
    return out


def ensure_loaded() -> bool:
    """Preload index + model; returns True when ready."""
    global _model
    st = _load()
    if _model is None:
        with _lock:
            if _model is None:
                _model = _get_model(st["model_id"])
    return True
