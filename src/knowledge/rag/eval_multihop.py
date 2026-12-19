# -*- coding: utf-8 -*-
"""Evaluate retrieval on the multi-hop set: every evidence group must be hit.

An item has two evidence passages (e.g. CountryRegs + DPV). A system "covers"
the item at rank k only if at least one retrieved passage matches each group's
(source, title, section) tuple.

Usage:
    python src/knowledge/rag/eval_multihop.py --system bm25 --k 10
    python src/knowledge/rag/eval_multihop.py --system sag2 --k 10
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent.parent
EVAL = ROOT / "src/knowledge/rag" / "eval"
DATA = EVAL / "multihop_v1.jsonl"


def norm(v: str) -> str:
    v = (v or "").strip()
    return "" if v == "-" else v


def key(item: dict) -> tuple:
    # document level: for bridge questions the fact can live in any section
    return (item.get("source", ""), norm(item.get("title")))


def groups(row: dict) -> list:
    out = []
    for e in row.get("evidence") or []:
        k = key(e)
        if k not in out:
            out.append(k)
    return out


def run_bm25(rows: list, k: int) -> list:
    sys.path.insert(0, str(ROOT / "src/knowledge/rag"))
    from retriever import PlantVirusKnowledgeBase
    kb = PlantVirusKnowledgeBase()
    kb.load_all()
    out = []
    for i, row in enumerate(rows, 1):
        hits = kb.search(row["question"], top_k=k)
        out.append({"id": row["id"], "type": row["type"],
                    "retrieved": [key(h) for h in hits],
                    "groups": [list(g) for g in groups(row)]})
        if i % 20 == 0:
            print("  bm25 %d/%d" % (i, len(rows)), flush=True)
    return out


def run_sag2_quota(rows: list, k: int) -> list:
    sys.path.insert(0, str(ROOT / "src/knowledge/rag"))
    from sag2_pilot import deep_search_quota
    out = []
    for i, row in enumerate(rows, 1):
        hits = deep_search_quota(row["question"], top_k=k)
        out.append({"id": row["id"], "type": row["type"],
                    "retrieved": [key(h) for h in hits],
                    "groups": [list(g) for g in groups(row)]})
        if i % 10 == 0:
            print("  sag2_quota %d/%d" % (i, len(rows)), flush=True)
    return out


def run_sag2(rows: list, k: int) -> list:
    sys.path.insert(0, str(ROOT / "src/knowledge/rag"))
    from sag2_pilot import deep_search
    out = []
    for i, row in enumerate(rows, 1):
        hits, _ = deep_search(row["question"], top_k=k)
        out.append({"id": row["id"], "type": row["type"],
                    "retrieved": [key(h) for h in hits],
                    "groups": [list(g) for g in groups(row)]})
        if i % 10 == 0:
            print("  sag2 %d/%d" % (i, len(rows)), flush=True)
    return out


def score(details: list, k: int) -> dict:
    n = len(details)
    all_hit = any_hit = 0
    rr = 0.0
    per_type = {}
    for d in details:
        gs = [set([tuple(g)]) for g in d["groups"]]
        retrieved = list(map(tuple, d["retrieved"][:k]))
        hit_groups = [any(r in g for r in retrieved) for g in gs]
        covered = all(hit_groups)
        first_full = None
        for r, rk in enumerate(retrieved, 1):
            seen = [any(x in g for x in retrieved[:r]) for g in gs]
            if all(seen):
                first_full = r
                break
        stat = per_type.setdefault(d["type"], {"n": 0, "all": 0, "any": 0})
        stat["n"] += 1
        if any(hit_groups):
            any_hit += 1
            stat["any"] += 1
        if covered:
            all_hit += 1
            stat["all"] += 1
            rr += 1.0 / (first_full or k)
    return {
        "n": n,
        "k": k,
        "all_hops_recall": round(all_hit / n, 4) if n else 0.0,
        "any_hop_recall": round(any_hit / n, 4) if n else 0.0,
        "mrr_all_hops": round(rr / n, 4) if n else 0.0,
        "per_type": {
            t: {"n": v["n"], "all_hops_recall": round(v["all"] / v["n"], 4),
                "any_hop_recall": round(v["any"] / v["n"], 4)}
            for t, v in sorted(per_type.items())
        },
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--system", choices=["bm25", "sag2", "sag2_quota"], default="bm25")
    ap.add_argument("--k", type=int, default=10)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--type", default="")
    args = ap.parse_args()
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

    rows = [json.loads(l) for l in DATA.read_text(encoding="utf-8").splitlines() if l.strip()]
    if args.type:
        rows = [r for r in rows if r["type"] == args.type]
    if args.limit:
        rows = rows[: args.limit]
    print("items:", len(rows), Counter(r["type"] for r in rows), flush=True)

    if args.system == "bm25":
        details = run_bm25(rows, args.k)
    elif args.system == "sag2_quota":
        details = run_sag2_quota(rows, args.k)
    else:
        details = run_sag2(rows, args.k)
    summary = score(details, args.k)
    summary["system"] = args.system
    out = EVAL / ("retrieval_multihop_%s_k%d.json" % (args.system, args.k))
    out.write_text(json.dumps({"summary": summary, "details": details},
                              ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=1), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
