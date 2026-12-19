# -*- coding: utf-8 -*-
"""Stage C: definitive fusion+rerank evaluation with exact passage pairing.

Rebuilds RRF fusion keeping FULL passage keys (source/title/section/text),
scores with the official anchor (source,title,section) rule, and reranks the
fused top-30 with correctly paired (question, exact passage text).

    setsid nohup ~/pvrag_venv/bin/python -u scripts/eval_fusion_stageC.py \\
        > fusion_stageC.log 2>&1 < /dev/null &
"""
from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path

BASE = Path.home() / "pvrag_baselines"
K = 60
FUSE_WA = 0.5
FUSE_DEPTH = 30
MODEL = "/tmp/bge_rr_v2"
KB = str(Path.home() / "plant_virus_db_pipeline/kb_sag2.sqlite")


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
                    key = (x.get("source", ""), (x.get("title") or "").strip().lower(),
                           (x.get("section") or "").strip().lower())
                    t = (x.get("title") or "").strip().lower()
                    if t:
                        a.add(key)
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

    # BM25 candidates with full keys + text
    bm25 = {}
    with open(BASE / "cands/bm25_top50.jsonl", encoding="utf-8") as f:
        for line in f:
            if line.strip():
                r = json.loads(line)
                rows = []
                for it in (r.get("bm25") or [])[:50]:
                    if isinstance(it, dict):
                        t = str(it.get("title") or "").strip().lower()
                        rows.append({"source": str(it.get("source") or ""), "title": t,
                                     "section": str(it.get("section") or "").lower(),
                                     "text": (it.get("text") or "")[:1800]})
                bm25[r["id"]] = rows

    dn = json.load(open(BASE / "out/retrieval_bgem3_k10.json", encoding="utf-8"))
    dense = {}
    for row in dn["details"]["bgem3_dense_nocap"]:
        rows = []
        for it in row["retrieved"]:
            if isinstance(it, (list, tuple)) and len(it) >= 3:
                rows.append({"source": str(it[0]), "title": str(it[1]).strip().lower(),
                             "section": str(it[2]).strip().lower(), "text": ""})
        dense[row["id"]] = rows

    # passage texts by (title, section) from the KB
    text_by_key = {}
    con = sqlite3.connect(KB)
    for rid, ttl, sec, txt in con.execute(
            "SELECT rowid, title, section, text FROM passages"):
        t = (ttl or "").strip().lower()
        sc = (sec or "").strip().lower()
        if t:
            text_by_key[(t, sc)] = (txt or "")[:1800]
    con.close()
    print("text keys:", len(text_by_key), flush=True)

    def fuse(da, db, wa):
        out = {}
        for qid in set(da) & set(db):
            sc2 = {}
            for i, p in enumerate(da[qid], 1):
                k = (p["source"], p["title"], p["section"])
                sc2[k] = sc2.get(k, 0.0) + wa / (K + i)
            for i, p in enumerate(db[qid], 1):
                k = (p["source"], p["title"], p["section"])
                sc2[k] = sc2.get(k, 0.0) + (1 - wa) / (K + i)
            out[qid] = [k for k, _ in sorted(sc2.items(), key=lambda kv: -kv[1])]
        return out

    fused = fuse(dense, bm25, FUSE_WA)

    ce = CrossEncoder(MODEL, device="cpu", max_length=512)

    def sc(name, lists):
        hit = rr = 0.0
        n = 0
        per = {}
        for qid, keys in lists.items():
            ak = anchors.get(qid)
            if not ak:
                continue
            n += 1
            s = anchor_src.get(qid, "?")
            e = per.setdefault(s, [0, 0])
            e[0] += 1
            rank = None
            for i, k in enumerate(keys[:10], 1):
                if k in ak:
                    rank = i
                    break
            if rank:
                hit += 1
                rr += 1.0 / rank
                e[1] += 1
        return {"system": name, "n": n, "recall": round(hit / n, 4),
                "mrr": round(rr / n, 4),
                "per": {s: round(v[1] / v[0], 3) for s, v in sorted(per.items())}}

    results = {"fused_prerank": sc("fused_prerank", fused)}

    final = {}
    texts_missing = 0
    t0 = time.time()
    pairs = 0
    for i, (qid, keys) in enumerate(sorted(fused.items()), 1):
        head = keys[:FUSE_DEPTH]
        qtext = questions.get(qid, "")
        texts = []
        for (src, ttl, sec) in head:
            txt = text_by_key.get((ttl, sec))
            if txt is None:
                txt = text_by_key.get((ttl, ""))
            if txt is None:
                txt = ""
                texts_missing += 1
            texts.append(txt)
        try:
            scores = ce.predict([(qtext, txt) for txt in texts])
        except Exception:
            scores = [0.0] * len(head)
        order = sorted(range(len(head)), key=lambda j: -scores[j])
        final[qid] = [head[j] for j in order] + head[FUSE_DEPTH:]
        pairs += len(head)
        if i % 25 == 0:
            print("  %d/%d  %.0fs pairs=%d missing_text=%d" %
                  (i, len(fused), time.time() - t0, pairs, texts_missing), flush=True)

    results["fusion_rr_final"] = sc("fusion_rr_final", final)
    for r in results.values():
        print(json.dumps(r, ensure_ascii=False))
    out = BASE / "out/retrieval_fusion_stageC.json"
    out.write_text(json.dumps({"summary": list(results.values()),
                               "texts_missing": texts_missing,
                               "details": {"fusion_rr_final": [
                                   {"id": q, "retrieved": [list(k) for k in v[:10]]}
                                   for q, v in final.items()]}},
                              ensure_ascii=False), encoding="utf-8")
    print("written", out, "| pairs", pairs, "| %.0f min" % ((time.time() - t0) / 60))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
