"""fetch_gapfill.py

Stage 2 of the gap-fill pipeline: turn inventory entries into downloaded full text and
graded symptom figures.

For each selected species it takes the open-access papers recorded in inventory.jsonl, asks
paper-fetch for the full text plus body assets, then runs extract_gapfill over the resulting
body.md to grade the figures and pull symptom sentences, hosts and vectors.

Everything is appended to fetch_results.jsonl as each paper finishes, so an interrupted run
resumes without re-downloading.

Usage:
    python fetch_gapfill.py --top 8 --per-species 3
    python fetch_gapfill.py --names "Begomovirus vignaradiataindiaense" --per-species 2
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import extract_gapfill as EX  # noqa: E402

HERE = Path(__file__).resolve().parent
INVENTORY = HERE / "inventory" / "inventory.jsonl"
PAPERS = HERE / "papers"
RESULTS = HERE / "fetch_results.jsonl"


def load_inventory() -> list[dict]:
    recs = []
    for line in INVENTORY.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            try:
                recs.append(json.loads(line))
            except Exception:
                pass
    return recs


def done_keys() -> set[str]:
    """Keys that finished successfully. Failures are retried on the next run."""
    keys: set[str] = set()
    if not RESULTS.exists():
        return keys
    for line in RESULTS.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            r = json.loads(line)
        except Exception:
            continue
        if r.get("status") == "completed":
            keys.add(r.get("key", ""))
    return keys


def fetch_one(query: str, timeout: int = 300) -> dict | None:
    """Call paper-fetch and return its v2 receipt, or None on failure."""
    cmd = ["paper-fetch", "fetch", "--preset", "archive", "--query", query,
           "--output-dir", str(PAPERS), "--asset-profile", "body", "--progress", "none"]
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8-sig",
                           errors="replace", timeout=timeout)
    except subprocess.TimeoutExpired:
        return {"status": "timeout"}
    out = (p.stdout or "").strip()
    if not out:
        return {"status": "no_output", "stderr": (p.stderr or "")[-300:]}
    try:
        return json.loads(out)
    except Exception:
        return {"status": "unparsed", "raw": out[:300]}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--top", type=int, default=0, help="take the N highest-ranked species")
    ap.add_argument("--names", nargs="*", default=None)
    ap.add_argument("--per-species", type=int, default=3)
    ap.add_argument("--min-s", type=int, default=3)
    ap.add_argument("--min-oa", type=int, default=3)
    args = ap.parse_args()

    recs = load_inventory()
    if args.names:
        want = {n.lower() for n in args.names}
        targets = [r for r in recs if r["ictv_name"].lower() in want]
    else:
        pool = [r for r in recs if r["n_S"] >= args.min_s and r["n_oa"] >= args.min_oa]
        pool.sort(key=lambda r: (-r["n_S"], -r["n_oa"]))
        targets = pool[: args.top or 5]

    print(f"species: {len(targets)}")
    done = done_keys()
    t0 = time.time()
    n_papers = 0

    with RESULTS.open("a", encoding="utf-8") as fh:
        for si, rec in enumerate(targets, 1):
            oa = rec.get("OA") or []
            picked = [o for o in oa if (o.get("doi") or o.get("pmcid"))][: args.per_species]
            print(f"[{si}/{len(targets)}] {rec['ictv_name'][:44]}  ({len(picked)} papers)")
            for o in picked:
                query = o.get("doi") or f"https://pmc.ncbi.nlm.nih.gov/articles/{o['pmcid']}/"
                key = f"{rec['ictv_name']}|{query}"
                if key in done:
                    print(f"    skip (done) {query}")
                    continue
                receipt = fetch_one(query) or {}
                n_papers += 1
                row = {
                    "key": key, "ictv_name": rec["ictv_name"], "query": query,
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
                    ext = EX.extract(Path(body), rec["ictv_name"], None)
                    row["n_symptom_figures"] = len(ext["symptom_figures"])
                    row["n_all_figures"] = ext.get("n_figure_captions", 0)
                    row["figure_titles"] = [f["caption"][:90] for f in ext["symptom_figures"]]
                    row["host_candidates"] = [h["name"] for h in ext["host_candidates"][:3]]
                    lv: dict[str, int] = {}
                    for v in ext["vector_items"]:
                        lv[v["level"]] = lv.get(v["level"], 0) + 1
                    row["vector_levels"] = lv
                fh.write(json.dumps(row, ensure_ascii=False) + "\n")
                fh.flush()
                print(f"    {row['status']:10s} {row['source'] or '-':18s} "
                      f"symptom_figs={row['n_symptom_figures']}  {query[:60]}")

    dt = (time.time() - t0) / 60
    print(f"papers fetched: {n_papers} in {dt:.1f} min")


if __name__ == "__main__":
    main()
