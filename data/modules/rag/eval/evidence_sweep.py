# -*- coding: utf-8 -*-
"""Retrieval-only sweep over the production service's /debug/retrieve endpoint.

Dumps the exact fragments the live pipeline returns for a (top_k, per_doc_cap)
grid, so evidence coverage can be scored offline. No generation, no LLM cost.

    KNOWLEDGE_DEBUG_TOKEN=... python evidence_sweep.py \
        --url http://127.0.0.1:5002/debug/retrieve --out evidence_sweep_out.jsonl
"""
from __future__ import annotations

import argparse
import json
import os
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import requests

HERE = Path(__file__).resolve().parent
CONFIGS = [(3, 12, 1, 0), (3, 12, 1, 1), (4, 12, 1, 1), (4, 16, 1, 1), (2, 9, 1, 1)]


def log(msg):
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--spans", default=str(HERE / "gold_spans_probe160.jsonl"))
    ap.add_argument("--out", default=str(HERE / "evidence_sweep_out.jsonl"))
    ap.add_argument("--url", default="http://127.0.0.1:5002/debug/retrieve")
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--timeout", type=float, default=90)
    ap.add_argument("--configs", default="",
                    help="cap,top_k,expand,lookup pairs separated by ';'")
    args = ap.parse_args()

    token = os.environ.get("KNOWLEDGE_DEBUG_TOKEN", "")
    if not token:
        raise SystemExit("KNOWLEDGE_DEBUG_TOKEN not set")
    global CONFIGS
    if args.configs:
        CONFIGS = [tuple(int(x) for x in c.split(",")) for c in args.configs.split(";") if c.strip()]
    rows = [json.loads(l) for l in open(args.spans, encoding="utf-8") if l.strip()]
    log(f"questions={len(rows)} configs={CONFIGS} url={args.url}")

    def one(cfg, cap, tk, ex, lk, q):
        try:
            r = requests.post(args.url,
                              json={"q": q["question"], "top_k": tk, "per_doc_limit": cap,
                                    "expand_struct": ex, "struct_lookup": lk},
                              headers={"X-Debug-Token": token},
                              timeout=args.timeout)
            r.raise_for_status()
            d = r.json()
            return cfg, {"cfg": cfg, "id": q["id"], "frags": d.get("frags") or [],
                         "info": d.get("info"), "retrieve_ms": d.get("retrieve_ms")}
        except Exception as e:  # noqa: BLE001
            return cfg, {"cfg": cfg, "id": q["id"], "frags": [],
                         "error": str(e)[:200]}

    t0 = time.time()
    n = 0
    with open(args.out, "w", encoding="utf-8") as f, \
            ThreadPoolExecutor(max_workers=args.workers) as pool:
        for cap, tk, ex, lk in CONFIGS:
            cfg = f"cap{cap}_k{tk}_e{ex}_l{lk}"
            t = time.time()
            futs = [pool.submit(one, cfg, cap, tk, ex, lk, r) for r in rows]
            for fut in as_completed(futs):
                _, rec = fut.result()
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
                n += 1
            f.flush()
            log(f"{cfg} done {len(rows)} in {time.time()-t:.0f}s")
    log(f"ALL DONE {n} rows in {time.time()-t0:.0f}s -> {args.out}")


if __name__ == "__main__":
    main()
