#!/usr/bin/env python3
"""Build intraspecific (same-species) CDS cohorts for WALRUS.

Unlike the cross-species `walrus_db_export.py` cohorts (one CDS per species),
this script keeps multiple isolates of the same virus species, which is the
correct scope for intraspecific selection / population-genetic questions.

Source: the PlantVirusDB reference annotation layer
    Plant_Virus_Ref.fasta + reference_cds.tsv + Plant_Virus_Ref.Info.tsv

A cohort is emitted only when at least `--min-isolates` distinct genomes of the
same species carry the same protein family (family_id).  The output schema is
the same as the Gene Catalog index, with `scope = "species"` and `species`,
`n_isolates`, and `source = "reference"` fields.

Output:
    src/web/site/tools/walrus/db/species/index.json
    src/web/site/tools/walrus/db/species/groups/<id>.fa
"""

import argparse
import collections
import csv
import json
import os
import re
import statistics
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
sys.path.insert(0, HERE)

from vgv_export import extract_cds, read_fasta, translate  # noqa: E402

FASTA = os.path.join(ROOT, "data", "site", "Plant_Virus_Ref.fasta")
CDS = os.path.join(ROOT, "src/db_builder/orf_annotation", "static_data", "reference_cds.tsv")
INFO = os.path.join(ROOT, "data", "site", "Plant_Virus_Ref.Info.tsv")
OUT = os.path.join(ROOT, "src/web/site", "tools", "walrus", "db", "species")


def slug(value, limit=120):
    value = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(value or "")).strip("_")
    return (value or "cohort")[:limit]


def product_key(row):
    fid = (row.get("family_id") or "").strip()
    if re.match(r"^(F\d+|FAM\d+)$", fid):
        return fid
    text = (row.get("canonical_function") or row.get("family_consensus")
            or row.get("verbatim") or fid or "protein")
    return "PROD:" + slug(text.lower(), 60)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--fasta", default=FASTA)
    ap.add_argument("--cds", default=CDS)
    ap.add_argument("--info", default=INFO)
    ap.add_argument("--out", default=OUT)
    ap.add_argument("--max-seqs", type=int, default=24)
    ap.add_argument("--min-isolates", type=int, default=3)
    args = ap.parse_args()

    seqs = read_fasta(args.fasta)
    info = {}
    for row in csv.DictReader(open(args.info, encoding="utf-8"), delimiter="\t"):
        acc = (row.get("Accession") or "").strip()
        if acc:
            info[acc] = row

    groups = collections.defaultdict(dict)  # (species, family_id) -> genome -> record
    products = collections.defaultdict(collections.Counter)
    taxonomy = {}
    stats = collections.Counter()

    for row in csv.DictReader(open(args.cds, encoding="utf-8"), delimiter="\t"):
        acc = (row.get("genome") or "").strip()
        seq = seqs.get(acc)
        if not seq:
            stats["no_genome"] += 1
            continue
        try:
            nt = extract_cds(seq, int(row["start"]), int(row["end"]),
                             row.get("strand", "+"), row.get("length"))
        except (TypeError, ValueError, KeyError):
            stats["bad_coordinates"] += 1
            continue
        if len(nt) % 3:
            stats["not_triplet"] += 1
            continue
        aa = translate(nt)
        if "*" in aa[:-1]:
            stats["internal_stop"] += 1
            continue
        if aa.endswith("*"):
            nt = nt[:-3]
        if len(nt) < 90:
            stats["too_short"] += 1
            continue

        meta = info.get(acc, {})
        species = (row.get("species") or meta.get("Species_ICTV")
                   or meta.get("VMR_Species") or "").strip()
        genus = (row.get("genus") or meta.get("VMR_Genus") or "").strip()
        family = (row.get("family") or meta.get("VMR_Family") or "").strip()
        if not species:
            stats["no_species"] += 1
            continue
        fid = product_key(row)
        key = (species, fid)
        taxonomy[key] = {"species": species, "genus": genus, "family": family}
        product = (row.get("canonical_function") or row.get("verbatim")
                   or row.get("family_consensus") or fid).strip()
        products[key][product] += 1

        # One CDS per genome; pick the longest call for that genome.
        prev = groups[key].get(acc)
        if prev is None or len(nt) > len(prev["nt"]):
            groups[key][acc] = {
                "acc": acc,
                "pid": (row.get("protein_id") or row.get("orf_id") or "").strip(),
                "nt": nt,
                "product": product,
            }

    out_groups = os.path.join(args.out, "groups")
    os.makedirs(out_groups, exist_ok=True)
    index_groups = []
    total_bytes = 0

    for (species, fid), by_acc in groups.items():
        if len(by_acc) < args.min_isolates:
            continue
        items = [by_acc[a] for a in sorted(by_acc)]
        if len(items) > args.max_seqs:
            n = args.max_seqs
            items = [items[round(i * (len(items) - 1) / (n - 1))] for i in range(n)]
        gid = slug(species + "__" + fid, 150)
        path = os.path.join(out_groups, gid + ".fa")
        with open(path, "w", encoding="utf-8") as fh:
            for rec in items:
                fh.write(">%s|%s %s\n" % (rec["acc"], rec["pid"], rec["acc"]))
                seq = rec["nt"]
                for i in range(0, len(seq), 70):
                    fh.write(seq[i:i + 70] + "\n")
        total_bytes += os.path.getsize(path)
        meta = taxonomy[(species, fid)]
        index_groups.append({
            "id": gid,
            "scope": "species",
            "source": "reference",
            "species": species,
            "genus": meta["genus"],
            "family": meta["family"],
            "family_id": fid,
            "product": products[(species, fid)].most_common(1)[0][0],
            "n_isolates": len(by_acc),
            "n_species": 1,
            "n_seqs": len(items),
            "median_nt": int(statistics.median([len(r["nt"]) for r in items])),
            "file": "/tools/walrus/db/species/groups/%s.fa" % gid,
        })

    index_groups.sort(key=lambda g: (g["family"].lower(), g["genus"].lower(),
                                     g["species"].lower(), g["product"].lower()))
    families = sorted({g["family"] for g in index_groups if g["family"]}, key=str.lower)
    genera = sorted({g["genus"] for g in index_groups if g["genus"]}, key=str.lower)
    species_list = sorted({g["species"] for g in index_groups}, key=str.lower)
    index = {
        "schema": "pvdb-walrus-species-v1",
        "scope": "species",
        "generated": "2026-12-02",
        "source": "PlantVirusDB reference layer; multiple isolates per species where available",
        "families": families,
        "genera": genera,
        "species": species_list,
        "stats": {
            "groups": len(index_groups),
            "families": len(families),
            "genera": len(genera),
            "species": len(species_list),
            "isolates": sum(g["n_isolates"] for g in index_groups),
            "bytes": total_bytes,
            "skipped": dict(stats),
        },
        "groups": index_groups,
    }
    with open(os.path.join(args.out, "index.json"), "w", encoding="utf-8") as fh:
        json.dump(index, fh, ensure_ascii=False, indent=1)
    with open(os.path.join(args.out, "README.md"), "w", encoding="utf-8") as fh:
        fh.write("# Intraspecific species cohorts for WALRUS\n\n")
        fh.write("Generated by `tools/walrus_species_export.py` from the reference layer. "
                 "Each cohort keeps multiple isolates of one virus species for intraspecific "
                 "selection / population-genetic questions.\n\n")
        fh.write("Counts: %d cohorts, %d species, %d genomes, %.1f MB FASTA.\n" %
                 (len(index_groups), len(species_list),
                  sum(g["n_isolates"] for g in index_groups), total_bytes / 1048576.0))
    print("species_groups=%d species=%d isolates=%d bytes=%.1fMB" %
          (len(index_groups), len(species_list),
           sum(g["n_isolates"] for g in index_groups), total_bytes / 1048576.0))


if __name__ == "__main__":
    main()
