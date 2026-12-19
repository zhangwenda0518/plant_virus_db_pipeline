#!/usr/bin/env python3
"""Draw the manual-review sample for the PVDB-I isolate layer.

Writes two TSVs under out/isolate_review/:
  sample_<N>.tsv    random active entities with two sample titles per entity,
                    plus empty verdict/note columns for a curator
  review_queue.tsv  entities that are already flagged (multi-country or
                    geo-like designation) and are not published as pages

The sample is seeded, so the same snapshot always yields the same 200 rows.

Usage
  python scripts/sample_isolate_review.py
  python scripts/sample_isolate_review.py --n 300 --seed 7
"""
from __future__ import annotations

import argparse
import csv
import random
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "site"
OUT = ROOT / "out" / "isolate_review"

FIELDS = [
    "isolate_id", "species_ictv", "designation_raw", "n_accessions", "n_segments",
    "n_countries", "n_hosts", "hosts", "countries", "sample_titles", "verdict", "note",
]


def read_tsv(path: Path) -> list[dict]:
    with open(path, encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh, delimiter="\t"))


def row_for(entity: dict, members: list[dict]) -> dict:
    titles = " || ".join(
        (m.get("genbank_title") or "")[:160] for m in members[:2]
    )
    return {
        "isolate_id": entity["isolate_id"],
        "species_ictv": entity["species_ictv"],
        "designation_raw": entity.get("designation_raw") or entity["designation_canon"],
        "n_accessions": entity["n_accessions"],
        "n_segments": entity.get("n_segments", ""),
        "n_countries": entity.get("n_countries", ""),
        "n_hosts": entity.get("n_hosts", ""),
        "hosts": entity.get("hosts", ""),
        "countries": entity.get("countries", ""),
        "sample_titles": titles,
        "verdict": "",
        "note": "",
    }


def write(path: Path, rows: list[dict]) -> None:
    with open(path, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS, delimiter="\t", lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--index", type=Path, default=DATA / "isolate_index.tsv")
    ap.add_argument("--accessions", type=Path, default=DATA / "isolate_accessions.tsv")
    ap.add_argument("--out", type=Path, default=OUT)
    ap.add_argument("--n", type=int, default=200)
    ap.add_argument("--seed", type=int, default=42)
    args = ap.parse_args()

    index = read_tsv(args.index)
    accessions = read_tsv(args.accessions)
    by_id: dict[str, list[dict]] = defaultdict(list)
    for a in accessions:
        by_id[a["isolate_id"]].append(a)

    active = [r for r in index if r["status"] == "active"]
    review = [r for r in index if r["status"] == "review"]

    rng = random.Random(args.seed)
    sample = rng.sample(active, min(args.n, len(active)))
    sample.sort(key=lambda r: -int(r["n_accessions"]))

    args.out.mkdir(parents=True, exist_ok=True)
    sample_path = args.out / f"sample_{len(sample)}.tsv"
    write(sample_path, [row_for(e, by_id.get(e["isolate_id"], [])) for e in sample])
    write(args.out / "review_queue.tsv",
          [row_for(e, by_id.get(e["isolate_id"], [])) for e in review])

    print(f"active={len(active)} review={len(review)}")
    print(f"wrote {sample_path} ({len(sample)} rows, seed={args.seed})")
    print(f"wrote {args.out / 'review_queue.tsv'} ({len(review)} rows)")
    print("Fill verdict with keep|split|merge|drop and a one-line note, then "
          "compute precision = keep / total.")


if __name__ == "__main__":
    main()
