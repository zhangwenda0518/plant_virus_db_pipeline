# -*- coding: utf-8 -*-
"""Shared helpers for the external bge-m3 baseline runs (new files only)."""
from __future__ import annotations

import json
from collections import Counter, defaultdict
from pathlib import Path


def norm(v: str) -> str:
    v = (v or "").strip()
    return "" if v == "-" else v


def key_of(item: dict) -> tuple:
    return (item.get("source", ""), norm(item.get("title")), norm(item.get("section")))


def anchor_keys(row: dict) -> set:
    return {(a.get("source", ""), norm(a.get("title")), norm(a.get("section")))
            for a in (row.get("anchors") or [])}


def load_rows(path, limit: int = 0) -> list:
    rows = []
    with Path(path).open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    rows = [r for r in rows if r.get("anchors") and r.get("question")]
    return rows[:limit] if limit else rows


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


def score(details: list, k: int, pick, system: str) -> tuple:
    """Replicates 6.knowledge_rag/eval_hybrid.py scoring exactly."""
    hit = 0
    rr = 0.0
    per = defaultdict(lambda: [0, 0])
    det = []
    for d in details:
        anchors = set(map(tuple, d["anchor_keys"]))
        src = next(iter(anchors))[0] if anchors else "?"
        per[src][0] += 1
        ranked = pick(d)
        rank = None
        for i, it in enumerate(ranked[:k], 1):
            if key_of(it) in anchors:
                rank = i
                break
        if rank:
            hit += 1
            per[src][1] += 1
            rr += 1.0 / rank
        det.append({"id": d["id"], "retrieved": [list(key_of(x)) for x in ranked[:k]]})
    n = len(details)
    summary = {"system": system, "n": n, "k": k,
               "recall_any": round(hit / n, 4), "mrr": round(rr / n, 4),
               "per_source_recall": {s: {"n": v[0], "recall": round(v[1] / v[0], 4)}
                                     for s, v in sorted(per.items())}}
    return summary, det


def write_bundle(path, summaries: list, details: dict) -> None:
    Path(path).write_text(json.dumps({"summary": summaries, "details": details},
                                     ensure_ascii=False, indent=1), encoding="utf-8")
    print("written", path, flush=True)
