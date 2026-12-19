# -*- coding: utf-8 -*-
"""Reranker-only eval: BM25 top-100 -> cross-encoder top-30 rerank.

    python src/knowledge/rag/eval_rerank_only.py --k 10 --limit 0
"""
from __future__ import annotations
import argparse, json, sys, time
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent.parent
sys.path.insert(0, str(ROOT / "src/knowledge/rag"))
EVAL = ROOT / "src/knowledge/rag" / "eval"

def norm(v):
    v=(v or "").strip(); return "" if v=="-" else v

def key_of(it):
    return (it.get("source",""), norm(it.get("title")), norm(it.get("section")))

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
    with (EVAL / "eval_dataset_v1.jsonl").open(encoding="utf-8") as f:
        for line in f:
            if line.strip():
                r = json.loads(line)
                if r.get("anchors") and r.get("question"):
                    rows.append(r)
    if args.limit:
        rows = rows[:args.limit]
    from retriever import PlantVirusKnowledgeBase
    from sentence_transformers import CrossEncoder
    kb = PlantVirusKnowledgeBase(); kb.load_all()
    ce = CrossEncoder("cross-encoder/ms-marco-MiniLM-L-6-v2", device="cpu")

    def anchors(row):
        out = set()
        for a in row.get("anchors") or []:
            out.add((a.get("source",""), norm(a.get("title")), norm(a.get("section"))))
        return out

    def cap(ranked, k, per_doc=2):
        seen={}; out=[]
        for it in ranked:
            kk=(it.get("source",""), it.get("title",""))
            if seen.get(kk,0)>=per_doc: continue
            seen[kk]=seen.get(kk,0)+1; out.append(it)
            if len(out)>=k: break
        return out

    def score(name, lists):
        hit=0; rr=0.0; per=defaultdict(lambda:[0,0])
        for row, l in zip(rows, lists):
            ak=anchors(row); src=next(iter(ak))[0]
            per[src][0]+=1
            rank=None
            for i, it in enumerate(l[:args.k],1):
                if key_of(it) in ak: rank=i; break
            if rank:
                hit+=1; per[src][1]+=1; rr+=1.0/rank
        n=len(rows)
        return {"system":name,"n":n,"k":args.k,"recall_any":round(hit/n,4),
                "mrr":round(rr/n,4),
                "per_source_recall":{s:{"n":v[0],"recall":round(v[1]/v[0],4)} for s,v in sorted(per.items())}}

    bm25_lists=[]; rr_lists=[]
    t0=time.time()
    for i,row in enumerate(rows,1):
        q=row["question"]
        cands=kb.search(q, top_k=100, per_doc_limit=100)
        bm25_lists.append(cands)
        head=cands[:args.rerank]
        scores=ce.predict([(q,(it.get("text") or "")[:1500]) for it in head])
        order=sorted(range(len(head)), key=lambda i:-scores[i])
        rr_lists.append([head[i] for i in order]+cands[args.rerank:])
        if i%50==0: print("  %d/%d %.0fs"%(i,len(rows),time.time()-t0),flush=True)
    res=[score("bm25",bm25_lists), score("bm25+rerank",rr_lists)]
    for r in res: print(json.dumps(r,ensure_ascii=False),flush=True)
    (EVAL/("retrieval_rerank_only_k%d.json" % args.k)).write_text(
        json.dumps({"summary":res},ensure_ascii=False,indent=1),encoding="utf-8")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
