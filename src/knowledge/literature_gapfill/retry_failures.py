"""retry_failures.py

Re-fetch the papers that failed the first time, one publisher at a time.

The failure pattern in the first pass was not random: MDPI alternated success and timeout
while BMC failed outright. Four workers hitting the same publisher at once is the simplest
explanation for the first pattern, so this retry keeps a single worker per publisher and only
parallelises across publishers. Each attempt also gets a longer timeout than the bulk run.

Two modes:
    --via-unpaywall   ask Unpaywall for a free copy and use that URL instead of the DOI, which
                      is the only route for publishers that do not serve HTML to us at all
    default           retry the original DOI or PMC link

Results land in fetch_results_retry.jsonl and are merged into the main table afterwards.

Usage:
    python retry_failures.py --dry-run
    python retry_failures.py --timeout 180 --max-parallel 4
    python retry_failures.py --via-unpaywall
"""

from __future__ import annotations

import argparse
import collections
import glob
import json
import re
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
RETRY = HERE / "fetch_results_retry.jsonl"
DOI_PREFIX = re.compile(r"(10\.\d+)/")
UA = "plant-virus-db-gapfill/1.0 (mailto:noreply@example.org)"


def load_all() -> list[dict]:
    rows = []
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
                rows.append(json.loads(line))
            except Exception:
                pass
    return rows


def prefix(query: str) -> str:
    m = DOI_PREFIX.search(query)
    if m:
        return m.group(1)
    return "PMC" if "pmc" in query.lower() else "other"


def failed_rows(rows: list[dict]) -> list[dict]:
    """Latest status wins: a paper that succeeded in a later file is not retried."""
    best: dict[str, dict] = {}
    for r in rows:
        key = r.get("key", "")
        if not key:
            continue
        if key not in best or r.get("status") == "completed":
            best[key] = r
    return [r for r in best.values() if r.get("status") in ("failed", "timeout")]


def unpaywall_url(doi: str) -> str | None:
    url = f"https://api.unpaywall.org/v2/{urllib.parse.quote(doi)}?email=noreply@example.org"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=25) as fh:
            data = json.load(fh)
    except Exception:
        return None
    best = data.get("best_oa_location") or {}
    pmc = (best.get("url_for_pdf") or "").replace(".pdf", "") if best.get("url_for_pdf") else ""
    for cand in (best.get("url"), best.get("url_for_pdf")):
        if cand:
            # a PMC copy is the most reliable source we can actually parse
            if "pmc" in cand.lower() or "europepmc" in cand.lower():
                return cand
    if data.get("best_oa_location", {}).get("url_for_landing_page"):
        return data["best_oa_location"]["url_for_landing_page"]
    return (best.get("url") or pmc or None)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--timeout", type=int, default=180)
    ap.add_argument("--max-parallel", type=int, default=4, help="publishers processed at once")
    ap.add_argument("--concurrency", type=int, default=4, help="total requests in flight")
    ap.add_argument("--host-parallel", type=int, default=1,
                    help="shards per large publisher; 1 keeps a publisher strictly serial")
    ap.add_argument("--via-unpaywall", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()

    import fetch_gapfill as FG
    import extract_gapfill as EX

    rows = load_all()
    todo = failed_rows(rows)
    if args.limit:
        todo = todo[: args.limit]
    groups: dict[str, list[dict]] = collections.defaultdict(list)
    for r in todo:
        groups[prefix(r.get("query", ""))].append(r)

    print(f"retrying {len(todo)} papers across {len(groups)} publisher groups")
    for k, v in sorted(groups.items(), key=lambda kv: -len(kv[1])):
        print(f"  {k:12s} {len(v)}")
    if args.dry_run:
        return

    done_keys = {r.get("key") for r in rows if r.get("status") == "completed"}

    def handle_group(name: str, items: list[dict]) -> None:
        with RETRY.open("a", encoding="utf-8") as fh:
            for r in items:
                key = r["key"]
                if key in done_keys:
                    continue
                query = r.get("query", "")
                if args.via_unpaywall and query.startswith("10."):
                    alt = unpaywall_url(query)
                    if alt:
                        query = alt
                receipt = FG.fetch_one(query, timeout=args.timeout) or {}
                row = {
                    "key": key, "ictv_name": r.get("ictv_name", ""), "query": query,
                    "status": receipt.get("status"),
                    "overall": (receipt.get("acceptance") or {}).get("overall"),
                    "source": receipt.get("source"),
                    "route": (receipt.get("acquisition") or {}).get("route"),
                    "assets": (receipt.get("acceptance") or {}).get("asset_summary"),
                    "body_path": receipt.get("body_path"),
                    "retry": True, "original_query": r.get("query", ""),
                    "n_symptom_figures": 0, "n_all_figures": 0, "figure_titles": [],
                    "host_candidates": [], "vector_levels": {},
                }
                body = receipt.get("body_path")
                if body and Path(body).exists() and row["status"] == "completed":
                    ext = EX.extract(Path(body), row["ictv_name"], None)
                    row["n_symptom_figures"] = len(ext["symptom_figures"])
                    row["n_all_figures"] = ext.get("n_figure_captions", 0)
                    row["figure_titles"] = [f["caption"][:90] for f in ext["symptom_figures"]]
                fh.write(json.dumps(row, ensure_ascii=False) + "\n")
                fh.flush()
                print(f"[{name}] {row['status']:12s} {(row['source'] or '-'):16s} "
                      f"{row['ictv_name'][:30]:30s} {query[:52]}", flush=True)

    with ThreadPoolExecutor(max_workers=args.concurrency) as pool:
        units = []
        for k, v in groups.items():
            # Only split a publisher when the queue is long enough to be worth the risk of
            # tripping its rate limit again; small groups stay strictly serial.
            per = args.host_parallel if len(v) >= args.host_parallel * 6 else 1
            for i in range(per):
                units.append((f"{k}#{i + 1}/{per}" if per > 1 else k, v[i::per]))
        print(f"\n{len(units)} parallel units across {len(groups)} publishers")
        futures = [pool.submit(handle_group, name, items) for name, items in units]
        for f in futures:
            f.result()

    print(f"retry finished, wrote {RETRY.name}")


if __name__ == "__main__":
    main()
