#!/usr/bin/env python3
"""Build static PlantVirusDB CDS cohorts for the WALRUS browser workbench.

WALRUS needs one clean coding sequence (CDS) per record.  The full
PlantVirusDB annotation layer already has that information in
``src/db_builder/orf_annotation/static_data/reference_cds.tsv`` plus the reference
genomes in ``data/site/Plant_Virus_Ref.fasta``.  This script joins them,
removes internal-stop / non-triplet records, trims the terminal stop codon,
deduplicates to one sequence per species, and writes small FASTA cohorts
grouped by family → genus + protein family.

The browser only downloads the cohort the user selects, so the full database
is never shipped to the client at once.

Example:
    python tools/walrus_db_export.py --out src/web/site/tools/walrus/db

Output:
    src/web/site/tools/walrus/db/index.json
    src/web/site/tools/walrus/db/groups/<genus>__<family>.fa
    src/web/site/tools/walrus/db/README.md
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

DEFAULT_FASTA = os.path.join(ROOT, "data", "site", "Plant_Virus_Ref.fasta")
DEFAULT_CDS = os.path.join(ROOT, "src/db_builder/orf_annotation", "static_data", "reference_cds.tsv")
DEFAULT_INFO = os.path.join(ROOT, "data", "site", "Plant_Virus_Ref.Info.tsv")
DEFAULT_OUT = os.path.join(ROOT, "src/web/site", "tools", "walrus", "db")

MIN_NT = 90
MIN_SPECIES = 3


def slug(value, limit=80):
    value = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(value or "")).strip("_")
    return (value or "group")[:limit]


def product_key(row):
    """Return a stable protein-family key.

    The annotation table normally carries a curated family_id (F000123).
    A few rows store an ORF id in that column; those fall back to the
    normalised product name so they do not create one group per record.
    """
    fid = (row.get("family_id") or "").strip()
    if re.match(r"^(F\d+|FAM\d+)$", fid):
        return fid
    text = (row.get("canonical_function") or row.get("family_consensus")
            or row.get("verbatim") or fid or "protein")
    return "PROD:" + slug(text.lower(), 60)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--fasta", default=DEFAULT_FASTA)
    ap.add_argument("--cds", default=DEFAULT_CDS)
    ap.add_argument("--info", default=DEFAULT_INFO)
    ap.add_argument("--out", default=DEFAULT_OUT)
    ap.add_argument("--max-seqs", type=int, default=24,
                    help="maximum sequences per cohort (one per species; default 24)")
    ap.add_argument("--min-species", type=int, default=MIN_SPECIES)
    args = ap.parse_args()

    seqs = read_fasta(args.fasta)
    info = {}
    with open(args.info, encoding="utf-8", newline="") as fh:
        for row in csv.DictReader(fh, delimiter="\t"):
            acc = (row.get("Accession") or "").strip()
            if acc:
                info[acc] = row

    # (genus, family) -> species -> best record
    groups = collections.defaultdict(dict)
    group_meta = {}
    products = collections.defaultdict(collections.Counter)
    stats = collections.Counter()
    total_rows = 0

    with open(args.cds, encoding="utf-8", newline="") as fh:
        for row in csv.DictReader(fh, delimiter="\t"):
            total_rows += 1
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
            if len(nt) < MIN_NT:
                stats["too_short"] += 1
                continue

            meta = info.get(acc, {})
            genus = (row.get("genus") or meta.get("VMR_Genus") or "").strip()
            family = (row.get("family") or meta.get("VMR_Family") or "").strip()
            taxon = genus or family
            species = (row.get("species") or meta.get("Species_ICTV")
                       or meta.get("VMR_Species") or acc).strip()
            if not taxon:
                stats["no_genus"] += 1
                continue
            fid = product_key(row)
            key = (taxon, fid)
            if key not in group_meta:
                group_meta[key] = {"genus": genus, "family": family,
                                   "level": "genus" if genus else "family"}
            else:
                gm = group_meta[key]
                if not gm.get("family") and family:
                    gm["family"] = family
                if not gm.get("genus") and genus:
                    gm["genus"] = genus
                    gm["level"] = "genus"
            product = (row.get("canonical_function") or row.get("verbatim")
                       or row.get("family_consensus") or fid).strip()
            products[key][product] += 1

            prev = groups[key].get(species)
            if prev is None or len(nt) > len(prev["nt"]):
                groups[key][species] = {
                    "acc": acc,
                    "pid": (row.get("protein_id") or row.get("orf_id") or "").strip(),
                    "nt": nt,
                    "product": product,
                }

    out_groups = os.path.join(args.out, "groups")
    os.makedirs(out_groups, exist_ok=True)
    index_groups = []
    written = 0
    total_bytes = 0

    old_index = {}
    index_path = os.path.join(args.out, "index.json")
    if os.path.isfile(index_path):
        try:
            old = json.load(open(index_path, encoding="utf-8"))
            old_index = {g.get("id"): g for g in old.get("groups", [])}
        except Exception:
            old_index = {}

    for (taxon, fid), by_species in groups.items():
        if len(by_species) < args.min_species:
            continue
        items = [by_species[s] for s in sorted(by_species, key=lambda x: x.lower())]
        if len(items) > args.max_seqs:
            # Evenly span the sorted species list instead of taking the first N.
            n = args.max_seqs
            items = [items[round(i * (len(items) - 1) / (n - 1))] for i in range(n)]
        gid = slug(taxon + "__" + fid, 120)
        path = os.path.join(out_groups, gid + ".fa")
        with open(path, "w", encoding="utf-8") as fh:
            for rec in items:
                label = "%s|%s" % (rec["acc"], rec["pid"])
                fh.write(">%s %s\n" % (label, rec["acc"]))
                seq = rec["nt"]
                for i in range(0, len(seq), 70):
                    fh.write(seq[i:i + 70] + "\n")
        size = os.path.getsize(path)
        total_bytes += size
        product = products[(taxon, fid)].most_common(1)[0][0]
        lengths = [len(rec["nt"]) for rec in items]
        gm = group_meta.get((taxon, fid), {"genus": "", "family": "", "level": "family"})
        item = {
            "id": gid,
            "scope": "cross_species",
            "source": "reference",
            "genus": gm["genus"],
            "family": gm["family"],
            "taxon_level": gm["level"],
            "taxon": taxon,
            "family_id": fid,
            "product": product,
            "n_species": len(by_species),
            "n_seqs": len(items),
            "median_nt": int(statistics.median(lengths)),
            "file": "/tools/walrus/db/groups/%s.fa" % gid,
        }
        prev = old_index.get(gid, {})
        for k in ("aligned", "aligned_ref", "aligned_nt", "aligned_mode"):
            if prev.get(k):
                item[k] = prev[k]
        index_groups.append(item)
        written += 1

    index_groups.sort(key=lambda g: ((g.get("family") or "").lower(), (g.get("genus") or "").lower(),
                                     g["product"].lower(), g["family_id"]))
    genera = sorted({g["genus"] for g in index_groups if g.get("genus")}, key=str.lower)
    families = sorted({g["family"] for g in index_groups if g.get("family")}, key=str.lower)
    index = {
        "schema": "pvdb-walrus-cohorts-v1",
        "generated": "2026-12-02",
        "source": "PlantVirusDB reference layer: Plant_Virus_Ref.fasta + reference_cds.tsv + Plant_Virus_Ref.Info.tsv",
        "notes": "One CDS per species; terminal stop trimmed; internal-stop / non-triplet CDS excluded; cohorts capped at %d sequences." % args.max_seqs,
        "stats": {
            "genomes": len(seqs),
            "cds_rows": total_rows,
            "clean_cds": sum(len(v) for v in groups.values()),
            "groups": written,
            "genera": len(genera),
            "families": len(families),
            "bytes": total_bytes,
            "skipped": dict(stats),
        },
        "genera": genera,
        "families": families,
        "groups": index_groups,
    }
    with open(os.path.join(args.out, "index.json"), "w", encoding="utf-8") as fh:
        json.dump(index, fh, ensure_ascii=False, indent=1)
    with open(os.path.join(args.out, "README.md"), "w", encoding="utf-8") as fh:
        fh.write("# PlantVirusDB CDS cohorts for WALRUS\n\n")
        fh.write("Generated by `tools/walrus_db_export.py`.\n\n")
        fh.write("This directory is a static export of the PlantVirusDB reference layer. "
                 "`index.json` lists family → genus + protein-family cohorts; each FASTA contains "
                 "one clean CDS per species, with the terminal stop codon removed.\n\n")
        fh.write("Regenerate after a database update:\n\n")
        fh.write("```bash\npython tools/walrus_db_export.py --out src/web/site/tools/walrus/db\n```\n\n")
        fh.write("Counts: %d cohorts, %d genera, %.1f MB FASTA.\n" %
                 (written, len(genera), total_bytes / 1048576.0))
    print("groups=%d genera=%d bytes=%.1fMB skipped=%s" %
          (written, len(genera), total_bytes / 1048576.0, dict(stats)))


if __name__ == "__main__":
    main()
