#!/usr/bin/env python
"""Import the PVDCDB molecule layer in full (24,982 molecules).

Background
----------
`import_pvdcdb.py` only pulled the **plant antiviral compound** layer
(`integrated_plant_antiviral_compound_full`, 1,251 rows).  The PVDCDB portal's
"Small Molecules" page (`#/small-molecules?type=molecule`) is backed by the
much larger molecule layer:

    integrated_molecule_antiviral_compound_full      24,982 rows
      ├─ scope=plant_virus_direct                        387
      └─ scope=general_antiviral_background           24,595

That layer used to be consulted only as a name -> structure lookup source, so
our own site appeared to hold "a few hundred" compounds.  This importer
publishes the whole layer as a separate, clearly scoped dataset instead of
mixing it into the curated PVDB-C compound table:

    data/site/pvdcdb_molecules.json             search/table index (~25k rows)
    data/site/pvdcdb_mol_detail/NN.json         32 shards: SMILES / InChIKey /
                                                descriptors / targets / hosts

Structures come from two places:
  * general background: `integrated_general_antiviral_compound_full` carries
    canonical SMILES + RDKit descriptors directly in its list endpoint
    (24,595 rows, 13 cached pages);
  * plant_virus_direct: the 387 molecules are a subset of the 1,251 plant
    compounds already cached by `import_pvdcdb.py`
    (`src/tools/chemistry/data/pvdcdb_cache.json`, full detail per compound).

Scope caveat kept in the output: the 24,595 background molecules are general
antiviral assay entities (mostly ChEMBL), **not** plant-virus-specific hits.
Only `scope=plant_virus_direct` means a plant-virus activity record exists.

Usage
-----
    python src/tools/chemistry/import_pvdcdb_molecules.py             # cached lists
    python src/tools/chemistry/import_pvdcdb_molecules.py --refresh   # refetch lists
"""

from __future__ import annotations

import argparse
import json
import re
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1].parent.parent
DATA = ROOT / "data" / "site"
CACHE_DIR = ROOT / "src/tools/chemistry" / "data"
MOLECULE_LIST_CACHE = CACHE_DIR / "pvdcdb_molecule_list_raw.json"
GENERAL_LIST_CACHE = CACHE_DIR / "pvdcdb_general_list_raw.json"
PLANT_DETAIL_CACHE = CACHE_DIR / "pvdcdb_cache.json"
PLANT_COMPOUNDS = DATA / "pvdcdb_compounds.json"

OUT_INDEX = DATA / "pvdcdb_molecules.json"
OUT_META = DATA / "pvdcdb_molecules_meta.json"
OUT_DETAIL_DIR = DATA / "pvdcdb_mol_detail"
N_SHARDS = 32

API = "https://dpai.ccnu.edu.cn/PVDCDB/api"
UA = {"User-Agent": "Mozilla/5.0 (compatible; PlantVirusDB importer)"}
TIMEOUT = 90

_MOLECULE = "integrated_molecule_antiviral_compound_full"
_GENERAL = "integrated_general_antiviral_compound_full"


# --------------------------------------------------------------------- helpers
def _fetch_list(endpoint: str, session: requests.Session, page_size: int = 2000) -> list[dict]:
    rows: list[dict] = []
    page = 1
    while True:
        payload = {"current_page": page, "page_size": page_size}
        r = session.post(f"{API}/{endpoint}/get_public_data_list", json=payload,
                         headers=UA, timeout=TIMEOUT)
        r.raise_for_status()
        data = (r.json().get("data") or {})
        batch = data.get("list_data") or []
        rows.extend(batch)
        total = int(data.get("total_num") or 0)
        print(f"  {endpoint} page {page}: +{len(batch)} -> {len(rows)}/{total}", flush=True)
        if len(rows) >= total or not batch:
            break
        page += 1
        time.sleep(0.15)
    return rows[:total] if total else rows


def _load_or_fetch(path: Path, endpoint: str, session: requests.Session,
                   refresh: bool) -> list[dict]:
    if path.exists() and not refresh:
        rows = json.loads(path.read_text(encoding="utf-8"))
        print(f"cache {path.name}: {len(rows)} rows")
        return rows
    print(f"fetch {endpoint} ...")
    rows = _fetch_list(endpoint, session)
    path.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
    print(f"wrote {path.name}: {len(rows)} rows")
    return rows


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _int(v):
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return 0


def _split_list(v) -> list[str]:
    if not v:
        return []
    if isinstance(v, list):
        return [str(x).strip() for x in v if str(x).strip()]
    return [x.strip() for x in re.split(r"[;,]", str(v)) if x.strip()]


def _shard_for(mid: str) -> int:
    m = re.search(r"(\d+)$", mid or "")
    return (int(m.group(1)) if m else abs(hash(mid))) % N_SHARDS


def _descriptors(d: dict) -> dict:
    return {
        "alogp": _num(d.get("alogp")),
        "tpsa": _num(d.get("tpsa")),
        "hbd": _int(d.get("hbond_donors")),
        "hba": _int(d.get("hbond_acceptors")),
        "rotb": _int(d.get("rotatable_bonds")),
        "aromatic_rings": _int(d.get("aromatic_rings")),
        "heavy_atoms": _int(d.get("heavy_atoms")),
        "qed": _num(d.get("qed_weighted")),
        "np_likeness": _num(d.get("natural_product_likeness")),
        "ro5_violations": _int(d.get("rule_of_five_violations")),
    }


# ------------------------------------------------------------------------ main
def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--refresh", action="store_true", help="ignore cached list pages")
    args = ap.parse_args()

    session = requests.Session()
    molecules = _load_or_fetch(MOLECULE_LIST_CACHE, _MOLECULE, session, args.refresh)
    general = _load_or_fetch(GENERAL_LIST_CACHE, _GENERAL, session, args.refresh)

    general_by_mol = {}
    for row in general:
        mid = row.get("molecule_public_id")
        if mid:
            general_by_mol[mid] = row

    plant_detail = {}
    if PLANT_DETAIL_CACHE.exists():
        cache = json.loads(PLANT_DETAIL_CACHE.read_text(encoding="utf-8"))
        for key, val in cache.items():
            if key.startswith("plant:") and isinstance(val, dict) and val.get("molecule_public_id"):
                plant_detail[val["molecule_public_id"]] = val
    plant_basic = {}
    if PLANT_COMPOUNDS.exists():
        doc = json.loads(PLANT_COMPOUNDS.read_text(encoding="utf-8"))
        for row in doc.get("compounds") or []:
            mid = row.get("molecule_public_id")
            if mid:
                plant_basic[mid] = row

    print(f"molecule index rows: {len(molecules)} · general structure rows: {len(general)} · "
          f"plant details: {len(plant_detail)}")

    index_rows: list[list] = []
    shards: dict[int, dict] = {i: {} for i in range(N_SHARDS)}
    missing_structure = 0
    scope_counts: dict[str, int] = {}
    type_counts: dict[str, int] = {}
    activity_rows_total = 0
    active_rows_total = 0
    plant_with_activity = 0

    for row in molecules:
        mid = row.get("molecule_public_id") or row.get("public_id")
        if not mid:
            continue
        scope = row.get("scope") or "unknown"
        g = general_by_mol.get(mid) if scope == "general_antiviral_background" else None
        p = plant_detail.get(mid) if scope == "plant_virus_direct" else None
        pb = plant_basic.get(mid) if scope == "plant_virus_direct" else None
        src = g or p or {}

        smiles = src.get("canonical_smiles") or (pb or {}).get("smiles")
        inchikey = (src or {}).get("standard_inchi_key")

        scope_code = ("P" if scope == "plant_virus_direct"
                      else "G" if scope == "general_antiviral_background" else "U")
        type_raw = row.get("molecule_type") or (src or {}).get("molecule_type")
        type_code = {"Small molecule": "SM", "Protein": "PR", "Oligosaccharide": "OS",
                     "Oligonucleotide": "ON"}.get(type_raw or "", "U")
        cid = str((src or {}).get("pubchem_cid") or "") or None
        chembl = (src or {}).get("chembl_id")
        index_rows.append([
            mid,
            row.get("display_name") or row.get("preferred_name"),
            scope_code,
            type_code,
            row.get("molecular_formula") or (src or {}).get("molecular_formula"),
            _num(row.get("molecular_weight") or (src or {}).get("molecular_weight")),
            cid,
            chembl,
            _int(row.get("virus_count")),
            _int(row.get("activity_rows")),
            _int(row.get("active_rows")),
            _int(row.get("target_count")),
            1 if smiles else 0,
            row.get("public_id"),
        ])
        scope_counts[scope] = scope_counts.get(scope, 0) + 1
        type_counts[type_raw or "Unknown"] = type_counts.get(type_raw or "Unknown", 0) + 1
        if not smiles:
            missing_structure += 1
        activity_rows_total += _int(row.get("activity_rows"))
        active_rows_total += _int(row.get("active_rows"))
        if scope == "plant_virus_direct" and _int(row.get("activity_rows")):
            plant_with_activity += 1

        shards[_shard_for(mid)][mid] = {
            "smiles": smiles,
            "inchikey": inchikey,
            "cas": (src or {}).get("cas"),
            "molecule_class": row.get("molecule_class"),
            "natural_product": (src or {}).get("natural_product"),
            "source_database": (src or {}).get("source_database"),
            "source_id": (src or {}).get("source_id") or chembl or cid,
            "descriptors": _descriptors(src or {}),
            "target_names": _split_list((src or {}).get("target_names")),
            "target_organisms": _split_list((src or {}).get("target_organisms")),
            "external_url": (src or {}).get("external_url"),
            "structure_download_url": (src or {}).get("structure_download_url"),
        }

    index_rows.sort(key=lambda r: r[0])
    generated = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    stats = {
        "total": len(index_rows),
        "by_scope": scope_counts,
        "by_type": type_counts,
        "with_structure": len(index_rows) - missing_structure,
        "with_pubchem_cid": sum(1 for r in index_rows if r[6]),
        "with_chembl_id": sum(1 for r in index_rows if r[7]),
        "activity_rows_total": activity_rows_total,
        "active_rows_total": active_rows_total,
        "plant_virus_direct_with_activity": plant_with_activity,
    }

    DATA.mkdir(parents=True, exist_ok=True)
    doc = {
        "generated": generated,
        "source": {
            "name": "PlantVirDisConDB (PVDCDB) molecule layer",
            "url": "https://dpai.ccnu.edu.cn/PVDCDB/#/small-molecules?type=molecule",
            "api": f"{API}/{_MOLECULE}",
            "structures": [
                f"{API}/{_GENERAL}",
                "data/site/pvdcdb_compounds.json (plant_virus_direct subset)",
            ],
            "note": ("Full import of the PVDCDB molecule layer: 24,982 molecules. "
                     "24,595 are general antiviral assay background (not plant-virus "
                     "specific); 387 carry scope=plant_virus_direct. Structure detail "
                     "lives in data/site/pvdcdb_mol_detail/NN.json shards. Attribution: "
                     "PVDCDB, CCNU."),
        },
        "stats": stats,
        "fields": ["id", "name", "scope", "molecule_type", "formula", "mw",
                   "pubchem_cid", "chembl_id", "virus_count", "activity_rows",
                   "active_rows", "target_count", "has_structure", "pvdcdb_public_id"],
        "codes": {
            "scope": {"P": "plant_virus_direct", "G": "general_antiviral_background",
                      "U": "unknown"},
            "molecule_type": {"SM": "Small molecule", "PR": "Protein",
                              "OS": "Oligosaccharide", "ON": "Oligonucleotide",
                              "U": "Unknown / not assigned"},
        },
        "detail_layout": {
            "dir": "pvdcdb_mol_detail",
            "shards": N_SHARDS,
            "key": "molecule id (id % shards, numeric suffix)",
        },
        "molecules": index_rows,
    }
    OUT_INDEX.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    OUT_META.write_text(json.dumps(
        {k: v for k, v in doc.items() if k != "molecules"},
        ensure_ascii=False, indent=1), encoding="utf-8")

    OUT_DETAIL_DIR.mkdir(parents=True, exist_ok=True)
    for i, bucket in shards.items():
        (OUT_DETAIL_DIR / f"{i:02d}.json").write_text(
            json.dumps(bucket, ensure_ascii=False), encoding="utf-8")
    for stale in OUT_DETAIL_DIR.glob("*.json"):
        idx = int(stale.stem)
        if idx >= N_SHARDS:
            stale.unlink()

    print(f"wrote {OUT_INDEX} ({len(index_rows)} molecules, "
          f"{OUT_INDEX.stat().st_size / 1e6:.1f} MB)")
    print(f"wrote {OUT_DETAIL_DIR} ({N_SHARDS} shards, "
          f"{sum(p.stat().st_size for p in OUT_DETAIL_DIR.glob('*.json')) / 1e6:.1f} MB)")
    print(f"missing structure: {missing_structure}")
    print(json.dumps(stats, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
