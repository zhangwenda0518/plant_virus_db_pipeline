"""diagnose_failures.py

Group failed and timed-out fetches so the overnight run reports why papers were missed
rather than just how many. Kept because the same grouping is needed after every batch.

Usage:
    python diagnose_failures.py
    python diagnose_failures.py --samples 12
"""

from __future__ import annotations

import argparse
import collections
import glob
import json
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
DOI_PREFIX = re.compile(r"(10\.\d+)/")


def load() -> list[dict]:
    """One record per paper key. The worker shards and the merged table overlap."""
    best: dict[str, dict] = {}
    files = glob.glob(str(HERE / "fetch_results_part*.jsonl"))
    for extra in ("fetch_results.jsonl", "fetch_results_retry.jsonl"):
        p = HERE / extra
        if p.exists():
            files.append(str(p))
    for f in files:
        for line in Path(f).read_text(encoding="utf-8", errors="replace").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except Exception:
                continue
            key = r.get("key") or r.get("query") or str(len(best))
            if key not in best or r.get("status") == "completed":
                best[key] = r
    return list(best.values())


def label(row: dict) -> str:
    q = row.get("query", "")
    m = DOI_PREFIX.search(q)
    if m:
        return m.group(1)
    return "PMC" if "pmc" in q.lower() else "other"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--samples", type=int, default=10)
    ap.add_argument("--blocks", type=int, default=0,
                    help="split the run into N consecutive blocks and report the rate per block")
    args = ap.parse_args()

    rows = load()
    status = collections.Counter(r.get("status") for r in rows)
    total = len(rows)
    print(f"records {total}")
    for k, v in status.most_common():
        print(f"  {k:14s} {v:5d}  {100 * v / total:5.1f}%")

    body = sum(1 for r in rows
               if r.get("status") == "completed" and r.get("source") != "metadata_only"
               and r.get("body_path"))
    meta = sum(1 for r in rows if r.get("source") == "metadata_only")
    print(f"\nfull text body : {body} ({100 * body / total:.1f}%)")
    print(f"metadata only  : {meta} ({100 * meta / total:.1f}%)")

    bad = [r for r in rows if r.get("status") in ("failed", "timeout")]
    by = collections.Counter(f"{r.get('status')}/{label(r)}" for r in bad)
    print("\nfailures by publisher prefix:")
    for k, v in by.most_common(15):
        print(f"  {k:22s} {v}")

    print(f"\nsamples ({min(args.samples, len(bad))} of {len(bad)}):")
    for r in bad[: args.samples]:
        print(f"  {r.get('status'):8s} {r.get('query','')[:52]:52s} {r.get('ictv_name','')[:30]}")

    if args.blocks:
        # A cumulative rate that looks frozen between two checkpoints can be an artefact of a
        # stuck counter; per-block rates show whether the yield really is uniform.
        print(f"\nfull-text rate per block of the run ({args.blocks} blocks):")
        step = max(len(rows) // args.blocks, 1)
        for start in range(0, len(rows), step):
            block = rows[start:start + step]
            if not block:
                continue
            ok = sum(1 for r in block if r.get("status") == "completed"
                     and r.get("source") != "metadata_only" and r.get("body_path"))
            print(f"  {start:5d}-{start + len(block) - 1:<5d} n={len(block):4d} "
                  f"full text {ok:4d}  {100 * ok / len(block):5.1f}%")


if __name__ == "__main__":
    main()
