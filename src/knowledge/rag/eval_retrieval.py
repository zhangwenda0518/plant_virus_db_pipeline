# -*- coding: utf-8 -*-
"""Retrieval evaluation against the easy-dataset QA anchors.

Each QA row carries `anchors` (source/title/section) derived from the eval
corpus manifest. A retrieved passage counts as a hit when its
(source, title, section) tuple matches any anchor of the question.

Usage:
    python src/knowledge/rag/eval_retrieval.py --system bm25 --k 10
    python src/knowledge/rag/eval_retrieval.py --system sag2 --k 10 --limit 100
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent.parent
EVAL = ROOT / "src/knowledge/rag" / "eval"
DEFAULT_QUESTIONS = EVAL / "eval_dataset_v1.jsonl"


def norm(v: str) -> str:
    v = (v or "").strip()
    return "" if v == "-" else v


def key(item: dict) -> tuple:
    return (item.get("source", ""), norm(item.get("title")), norm(item.get("section")))


def anchor_keys(row: dict) -> set:
    out = set()
    for a in row.get("anchors") or []:
        out.add((a.get("source", ""), norm(a.get("title")), norm(a.get("section"))))
    return out


def load_rows(path: Path, limit: int) -> list:
    rows = []
    with path.open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    rows = [r for r in rows if r.get("anchors") and r.get("question")]
    return rows[:limit] if limit else rows


def run_bm25(rows: list, k: int) -> list:
    sys.path.insert(0, str(ROOT / "src/knowledge/rag"))
    from retriever import PlantVirusKnowledgeBase
    kb = PlantVirusKnowledgeBase()
    kb.load_all()
    out = []
    for i, row in enumerate(rows, 1):
        hits = kb.search(row["question"], top_k=k)
        out.append({"id": row["id"], "question": row["question"],
                    "retrieved": [key(h) for h in hits],
                    "anchor_keys": sorted(anchor_keys(row))})
        if i % 25 == 0:
            print("  bm25 %d/%d" % (i, len(rows)), flush=True)
    return out


def run_sag2(rows: list, k: int) -> list:
    sys.path.insert(0, str(ROOT / "src/knowledge/rag"))
    from sag2_pilot import deep_search
    out = []
    for i, row in enumerate(rows, 1):
        hits, _terms = deep_search(row["question"], top_k=k)
        out.append({"id": row["id"], "question": row["question"],
                    "retrieved": [key(h) for h in hits],
                    "anchor_keys": sorted(anchor_keys(row))})
        if i % 10 == 0:
            print("  sag2 %d/%d" % (i, len(rows)), flush=True)
    return out


def score(details: list, k: int) -> dict:
    n = len(details)
    hit_any = 0
    rr = 0.0
    per_source = {}
    for d in details:
        anchors = set(map(tuple, d["anchor_keys"]))
        src = anchors and next(iter(anchors))[0] or "?"
        stat = per_source.setdefault(src, {"n": 0, "hit": 0})
        stat["n"] += 1
        rank = None
        for i, r in enumerate(d["retrieved"][:k], 1):
            if tuple(r) in anchors:
                rank = i
                break
        if rank:
            hit_any += 1
            stat["hit"] += 1
            rr += 1.0 / rank
    return {
        "n": n,
        "k": k,
        "recall_any": round(hit_any / n, 4) if n else 0.0,
        "mrr": round(rr / n, 4) if n else 0.0,
        "per_source_recall": {
            s: {"n": v["n"], "recall": round(v["hit"] / v["n"], 4)}
            for s, v in sorted(per_source.items())
        },
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--system", choices=["bm25", "sag2"], default="bm25")
    ap.add_argument("--k", type=int, default=10)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--per-source", type=int, default=0,
                    help="take the first N questions per anchor source (balanced subset)")
    ap.add_argument("--questions", type=Path, default=DEFAULT_QUESTIONS)
    args = ap.parse_args()
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

    rows = load_rows(args.questions, args.limit)
    if args.per_source:
        picked, counts = [], {}
        for row in rows:
            src = (row.get("anchors") or [{}])[0].get("source", "?")
            if counts.get(src, 0) >= args.per_source:
                continue
            counts[src] = counts.get(src, 0) + 1
            picked.append(row)
        rows = picked
    if not rows:
        raise SystemExit("no usable questions in %s" % args.questions)
    print("questions:", len(rows), "system:", args.system, flush=True)

    details = run_bm25(rows, args.k) if args.system == "bm25" else run_sag2(rows, args.k)
    summary = score(details, args.k)
    summary["system"] = args.system
    summary["questions_file"] = str(args.questions)
    if args.per_source:
        summary["subset_per_source"] = args.per_source

    suffix = "_ps%d" % args.per_source if args.per_source else ""
    if args.questions.name != DEFAULT_QUESTIONS.name:
        if "backen" in args.questions.stem:
            suffix += "_zh_backen"
        elif "zh" in args.questions.stem:
            suffix += "_zh"
        else:
            suffix += "_" + args.questions.stem
    out = EVAL / ("retrieval_%s_k%d%s.json" % (args.system, args.k, suffix))
    out.write_text(json.dumps({"summary": summary, "details": details},
                              ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=1), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
