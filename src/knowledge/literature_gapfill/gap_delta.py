"""gap_delta.py

Compare the gap matrix before and after the literature pass, per species.

Coverage summary numbers are aggregate and easy to over-read; this joins the species the
pipeline actually produced against src/tools/coverage_audit/out/coverage_matrix.tsv so each claimed
gain can be traced to a species that was flagged as missing that dimension.

Counts kept here are deliberately conservative:
    photo   a species counts only when the reviewer kept at least one figure
    symptom a species counts only when a sentence named the virus
The candidate-only numbers are reported separately, since those still need review.

Usage:
    python gap_delta.py
    python gap_delta.py --tsv gap_delta.tsv
"""

from __future__ import annotations

import argparse
import collections
import csv
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
MATRIX = HERE.parent.parent.parent / "src/tools/coverage_audit" / "out" / "coverage_matrix.tsv"
REVIEW = HERE / "review" / "review.tsv"
SYMPTOM = HERE / "symptom_named.tsv"


def load_matrix() -> dict[str, dict]:
    out: dict[str, dict] = {}
    with MATRIX.open(encoding="utf-8", errors="replace", newline="") as fh:
        for row in csv.DictReader(fh, delimiter="\t"):
            out[row["ictv_name"]] = row
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tsv", default="")
    args = ap.parse_args()

    matrix = load_matrix()
    total = len(matrix)
    print(f"species in matrix : {total}")

    photos = collections.Counter()
    own_photos: collections.Counter = collections.Counter()
    if REVIEW.exists():
        with REVIEW.open(encoding="utf-8", newline="") as fh:
            for r in csv.DictReader(fh, delimiter="\t"):
                if r.get("decision") != "keep":
                    continue
                own_photos[r["ictv_name"]] += 1
                names = [r["ictv_name"]]
                if r.get("also"):
                    names += [x.strip() for x in r["also"].split("/") if x.strip()]
                for n in names:
                    photos[n] += 1

    symptoms: set[str] = set()
    if SYMPTOM.exists():
        with SYMPTOM.open(encoding="utf-8", newline="") as fh:
            for r in csv.DictReader(fh, delimiter="\t"):
                symptoms.add(r["virus"])

    def gap(species: set[str], col: str) -> tuple[int, int]:
        """How many of these species were actually flagged as missing that dimension."""
        flagged = sum(1 for s in species if matrix.get(s, {}).get(col) == "1")
        unknown = sum(1 for s in species if s not in matrix)
        return flagged, unknown

    if photos:
        borrowed = {n for n in photos if n not in own_photos}
        print(f"\nphoto coverage, two ways of counting:")
        print(f"  species with their own figure : {len(own_photos)}")
        print(f"  species only via a shared one : {len(borrowed)}")
        print(f"  total if shared is counted    : {len(photos)}")
        for label, species in (("own only", set(own_photos)), ("including shared", set(photos))):
            flagged = sum(1 for s in species if matrix.get(s, {}).get("gap_photo") == "1")
            before = sum(1 for r in matrix.values() if r.get("gap_photo") == "1")
            print(f"  gap_photo {label:16s}: {before} -> {before - flagged}"
                  f"  ({100 * flagged / total:.1f}% of library)")

    for label, species, col in (("symptom", symptoms, "gap_symptom"),):
        if not species:
            continue
        before = sum(1 for r in matrix.values() if r.get(col) == "1")
        flagged, unknown = gap(species, col)
        after = before - flagged
        print(f"\n{label}:")
        print(f"  species with new evidence   : {len(species)}")
        print(f"  of them flagged {col:12s}: {flagged}")
        print(f"  not found in matrix         : {unknown}")
        print(f"  {col}: {before} -> {after} "
              f"({100 * (before - after) / total:.1f}% of the library newly covered)")

    if args.tsv:
        out = HERE / args.tsv
        with out.open("w", encoding="utf-8", newline="") as fh:
            w = csv.writer(fh, delimiter="\t")
            w.writerow(["ictv_name", "kept_figures", "has_symptom_statement",
                        "gap_photo_before", "gap_symptom_before", "family"])
            for name in sorted(set(photos) | symptoms):
                m = matrix.get(name, {})
                w.writerow([name, photos.get(name, 0), "yes" if name in symptoms else "",
                            m.get("gap_photo", ""), m.get("gap_symptom", ""), m.get("family", "")])
        print(f"\nwrote {out.name}")


if __name__ == "__main__":
    main()
