# -*- coding: utf-8 -*-
"""Re-judge the evidence-complete failures with the calibrated judge (v2).

v2 adds one rule: extra correct detail beyond the reference does not lower the
score, and when the reference says "not specified", a source-supported answer
that goes further is also correct. This script isolates the measurement effect
on the 594-run failures where all gold facts were in the retrieved fragments.

    python -I -X utf8 6.knowledge_rag/eval/rejudge_v2.py --workers 3
"""
from __future__ import annotations

import argparse
import collections
import json
import re
import sys
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))

import eval_e2e_rag as E  # noqa: E402


def toks(s):
    s = unicodedata.normalize("NFKC", s or "").lower()
    s = re.sub(r"[^a-z0-9]+", " ", s)
    return s.split()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--e2e", default=str(HERE / "e2e_rag_v1_full594_prod.jsonl"))
    ap.add_argument("--sweep", default=str(HERE / "evidence_sweep_594.jsonl"))
    ap.add_argument("--spans", default=str(HERE / "gold_spans_594.jsonl"))
    ap.add_argument("--out", default=str(HERE / "rejudge_v2.jsonl"))
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()

    spans = {}
    for line in open(args.spans, encoding="utf-8"):
        if line.strip():
            r = json.loads(line)
            spans[r["id"]] = [toks(x) for x in r["spans"]]
    frags = {}
    for line in open(args.sweep, encoding="utf-8"):
        if line.strip():
            r = json.loads(line)
            if r.get("cfg") == "cap3_k12_e1_l1":
                frags[r["id"]] = [set(toks(f.get("text") or "")) for f in r["frags"]]
    rows = {}
    for line in open(args.e2e, encoding="utf-8"):
        if line.strip():
            r = json.loads(line)
            rows[r["id"]] = r

    cases = []
    for qid, sp in spans.items():
        if not sp or qid not in rows or qid not in frags:
            continue
        sets = frags[qid]
        cov = sum(1 for st in sp if st and any(all(t in fs for t in st) for fs in sets)) / len(sp)
        if cov == 1 and rows[qid]["correctness"] < 2:
            cases.append(rows[qid])
    if args.limit:
        cases = cases[: args.limit]
    key = E.api_key()
    print(f"[{time.strftime('%H:%M:%S')}] evidence-complete failures={len(cases)}", flush=True)

    def work(r):
        item = {"question": r["question"], "answer": r.get("gold", "")}
        res = {"answer": r.get("answer", ""), "sources": r.get("sources") or []}
        try:
            v2 = E.judge(item, res, key, prompt=E.JUDGE_V2)
        except Exception as e:  # noqa: BLE001
            v2 = {"correctness": r.get("correctness", 0), "error": str(e)[:160]}
        return {"id": r["id"], "question": r["question"], "gold": r.get("gold", ""),
                "answer": r.get("answer", ""), "v1": {k: r.get(k) for k in
                ("correctness", "grounded", "hallucination", "reason")}, "v2": v2}

    recs = []
    with open(args.out, "w", encoding="utf-8") as f, \
            ThreadPoolExecutor(max_workers=args.workers) as pool:
        futs = {pool.submit(work, r): r for r in cases}
        for fut in as_completed(futs):
            rec = fut.result()
            recs.append(rec)
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            f.flush()
    flips = [r for r in recs if r["v2"].get("correctness") == 2]
    summary = {
        "n": len(recs),
        "v1_correct": sum(1 for r in recs if r["v1"]["correctness"] == 2),
        "v2_correct": sum(1 for r in recs if r["v2"].get("correctness") == 2),
        "v1_dist": dict(collections.Counter(r["v1"]["correctness"] for r in recs)),
        "v2_dist": dict(collections.Counter(r["v2"].get("correctness") for r in recs)),
        "flips_to_2": len(flips),
    }
    (HERE / "rejudge_v2_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    print("\nflipped to correct (v2):")
    for r in flips:
        print("-", r["id"], "|", r["question"][:80])
        print("   v1:", r["v1"]["correctness"], "|", (r["v1"].get("reason") or "")[:120])
        print("   v2:", (r["v2"].get("reason") or "")[:120])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
