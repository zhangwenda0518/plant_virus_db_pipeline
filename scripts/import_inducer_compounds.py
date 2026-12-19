#!/usr/bin/env python3
"""Import inducer-only entities into the compound index (idempotent).

The chemistry layer and the immunity-inducer layer were built separately.  Some
inducers already point at a compound (``compound_id`` present in
``compound_index.json``); others point at IDs (PVDB-C01671..) that were never
materialised.  This script creates the missing compound records from the
inducer records, so the published KPI (compounds / compound-virus links /
PubChem mappings) can be recomputed from one file.

Run from the repository root:

    python scripts/import_inducer_compounds.py

It writes ``data/site/compound_index.json`` atomically and prints the new
counts.  Re-running is a no-op when every inducer ID already exists.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
COMPOUND = ROOT / "data/site/compound_index.json"
INDUCER = ROOT / "data/site/inducer_index.json"


def _text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, list):
        return " ".join(_text(v) for v in value if v)
    return str(value).strip()


def _new_compound(inducer: dict) -> dict:
    name = (
        _text(inducer.get("name_canonical"))
        or _text(inducer.get("name_latin"))
        or _text(inducer.get("name_zh"))
        or _text(inducer.get("inducer_id"))
    )
    virus = _text(inducer.get("virus_species")) or _text(inducer.get("canonical_virus"))
    evidence = " ".join(
        part for part in (
            _text(inducer.get("effect_text")),
            _text(inducer.get("mechanism_text")),
        ) if part
    )
    viruses = []
    if virus:
        viruses.append(
            {
                "virus": virus,
                "evidence": evidence[:600],
                "n": 1,
                "years": [],
                "source": "immunity_inducers",
            }
        )
    return {
        "activities": [],
        "chem_match": "inducer",
        "chem_status": "inducer",
        "chembl_id": inducer.get("chembl_id"),
        "compound_id": inducer["compound_id"],
        "entry_kind": "inducer",
        "formula": None,
        "hba": None,
        "hbd": None,
        "inchikey": None,
        "mw": None,
        "n_pairs": len(viruses),
        "n_papers": 0,
        "n_viruses": len({v["virus"] for v in viruses}),
        "name": name,
        "pref_name": name,
        "pubchem_cid": inducer.get("pubchem_cid"),
        "rotb": None,
        "smiles": None,
        "tpsa": None,
        "viruses": viruses,
        "xlogp": None,
    }


def main() -> int:
    data = json.loads(COMPOUND.read_text(encoding="utf-8"))
    inducers = json.loads(INDUCER.read_text(encoding="utf-8")).get("inducers", [])
    compounds = data.get("compounds", [])
    by_id = {c.get("compound_id"): c for c in compounds}

    added = []
    for inducer in inducers:
        cid = (inducer.get("compound_id") or "").strip()
        if not cid or cid in by_id:
            continue
        record = _new_compound(inducer)
        compounds.append(record)
        by_id[cid] = record
        added.append(cid)

    compounds.sort(key=lambda c: str(c.get("compound_id", "")))
    data["compounds"] = compounds
    stats = data.setdefault("stats", {})
    stats["total"] = len(compounds)
    stats["base_chemicals"] = sum(1 for c in compounds if c.get("entry_kind") != "inducer")
    stats["inducer_imports"] = sum(1 for c in compounds if c.get("entry_kind") == "inducer")
    stats["virus_links"] = sum(len(c.get("viruses") or []) for c in compounds)
    stats["viruses"] = len(
        {v.get("virus") for c in compounds for v in (c.get("viruses") or []) if v.get("virus")}
    )
    # Original semantics: compounds carrying a PubChem CID (not unique CIDs).
    stats["mapped_pubchem"] = sum(1 for c in compounds if c.get("pubchem_cid") is not None)
    stats["with_formula"] = sum(1 for c in compounds if c.get("formula"))
    stats["with_smiles"] = sum(1 for c in compounds if c.get("smiles"))

    tmp = COMPOUND.with_suffix(COMPOUND.suffix + ".tmp")
    tmp.write_text(
        json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n",
        encoding="utf-8",
    )
    os.replace(tmp, COMPOUND)

    print(f"added={len(added)} total={stats['total']} links={stats['virus_links']} "
          f"viruses={stats['viruses']} pubchem={stats['mapped_pubchem']}")
    if added:
        print("first/last added:", added[0], added[-1])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
