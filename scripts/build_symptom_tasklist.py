"""build_symptom_tasklist.py

Prepare the reading list for model-based symptom extraction.

The regex pass showed its own ceiling: it can attribute 22 species, because sentences in real
papers mix several viruses and a cut sentence loses the context that says who caused what. A
model reading the whole section keeps that context.

Only species that are actually in the symptom gap and have a full text on disk go into the
queue, and each species points at the paper that mentions it most often — that is the study most
likely to describe its symptoms.

Usage:
    python build_symptom_tasklist.py
    python build_symptom_tasklist.py --per-species 2 --limit 20
"""

from __future__ import annotations

import argparse
import csv
import glob
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GAP = ROOT / "src/knowledge/literature_gapfill"
OUT = GAP / "symptom_tasklist.json"


def load_results() -> list[dict]:
    best: dict[str, dict] = {}
    files = glob.glob(str(GAP / "fetch_results_part*.jsonl"))
    for extra in ("fetch_results.jsonl", "fetch_results_retry.jsonl"):
        p = GAP / extra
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


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--per-species", type=int, default=1)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--min-mentions", type=int, default=3)
    args = ap.parse_args()

    matrix = ROOT / "src/tools/coverage_audit" / "out" / "coverage_matrix.tsv"
    gap_sym, fam, species = set(), {}, set()
    with matrix.open(encoding="utf-8", errors="replace", newline="") as fh:
        for row in csv.DictReader(fh, delimiter="\t"):
            nm = row.get("ictv_name") or ""
            if not nm:
                continue
            species.add(nm)
            fam[nm] = row.get("family", "")
            if row.get("gap_symptom") == "1":
                gap_sym.add(nm)

    rows = [r for r in load_results()
            if r.get("status") == "completed" and r.get("body_path")
            and r.get("source") != "metadata_only"]

    # the matrix keeps a few higher taxa as rows; they are not species and cannot have symptoms
    def is_species(name: str) -> bool:
        return not re.search(r"(viridae|viricetes|virales|viroidae|satellitidae)$", name, re.I)

    by_species: dict[str, list[tuple[int, dict]]] = {}
    for r in rows:
        name = r.get("ictv_name") or ""
        if name not in gap_sym or not is_species(name):
            continue
        body = Path(r["body_path"])
        if not body.exists():
            continue
        try:
            text = body.read_text(encoding="utf-8", errors="replace")
        except Exception:
            continue
        mentions = text.lower().count(name.lower())
        if mentions < args.min_mentions:
            continue
        by_species.setdefault(name, []).append((mentions, r))

    queue = []
    for name, items in sorted(by_species.items(), key=lambda kv: -max(m for m, _ in kv[1])):
        items.sort(key=lambda x: -x[0])
        for mentions, r in items[: args.per_species]:
            queue.append({
                "virus": name,
                "family": fam.get(name, ""),
                "mentions": mentions,
                "body_path": r["body_path"],
                "doi": r.get("query", ""),
                "source": r.get("source", ""),
            })
    if args.limit:
        queue = queue[: args.limit]

    OUT.write_text(json.dumps(queue, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"gap species with a usable paper : {len(by_species)}")
    print(f"tasks queued                    : {len(queue)}")
    print(f"wrote {OUT.name}")
    print("\nfirst 10:")
    for q in queue[:10]:
        print(f"  {q['virus'][:40]:40s} mentions={q['mentions']:3d}  {Path(q['body_path']).name[:52]}")


if __name__ == "__main__":
    main()
