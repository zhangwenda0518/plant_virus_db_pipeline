# -*- coding: utf-8 -*-
"""Production hybrid retrieval: BM25 + dense vectors + RRF + cross-encoder rerank.

Legs run against the same passage store (kb_sag2.sqlite). The BM25 leg reuses
PlantVirusKnowledgeBase.search (entity boosts included); the dense leg uses the
kb_vec.sqlite index; fusion is reciprocal rank fusion; an optional ms-marco
MiniLM cross-encoder reranks the fused top-N (354 pairs/s on CPU).

    from hybrid import hybrid_search
    hits = hybrid_search("How is TYLCV spread?", top_k=8, rerank=30)
"""
from __future__ import annotations

import os
import re
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent.parent
sys.path.insert(0, str(ROOT / "src/knowledge/rag"))

_kb = None
_kb_lock = threading.Lock()
_rrf_lock = threading.Lock()

RERANK_MODEL = os.environ.get(
    "KNOWLEDGE_RERANK_MODEL", "cross-encoder/ms-marco-MiniLM-L-6-v2")
# "onnx" = local int8 export (no torch, ~150 MB); "auto" tries ONNX first and
# falls back to sentence-transformers when the artifact is not there.
RERANK_BACKEND = os.environ.get("KNOWLEDGE_RERANK_BACKEND", "auto")
# Passage chars fed to the cross-encoder. 39.106 has 2 vCPUs: 1500 chars costs
# ~8 s for 30 pairs, 900 chars ~3 s — same ranking signal at half the budget.
RERANK_CHARS = int(os.environ.get("KNOWLEDGE_RERANK_CHARS", "1500"))
_ce = None
_ce_lock = threading.Lock()
_onnx_failed = False


def _get_kb():
    """Reuse the same KB singleton as api_server (retriever.get_kb) so the
    130k-passage index is loaded once, not once per module.

    The retriever import happens *outside* the lock: importing while holding a
    threading.Lock can deadlock against another thread's module import (this
    killed the service once — all threads parked on futex).
    """
    global _kb
    if _kb is not None:
        return _kb
    from retriever import get_kb
    with _kb_lock:
        if _kb is None:
            _kb = get_kb()
        return _kb


def _get_ce():
    global _ce, _onnx_failed
    if _ce is not None:
        return _ce
    if RERANK_BACKEND in ("onnx", "auto") and not _onnx_failed:
        try:
            from onnx_rerank import OnnxCrossEncoder
            with _ce_lock:
                if _ce is None:
                    _ce = OnnxCrossEncoder(RERANK_MODEL)
            return _ce
        except Exception as e:  # noqa: BLE001
            if RERANK_BACKEND == "onnx":
                raise
            _onnx_failed = True
            print("onnx reranker unavailable: %s" % str(e)[:160], flush=True)
    from sentence_transformers import CrossEncoder
    with _ce_lock:
        if _ce is None:
            _ce = CrossEncoder(RERANK_MODEL, device="cpu")
        return _ce


def norm(v: str) -> str:
    v = (v or "").strip()
    return "" if v == "-" else v


def key_of(it: dict) -> tuple:
    return (it.get("source", ""), norm(it.get("title")), norm(it.get("section")))


def rrf_fuse(list_a: list, list_b: list, k_rrf: int = 60, cap: int = 100) -> list:
    scores = {}
    items = {}
    for rank, it in enumerate(list_a[:cap], 1):
        k = key_of(it)
        scores[k] = scores.get(k, 0.0) + 1.0 / (k_rrf + rank)
        items[k] = it
    for rank, it in enumerate(list_b[:cap], 1):
        k = key_of(it)
        scores[k] = scores.get(k, 0.0) + 1.0 / (k_rrf + rank)
        items[k] = it
    ranked = sorted(scores.items(), key=lambda kv: -kv[1])
    return [items[k] for k, _ in ranked]


def rerank_passages(query: str, cands: list, top_n: int = 30, max_chars: int | None = None) -> list:
    """Cross-encode the fused candidates; keep the tail in fused order."""
    if not cands or top_n <= 0:
        return cands
    max_chars = RERANK_CHARS if max_chars is None else max_chars
    head = cands[:top_n]
    pairs = [(query, (it.get("text") or "")[:max_chars]) for it in head]
    with _rrf_lock:
        scores = _get_ce().predict(pairs)
    order = sorted(range(len(head)), key=lambda i: -scores[i])
    return [head[i] for i in order] + cands[top_n:]


def apply_doc_cap(ranked: list, top_k: int, cap_per_doc: int = 2,
                  struct_bonus: int = 0) -> list:
    """Diversity-first per-doc cap. When the pool is doc-poor (narrow queries
    whose candidates collapse onto 1-2 documents), the cap would starve the
    context below top_k; top up with overflow passages instead.

    `struct_bonus` raises the cap for DPV/ICTV entries only: their docs are one
    virus/family with 31-70 sections, whereas a CountryRegs "document" is a
    country file holding many unrelated notifications (a higher cap there mixes
    notifications and was measured to hurt).
    """
    seen = {}
    out = []
    rest = []
    for it in ranked:
        k = (it.get("source", ""), it.get("title", ""))
        c = seen.get(k, 0)
        cap = cap_per_doc + (struct_bonus if it.get("source") in STRUCT_SOURCES else 0)
        if c < cap:
            seen[k] = c + 1
            out.append(it)
        else:
            rest.append(it)
        if len(out) >= top_k:
            break
    if len(out) < top_k:
        out.extend(rest[: top_k - len(out)])
    return out[:top_k]


def expand_query_for_dense(query: str) -> str:
    """Append acronym expansions so the dense leg sees what BM25 sees.

    BM25 has a built-in acronym boost; a bare "TYLCV" is noise to the
    embedding model, so spell it out before embedding.
    """
    try:
        kb = _get_kb()
    except Exception:
        return query
    extra = []
    for w in re.findall(r"[A-Za-z][A-Za-z0-9-]{1,15}", query):
        t = kb._acronym.get(w.upper())
        if t and (w.isupper() or any(c.isupper() for c in w)) and t not in extra:
            extra.append(t)
    return query + (" " + " ".join(extra) if extra else "")


FUSION_ENABLED = os.environ.get("KNOWLEDGE_FUSION", "1") not in ("0", "false")
FUSION_WA = float(os.environ.get("KNOWLEDGE_FUSION_WA", "0.5"))
FUSION_DEPTH = int(os.environ.get("KNOWLEDGE_FUSION_DEPTH", "25"))
STRUCT_SOURCES = {"DPV", "ICTV"}
STRUCT_EXPAND = int(os.environ.get("KNOWLEDGE_STRUCT_EXPAND", "0"))
STRUCT_LOOKUP = int(os.environ.get("KNOWLEDGE_STRUCT_LOOKUP", "0"))
STRUCT_CAP_BONUS = int(os.environ.get("KNOWLEDGE_STRUCT_CAP_BONUS", "1"))


def _struct_lookup(query: str, results: list, top_n: int = 2) -> list:
    """Add the best-matching *other* sections of the structured entry already hit.

    Failure mode this fixes: the right entry is retrieved but the per-doc cap
    keeps a wrong section (JGMV's Notes instead of Relationships), so the answer
    paragraph never reaches the generator. Only entries already present in
    `results` are expanded, so a mis-resolved entity cannot inject a new doc.
    """
    if not results:
        return results
    try:
        from retriever import _tokens
        kb = _get_kb()
        tf_list, dl_list, idf = kb._tf, kb._dl, kb._idf
        order = getattr(kb, "_doc_passage_idx", None) or {}
        if not order:
            return results
        q_tokens = set(_tokens(query))
        if not q_tokens:
            return results
        have = {it.get("pid") for it in results}
        # Pick the entry the question actually names, not merely the top-ranked
        # structured hit: for "host range of Pyrstoviridae", other families'
        # "Host range" sections outrank Pyrstoviridae, and expanding the wrong
        # entry buried the Summary passage that holds the answer.
        qn = " ".join(_tokens(query))
        did = pos = None
        for i, it in enumerate(results[:6]):
            if it.get("source") not in STRUCT_SOURCES or it.get("doc_id") is None:
                continue
            tn = _tokens(it.get("title") or "")
            head = tn[0] if tn else ""
            named = (len(head) >= 7 and head in qn) or (len(tn) >= 2 and " ".join(tn) in qn)
            if not named:
                # acronym-named questions ("JGMV ...") point at the same entry
                acr = getattr(kb, "_acronym", {}) or {}
                ttl = (it.get("title") or "").lower()
                for w in re.findall(r"[A-Za-z][A-Za-z0-9-]{1,11}", query):
                    if (w.isupper() or sum(c.isupper() for c in w) >= 2) and acr.get(w.upper()) == ttl:
                        named = True
                        break
            if named:
                did, pos = it.get("doc_id"), i
                break
        if did is None:
            return results
        k1, b = 1.5, 0.75
        inv_avg = 1.0 / (kb._avgdl or 1.0)
        scored = []
        for pid in order.get(did, []):
            if pid in have:
                continue
            tf = tf_list[pid]
            s = 0.0
            for t in q_tokens:
                f = tf.get(t)
                if f:
                    s += idf.get(t, 0.0) * f * (k1 + 1) / (
                        f + k1 * (1 - b + b * dl_list[pid] * inv_avg))
            if s > 0:
                scored.append((s, pid))
        if not scored:
            return results
        scored.sort(reverse=True)
        extra, seen_sec = [], set()
        for _, pid in scored:
            p = kb._passages[pid]
            sec = (p.get("section") or "").strip().lower()
            if sec in seen_sec:
                continue
            seen_sec.add(sec)
            extra.append({"title": p["title"], "source": p["source"],
                          "section": p.get("section", ""), "text": p["text"][:1800],
                          "fields": kb._fields[p["doc_id"]], "score": 0,
                          "coverage": 0, "doc_id": p["doc_id"], "pid": pid,
                          "in_doc_lookup": True})
            if len(extra) >= top_n:
                break
        if not extra:
            return results
        return results[: pos + 1] + extra + results[pos + 1:]
    except Exception as e:  # noqa: BLE001
        if os.environ.get("KNOWLEDGE_DEBUG"):
            print("struct_lookup failed:", repr(e), flush=True)
        return results


def _expand_struct_impl(results: list, budget: int = 1600, max_sections: int = 4) -> list:
    """Stitch the neighbouring sections of a DPV/ICTV entry onto each hit.

    A DPV entry averages 31 passages and an ICTV entry 70, so per_doc_limit=2
    can hide the section that actually carries the fact (measured: the JGMV
    "Relationships" and Pyrstoviridae "Summary" passages are both in the KB
    yet absent from the top-9 context). Sections are merged in document order
    and the hit stays first inside the merged text, so citations remain valid.
    """
    if not results:
        return results
    kb = _get_kb()
    order = getattr(kb, "_doc_passage_idx", None) or {}
    passages = getattr(kb, "_passages", [])
    used = set()
    out = []
    for it in results:
        if it.get("source") not in STRUCT_SOURCES or not order:
            out.append(it)
            continue
        did, pid = it.get("doc_id"), it.get("pid")
        seq = order.get(did) or []
        if did is None or pid is None or pid not in seq:
            out.append(it)
            continue
        pos = seq.index(pid)
        picks = [pos] + [p for p in (pos + 1, pos + 2, pos - 1) if 0 <= p < len(seq)]
        parts, size = [], 0
        # always keep the hit itself; neighbours only if they fit the budget
        for n, pi in enumerate(picks):
            key = (did, seq[pi])
            if key in used:
                continue
            p = passages[seq[pi]]
            sec = (p.get("section") or "").strip()
            piece = (f"## {sec}\n" if sec else "") + (p.get("text") or "")
            if parts and size + len(piece) > budget:
                continue
            used.add(key)
            parts.append(piece)
            size += len(piece) + 2
            if len(parts) >= max_sections:
                break
        if len(parts) <= 1:
            out.append(it)
            continue
        merged = dict(it)
        merged["text"] = "\n\n".join(parts)
        merged["expanded"] = len(parts)
        out.append(merged)
    return out


def _rrf_fuse(list_a: list, list_b: list) -> list:
    """RRF over rank positions; keys are (source, title, section) strings."""
    scores = {}
    for rank, it in enumerate(list_a, 1):
        k = key_of(it)
        scores[k] = scores.get(k, 0.0) + FUSION_WA / (60 + rank)
    for rank, it in enumerate(list_b, 1):
        k = key_of(it)
        scores[k] = scores.get(k, 0.0) + (1 - FUSION_WA) / (60 + rank)
    ranked = sorted(scores.items(), key=lambda kv: -kv[1])
    out = []
    for k, _ in ranked:
        it = None
        for lst in (list_a, list_b):
            for cand in lst:
                if key_of(cand) == k:
                    it = cand
                    break
            if it:
                break
        if it:
            out.append(it)
    return out


def hybrid_search(query: str, top_k: int = 12, per_doc_limit: int = 2,
                  rerank: int = 0, bm25_k: int = 50, dense_k: int = 25,
                  dense_extra: bool = False, expand_struct: int | None = None,
                  struct_lookup: int | None = None) -> tuple:
    """Production retrieval (2026-11-23 config).

    Default = RRF fusion of BM25 + bge-m3 dense (official eval R@10 0.9648),
    no rerank (bge rerank on the fused list measured harmful, 0.8238; ms-marco
    rerank on BM25-only reached 0.9060).  Falls back to plain BM25 when the
    dense leg is unavailable.  Set KNOWLEDGE_FUSION=0 for BM25-only.

    Returns (results, info). Each result mirrors kb.search item shape.
    """
    info = {"legs": {}}
    kb = _get_kb()
    bm25 = kb.search(query, top_k=bm25_k, per_doc_limit=bm25_k) or []
    info["legs"]["bm25"] = len(bm25)
    pool = list(bm25)
    if FUSION_ENABLED:
        dense = []
        try:
            import dense_bge
            dense_bge.warm()
            dense = dense_bge.search(query, top_k=dense_k)
            info["legs"]["dense"] = len(dense)
        except Exception as e:  # noqa: BLE001
            info["legs"]["dense_error"] = str(e)[:120]
        if dense:
            pool = _rrf_fuse(bm25, dense)
            info["legs"]["fusion"] = "rrf(%.2f)" % FUSION_WA
    if rerank and pool:
        pool = rerank_passages(query, pool, top_n=rerank)
        info["legs"]["rerank"] = rerank
    results = apply_doc_cap(pool, top_k, per_doc_limit, STRUCT_CAP_BONUS)
    lookup = STRUCT_LOOKUP if struct_lookup is None else int(struct_lookup)
    if lookup and results:
        results = _struct_lookup(query, results, top_n=2)
        info["legs"]["struct_lookup"] = len(results)
    expand = STRUCT_EXPAND if expand_struct is None else int(expand_struct)
    if expand and results:
        results = _expand_struct_impl(results)
        info["legs"]["struct_expand"] = expand
    # light-touch rerank: reorder only the first N slots (default off) —
    # promotes top-slot precision without shrinking the material face
    rtop = int(os.environ.get("KNOWLEDGE_RERANK_TOP", "0"))
    if rtop > 0 and results:
        try:
            head = results[:rtop]
            scores = _get_ce().predict([(query, (it.get("text") or "")[:1800])
                                        for it in head])
            order = sorted(range(len(head)), key=lambda j: -scores[j])
            results = [head[j] for j in order] + results[rtop:]
            info["legs"]["rerank_top"] = rtop
        except Exception as e:  # noqa: BLE001
            info["legs"]["rerank_top_error"] = str(e)[:80]
    for it, r in zip(results, range(1, len(results) + 1)):
        it.setdefault("score", 0)
        it["hybrid_rank"] = r
    info["pool"] = len(pool)
    return results, info
