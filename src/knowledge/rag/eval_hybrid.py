# -*- coding: utf-8 -*-
"""Hybrid retrieval evaluation: BM25 vs dense vs RRF fusion (+ optional rerank).

Caches both candidate lists once, then scores variants offline.

    python src/knowledge/rag/eval_hybrid.py --k 10 [--limit 100]
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent.parent
sys.path.insert(0, str(ROOT / "src/knowledge/rag"))
EVAL = ROOT / "src/knowledge/rag" / "eval"


def norm(v: str) -> str:
    v = (v or "").strip()
    return "" if v == "-" else v


def key_of(item: dict) -> tuple:
    return (item.get("source", ""), norm(item.get("title")), norm(item.get("section")))


def load_rows(path: Path, limit: int) -> list:
    rows = []
    with path.open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return [r for r in rows if r.get("anchors") and r.get("question")][:limit] if limit else \
           [r for r in rows if r.get("anchors") and r.get("question")]




def _anchor_keys(row: dict) -> set:
    out = set()
    for a in row.get("anchors") or []:
        out.add((a.get("source", ""), norm(a.get("title")), norm(a.get("section"))))
    return out


def rrf_fuse(list_a: list, list_b: list, k_rrf: int = 60, cap: int = 100) -> list:
    """Reciprocal rank fusion of two ranked lists of items with .key()."""
    scores = {}
    items = {}
    for rank, it in enumerate(list_a[:cap], 1):
        k = key_of(it)
        scores[k] = scores.get(k, 0.0) + 1.0 / (k_rrf + rank)
        items[k] = it
    for rank, it in enumerate(list_b[:cap], 1):
        k = key_of(it)
        w_b = 1.0 / (k_rrf + rank)
        scores[k] = scores.get(k, 0.0) + w_b
        items[k] = it
    ranked = sorted(scores.items(), key=lambda kv: -kv[1])
    return [items[k] for k, _ in ranked]


def weighted_fuse(list_a: list, list_b: list, w_a: float = 0.7,
                  w_b: float = 0.3, cap: int = 100) -> list:
    """Weighted reciprocal-rank fusion (BM25 leg gets the larger weight)."""
    scores = {}
    items = {}
    for rank, it in enumerate(list_a[:cap], 1):
        k = key_of(it)
        scores[k] = scores.get(k, 0.0) + w_a / (60 + rank)
        items[k] = it
    for rank, it in enumerate(list_b[:cap], 1):
        k = key_of(it)
        scores[k] = scores.get(k, 0.0) + w_b / (60 + rank)
        items[k] = it
    ranked = sorted(scores.items(), key=lambda kv: -kv[1])
    return [items[k] for k, _ in ranked]

def apply_doc_cap(ranked: list, top_k: int, cap_per_doc: int = 2) -> list:
    seen = Counter()
    out = []
    for it in ranked:
        k = (it.get("source", ""), it.get("title", ""))
        if seen[k] >= cap_per_doc:
            continue
        seen[k] += 1
        out.append(it)
        if len(out) >= top_k:
            break
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--k", type=int, default=10)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--per-source", type=int, default=0)
    ap.add_argument("--questions", type=Path, default=EVAL / "eval_dataset_v1.jsonl")
    ap.add_argument("--rerank", type=int, default=0,
                    help="rerank top-N fused candidates with cross-encoder")
    ap.add_argument("--tag", default="hybrid")
    args = ap.parse_args()
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    rows = load_rows(args.questions, args.limit)
    print("questions:", len(rows), flush=True)

    import kb_vec
    from retriever import PlantVirusKnowledgeBase
    kb = PlantVirusKnowledgeBase()
    kb.load_all()
    dense_ok = True
    try:
        kb_vec.ensure_loaded()
    except Exception as e:
        print("dense index unavailable:", e, flush=True)
        dense_ok = False

    details = []
    t0 = time.time()
    for i, row in enumerate(rows, 1):
        q = row["question"]
        bm25 = kb.search(q, top_k=100, per_doc_limit=100)
        den = kb_vec.dense_search(q, top_k=100) if dense_ok else []
        details.append({"id": row["id"], "question": q,
                        "bm25": bm25, "dense": den,
                        "anchor_keys": sorted(_anchor_keys(row))})
        if i % 25 == 0:
            print("  cands %d/%d  %.1fs" % (i, len(rows), time.time() - t0), flush=True)
    print("candidates cached in", round(time.time() - t0, 1), "s", flush=True)

    k = args.k
    reranker = None
    if args.rerank:
        from sentence_transformers import CrossEncoder
        reranker = CrossEncoder("cross-encoder/ms-marco-MiniLM-L-6-v2", device="cpu")

    def score_config(name: str, pick: callable) -> dict:
        hit = 0
        rr = 0.0
        per = defaultdict(lambda: [0, 0])
        det = []
        for d in details:
            hits_list = pick(d)
            anchors = set(map(tuple, d["anchor_keys"]))
            src = next(iter(anchors))[0] if anchors else "?"
            per[src][0] += 1
            rank = None
            for i, it in enumerate(hits_list[:k], 1):
                if key_of(it) in anchors:
                    rank = i
                    break
            if rank:
                hit += 1
                per[src][1] += 1
                rr += 1.0 / rank
            det.append({"id": d["id"], "retrieved": [key_of(x) for x in hits_list[:k]]})
        n = len(details)
        summary = {"system": name, "n": n, "k": k,
                   "recall_any": round(hit / n, 4), "mrr": round(rr / n, 4),
                   "per_source_recall": {s: {"n": v[0], "recall": round(v[1] / v[0], 4)}
                                         for s, v in sorted(per.items())}}
        return summary, det

    configs = []
    configs.append(score_config("bm25_raw",
        lambda d: apply_doc_cap(d["bm25"], k)))
    if reranker is not None:
        def brr(d):
            cands = d["bm25"][:args.rerank]
            scores = reranker.predict([(d["question"], (it.get("text") or "")[:1500]) for it in cands])
            order = sorted(range(len(cands)), key=lambda i: -scores[i])
            return [cands[i] for i in order] + d["bm25"][args.rerank:]
        configs.append(score_config("bm25+rerank", brr))
    if dense_ok:
        configs.append(score_config("dense_raw",
            lambda d: apply_doc_cap(d["dense"], k)))
        configs.append(score_config("rrf",
            lambda d: apply_doc_cap(rrf_fuse(d["bm25"], d["dense"], cap=100), k)))
        if reranker is not None:
            def rr_pick(d):
                fused = rrf_fuse(d["bm25"], d["dense"], cap=100)
                cands = fused[:args.rerank]
                pairs = [(d["question"], (it.get("text") or "")[:1500]) for it in cands]
                scores = reranker.predict(pairs)
                order = sorted(range(len(cands)), key=lambda i: -scores[i])
                rest = fused[args.rerank:]
                return [cands[i] for i in order] + rest
            configs.append(score_config("rrf+rerank", rr_pick))
        configs.append(score_config("wsum",
            lambda d: apply_doc_cap(weighted_fuse(d["bm25"], d["dense"]), k)))
        def ws_pick(d):
            fused = weighted_fuse(d["bm25"], d["dense"])
            cands = fused[:args.rerank]
            scores = reranker.predict([(d["question"], (it.get("text") or "")[:1500]) for it in cands])
            order = sorted(range(len(cands)), key=lambda i: -scores[i])
            return [cands[i] for i in order] + fused[args.rerank:]
        if reranker is not None:
            configs.append(score_config("wsum+rerank", ws_pick))
        # union pool: BM25 ranking first, dense-only hits appended as extra
        # rerank candidates (dense can only add, never displace BM25 hits)
        def union_pick(d, rerank_n=40):
            bm = d["bm25"]
            seen = {key_of(it) for it in bm[:50]}
            extra = [it for it in d["dense"][:30] if key_of(it) not in seen]
            pool = bm[:50] + extra
            cands = pool[:rerank_n]
            scores = reranker.predict([(d["question"], (it.get("text") or "")[:1500]) for it in cands])
            order = sorted(range(len(cands)), key=lambda i: -scores[i])
            return [cands[i] for i in order] + pool[rerank_n:]
        if reranker is not None:
            configs.append(score_config("bm25+union+rerank", union_pick))

    summaries = []
    all_details = {}
    for summary, det in configs:
        summaries.append(summary)
        all_details[summary["system"]] = det
        print(json.dumps(summary, ensure_ascii=False), flush=True)
    out = EVAL / ("retrieval_%s_k%d.json" % (args.tag, args.k))
    out.write_text(json.dumps({"summary": summaries, "details": all_details},
                              ensure_ascii=False, indent=1), encoding="utf-8")
    print("written", out, flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
