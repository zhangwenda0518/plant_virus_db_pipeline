"""run_fetch_batch.py

Fan the gap-fill fetch over several workers and merge the results afterwards.

Concurrency matters here: at roughly 36 s per paper, the 2,365 open-access papers behind the
917 species in the inventory are about 24 h of wall clock on one worker. Because three
processes appending to one JSONL interleaved a line during the inventory run, each worker
writes its own file and the parent merges them on completion.

Every worker re-reads all result files at start, so an interrupted batch resumes without
re-fetching anything that already came back complete.

Usage:
    python run_fetch_batch.py --workers 4                 # all OA papers
    python run_fetch_batch.py --workers 4 --per-species 2
    python run_fetch_batch.py --workers 1 --worker 0 --per-species 2   # one shard manually
    python run_fetch_batch.py --merge                     # merge shards, print summary
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
INVENTORY = HERE / "inventory" / "inventory.jsonl"
RESULTS = HERE / "fetch_results.jsonl"


def load_inventory() -> list[dict]:
    recs = []
    for line in INVENTORY.read_text(encoding="utf-8").splitlines():
        if line.strip():
            try:
                recs.append(json.loads(line))
            except Exception:
                pass
    return recs


def shard_files() -> list[Path]:
    return sorted(HERE.glob("fetch_results_part*.jsonl"))


def done_keys() -> set[str]:
    keys: set[str] = set()
    for path in shard_files() + ([RESULTS] if RESULTS.exists() else []):
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                r = json.loads(line)
            except Exception:
                continue
            if r.get("status") == "completed":
                keys.add(r.get("key", ""))
    return keys


def build_targets(per_species: int, min_oa: int) -> list[dict]:
    """One record per paper, ordered species by species so shards interleave neatly."""
    targets: list[dict] = []
    pool = [r for r in load_inventory() if r.get("n_oa", 0) >= min_oa]
    pool.sort(key=lambda r: (-r["n_oa"], r["ictv_name"]))
    for rec in pool:
        oa = rec.get("OA") or []
        picked = [o for o in oa if (o.get("doi") or o.get("pmcid"))][:per_species or None]
        for o in picked:
            targets.append({
                "ictv_name": rec["ictv_name"],
                "query": o.get("doi") or f"https://pmc.ncbi.nlm.nih.gov/articles/{o['pmcid']}/",
                "pmcid": o.get("pmcid") or "",
            })
    return targets


def run_worker(idx: int, total: int, targets: list[dict], out: Path, timeout: int) -> None:
    import fetch_gapfill as FG

    mine = targets[idx::total]
    done = done_keys()
    out.parent.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    n_ok = n_skip = n_fail = 0
    with out.open("a", encoding="utf-8") as fh:
        for k, t in enumerate(mine, 1):
            key = f"{t['ictv_name']}|{t['query']}"
            if key in done:
                n_skip += 1
                continue
            receipt = FG.fetch_one(t["query"], timeout=timeout) or {}
            row = {
                "key": key, "ictv_name": t["ictv_name"], "query": t["query"],
                "status": receipt.get("status"),
                "overall": (receipt.get("acceptance") or {}).get("overall"),
                "source": receipt.get("source"),
                "route": (receipt.get("acquisition") or {}).get("route"),
                "assets": (receipt.get("acceptance") or {}).get("asset_summary"),
                "body_path": receipt.get("body_path"),
                "n_symptom_figures": 0, "n_all_figures": 0, "figure_titles": [],
                "host_candidates": [], "vector_levels": {},
            }
            body = receipt.get("body_path")
            if body and Path(body).exists():
                import extract_gapfill as EX
                ext = EX.extract(Path(body), t["ictv_name"], None)
                row["n_symptom_figures"] = len(ext["symptom_figures"])
                row["n_all_figures"] = ext.get("n_figure_captions", 0)
                row["figure_titles"] = [f["caption"][:90] for f in ext["symptom_figures"]]
                row["vector_levels"] = {}
            if row["status"] == "completed":
                n_ok += 1
            else:
                n_fail += 1
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
            fh.flush()
            rate = (time.time() - t0) / max(k, 1)
            left = rate * (len(mine) - k) / 60
            print(f"w{idx} [{k}/{len(mine)}] {row['status']:12s} "
                  f"{(row['source'] or '-'):16s} {t['ictv_name'][:30]:30s} ETA {left:5.0f} min",
                  flush=True)
    print(f"w{idx} done: ok={n_ok} fail={n_fail} skip={n_skip} "
          f"in {(time.time() - t0) / 60:.1f} min", flush=True)


def merge() -> None:
    seen: dict[str, dict] = {}
    for path in shard_files() + ([RESULTS] if RESULTS.exists() else []):
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                r = json.loads(line)
            except Exception:
                continue
            key = r.get("key", "")
            if not key:
                continue
            # a later completed result beats an earlier failure
            if key not in seen or r.get("status") == "completed":
                seen[key] = r
    with RESULTS.open("w", encoding="utf-8") as fh:
        for r in seen.values():
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    ok = sum(1 for r in seen.values() if r.get("status") == "completed")
    print(f"merged {len(seen)} records into {RESULTS.name}: {ok} completed, "
          f"{len(seen) - ok} other")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--worker", type=int, default=-1, help="run only this shard index")
    ap.add_argument("--per-species", type=int, default=0, help="0 = every OA paper")
    ap.add_argument("--min-oa", type=int, default=1)
    ap.add_argument("--timeout", type=int, default=90)
    ap.add_argument("--merge", action="store_true")
    args = ap.parse_args()

    if args.merge:
        merge()
        return

    targets = build_targets(args.per_species, args.min_oa)
    print(f"targets: {len(targets)} papers across {args.workers} worker(s)")

    if args.worker >= 0:
        run_worker(args.worker, args.workers, targets,
                   HERE / f"fetch_results_part{args.worker}.jsonl", args.timeout)
        return

    procs = []
    for i in range(args.workers):
        cmd = [sys.executable, str(HERE / "run_fetch_batch.py"), "--workers", str(args.workers),
               "--worker", str(i), "--per-species", str(args.per_species),
               "--min-oa", str(args.min_oa), "--timeout", str(args.timeout)]
        log = (HERE / f"_worker{i}.log").open("w", encoding="utf-8")
        procs.append((i, subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT), log))
        print(f"started worker {i}")
        time.sleep(2)

    worst = 0
    for i, p, log in procs:
        p.wait()
        log.close()
        worst = max(worst, p.returncode or 0)
    print(f"all workers exited (worst code {worst}); merging")
    merge()


if __name__ == "__main__":
    main()
