#!/usr/bin/env python3
"""Export reference genomes + CDS coordinates for browser cawlign extraction.

The WALRUS cawlign-extract page needs, for a selected reference accession:

    reference genome FASTA
    reference CDS coordinates (protein_id, start, end, strand, product)

Generating one file per accession would create ~8k files.  This script groups
references by genus (or family when genus is missing), writes one genome FASTA
and one CDS JSON per taxon, and a compact index for the browser.

Output:
    src/web/site/tools/walrus/refs/index.json
    src/web/site/tools/walrus/refs/genomes/<taxon>.fa
    src/web/site/tools/walrus/refs/cds/<taxon>.json
"""

import argparse
import collections
import csv
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
sys.path.insert(0, HERE)

from vgv_export import read_fasta  # noqa: E402

FASTA = os.path.join(ROOT, "data", "site", "Plant_Virus_Ref.fasta")
CDS = os.path.join(ROOT, "src/db_builder/orf_annotation", "static_data", "reference_cds.tsv")
INFO = os.path.join(ROOT, "data", "site", "Plant_Virus_Ref.Info.tsv")
OUT = os.path.join(ROOT, "src/web/site", "tools", "walrus", "refs")


def slug(value, limit=100):
    value = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(value or "")).strip("_")
    return (value or "taxon")[:limit]


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--fasta", default=FASTA)
    ap.add_argument("--cds", default=CDS)
    ap.add_argument("--info", default=INFO)
    ap.add_argument("--out", default=OUT)
    args = ap.parse_args()

    seqs = read_fasta(args.fasta)
    info = {}
    for row in csv.DictReader(open(args.info, encoding="utf-8"), delimiter="\t"):
        acc = (row.get("Accession") or "").strip()
        if acc:
            info[acc] = row

    by_acc = collections.defaultdict(list)
    for row in csv.DictReader(open(args.cds, encoding="utf-8"), delimiter="\t"):
        acc = (row.get("genome") or "").strip()
        if not acc or acc not in seqs:
            continue
        try:
            start = int(row.get("start") or 0)
            end = int(row.get("end") or 0)
        except ValueError:
            continue
        if start < 1 or end < 1:
            continue
        by_acc[acc].append({
            "protein_id": (row.get("protein_id") or row.get("orf_id") or "").strip(),
            "product": (row.get("canonical_function") or row.get("verbatim")
                        or row.get("family_consensus") or "CDS").strip(),
            "start": start,
            "end": end,
            "strand": row.get("strand") if row.get("strand") in ("+", "-") else "+",
            "length": (row.get("length") or "").strip(),
            "family_id": (row.get("family_id") or "").strip(),
            "genus": (row.get("genus") or "").strip(),
            "family": (row.get("family") or "").strip(),
        })

    taxa = collections.defaultdict(list)
    refs = []
    for acc, cds_rows in by_acc.items():
        meta = info.get(acc, {})
        genus = (cds_rows[0].get("genus") if cds_rows and cds_rows[0].get("genus") else "") or meta.get("VMR_Genus") or ""
        family = (cds_rows[0].get("family") if cds_rows and cds_rows[0].get("family") else "") or meta.get("VMR_Family") or ""
        taxon = (genus or family or "").strip()
        if not taxon:
            continue
        species = meta.get("Species_ICTV") or meta.get("VMR_Species") or acc
        taxa[taxon].append(acc)
        refs.append({
            "acc": acc,
            "species": species,
            "family": family,
            "genus": genus,
            "taxon": taxon,
            "taxon_level": "genus" if genus else "family",
            "length": len(seqs[acc]),
            "n_cds": len(cds_rows),
            "genome_file": "/tools/walrus/refs/genomes/%s.fa" % slug(taxon),
            "cds_file": "/tools/walrus/refs/cds/%s.json" % slug(taxon),
        })

    # Recover family from reference_cds rows for grouping metadata when Info is empty.
    cds_family = {}
    for row in csv.DictReader(open(args.cds, encoding="utf-8"), delimiter="\t"):
        acc = (row.get("genome") or "").strip()
        if acc and row.get("family"):
            cds_family[acc] = row["family"]
    for r in refs:
        if not r["family"] and r["acc"] in cds_family:
            r["family"] = cds_family[r["acc"]]

    gdir = os.path.join(args.out, "genomes")
    cdir = os.path.join(args.out, "cds")
    os.makedirs(gdir, exist_ok=True)
    os.makedirs(cdir, exist_ok=True)

    for taxon, accs in taxa.items():
        base = slug(taxon)
        with open(os.path.join(gdir, base + ".fa"), "w", encoding="utf-8") as fh:
            for acc in sorted(accs):
                fh.write(">" + acc + "\n")
                seq = seqs[acc]
                for i in range(0, len(seq), 70):
                    fh.write(seq[i:i + 70] + "\n")
        cds_map = {acc: sorted(by_acc[acc], key=lambda x: (x["start"], x["end"], x["protein_id"]))
                   for acc in sorted(accs)}
        with open(os.path.join(cdir, base + ".json"), "w", encoding="utf-8") as fh:
            json.dump(cds_map, fh, ensure_ascii=False)

    refs.sort(key=lambda r: (r["family"].lower(), r["genus"].lower(), r["acc"]))
    families = sorted({r["family"] for r in refs if r["family"]}, key=str.lower)
    genera = sorted({r["genus"] for r in refs if r["genus"]}, key=str.lower)
    index = {
        "schema": "pvdb-walrus-refs-v1",
        "generated": "2026-12-02",
        "source": "Plant_Virus_Ref.fasta + reference_cds.tsv + Plant_Virus_Ref.Info.tsv",
        "families": families,
        "genera": genera,
        "references": refs,
    }
    with open(os.path.join(args.out, "index.json"), "w", encoding="utf-8") as fh:
        json.dump(index, fh, ensure_ascii=False, indent=1)
    with open(os.path.join(args.out, "README.md"), "w", encoding="utf-8") as fh:
        fh.write("# PlantVirusDB reference genomes + CDS for cawlign extraction\n\n")
        fh.write("Generated by `tools/walrus_ref_export.py`.\n\n")
        fh.write("`index.json` lists reference accessions; `genomes/<taxon>.fa` contains the "
                 "full reference genomes and `cds/<taxon>.json` contains the CDS coordinates "
                 "used by the browser cawlign-extract page.\n\n")
        fh.write("Counts: %d references, %d taxa, %d CDS rows.\n" %
                 (len(refs), len(taxa), sum(len(v) for v in by_acc.values())))
    print("refs=%d taxa=%d cds=%d" % (len(refs), len(taxa), sum(len(v) for v in by_acc.values())))


if __name__ == "__main__":
    main()
