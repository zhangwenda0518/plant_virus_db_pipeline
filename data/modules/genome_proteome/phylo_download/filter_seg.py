#!/usr/bin/env python3
"""Keep only the sequences inferred to belong to one genomic segment.

Both routes need this: a marker FASTA for a segmented family contains proteins
from every component, and aligning them together would compare different
molecules.  The segment assignment comes from seg_inferred.tsv (CDS content),
not from GenBank text, because most records do not state it.

    python3 filter_seg.py --markers markers/Fimoviridae/RdRp.faa \
        --seginferred seg_inferred.tsv --segment RNA1 --out RNA1.fa
"""
import argparse
import csv


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--markers", required=True)
    ap.add_argument("--seginferred", default="seg_inferred.tsv")
    ap.add_argument("--segment", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    want = {}
    with open(args.seginferred, encoding="utf-8") as f:
        for r in csv.DictReader(f, delimiter="\t"):
            if (r.get("segment") or "").strip() == args.segment:
                want[r["accession"].strip().split(".")[0]] = True

    kept = 0
    with open(args.markers, encoding="utf-8") as f, \
            open(args.out, "w", encoding="utf-8") as out:
        keep = False
        for line in f:
            if line.startswith(">"):
                acc = line[1:].split("|")[0].strip().split(".")[0]
                keep = acc in want
                if keep:
                    kept += 1
                    out.write(line)
            elif keep:
                out.write(line)
    print(f"{args.segment}: {kept} sequences -> {args.out}")


if __name__ == "__main__":
    main()
