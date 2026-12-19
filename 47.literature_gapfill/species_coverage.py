"""species_coverage.py

Answer the question the figure hunt is actually about: how many gap species ended up with
at least one usable photograph, and how far that is from the pool we started with.

Reports three layers, because "we got pictures" means different things at each:
    all gap species      every species the inventory flagged as missing a photo
    species with papers  those that had at least one open-access paper to try
    species with a body  those where a full text came back and was graded
    species with figures those where the grader proposed at least one candidate

Verdicts recorded in review/selection.tsv, when present, split candidates into kept and
dropped so the final count reflects human review rather than the grader alone.

Usage:
    python species_coverage.py
    python species_coverage.py --tsv species_coverage.tsv
"""

from __future__ import annotations

import argparse
import csv
import glob
import json
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
INVENTORY = HERE / "inventory" / "inventory.jsonl"
SELECTION = HERE / "review" / "selection.tsv"


def load_results() -> list[dict]:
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


def load_kept() -> set[str]:
    if not SELECTION.exists():
        return set()
    out = set()
    for i, line in enumerate(SELECTION.read_text(encoding="utf-8").splitlines()):
        p = line.split("\t")
        if i and len(p) >= 2 and p[1] == "keep":
            out.add(p[3])
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tsv", default="")
    args = ap.parse_args()

    inv = []
    for line in INVENTORY.read_text(encoding="utf-8").splitlines():
        if line.strip():
            try:
                inv.append(json.loads(line))
            except Exception:
                pass
    rows = load_results()
    kept_species = load_kept()

    with_papers = {r["ictv_name"] for r in inv if r.get("n_oa", 0) > 0}
    with_body = {r["ictv_name"] for r in rows
                 if r.get("status") == "completed" and r.get("source") != "metadata_only"
                 and r.get("body_path")}
    with_fig = {r["ictv_name"] for r in rows if (r.get("n_symptom_figures") or 0) > 0}

    print(f"gap species in inventory : {len(inv)}")
    print(f"  with an OA paper       : {len(with_papers)}")
    print(f"  full text recovered    : {len(with_body)}")
    print(f"  candidate figure found : {len(with_fig)}")
    if kept_species:
        print(f"  figure kept by reviewer: {len(kept_species)}")

    per = defaultdict(lambda: {"papers": 0, "body": 0, "figs": 0})
    for r in rows:
        d = per[r["ictv_name"]]
        d["papers"] += 1
        if r.get("status") == "completed" and r.get("source") != "metadata_only":
            d["body"] += 1
        d["figs"] += r.get("n_symptom_figures") or 0

    if args.tsv:
        out = HERE / args.tsv
        with out.open("w", encoding="utf-8", newline="") as fh:
            w = csv.writer(fh, delimiter="\t")
            w.writerow(["ictv_name", "papers_tried", "full_text", "candidate_figs",
                        "kept_by_reviewer"])
            for name in sorted(per, key=lambda k: (-per[k]["figs"], k)):
                d = per[name]
                w.writerow([name, d["papers"], d["body"], d["figs"],
                            "yes" if name in kept_species else ""])
        print(f"wrote {out.name}")

    no_fig = sorted(with_papers - with_fig)
    print(f"\nOA species still without any candidate: {len(no_fig)}")
    for name in no_fig[:15]:
        print(f"  {name}")


if __name__ == "__main__":
    main()
