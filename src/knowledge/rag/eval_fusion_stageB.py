# -*- coding: utf-8 -*-
"""Stage B: rerank the RRF-fused top-30 with bge-reranker-v2-m3.

Rebuilds RRF fusion (bge-m3 dense x BM25 top-50, wa=0.5), reranks the fused
top-30 passages per question with the cross-encoder, scores final top-10.

    nohup ~/pvrag_venv/bin/python eval_fusion_stageB.py > fusion_stageB.log 2>&1 &
"""
from __future__ import annotations

import json
import time
from pathlib import Path

BASE = Path.home() / "pvrag_baselines"
K = 60
FUSE_WA = 0.5
FUSE_DEPTH = 30
MODEL = str(BASE / "models/bge-reranker-v2-m3")


def main() -> int:
    from sentence_transformers import CrossEncoder

    anchors = {}
    anchor_src = {}
    questions = {}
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
                questions[r["id"]] = r.get("question") or ""

    def titles(items):
        out = []
        for it in items[:50]:
            if isinstance(it, str):
                out.append(it.strip().lower())
            elif isinstance(it, dict):
                out.append(str(it.get("title") or "").strip().lower())
            elif isinstance(it, (list, tuple)) and len(it) >= 2:
                out.append(str(it[1]).strip().lower())
        return [t for t in out if t]

    bm25 = {}
    text_by_title = {}
    with open(BASE / "cands/bm25_top50.jsonl", encoding="utf-8") as f:
        for line in f:
            if line.strip():
                r = json.loads(line)
                rows = []
                for it in (r.get("bm25") or [])[:50]:
                    t = str(it.get("title") or "").strip().lower()
                    if t and t not in text_by_title:
                        text_by_title[t] = (it.get("text") or "")[:1800]
                    rows.append(t)
                bm25[r["id"]] = rows

    dn = json.load(open(BASE / "out/retrieval_bgem3_k10.json", encoding="utf-8"))
    dense = {row["id"]: titles(row["retrieved"])
             for row in dn["details"]["bgem3_dense_nocap"]}

    def fuse(da, db, wa):
        out = {}
        for qid in set(da) & set(db):
            sc2 = {}
            for i, t in enumerate(da[qid], 1):
                sc2[t] = sc2.get(t, 0.0) + wa / (K + i)
            for i, t in enumerate(db[qid], 1):
                sc2[t] = sc2.get(t, 0.0) + (1 - wa) / (K + i)
            out[qid] = [t for t, _ in sorted(sc2.items(), key=lambda kv: -kv[1])]
        return out

    fused = fuse(dense, bm25, FUSE_WA)

    ce = CrossEncoder(MODEL, device="cpu", max_length=512)

    def sc(name, lists):
        hit = rr = 0.0
        n = 0
        per = {}
        for qid, ts in lists.items():
            ak = anchors.get(qid)
            if not ak:
                continue
            n += 1
            s = anchor_src.get(qid, "?")
            e = per.setdefault(s, [0, 0])
            e[0] += 1
            rank = None
            for i, t in enumerate(ts[:10], 1):
                for a in ak:
                    if t == a or t in a or a in t:
                        rank = i
                        break
                if rank:
                    break
            if rank:
                hit += 1
                rr += 1.0 / rank
                e[1] += 1
        return {"system": name, "n": n, "recall": round(hit / n, 4),
                "mrr": round(rr / n, 4),
                "per": {s: round(v[1] / v[0], 3) for s, v in sorted(per.items())}}

    # prerank reference (fusion before rerank)
    results = {"fused_prerank": sc("fused_prerank", fused)}

    final = {}
    t0 = time.time()
    pairs = 0
    for i, (qid, ts) in enumerate(sorted(fused.items()), 1):
        head = ts[:FUSE_DEPTH]
        qtext = questions.get(qid, "")
        texts = [text_by_title.get(t, "") for t in head]
        try:
            scores = ce.predict([(qtext, txt) for txt in texts])
        except Exception:
            scores = [0.0] * len(head)
        order = sorted(range(len(head)), key=lambda j: -scores[j])
        final[qid] = [head[j] for j in order] + ts[FUSE_DEPTH:]
        pairs += len(head)
        if i % 25 == 0:
            print("  %d/%d  %.0fs  pairs=%d" % (i, len(fused), time.time() - t0,
                                                pairs), flush=True)

    results["fusion_rr_final"] = sc("fusion_rr_final", final)
    for r in results.values():
        print(json.dumps(r, ensure_ascii=False))
    out = BASE / "out/retrieval_fusion_rr_final.json"
    out.write_text(json.dumps({"summary": list(results.values()),
                               "details": {"fusion_rr_final": [
                                   {"id": q, "retrieved": v[:10]}
                                   for q, v in final.items()]}},
                              ensure_ascii=False), encoding="utf-8")
    print("written", out, "| pairs", pairs, "| %.0f min" % ((time.time() - t0) / 60))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
