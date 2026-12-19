# -*- coding: utf-8 -*-
"""Measure answer comprehensiveness: fraction of question-relevant fragment facts
that the generated answer covers (LLM-judged), stratified 10 per source.

    E2E_QUERY_URL=http://.../query python src/knowledge/rag/eval_comprehensiveness.py \
        --limit 40 --workers 3 --tag before
Outputs eval/comprehensiveness_<tag>.jsonl + comprehensiveness_summary_<tag>.json
"""
from __future__ import annotations

import argparse
import json
import os
import random
import re
import sys
import threading
import time
import urllib.request
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent.parent
EVAL = ROOT / "src/knowledge/rag" / "eval"
QUERY_URL = os.environ.get("E2E_QUERY_URL", "http://39.106.101.94/knowledge/query")
CHAT_URL = "https://api.deepseek.com/chat/completions"
LOCK = threading.Lock()

JUDGE_PROMPT = """You are evaluating answer comprehensiveness for a plant-virology RAG system.
Given: a question, numbered retrieved fragments, and the generated answer.
Step 1: list the DISTINCT facts in the fragments that are relevant to the question
(relevant = helps answer it; ignore boilerplate/citations/lists-of-reference noise).
Step 2: check which of those facts the answer covers.
Return JSON only:
{"relevant_facts": ["fact1", "fact2", ...],
 "covered": [0, 2, ...],
 "missing": [1, ...],
 "coverage": 0.0-1.0,
 "note": "one short sentence"}
Be strict: a fact counts as covered only if the answer states its substance (not a vague mention).

Question: %s

Fragments:
%s

Answer:
%s
"""


def api_key() -> str:
    src = ROOT / "src/knowledge/symptom_harvest" / "harvest_symptoms.py"
    m = re.search(r"DEFAULT_KEY\s*=\s*['\"]([^'\"]+)",
                  src.read_text(encoding="utf-8", errors="replace"))
    return m.group(1) if m else ""


def post_json(url, payload, timeout=180):
    body = json.dumps(payload).encode()
    req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", "replace"))


def chat(payload, key, timeout=120):
    body = json.dumps(payload).encode()
    req = urllib.request.Request(CHAT_URL, data=body, headers={
        "Content-Type": "application/json", "Authorization": "Bearer " + key})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", "replace"))


def judge_one(q, fragments, answer, key) -> dict:
    def ftext(f):
        return f.get("text") if isinstance(f, dict) else str(f)
    frag_txt = "\n".join("[%d] %s" % (i, (ftext(f) or "")[:800])
                         for i, f in enumerate(fragments, 1))
    payload = {"model": "deepseek-chat", "temperature": 0,
               "messages": [{"role": "user",
                             "content": JUDGE_PROMPT % (q, frag_txt, answer[:4000])}],
               "response_format": {"type": "json_object"}}
    try:
        resp = chat(payload, key)
        out = json.loads(resp["choices"][0]["message"]["content"])
        return {"relevant_facts": out.get("relevant_facts", []),
                "covered": out.get("covered", []),
                "missing": out.get("missing", []),
                "coverage": float(out.get("coverage", 0)),
                "note": str(out.get("note", ""))[:200]}
    except Exception as e:  # noqa: BLE001
        return {"relevant_facts": [], "covered": [], "missing": [],
                "coverage": -1, "note": "judge error: %s" % str(e)[:80]}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=40)
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--tag", default="before")
    args = ap.parse_args()
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

    rows = [json.loads(l) for l in (EVAL / "eval_dataset_v1_clean.jsonl")
            .read_text(encoding="utf-8").splitlines() if l.strip()]
    by_src = defaultdict(list)
    for r in rows:
        by_src[r["anchors"][0]["source"]].append(r)
    rng = random.Random(77)
    sample = []
    for src in sorted(by_src):
        pool = by_src[src][:]
        rng.shuffle(pool)
        sample.extend(pool[: max(1, args.limit // 4)])
    sample = sample[:args.limit]
    print("questions:", len(sample), "url:", QUERY_URL, flush=True)

    key = api_key()
    out_path = EVAL / ("comprehensiveness_%s.jsonl" % args.tag)
    done_ids = set()
    if out_path.exists():
        for l in out_path.read_text(encoding="utf-8").splitlines():
            if l.strip():
                done_ids.add(json.loads(l)["id"])

    def work(r):
        try:
            resp = post_json(QUERY_URL, {"query": r["question"]}, timeout=180)
        except Exception as e:  # noqa: BLE001
            return {"id": r["id"], "error": str(e)[:100]}
        frags = (resp.get("fragments") or [])[:12]
        res = judge_one(r["question"], frags, resp.get("answer") or "", key)
        return {"id": r["id"], "source": r["anchors"][0]["source"],
                "n_fragments": len(frags), "answer_len": len(resp.get("answer") or ""),
                **res}

    results = []
    with out_path.open("a", encoding="utf-8") as f:
        with ThreadPoolExecutor(max_workers=args.workers) as ex:
            futs = [ex.submit(work, r) for r in sample if r["id"] not in done_ids]
            for i, fut in enumerate(as_completed(futs), 1):
                res = fut.result()
                results.append(res)
                f.write(json.dumps(res, ensure_ascii=False) + "\n")
                f.flush()
                if i % 10 == 0:
                    print("  %d/%d" % (i, len(futs)), flush=True)

    ok = [r for r in results if r.get("coverage", -1) >= 0]
    covs = [r["coverage"] for r in ok]
    per = defaultdict(list)
    for r in ok:
        per[r.get("source", "?")].append(r["coverage"])
    summary = {"tag": args.tag, "n": len(results), "n_judge_ok": len(ok),
               "mean_coverage": round(sum(covs) / len(covs), 4) if covs else None,
               "p50_coverage": round(sorted(covs)[len(covs) // 2], 4) if covs else None,
               "full_coverage_rate": round(sum(1 for c in covs if c >= 0.99) / len(covs), 4) if covs else None,
               "mean_fragments": round(sum(r.get("n_fragments", 0) for r in results)
                                       / max(len(results), 1), 2),
               "by_source": {s: round(sum(v) / len(v), 4) for s, v in sorted(per.items())},
               "generated": time.strftime("%Y-%m-%d %H:%M")}
    (EVAL / ("comprehensiveness_summary_%s.json" % args.tag)).write_text(
        json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
