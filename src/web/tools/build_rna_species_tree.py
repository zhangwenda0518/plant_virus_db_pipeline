#!/usr/bin/env python3
"""Build the taxonomy browser index for the /features/ RNA page.

The /features/ page is organised as a left taxonomy tree (family -> genus ->
species) and a right panel that shows one reference virus (accession) at a time.
Doing the name resolution in the browser would mean loading the 1.5 MB
species_index.json plus the 1.8 MB rna_record_index.json and re-implementing the
ICTV/NCBI alias logic in JavaScript.  This script pre-resolves it once and emits
two compact files:

  data/site/rna_species_tree.json    family -> genus -> species -> accession[]
  data/site/scanfold_acc_index.json  accession -> ScanFold window-scan summary

Each species carries ``m: 1`` when its canonical species_index entry is in the
ICTV MSL41 plant-virus baseline (42 families); ``m: 0`` marks local-expansion
entries.  The web page uses this flag to default to the 42-family scope.

Sources (read-only):
  data/site/rna_record_index.json          built by tools/build_rna_figure_index.py
  data/site/taxa/species_index.json        species -> family / genus / ICTV / NCBI / aliases
  data/site/scanfold_full_summary.tsv     ScanFold per-record window scan

Usage:
  python -I tools/build_rna_species_tree.py
"""
from __future__ import annotations

import csv
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1].parent.parent
DATA = ROOT / "data" / "site"
RNA_INDEX = DATA / "rna_record_index.json"
SPECIES_INDEX = DATA / "taxa" / "species_index.json"
SCANFOLD_TSV = DATA / "scanfold_full_summary.tsv"
OUT_TREE = DATA / "rna_species_tree.json"
OUT_SF = DATA / "scanfold_acc_index.json"

GENERATED = "2026-12-03"


def norm(value) -> str:
    return str(value or "").strip().lower()


def pick_canonical(entries: list[dict]) -> dict[str, dict]:
    """Group species_index entries by ICTV name (or display name) and pick one.

    species_index.json contains legacy species pages that share an ICTV name with
    the modern page (e.g. "Abutilon Brazil virus" and "Begomovirus
    abutilonbrazilense").  Keeping both would duplicate species in the tree, so
    prefer the entry whose display name is the ICTV name, then the one with more
    reference records.
    """
    grouped: dict[str, list[dict]] = {}
    for entry in entries:
        key = norm(entry.get("ictv") or entry.get("name"))
        if not key:
            continue
        grouped.setdefault(key, []).append(entry)

    canonical: dict[str, dict] = {}
    for key, group in grouped.items():
        def score(entry: dict) -> tuple[int, int]:
            name_is_key = 1 if norm(entry.get("name")) == key else 0
            return name_is_key, int(entry.get("records") or 0)

        canonical[key] = max(group, key=score)
    return canonical


def build_alias_map(canonical: dict[str, dict]) -> dict[str, str]:
    """alias (lower-case) -> canonical species key."""
    alias: dict[str, str] = {}
    for key, entry in canonical.items():
        for raw in (entry.get("ictv"), entry.get("name"), entry.get("ncbi")):
            a = norm(raw)
            if a:
                alias.setdefault(a, key)
        for raw in entry.get("aliases") or []:
            a = norm(raw)
            if a:
                alias.setdefault(a, key)
    return alias


def resolve_record(record: dict, alias: dict[str, str], canonical: dict[str, dict]) -> str | None:
    """Resolve an RNA record to one canonical species key.

    The record has both the NCBI/common name (`n`) and the ICTV name (`t`).  When
    both resolve, prefer the canonical entry that has a real family assignment.
    """
    candidates: list[str] = []
    for raw in (record.get("t"), record.get("n")):
        key = alias.get(norm(raw))
        if key and key not in candidates:
            candidates.append(key)
    if not candidates:
        return None
    if len(candidates) == 1:
        return candidates[0]

    def score(key: str) -> tuple[int, int]:
        family = str(canonical[key].get("family") or "").strip()
        assigned = 0 if family and family != "Unassigned" else 1
        return assigned, -int(canonical[key].get("records") or 0)

    return min(candidates, key=score)


def build_tree(rna: dict, canonical: dict[str, dict], alias: dict[str, str]) -> dict:
    by_key: dict[str, list[str]] = {}
    unmapped: list[dict] = []
    for record in rna["records"]:
        key = resolve_record(record, alias, canonical)
        if key:
            by_key.setdefault(key, []).append(record["a"])
        else:
            unmapped.append({
                "a": record["a"],
                "n": record.get("n") or "",
                "t": record.get("t") or "",
                "l": record.get("l") or 0,
            })

    families: dict[str, dict] = {}
    for key, accessions in by_key.items():
        entry = canonical[key]
        family = str(entry.get("family") or "").strip() or "Unassigned"
        genus = str(entry.get("genus") or "").strip()
        display = str(entry.get("ictv") or entry.get("name") or "").strip()
        secondary = str(entry.get("ncbi") or entry.get("name") or "").strip()
        if secondary.lower() == display.lower():
            secondary = ""

        species = {
            "key": key,
            "name": display,
            "ncbi": secondary,
            "m": 1 if int(entry.get("msl41") or 0) else 0,
            "n": len(accessions),
            "accs": sorted(accessions),
        }
        fam = families.setdefault(family, {"name": family, "genera": {}})
        gen = fam["genera"].setdefault(genus, {"name": genus, "species": []})
        gen["species"].append(species)

    family_list = []
    total_species = 0
    for family in families.values():
        genera = []
        family_records = 0
        for genus in family["genera"].values():
            genus["species"].sort(key=lambda s: s["name"].lower())
            genus_records = sum(s["n"] for s in genus["species"])
            genus_clean = {
                "name": genus["name"],
                "n": genus_records,
                "species": genus["species"],
            }
            genera.append(genus_clean)
            family_records += genus_records
            total_species += len(genus["species"])
        genera.sort(key=lambda g: (g["name"] == "", g["name"].lower()))
        family_list.append({
            "name": family["name"],
            "n": family_records,
            "genera": genera,
        })

    family_list.sort(key=lambda f: (f["name"] == "Unassigned", f["name"].lower()))
    unmapped.sort(key=lambda r: r["a"])

    # Families that exist in the taxonomy but have no record in the RNA layer.
    # They are kept out of the tree (nothing to browse) but reported separately so
    # the page can show "72 / 81 families" instead of looking like 9 are missing.
    all_family_species: dict[str, int] = {}
    all_family_records: dict[str, int] = {}
    for entry in canonical.values():
        family = str(entry.get("family") or "").strip() or "Unassigned"
        all_family_species[family] = all_family_species.get(family, 0) + 1
        all_family_records[family] = all_family_records.get(family, 0) + int(entry.get("records") or 0)

    with_records = {f["name"] for f in family_list}
    empty_families = [
        {
            "name": name,
            "m": 1 if any(
                int(entry.get("msl41") or 0)
                for entry in canonical.values()
                if (str(entry.get("family") or "").strip() or "Unassigned") == name
            ) else 0,
            "species": all_family_species[name],
            "records": all_family_records[name],
        }
        for name in all_family_species
        if name not in with_records
    ]
    empty_families.sort(key=lambda f: (f["name"] == "Unassigned", f["name"].lower()))

    named_genera = sum(1 for f in family_list for g in f["genera"] if g["name"])
    unassigned_genera = sum(1 for f in family_list for g in f["genera"] if not g["name"])

    msl41_families = {
        f["name"] for f in family_list
        if any(s.get("m") for g in f["genera"] for s in g["species"])
    }
    msl41_species = sum(
        1 for f in family_list for g in f["genera"] for s in g["species"] if s.get("m")
    )
    msl41_records = sum(
        s["n"] for f in family_list for g in f["genera"] for s in g["species"] if s.get("m")
    )
    total_families_msl41 = len({
        (str(entry.get("family") or "").strip() or "Unassigned")
        for entry in canonical.values() if int(entry.get("msl41") or 0)
    })

    return {
        "generated": GENERATED,
        "source": "rna_record_index.json + taxa/species_index.json",
        "stats": {
            "families": len(family_list),
            "families_total": len(all_family_species),
            "families_empty": len(empty_families),
            "genera": named_genera,
            "genera_unassigned": unassigned_genera,
            "species": total_species,
            "records": sum(f["n"] for f in family_list),
            "unmapped": len(unmapped),
            "records_total": len(rna["records"]),
            "families_msl41": len(msl41_families),
            "families_total_msl41": total_families_msl41,
            "families_extra": len(family_list) - len(msl41_families),
            "species_msl41": msl41_species,
            "species_extra": total_species - msl41_species,
            "records_msl41": msl41_records,
            "records_extra": sum(f["n"] for f in family_list) - msl41_records,
        },
        "families": family_list,
        "empty_families": empty_families,
        "unmapped": unmapped,
    }


def build_scanfold_index() -> dict:
    out: dict[str, dict] = {}
    if not SCANFOLD_TSV.exists():
        return out
    with SCANFOLD_TSV.open(encoding="utf-8", newline="") as fh:
        for row in csv.DictReader(fh, delimiter="\t"):
            acc = (row.get("acc") or "").strip()
            if not acc:
                continue
            try:
                out[acc] = {
                    "z": round(float(row["zmin"]), 2),
                    "n2": int(row["n_z2"]),
                    "win": int(row["windows"]),
                    # cover_frac_top5 is the fraction (0.1885); cover_top5 is nt.
                    "top5": round(float(row["cover_frac_top5"]), 4),
                    "ed": round(float(row["mean_ed"]), 1),
                }
            except (KeyError, TypeError, ValueError):
                continue
    return out


def main() -> int:
    if not RNA_INDEX.exists():
        raise SystemExit(f"missing {RNA_INDEX}")
    if not SPECIES_INDEX.exists():
        raise SystemExit(f"missing {SPECIES_INDEX}")

    rna = json.loads(RNA_INDEX.read_text(encoding="utf-8"))
    species = json.loads(SPECIES_INDEX.read_text(encoding="utf-8"))["species"]

    canonical = pick_canonical(species)
    alias = build_alias_map(canonical)
    tree = build_tree(rna, canonical, alias)
    scanfold = build_scanfold_index()

    OUT_TREE.write_text(
        json.dumps(tree, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )
    OUT_SF.write_text(
        json.dumps(scanfold, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )

    st = tree["stats"]
    print(
        f"{OUT_TREE.name}: {st['families']} families / {st['genera']} genera / "
        f"{st['species']} species / {st['records']} records "
        f"(unmapped {st['unmapped']} of {st['records_total']})"
    )
    print(f"{OUT_SF.name}: {len(scanfold)} ScanFold records")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
