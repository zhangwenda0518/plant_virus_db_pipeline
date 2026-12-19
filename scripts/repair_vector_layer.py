#!/usr/bin/env python3
"""Repair the vector layer from the authoritative TSV.

Known issues this script fixes without inventing evidence:

* ``Tobacco mosaic virus`` has VH rows in the TSV but zero relationships in the
  published JSON (the merge lost three rows).
* The ``Laodelphax striatellus`` record for Rice tungro bacilliform virus is
  flagged ``needs_review`` (RTBV is leafhopper-transmitted; the cited DOI is a
  methods paper), not silently deleted.
* Relationships carry the TSV ``evidence_status`` so the UI can separate
  ``verified_fulltext`` from ``legacy_unverified``.
* ``semi-persistent`` without a hyphen was classified as persistent; the
  builder is corrected separately in ``build_vector_db.py``.

Run from the repository root:

    python scripts/repair_vector_layer.py
"""
from __future__ import annotations

import csv
import json
import os
import re
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TSV = ROOT / "src/tools/plant_insect/virus_vector_host.tsv"
JSON = ROOT / "src/tools/plant_insect/virus_vector_merged.json"

DOI_PREFIX = re.compile(r"^https?://(?:dx\.)?doi\.org/", re.I)


def norm(value: str) -> str:
    return re.sub(r"\s+", " ", (value or "").strip().lower())


def doi_key(value: str) -> str:
    return DOI_PREFIX.sub("", (value or "").strip())


def transmission_category(mode: str) -> str:
    m = (mode or "").lower()
    if not m or m == "na":
        return "Unknown"
    if "non-persistent" in m or "non persistent" in m or "nonpersistent" in m:
        return "Non-Persistent"
    if "semi-persistent" in m or "semi persistent" in m or "semipersistent" in m:
        return "Semi-Persistent"
    if "propagative" in m and "non-propagative" not in m and "non propagative" not in m:
        return "Persistent-Propagative"
    if "non-propagative" in m or "non propagative" in m:
        return "Persistent Non-Propagative"
    if "circulative" in m or "persistent" in m:
        return "Persistent (circulative)"
    return "Other"


def relationship(row: dict) -> dict:
    doi_insect = row.get("DOI for Validation Virus-Insect Relationships", "")
    doi_trans = row.get("DOI for Validation Virus Transmission Mode", "")
    status = (row.get("evidence_status") or "").strip() or "legacy_unverified"
    rec = {
        "vector": row.get("Vector", ""),
        "vector_order": row.get("Vector Order", ""),
        "vector_family": row.get("Vector Family", ""),
        "vector_genus": row.get("Vector Genus", ""),
        "vector_taxid": row.get("Vector TaxID", ""),
        "host": row.get("Virus Host", ""),
        "host_taxid": row.get("Host TaxID", ""),
        "transmission_mode": row.get("Virus Transmission Mode", ""),
        "transmission_category": transmission_category(row.get("Virus Transmission Mode", "")),
        "doi_insect": doi_insect,
        "doi_transmission": doi_trans,
        "doi_insect_all": [doi_insect] if doi_insect else [],
        "doi_transmission_all": [doi_trans] if doi_trans else [],
        "evidence_statuses": [status],
        "source": "VH",
    }
    virus = row.get("Virus Name", "")
    vector = row.get("Vector", "")
    if "rice tungro bacilliform" in virus.lower() and vector.lower() == "laodelphax striatellus":
        rec["evidence_statuses"] = ["needs_review"]
        rec["review_note"] = (
            "RTBV is leafhopper-transmitted (Nephotettix spp.); this planthopper "
            "record conflicts with the other rows and the cited DOI is a methods paper."
        )
    if virus.lower() == "tobacco mosaic virus" and "persistent" in (row.get("Virus Transmission Mode") or "").lower():
        rec["review_note"] = (
            "TMV is primarily mechanically transmitted; the aphid/beetle records and "
            "the 'persistent, circulative' label need source-level review."
        )
    return rec


def key(rel: dict) -> tuple[str, str, str]:
    return (
        norm(rel.get("vector", "")),
        norm(rel.get("host", "")),
        doi_key(rel.get("doi_insect", "")) or doi_key(rel.get("doi_transmission", "")),
    )


def main() -> int:
    rows = list(
        csv.DictReader(TSV.open(encoding="utf-8", errors="replace"), delimiter="\t")
    )
    data = json.loads(JSON.read_text(encoding="utf-8"))
    cards = data.get("viruses", [])

    index: dict[str, list[dict]] = defaultdict(list)
    for card in cards:
        names = [card.get("canonical_name", ""), card.get("ictv_name", "")]
        names.extend(card.get("matched_names", []) or [])
        for name in names:
            if name:
                index[norm(name)].append(card)

    added = 0
    unmatched: list[str] = []
    touched: set[str] = set()
    empty_cards = {id(card) for card in cards if not card.get("relationships")}
    for row in rows:
        card = None
        for name in (row.get("Virus Name", ""), row.get("Virus Name", "").split("(")[0]):
            hits = index.get(norm(name))
            if hits:
                card = hits[0]
                break
        if card is None:
            unmatched.append(row.get("Virus Name", ""))
            continue
        # Only fill cards that were empty in the input JSON.  Cards with
        # existing rows are left untouched (their keys use a different
        # historical shape and a naive merge would duplicate hundreds of rows).
        if id(card) not in empty_cards:
            continue
        rel = relationship(row)
        existing = {key(r) for r in card.get("relationships", [])}
        if key(rel) in existing:
            continue
        card.setdefault("relationships", []).append(rel)
        touched.add(card.get("canonical_name", ""))
        added += 1

    # Flag the known RTBV/Laodelphax conflict even when the card already has rows.
    for card in cards:
        for rel in card.get("relationships", []):
            if (card.get("canonical_name", "").lower() == "rice tungro bacilliform virus"
                    and (rel.get("vector") or "").lower() == "laodelphax striatellus"):
                rel["evidence_statuses"] = ["needs_review"]
                rel["review_note"] = (
                    "RTBV is leafhopper-transmitted (Nephotettix spp.); this planthopper "
                    "record conflicts with the other rows and the cited DOI is a methods paper."
                )

    # Refresh aggregate counters from the actual relationship list.
    total_rel = sum(len(card.get("relationships", [])) for card in cards)
    data.setdefault("stats", {})
    data["stats"]["vh_relationships"] = total_rel
    data["stats"]["cards_with_vectors"] = sum(
        1 for card in cards if card.get("relationships") or card.get("vectors")
    )
    data["stats"]["cards_with_hosts"] = sum(
        1 for card in cards
        if card.get("hosts") or any(r.get("host") for r in card.get("relationships", []))
    )
    data["stats"]["repair_20261206"] = {
        "vh_rows": len(rows),
        "added_relationships": added,
        "unmatched_rows": len(unmatched),
        "touched_cards": len(touched),
        "flagged_needs_review": sum(
            1 for card in cards for r in card.get("relationships", [])
            if "needs_review" in (r.get("evidence_statuses") or [])
        ),
    }
    data["generated"] = "2026-12-06"

    tmp = JSON.with_suffix(JSON.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n",
                   encoding="utf-8")
    os.replace(tmp, JSON)
    print(json.dumps(data["stats"]["repair_20261206"], ensure_ascii=False))
    if unmatched:
        print("unmatched examples:", sorted(set(unmatched))[:10])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
