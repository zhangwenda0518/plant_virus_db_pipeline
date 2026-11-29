# -*- coding: utf-8 -*-
"""Offline A/B for the completeness pass on fixed drafts.

Reads eval/verify_pass_paired_judged.jsonl (question, gold, draft, fragments,
sources, draft_verdict), rewrites each draft with completeness.complete(), then
judges the rewritten answer with the SAME judge used for the draft. Nothing is
retrieved, nothing is served, nothing is restarted.

    python -I -X utf8 6.knowledge_rag/eval/run_completeness_paired.py --workers 3
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))              # completeness.py
sys.path.insert(0, str(ROOT.parent / "6.knowledge_rag"))

import completeness as C                    # noqa: E402
import eval_e2e_rag as E                    # noqa: E402


def log(msg):
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--paired", default=str(HERE / "verify_pass_paired_judged.jsonl"))
    ap.add_argument("--out", default=str(HERE / "completeness_paired.jsonl"))
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()

    rows = [json.loads(l) for l in open(args.paired, encoding="utf-8") if l.strip()]
    if args.limit:
        rows = rows[: args.limit]
    key = E.api_key()
    log(f"rows={len(rows)} workers={args.workers}")

    def work(row):
        t0 = time.time()
        try:
            ans, info = C.complete(row["question"], row["fragments"], row["draft"], key,
                                   timeout=150)
        except Exception as e:  # noqa: BLE001
            ans, info = row["draft"], {"status": "exception", "error": str(e)[:160]}
        item = {"question": row["question"], "answer": row.get("gold", "")}
        res = {"answer": ans, "sources": row.get("sources") or []}
        try:
            verdict = E.judge(item, res, key)
        except Exception as e:  # noqa: BLE001
            verdict = {"correctness": 0, "grounded": 0, "hallucination": 0,
                       "reason": f"judge error: {e}"[:160]}
        return {"id": row["id"], "question": row["question"], "gold": row.get("gold", ""),
                "draft": row["draft"], "new": ans, "cinfo": info,
                "draft_verdict": row.get("draft_verdict"), "new_verdict": verdict,
                "ms": int((time.time() - t0) * 1000)}

    done = 0
    with open(args.out, "w", encoding="utf-8") as f, \
            ThreadPoolExecutor(max_workers=args.workers) as pool:
        futs = {pool.submit(work, r): r for r in rows}
        for fut in as_completed(futs):
            rec = fut.result()
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            f.flush()
            done += 1
            if done % 10 == 0:
                log(f"  {done}/{len(rows)}")

    recs = [json.loads(l) for l in open(args.out, encoding="utf-8") if l.strip()]
    ok = [r for r in recs if r.get("draft_verdict")]
    b = sum(1 for r in ok if r["draft_verdict"]["correctness"] < 2 and r["new_verdict"]["correctness"] == 2)
    c = sum(1 for r in ok if r["draft_verdict"]["correctness"] == 2 and r["new_verdict"]["correctness"] < 2)
    N = b + c
    p = 2 * sum(math.comb(N, j) * 0.5 ** N for j in range(0, min(b, c) + 1)) if N else 1.0
    base = sum(1 for r in ok if r["draft_verdict"]["correctness"] == 2) / max(len(ok), 1)
    new = sum(1 for r in ok if r["new_verdict"]["correctness"] == 2) / max(len(ok), 1)
    changed = sum(1 for r in recs if r["cinfo"].get("changed"))
    mean_ms = sum(r["cinfo"].get("ms", 0) for r in recs) / max(len(recs), 1)
    summary = {
        "n": len(ok),
        "draft_correct": round(base, 4), "new_correct": round(new, 4),
        "delta_pp": round((new - base) * 100, 2),
        "improved": b, "regressed": c, "mcnemar_p": round(min(p, 1.0), 6),
        "changed": changed,
        "refusal_drafts": sum(1 for r in recs if r["cinfo"].get("refusal")),
        "refusal_recovered": sum(1 for r in recs if r["cinfo"].get("refusal")
                                 and r["new_verdict"]["correctness"] == 2),
        "status": {s: sum(1 for r in recs if r["cinfo"].get("status") == s)
                   for s in ("ok", "degenerate", "error", "skipped", "exception")},
        "mean_pass_ms": round(mean_ms),
    }
    (HERE / "completeness_paired_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    log(json.dumps(summary, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
