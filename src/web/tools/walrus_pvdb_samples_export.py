#!/usr/bin/env python3
"""Generate PlantVirusDB example cohorts for the WALRUS landing page.

The WALRUS app ships a small set of generic benchmark alignments
(``src/web/site/tools/walrus/app/samples.js``).  This script adds real
PlantVirusDB cohorts to the same gallery so visitors can launch a
plant-virus gene family without going through the catalog first.

The cohorts are read from the static export produced by
``tools/walrus_db_export.py`` (``src/web/site/tools/walrus/db``).  FASTA headers
are rewritten from ``ACC|PROT`` to ``Species_name|ACC|PROT`` using the
species column of ``src/db_builder/orf_annotation/static_data/reference_cds.tsv`` so
tree labels are readable.  The output is a standalone JS file that merges
its entries into ``window.WALRUS_SAMPLES`` and exposes card metadata in
``window.WALRUS_PVDB_META``.

Example:
    python tools/walrus_pvdb_samples_export.py

Output:
    src/web/site/tools/walrus/app/samples_pvdb.js
"""

import argparse
import csv
import datetime
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
sys.path.insert(0, HERE)

from vgv_export import read_fasta, translate  # noqa: E402

DEFAULT_DB = os.path.join(ROOT, "src/web/site", "tools", "walrus", "db")
DEFAULT_OUT = os.path.join(ROOT, "src/web/site", "tools", "walrus", "app", "samples_pvdb.js")
DEFAULT_CDS = os.path.join(ROOT, "src/db_builder/orf_annotation", "static_data", "reference_cds.tsv")

# Curated examples: real cohorts from the PlantVirusDB reference layer.
# ``min_nt`` / ``max_nt`` optionally keep only complete-length ORFs when a
# protein family contains both complete and partial/polyprotein annotations.
EXAMPLES = [
    {
        "key": "pvdb_begomovirus_cp.fa",
        "group": "Begomovirus__F000002",
        "scope": "cross_species",
        "tag": "PlantVirusDB · Cross-species",
        "name": "Begomovirus Coat Protein",
        "desc": (
            "24 of 1,114 Begomovirus species, one complete coat-protein CDS per "
            "species. Whitefly-transmitted geminiviruses of tomato, cassava, "
            "cotton and cucurbits — a classic diversifying-selection and "
            "clade-adaptation benchmark."
        ),
    },
    {
        "key": "pvdb_potyvirus_cp.fa",
        "group": "Potyvirus__F000064",
        "scope": "cross_species",
        "tag": "PlantVirusDB · Cross-species",
        "min_nt": 650,
        "max_nt": 1000,
        "name": "Potyvirus Coat Protein (complete ORFs)",
        "desc": (
            "Complete-length coat-protein ORFs (650–1000 nt) retained from the "
            "26-species Potyvirus cohort; divergent polyprotein-length "
            "annotations excluded. Includes Zucchini yellow mosaic virus and "
            "legume/cucurbit potyviruses — aphid-transmission determinants and "
            "immunodominant CP epitopes."
        ),
    },
    {
        "key": "pvdb_tobamovirus_cp.fa",
        "group": "Tobamovirus__F000050",
        "scope": "cross_species",
        "tag": "PlantVirusDB · Cross-species",
        "name": "Tobamovirus Coat Protein",
        "desc": (
            "24 of 60 Tobamovirus species. Tobacco/Tomato mosaic virus relatives "
            "with compact 402–537-nt CPs; strong purifying selection with "
            "host-range clustering."
        ),
    },
    {
        "key": "pvdb_orthotospovirus_nss.fa",
        "group": "Orthotospovirus__F000102",
        "scope": "cross_species",
        "tag": "PlantVirusDB · Cross-species",
        "name": "Orthotospovirus NSs Silencing Suppressor",
        "desc": (
            "24 of 27 Orthotospovirus species; NSs RNAi suppressor from tomato "
            "spotted wilt, groundnut bud necrosis and capsicum chlorosis "
            "viruses. A candidate for host-defence-driven diversifying selection."
        ),
    },
    {
        "key": "pvdb_tombusvirus_p19.fa",
        "group": "Tombusvirus__F000150",
        "scope": "cross_species",
        "tag": "PlantVirusDB · Cross-species",
        "name": "Tombusvirus P19 RNAi Suppressor",
        "desc": (
            "16 Tombusvirus species; the 19-kDa P19 silencing suppressor that "
            "binds siRNAs. Small, near-constant-length cohort (504–519 nt) for "
            "residue-level selection scans."
        ),
    },
    {
        "key": "pvdb_tymovirus_cp.fa",
        "group": "Tymovirus__F000056",
        "scope": "cross_species",
        "tag": "PlantVirusDB · Cross-species",
        "name": "Tymovirus Coat Protein",
        "desc": (
            "24 of 31 Tymovirus species; Turnip yellow mosaic virus relatives. "
            "Very low length variance (561–579 nt) — a fast, clean first run "
            "through Stage 0 → 3."
        ),
    },
    {
        "key": "pvdb_cucumovirus_cp.fa",
        "group": "Cucumovirus__F000311",
        "scope": "cross_species",
        "tag": "PlantVirusDB · Cross-species",
        "name": "Cucumovirus Coat Protein (CMV group)",
        "desc": (
            "8 Cucumovirus sequences including Cucumber mosaic virus strains, "
            "Peanut stunt virus and Gayfeather mild mottle virus. The smallest "
            "PVDP demo cohort — Stage 0 → 3 finishes in seconds."
        ),
    },
    {
        "key": "pvdb_wheat_mosaic_nc_isolates.fa",
        "group": "Wheat_mosaic_virus__F000125__full",
        "scope": "intraspecific",
        "tag": "PlantVirusDB · Intraspecific",
        "tag_short": "Intraspecific",
        "name": "Wheat Mosaic Virus NC — 5 Isolates",
        "desc": (
            "Five Wheat mosaic virus isolates (864-nt nucleocapsid CDS) from the "
            "full-database species expansion. Within-species dN/dS demo; use the "
            "intraspecific lane, not cross-species gene-family tests."
        ),
    },
]


def clean_label(name, fallback="virus"):
    name = str(name or "").strip()
    name = re.sub(r"[^0-9A-Za-z_.\-]+", "_", name)
    name = re.sub(r"_+", "_", name).strip("_")
    return name or fallback


def load_species_map(cds_path):
    """(genome, protein_id) -> species label."""
    species = {}
    with open(cds_path, encoding="utf-8", newline="") as fh:
        for row in csv.DictReader(fh, delimiter="\t"):
            genome = (row.get("genome") or "").strip()
            pid = (row.get("protein_id") or "").strip()
            sp = (row.get("species") or "").strip()
            if genome and pid and sp:
                species[(genome, pid)] = sp
    return species


def parse_header(header):
    parts = header.split()
    first = parts[0] if parts else header
    bits = first.split("|")
    acc = bits[0].strip()
    pid = bits[1].strip() if len(bits) > 1 else ""
    return acc, pid


def load_groups(db_dir):
    groups = {}
    for rel in ("index.json", os.path.join("species", "index.json")):
        path = os.path.join(db_dir, rel)
        if not os.path.isfile(path):
            continue
        data = json.load(open(path, encoding="utf-8"))
        for item in data.get("groups", []):
            groups[item["id"]] = item
    return groups


def build_spec(scope, group, n_seq, median_nt, filtered=False):
    if scope == "intraspecific":
        taxon = group.get("genus") or group.get("family") or "PlantVirusDB"
        return "%d isolates · %d nt · %s" % (n_seq, median_nt, taxon)
    taxon = group.get("genus") or group.get("family") or group.get("taxon") or "PlantVirusDB"
    species_total = group.get("n_species") or n_seq
    lead = "%d species" % n_seq
    if filtered or species_total != n_seq:
        lead = "%d/%s species" % (n_seq, format(species_total, ","))
    return "%s · ~%d codons · %s · %s" % (
        lead, int(round(median_nt / 3.0)), taxon, group.get("family_id", ""))


def build_entry(example, groups, species_map, db_dir):
    group = groups.get(example["group"])
    if not group:
        raise SystemExit("unknown cohort: %s" % example["group"])
    rel_file = os.path.join(db_dir, group["file"].replace("/tools/walrus/db/", ""))
    if not os.path.isfile(rel_file):
        raise SystemExit("cohort FASTA missing: %s" % rel_file)
    raw = read_fasta(rel_file)
    if not raw:
        raise SystemExit("empty cohort: %s" % rel_file)

    min_nt = example.get("min_nt")
    max_nt = example.get("max_nt")
    kept = []
    for header, seq in raw.items():
        seq = seq.upper()
        if min_nt and len(seq) < min_nt:
            continue
        if max_nt and len(seq) > max_nt:
            continue
        kept.append((header, seq))
    if not kept:
        raise SystemExit("no sequences left after length filter: %s" % example["key"])

    records = []
    used = set()
    for header, seq in kept:
        acc, pid = parse_header(header)
        if example.get("species_override"):
            species = example["species_override"]
        else:
            species = species_map.get((acc, pid), "")
        if not species:
            species = acc
        label = clean_label(species, fallback=acc)
        if example["scope"] == "intraspecific":
            label = "%s_isolate_%s" % (label, clean_label(acc))
        if label in used:
            label = "%s_%s" % (label, clean_label(acc))
        used.add(label)
        rec_header = "%s|%s" % (label, acc)
        if pid:
            rec_header += "|" + pid
        records.append((rec_header, seq))

    lengths = sorted(len(seq) for _, seq in records)
    median_nt = lengths[len(lengths) // 2]
    filtered = bool(min_nt or max_nt)
    spec = build_spec(example["scope"], group, len(records), median_nt, filtered=filtered)

    lines = []
    for header, seq in records:
        lines.append(">%s" % header)
        for i in range(0, len(seq), 70):
            lines.append(seq[i:i + 70])
    content = "\n".join(lines) + "\n"

    meta = {
        "tag": example["tag"],
        "spec": spec,
        "name": example["name"],
        "desc": example["desc"],
        "scope": example["scope"],
        "cohort": group["id"],
        "product": group.get("product", ""),
        "family": group.get("family", ""),
        "genus": group.get("genus", ""),
    }
    entry = {
        "id": example["key"],
        "title": example["name"],
        "subtitle": example["desc"],
        "code": "Universal",
        "pvdb": True,
        "pvdb_scope": example["scope"],
        "cohort": group["id"],
        "content": content,
    }

    # Sanity checks: clean coding sequences, unique labels, no internal stops.
    if len(records) < 3:
        raise SystemExit("%s: fewer than 3 sequences" % example["key"])
    for header, seq in records:
        if len(seq) % 3:
            raise SystemExit("%s: non-triplet CDS %s (%d nt)" % (example["key"], header, len(seq)))
        aa = translate(seq)
        if "*" in aa[:-1]:
            raise SystemExit("%s: internal stop in %s" % (example["key"], header))
        if re.search(r"[^ACGTN]", seq):
            raise SystemExit("%s: unexpected base in %s" % (example["key"], header))
    return example["key"], entry, meta, lengths


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--db", default=DEFAULT_DB)
    ap.add_argument("--cds", default=DEFAULT_CDS)
    ap.add_argument("--out", default=DEFAULT_OUT)
    args = ap.parse_args()

    groups = load_groups(args.db)
    species_map = load_species_map(args.cds)

    samples = {}
    metas = {}
    summary = []
    for example in EXAMPLES:
        key, entry, meta, lengths = build_entry(example, groups, species_map, args.db)
        samples[key] = entry
        metas[key] = meta
        summary.append((key, meta["spec"], len(entry["content"]), min(lengths), max(lengths)))

    stamp = datetime.date.today().isoformat()
    header = (
        "/* PlantVirusDB example cohorts for WALRUS — generated %s\n"
        " * by tools/walrus_pvdb_samples_export.py. Do not edit by hand.\n"
        " * Source: src/web/site/tools/walrus/db (reference CDS export) + reference_cds.tsv species names.\n"
        " */\n" % stamp
    )
    body = []
    body.append("window.WALRUS_SAMPLES = window.WALRUS_SAMPLES || {};\n")
    body.append("Object.assign(window.WALRUS_SAMPLES, ")
    body.append(json.dumps(samples, ensure_ascii=False, indent=1))
    body.append(");\n\n")
    body.append("window.WALRUS_PVDB_META = ")
    body.append(json.dumps(metas, ensure_ascii=False, indent=1))
    body.append(";\n")

    with open(args.out, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(header)
        fh.write("".join(body))

    print("wrote %s (%d examples, %.1f KB)" % (
        os.path.relpath(args.out, ROOT),
        len(samples),
        os.path.getsize(args.out) / 1024.0))
    for key, spec, nbytes, lo, hi in summary:
        print("  %-38s %-55s %5d-%-5d nt  %6.1f KB" % (key, spec, lo, hi, nbytes / 1024.0))


if __name__ == "__main__":
    main()
