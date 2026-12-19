# -*- coding: utf-8 -*-
"""Stage-A fusion test: zero-inference fusion of existing dense/BM25 rankings.

Answers "does a STRONG dense leg make fusion beat single-leg retrieval?"
Inputs (on yun280): ~/pvrag_baselines/{eval_dataset_v1.jsonl,
  cands/bm25_top50.jsonl, out/retrieval_bgem3_k10.json}

    python eval_fusion_stageA.py
"""
from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path

BASE = Path.home() / "pvrag_baselines"
K_RRF = 60


def main() -> int:
    anchors = {}
    anchor_src = {}
    with open(BASE / "eval_dataset_v1.jsonl", encoding="utf-8") as f:
        for line in f:
            if line.strip():
                r = json.loads(line)
                a = set()
                for x in r.get("anchors") or []:
                    t = (x.get("title") or "").strip().lower()
                    if t:
                        a.add(t)
                anchors[r["id"]] = a
                anchor_src[r["id"]] = (r.get("anchors") or [{}])[0].get("source", "?")

    bm25 = {}
    with open(BASE / "cands/bm25_top50.jsonl", encoding="utf-8") as f:
        for line in f:
            if line.strip():
                r = json.loads(line)
                bm25[r["id"]] = r.get("bm25") or r.get("cands") or []

    dn = json.load(open(BASE / "out/retrieval_bgem3_k10.json", encoding="utf-8"))
    det = dn.get("details") or {}
    dense = {}
    for sysname in ("bgem3_dense_nocap", "bgem3_dense"):
        for rec in (det.get(sysname) or []):
            dense[rec["id"]] = rec.get("retrieved") or []

    def to_titles(items):
        out = []
        for it in items[:50]:
            if isinstance(it, str):
                out.append(it.strip().lower())
            elif isinstance(it, dict):
                out.append(str(it.get("title") or it.get("n") or "").strip().lower())
            elif isinstance(it, (list, tuple)) and len(it) >= 2:
                out.append(str(it[1]).strip().lower())
        return [t for t in out if t]

    bm25_t = {qid: to_titles(v) for qid, v in bm25.items()}
    dense_t = {qid: to_titles(v) for qid, v in dense.items()}

    def hit_rank(titles, ak):
        for i, t in enumerate(titles[:10], 1):
            for a in ak:
                if t == a or t in a or a in t:
                    return i
        return None

    def score(name, lists):
        hit = rr = 0.0
        n = 0
        per = defaultdict(lambda: [0, 0])
        for qid, titles in lists.items():
            ak = anchors.get(qid) or set()
            if not ak:
                continue
            n += 1
            rank = hit_rank(titles, ak)
            s = anchor_src[qid]
            per[s][0] += 1
            if rank:
                hit += 1
                rr += 1.0 / rank
                per[s][1] += 1
        return {"system": name, "n": n, "recall_any": round(hit / n, 4) if n else 0,
                "mrr": round(rr / n, 4) if n else 0,
                "per_source": {s: round(v[1] / v[0], 3) for s, v in sorted(per.items())}}

    def fuse(list_a, list_b, wa=0.5):
        out = {}
        for qid in set(list_a) & set(list_b):
            scores = {}
            for rank, t in enumerate(list_a, 1):
                scores[t] = scores.get(t, 0.0) + wa / (K_RRF + rank)
            for rank, t in enumerate(list_b, 1):
                scores[t] = scores.get(t, 0.0) + (1 - wa) / (K_RRF + rank)
            out[qid] = [t for t, _ in sorted(scores.items(), key=lambda kv: -kv[1])]
        return out

    results = {}
    results["dense_ref"] = score("dense_ref", dense_t)
    results["fusion_rrf(0.5)"] = score("fusion_rrf", fuse(dense_t, bm25_t, 0.5))
    results["fusion_w(0.65d)"] = score("fusion_w65", fuse(dense_t, bm25_t, 0.65))
    results["fusion_w(0.35d)"] = score("fusion_w35", fuse(dense_t, bm25_t, 0.35))
    for r in results.values():
        print(json.dumps(r, ensure_ascii=False))
    out = BASE / "out/fusion_stageA.json"
    out.write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    print("written", out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
