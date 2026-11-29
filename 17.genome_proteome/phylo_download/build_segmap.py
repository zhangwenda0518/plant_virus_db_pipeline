#!/usr/bin/env python3
"""Build a segment lookup table from ICTV's processed accessions.

The GenBank DEFINITION line is not a reliable segment source: the same component
appears as "segment RNA1", "RNA 1", "SegA", "A", or not at all.  ICTV's own
processed_accessions_b.tsv has a normalised Segment_Name for exactly the
accessions in our manifest, so that is the authority.

    python3 build_segmap.py --processed ../processed_accessions_b.tsv \
                            --out segmap.tsv
"""
import argparse
import csv


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--processed", default="../processed_accessions_b.tsv")
    ap.add_argument("--out", default="segmap.tsv")
    args = ap.parse_args()

    n = has = 0
    with open(args.processed, encoding="utf-8", errors="replace") as f, \
            open(args.out, "w", encoding="utf-8") as out:
        out.write("accession\tsegment\tfamily\n")
        for r in csv.DictReader(f, delimiter="\t"):
            acc = (r.get("Accession") or "").strip()
            if not acc:
                continue
            n += 1
            seg = (r.get("Segment_Name") or "").strip()
            fam = (r.get("Family") or "").strip()
            if seg:
                has += 1
            base = acc.split(".")[0]
            out.write(f"{base}\t{seg}\t{fam}\n")
    print(f"rows={n} with_segment={has} -> {args.out}")


if __name__ == "__main__":
    main()
