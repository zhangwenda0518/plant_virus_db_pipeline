# -*- coding: utf-8 -*-
"""Multi-hop eval for hybrid + reranked retrieval.

    python src/knowledge/rag/eval_multihop_hybrid.py --k 10
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent.parent
sys.path.insert(0, str(ROOT / "src/knowledge/rag"))
EVAL = ROOT / "src/knowledge/rag" / "eval"

def norm(v):
    v = (v or "").strip()
    return "" if v == "-" else v

def key(it):
    return (it.get("source", ""), norm(it.get("title")))

def groups(row):
    out = []
    for e in row.get("evidence") or []:
        k = (e.get("source", ""), norm(e.get("title")))
        if k not in out:
            out.append(k)
    return out

def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--k", type=int, default=10)
    ap.add_argument("--rerank", type=int, default=30)
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    rows = []
    with EVAL.joinpath("multihop_v1.jsonl").open(encoding="utf-8") as f:
        for line in f:
            if line.strip():
                rows.append(json.loads(line))
    if args.limit:
        rows = rows[:args.limit]
    rows = [r for r in rows if r.get("question") and r.get("evidence")]

    import kb_vec
    from retriever import PlantVirusKnowledgeBase
    kb = PlantVirusKnowledgeBase(); kb.load_all()
    kb_vec.ensure_loaded()
    from sentence_transformers import CrossEncoder
    ce = CrossEncoder("cross-encoder/ms-marco-MiniLM-L-6-v2", device="cpu")

    from eval_hybrid import rrf_fuse, apply_doc_cap
    from eval_hybrid import key_of as doc_key

    def score(name, lists_per_q):
        all_hit = any_hit = 0
        mrr_all = 0.0
        for row, hits in zip(rows, lists_per_q):
            g = groups(row)
            # document-level matching: drop the section component
            ks = [(x[0], x[1]) for x in hits[:args.k]]
            hit_flags = [1 if tuple(gi) in ks else 0 for gi in g]
            if all(hit_flags):
                all_hit += 1
            if any(hit_flags):
                any_hit += 1
            mrr_all += sum(1.0 / (i + 1) for i, f in enumerate(hit_flags) if f)
        n = len(rows)
        return {"system": name, "n": n, "k": args.k,
                "all_hop_recall": round(all_hit/n,4),
                "any_hop_recall": round(any_hit/n,4),
                "mrr_all_hop": round(mrr_all/n,4)}

    out_cfgs=[]; det = {}

    t0 = time.time()
    bm25_lists = []
    dense_lists = []
    for i,row in enumerate(rows,1):
        q=row["question"]
        bm25_lists.append(kb.search(q, top_k=100, per_doc_limit=100))
        dense_lists.append(kb_vec.dense_search(q, top_k=100))
        if i % 20 == 0:
            print("  mh cands %d/%d %.0fs" % (i, len(rows), time.time() - t0), flush=True)
    fused_all = [rrf_fuse(a, b, cap=100) for a, b in zip(bm25_lists, dense_lists)]

    det = {}
    det["bm25"]=[[doc_key(x) for x in apply_doc_cap(l,args.k)] for l in bm25_lists]
    det["rrf"]=[[doc_key(x) for x in apply_doc_cap(l,args.k)] for l in fused_all]
    # rerank: cross-encoder over fused top-N, keep groups via per-doc cap after
    rr_lists = []
    for row,fused in zip(rows,fused_all):
        cands=fused[:args.rerank]
        pairs=[(row["question"],(it.get("text") or "")[:1500]) for it in cands]
        s = ce.predict(pairs)
        order = sorted(range(len(cands)), key=lambda i: -s[i])
        rr_lists.append([cands[i] for i in order]+fused[args.rerank:])
    det["rrf+rerank"]=[[doc_key(x) for x in apply_doc_cap(l,args.k)] for l in rr_lists]
    for name in ("bm25", "rrf", "rrf+rerank"):
        s = score(name, det[name])
        out_cfgs.append(s)
        print(json.dumps(s, ensure_ascii=False), flush=True)
    out = EVAL / ("retrieval_multihop_hybrid_k%d.json" % args.k)
    out.write_text(json.dumps({"summary":out_cfgs,"details":det},ensure_ascii=False,indent=1),encoding="utf-8")
    print("written",out,flush=True)
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
