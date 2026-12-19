#!/usr/bin/env python3
"""Build the Virus-Evolution dataset from the full Plant_Virus database.

The evolution page is species-centric: it loads a small species index up front
and fetches one species' records on demand, so the full 210k+ sequence database
can back the timeline without shipping every record to the browser.

Outputs
    src/web/site/tools/evolution/data.json           summary + species index (no records)
    src/web/site/tools/evolution/species/<id>.json   all records for one species
    src/web/site/tools/evolution/acc_species.tsv     accession -> species (job labels)

Only accessions present in Plant_Virus_Full.fasta are kept, so every row shown
on the page can actually be fetched by the alignment/TreeTime job service.
"""
from __future__ import annotations

import csv
import hashlib
import json
import os
import re
import shutil
import sys
from collections import Counter
from datetime import date

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
INFO = os.path.join(ROOT, "data", "site", "Plant_Virus_Full.Info.tsv")
REF_INFO = os.path.join(ROOT, "data", "site", "Plant_Virus_Ref.Info.tsv")
FASTA = os.path.join(ROOT, "data", "site", "Plant_Virus_Full.fasta")
TRACK_INDEX = os.path.join(ROOT, "src/web/site", "tools", "vgv", "track", "index.json")
OUTDIR = os.path.join(ROOT, "src/web/site", "tools", "evolution")
SPECIES_DIR = os.path.join(OUTDIR, "species")
OUT = os.path.join(OUTDIR, "data.json")
ACC_SPECIES = os.path.join(OUTDIR, "acc_species.tsv")

# Full is a sequence dump, not a curated plant-virus list: it still contains
# animal/human/fungal records picked up from patents and host mis-annotations
# (Zika, SFTSV, human astrovirus, tick phleboviruses, ...). The evolution page
# is a plant-virus view, so every species must be backed by a taxid in the
# curated Plant_Virus_Ref list. A handful of clearly plant-associated species
# that post-date Ref are kept explicitly.
PLANT_ALLOWLIST = {
    "Broussonetia kaempferi secovirus",
    "Hovenia acerba mottle-associated virus",
    "Raspberry associated virus A",
    "Red clover qin-related virus",
    "Solanum betaceum torradovirus 1",
    "Solanum macrocarpon coguvirus 1",
    "Soybean leaf-associated negative-stranded RNA virus 4",
    "Soybean leaf-associated ssRNA virus 1",
}

MONTHS = {m.lower(): i for i, m in enumerate(
    ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"], 1)}


def parse_date(text: str):
    """Return (year, month, day, display) or (None, None, None, '')."""
    s = (text or "").strip()
    if not s:
        return None, None, None, ""
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})$", s)
    if m:
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
        return y, mo, d, f"{y:04d}-{mo:02d}-{d:02d}"
    m = re.match(r"^(\d{4})-(\d{2})$", s)
    if m:
        y, mo = int(m.group(1)), int(m.group(2))
        return y, mo, None, f"{y:04d}-{mo:02d}"
    m = re.match(r"^(\d{4})$", s)
    if m:
        y = int(m.group(1))
        return y, None, None, f"{y:04d}"
    m = re.match(r"^([A-Za-z]{3})-(\d{4})$", s)
    if m:
        mo = MONTHS.get(m.group(1).lower())
        y = int(m.group(2))
        if mo:
            return y, mo, None, f"{y:04d}-{mo:02d}"
    m = re.match(r"^(\d{1,2})-([A-Za-z]{3})-(\d{4})$", s)
    if m:
        mo = MONTHS.get(m.group(2).lower())
        if mo:
            return int(m.group(3)), mo, int(m.group(1)), f"{int(m.group(3)):04d}-{mo:02d}-{int(m.group(1)):02d}"
    m = re.match(r"^(\d{4})/(\d{1,2})/(\d{1,2})$", s)
    if m:
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
        return y, mo, d, f"{y:04d}-{mo:02d}-{d:02d}"
    # Fallback: first 4-digit year in the string.
    m = re.search(r"(19|20)\d{2}", s)
    if m:
        y = int(m.group(0))
        return y, None, None, str(y)
    return None, None, None, ""


def fasta_accessions(path: str) -> set:
    accs = set()
    with open(path, "rb") as fh:
        for line in fh:
            if line.startswith(b">"):
                accs.add(line[1:].split(None, 1)[0].decode("ascii", "replace"))
    return accs


def species_id(name: str) -> str:
    return hashlib.sha1(name.encode("utf-8")).hexdigest()[:12]


def ref_taxids(path: str) -> set:
    ids = set()
    if not os.path.exists(path):
        print("warning: missing curated reference info:", path)
        return ids
    with open(path, encoding="utf-8") as fh:
        for row in csv.DictReader(fh, delimiter="\t"):
            try:
                tid = int(row.get("Taxid") or 0)
            except ValueError:
                tid = 0
            if tid:
                ids.add(tid)
    return ids


def plant_species(info_path: str, ref_ids: set, allowlist: set) -> set:
    """Species whose taxid appears in the curated plant-virus reference."""
    taxids = {}
    with open(info_path, encoding="utf-8") as fh:
        for row in csv.DictReader(fh, delimiter="\t"):
            name = (row.get("Species_ICTV") or row.get("Species_NCBI") or "").strip()
            if not name:
                continue
            try:
                tid = int(row.get("Taxid") or 0)
            except ValueError:
                tid = 0
            if tid:
                taxids.setdefault(name, Counter())[tid] += 1
    return {name for name, counts in taxids.items()
            if name in allowlist or any(tid in ref_ids for tid in counts)}


def main() -> int:
    tracks = []
    if os.path.exists(TRACK_INDEX):
        try:
            tracks = json.load(open(TRACK_INDEX, encoding="utf-8"))
        except Exception as exc:
            print("warning: cannot read track index:", exc)
    track_by_acc = {t["acc"]: t for t in tracks}

    seq_accs = fasta_accessions(FASTA)
    print("FASTA accessions:", len(seq_accs))

    ref_ids = ref_taxids(REF_INFO)
    kept_species = plant_species(INFO, ref_ids, PLANT_ALLOWLIST) if ref_ids else None
    if kept_species is not None:
        print("curated plant species:", len(kept_species))

    rows = csv.DictReader(open(INFO, encoding="utf-8"), delimiter="\t")

    species_records = {}
    species_family = {}
    species_aliases = {}
    species_countries = {}
    species_countries_complete = {}
    species_years = {}
    species_n = Counter()
    species_complete = Counter()
    species_dated = Counter()
    species_dated_complete = Counter()
    species_dated_collection = Counter()
    species_dated_complete_collection = Counter()
    species_dated_complete_release = Counter()
    seen_accs = set()
    acc_species_lines = []
    years_all = []

    for r in rows:
        acc = (r.get("Accession") or "").strip()
        if not acc or acc in seen_accs or acc not in seq_accs:
            continue
        species = (r.get("Species_ICTV") or r.get("Species_NCBI") or "").strip()
        if not species:
            continue
        if kept_species is not None and species not in kept_species:
            continue
        seen_accs.add(acc)
        species_ncbi = (r.get("Species_NCBI") or "").strip()
        family = (r.get("Family") or "").strip()
        cy, cmo, cd, cdisp = parse_date(r.get("Collection_Date", ""))
        if cy is not None and cy < 1900:
            # GenBank typos such as 1009-08-12 / 1023-10: cannot be placed on a
            # real sampling timeline, so treat the record as undated.
            cy, cmo, cd, cdisp = None, None, None, ""
        ry, rmo, rd, rdisp = parse_date(r.get("Release_Date", ""))
        if ry is not None and ry < 1900:
            ry, rmo, rd, rdisp = None, None, None, ""
        if cy is not None:
            y, mo, d, disp = cy, cmo, cd, cdisp
            date_source = "collection"
        elif ry is not None:
            # Most genomes/records without a Collection_Date still carry a
            # GenBank release date; the page shows this as a marked fallback.
            y, mo, d, disp = ry, rmo, rd, rdisp
            date_source = "release"
        else:
            y, mo, d, disp = None, None, None, ""
            date_source = ""
        country = (r.get("Country") or (r.get("Geo_Location") or "").split(":")[0]).strip()
        country_iso3 = (r.get("Country_ISO3") or "").strip()
        country_subdivision = (r.get("Country_Subdivision") or "").strip()
        host = (r.get("Host") or "").strip()
        segment = (r.get("Segment") or r.get("Segment_std") or "").strip()
        complete = (r.get("Nuc_Completeness") or "").strip().lower()
        length = None
        try:
            length = int(float(r.get("Length") or 0)) or None
        except Exception:
            length = None
        if length and length > 60000:
            # Same ceiling as the job service (MAX_LEN); keeps non-plant
            # contaminants (chloroviruses, bacteria) out of the timeline.
            continue

        track = track_by_acc.get(acc)
        rec = {
            "acc": acc,
            "species": species,
            "family": family,
            "date": disp,
            "year": y,
            "date_source": date_source,
            "collection_date": cdisp,
            "collection_year": cy,
            "release_date": rdisp,
            "release_year": ry,
            "country": country,
            "country_iso3": country_iso3,
            "country_subdivision": country_subdivision,
            "geo_location": (r.get("Geo_Location") or "").strip(),
            "host": host,
            "segment": segment,
            "segment_raw": (r.get("Segment") or "").strip(),
            "segment_std": (r.get("Segment_std") or "").strip(),
            "molecule": (r.get("Molecule_type") or r.get("Molecule_Type2") or "").strip(),
            "complete": complete,
            "length": length,
        }
        if track:
            rec["track"] = True
            rec["url"] = ("/tools/vgv/gb/?spe=" + acc + "&loc=" + acc + ":1.." +
                          str(track.get("length") or length or 1) + "&track=seq+ref+pro+prodom")

        species_records.setdefault(species, []).append(rec)
        acc_species_lines.append((acc, species))
        species_n[species] += 1
        if family and species not in species_family:
            species_family[species] = family
        if species_ncbi and species_ncbi != species:
            species_aliases.setdefault(species, set()).add(species_ncbi)
        if country:
            species_countries.setdefault(species, set()).add(country)
            if complete == "complete":
                species_countries_complete.setdefault(species, set()).add(country)
        if complete == "complete":
            species_complete[species] += 1
        if y:
            years_all.append(y)
            species_dated[species] += 1
            if date_source == "collection":
                species_dated_collection[species] += 1
            if complete == "complete":
                species_dated_complete[species] += 1
                if date_source == "collection":
                    species_dated_complete_collection[species] += 1
                else:
                    species_dated_complete_release[species] += 1
            ys = species_years.get(species)
            if ys is None:
                species_years[species] = [y, y]
            else:
                if y < ys[0]:
                    ys[0] = y
                if y > ys[1]:
                    ys[1] = y

    # ── species index ──────────────────────────────────────────────────────
    species_index = []
    for name, recs in species_records.items():
        ys = species_years.get(name)
        country_set = species_countries.get(name) or set()
        country_complete = species_countries_complete.get(name) or set()
        species_index.append({
            "name": name,
            "id": species_id(name),
            "family": species_family.get(name, ""),
            "n": len(recs),
            "n_complete": species_complete.get(name, 0),
            "n_dated": species_dated.get(name, 0),
            "n_dated_collection": species_dated_collection.get(name, 0),
            "n_dated_complete": species_dated_complete.get(name, 0),
            "n_dated_complete_collection": species_dated_complete_collection.get(name, 0),
            "n_dated_complete_release": species_dated_complete_release.get(name, 0),
            "n_countries": len(country_set),
            "n_countries_complete": len(country_complete),
            "year_min": ys[0] if ys else None,
            "year_max": ys[1] if ys else None,
            "aliases": sorted(species_aliases.get(name) or [],
                              key=lambda x: (len(x), x))[:3],
        })
    species_index.sort(key=lambda s: (-s["n_dated"], -s["n"], s["name"].lower()))

    # Default view: a species with a readable number of complete dated genomes
    # from several countries (top species have thousands of records). Viroids
    # are searchable but make a less representative landing view than a virus.
    VIROIDS = {"Pospiviroidae", "Avsunviroidae"}
    candidates = [s for s in species_index
                  if s["family"] not in VIROIDS
                  and 8 <= s["n_dated_complete"] <= 80 and s["n_countries_complete"] >= 3]
    if candidates:
        default_species = max(candidates,
                              key=lambda s: s["n_dated_complete"] * s["n_countries_complete"])["name"]
    else:
        default_species = max(
            species_index, key=lambda s: (s["n_dated_complete"], s["n_countries_complete"]))["name"] \
            if species_index else ""

    # ── per-species record files ──────────────────────────────────────────
    if os.path.isdir(SPECIES_DIR):
        shutil.rmtree(SPECIES_DIR)
    os.makedirs(SPECIES_DIR, exist_ok=True)
    for name, recs in species_records.items():
        recs.sort(key=lambda r: (r["year"] is None, r["year"] or 0, r["acc"]))
        payload = {"species": name, "family": species_family.get(name, ""), "records": recs}
        path = os.path.join(SPECIES_DIR, species_id(name) + ".json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, separators=(",", ":"))

    with open(ACC_SPECIES, "w", encoding="utf-8") as fh:
        for acc, sp in acc_species_lines:
            fh.write(acc + "\t" + sp + "\n")

    # ── summary + index ───────────────────────────────────────────────────
    n_dated = sum(species_dated.values())
    n_dated_complete = sum(species_dated_complete.values())
    n_dated_collection = sum(species_dated_collection.values())
    n_complete_dated_collection = sum(species_dated_complete_collection.values())
    n_complete_dated_release = sum(species_dated_complete_release.values())
    summary = {
        "n_total": len(seen_accs),
        "n_complete": sum(species_complete.values()),
        "n_dated": n_dated,
        "n_dated_collection": n_dated_collection,
        "n_dated_release": n_dated - n_dated_collection,
        "n_dated_complete": n_dated_complete,
        "n_complete_dated_collection": n_complete_dated_collection,
        "n_complete_dated_release": n_complete_dated_release,
        "n_species": len(species_records),
        "n_dated_species": sum(1 for v in species_dated.values() if v),
        "n_species_ge3_complete": sum(1 for v in species_dated_complete.values() if v >= 3),
        "n_species_ge10_complete": sum(1 for v in species_dated_complete.values() if v >= 10),
        "n_tracks": len(track_by_acc),
        "year_min": min(years_all) if years_all else None,
        "year_max": max(years_all) if years_all else None,
        "default_species": default_species,
    }
    json.dump({"generated": date.today().isoformat(), "summary": summary,
               "species": species_index},
              open(OUT, "w", encoding="utf-8"), ensure_ascii=False,
              separators=(",", ":"))
    print(f"wrote {OUT}: {summary['n_total']} records in {summary['n_species']} species "
          f"({summary['n_dated']} dated, {summary['n_dated_complete']} complete+dated, "
          f"{summary['n_species_ge3_complete']} species with >=3) "
          f"{summary['year_min']}-{summary['year_max']}; default={default_species}")

    # The left-hand taxonomy tree needs order/genus, which the source TSV does
    # not carry. Enrich in place; a missing taxdump only costs the tree levels.
    try:
        tools_dir = os.path.dirname(os.path.abspath(__file__))
        if tools_dir not in sys.path:
            sys.path.insert(0, tools_dir)
        from build_evolution_taxonomy import run as enrich_taxonomy
        enrich_taxonomy()
    except Exception as exc:
        print("warning: taxonomy enrichment skipped:", exc)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
