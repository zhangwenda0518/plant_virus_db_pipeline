#!/usr/bin/env python
"""Import PlantVirDisConDB (PVDCDB) plant antiviral compounds and enrich our
literature-mined names with structures.

Pipeline
--------
1. Fetch the PVDCDB plant antiviral compound list (1,251 records) and one
   detail record per compound (canonical SMILES, PubChem CID, ChEMBL ID,
   formula, MW, target organisms).
2. Fetch the PVDCDB general-antiviral molecule names (ChEMBL background,
   ~24.6k) purely as a name -> structure lookup source.
3. Match our literature-mined names (data/site/antivirals.json) against both
   PVDCDB layers by normalized name / source synonyms.
4. For the remaining names that are small molecules, retry PubChem PUG-REST
   name lookup with a cleaned name (stereo prefixes / punctuation removed),
   guarded by a title-token similarity check.

Outputs
-------
data/site/pvdcdb_compounds.json   imported public layer used by /genes/chem/
data/site/structure_overlay.json  structure enrichment for our existing names

Cache: src/tools/chemistry/data/pvdcdb_cache.json (raw API responses; safe to keep).

Usage
-----
    python src/tools/chemistry/import_pvdcdb.py            # use cache, fetch missing
    python src/tools/chemistry/import_pvdcdb.py --refresh  # ignore cache
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote

import requests

ROOT = Path(__file__).resolve().parents[1].parent.parent
DATA = ROOT / "data" / "site"
CACHE = ROOT / "src/tools/chemistry" / "data" / "pvdcdb_cache.json"
OUT_COMPOUNDS = DATA / "pvdcdb_compounds.json"
OUT_OVERLAY = DATA / "structure_overlay.json"

API = "https://dpai.ccnu.edu.cn/PVDCDB/api"
UA = {"User-Agent": "Mozilla/5.0 (compatible; PlantVirusDB importer)"}
TIMEOUT = 45

_PLANT = "integrated_plant_antiviral_compound_full"
_MOLECULE = "integrated_molecule_antiviral_compound_full"
_GENERAL_ACT = "integrated_general_antiviral_background_activity"


# --------------------------------------------------------------------- helpers
def norm_name(raw: str) -> str:
    """Normalize for cross-database name matching (no salt/derivative stripping)."""
    s = unicodedata.normalize("NFKC", raw or "").lower()
    s = s.replace("’", "'").replace("β", "beta").replace("α", "alpha").replace("γ", "gamma")
    s = re.sub(r"^\((?:[+\-±/rRsSdlDL0-9,\s]+)\)\s*[- ]?", "", s)  # stereo prefix
    s = re.sub(r"^(?:dl|l|d)[-\s](?=[a-z])", "", s)
    s = re.sub(r"[^a-z0-9']+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def post(endpoint: str, body: dict, session: requests.Session) -> dict:
    r = session.post(f"{API}/{endpoint}", json=body, headers=UA, timeout=TIMEOUT)
    r.raise_for_status()
    return r.json()


def fetch_list(endpoint: str, body: dict, session: requests.Session) -> list[dict]:
    rows: list[dict] = []
    page = 1
    while True:
        payload = dict(body, current_page=page, page_size=2000)
        data = post(f"{endpoint}/get_public_data_list", payload, session).get("data") or {}
        batch = data.get("list_data") or []
        rows.extend(batch)
        total = int(data.get("total_num") or 0)
        if len(rows) >= total or not batch:
            break
        page += 1
        time.sleep(0.2)
    return rows[:total] if total else rows


def fetch_details(endpoint: str, public_ids: list[str], session: requests.Session,
                  cache: dict, label: str, workers: int = 5) -> dict:
    todo = [pid for pid in public_ids if f"{label}:{pid}" not in cache]
    print(f"[{label}] details cached={len(public_ids)-len(todo)} to-fetch={len(todo)}", flush=True)

    def one(pid: str):
        for attempt in range(3):
            try:
                return pid, post(f"{endpoint}/get_item_show", {"public_id": pid}, session).get("data")
            except Exception:
                time.sleep(0.6 * (attempt + 1))
        return pid, None

    done = 0
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futures = {ex.submit(one, pid): pid for pid in todo}
        for fut in as_completed(futures):
            pid, detail = fut.result()
            if detail:
                cache[f"{label}:{pid}"] = detail
            done += 1
            if done % 50 == 0:
                print(f"  {label}: {done}/{len(todo)}", flush=True)
    return {pid: cache.get(f"{label}:{pid}") for pid in public_ids}


# --------------------------------------------------------------- PubChem retry
_PUBCHEM = ("https://pubchem.ncbi.nlm.nih.gov/rest/pug/compound/name/{}/property/"
            "Title,SMILES,ConnectivitySMILES,MolecularFormula,MolecularWeight/JSON")


def pubchem_lookup(name: str, session: requests.Session) -> dict | None:
    cleaned = norm_name(name)
    if not cleaned or len(cleaned) < 4:
        return None
    try:
        r = session.get(_PUBCHEM.format(quote(cleaned, safe="")), headers=UA, timeout=25)
        if r.status_code != 200:
            return None
        props = (r.json().get("PropertyTable") or {}).get("Properties") or []
        if not props:
            return None
        p = props[0]
        title = str(p.get("Title") or "")
        a, b = set(cleaned.split()), set(norm_name(title).split())
        # Guard against PubChem synonym collisions: require token overlap or containment.
        if not (a & b or cleaned in norm_name(title) or norm_name(title) in cleaned):
            return None
        return {
            "smiles": p.get("SMILES") or p.get("ConnectivitySMILES"),
            "pubchem_cid": str(p.get("CID") or ""),
            "formula": p.get("MolecularFormula"),
            "mw": _num(p.get("MolecularWeight")),
            "title": title,
            "source": "pubchem_name",
            "source_id": f"CID:{p.get('CID')}",
        }
    except Exception:
        return None


def _num(v):
    try:
        return float(v)
    except Exception:
        return None


# ----------------------------------------------------------------------- main
def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--refresh", action="store_true", help="ignore the local cache")
    args = ap.parse_args()

    cache = {} if args.refresh else (json.loads(CACHE.read_text(encoding="utf-8"))
                                     if CACHE.exists() else {})
    session = requests.Session()

    # 1. PVDCDB plant antiviral compounds -------------------------------------
    plant_rows = fetch_list(_PLANT, {}, session)
    plant_ids = [r["public_id"] for r in plant_rows]
    print(f"plant compounds: {len(plant_ids)}")
    details = fetch_details(_PLANT, plant_ids, session, cache, "plant")

    plant = []
    for row in plant_rows:
        d = details.get(row["public_id"]) or {}
        organisms = d.get("target_organisms") or ""
        if isinstance(organisms, str):
            organisms = [x.strip() for x in re.split(r"[;,]", organisms) if x.strip()]
        elif not isinstance(organisms, list):
            organisms = []
        plant.append({
            "public_id": row["public_id"],
            "name": row.get("display_name") or d.get("display_name"),
            "source_database": d.get("source_database") or row.get("source_database"),
            "source_id": d.get("source_id") or row.get("source_id"),
            "pubchem_cid": str(d.get("pubchem_cid") or "") or None,
            "chembl_id": d.get("chembl_id") or None,
            "smiles": d.get("canonical_smiles") or None,
            "formula": d.get("molecular_formula") or row.get("molecular_formula"),
            "mw": _num(d.get("molecular_weight") or row.get("molecular_weight")),
            "virus_count": int(row.get("virus_count") or 0),
            "activity_rows": int(row.get("activity_rows") or 0),
            "active_rows": int(row.get("active_rows") or 0),
            "natural_product": d.get("natural_product"),
            "target_organisms": organisms,
            "source_names": d.get("source_names"),
            "molecule_public_id": row.get("molecule_public_id"),
        })

    # 2. PVDCDB general antiviral background (name lookup only) ---------------
    general_rows = fetch_list(_MOLECULE, {"scope": "general_antiviral_background"}, session)
    print(f"general antiviral molecules: {len(general_rows)}")

    # 3. Match our literature names ------------------------------------------
    ours = json.loads((DATA / "antivirals.json").read_text(encoding="utf-8"))["compounds"]
    our_names = [c["name"] for c in ours]
    index = {c["name"]: c for c in json.loads((DATA / "compound_index.json")
                                              .read_text(encoding="utf-8"))["compounds"]}
    classes = {n: v for n, v in json.loads((DATA / "compound_classes.json")
                                           .read_text(encoding="utf-8"))["compounds"].items()}

    overlay: dict[str, dict] = {}
    plant_by_norm: dict[str, dict] = {}
    for p in plant:
        for key in {norm_name(p["name"]), *(norm_name(x) for x in (p.get("source_names") or "").split(";") if x)}:
            if key and len(key) >= 4:
                plant_by_norm.setdefault(key, p)

    def structure_of(rec: dict) -> dict | None:
        if not rec.get("smiles"):
            return None
        return {"smiles": rec["smiles"], "pubchem_cid": rec.get("pubchem_cid"),
                "chembl_id": rec.get("chembl_id"), "formula": rec.get("formula"),
                "mw": rec.get("mw"), "source": "pvdcdb_plant",
                "source_id": rec.get("public_id")}

    for name in our_names:
        hit = plant_by_norm.get(norm_name(name))
        if hit and structure_of(hit):
            overlay[name] = structure_of(hit)
    print(f"overlay after PVDCDB plant match: {len(overlay)}")

    # 3b. PVDCDB general background matching (names + lazy detail fetch) ------
    general_by_norm = {}
    for row in general_rows:
        general_by_norm.setdefault(norm_name(row.get("display_name")), row)
    unresolved = [n for n in our_names
                  if n not in overlay and not index.get(n, {}).get("smiles")
                  and (classes.get(n, {}).get("kind") == "small_molecule")]
    general_hits = [n for n in unresolved if norm_name(n) in general_by_norm]
    print(f"general-layer name matches: {len(general_hits)}")
    if general_hits:
        gids = [general_by_norm[norm_name(n)]["public_id"] for n in general_hits]
        gdetails = fetch_details(_MOLECULE, gids, session, cache, "general")
        for name in general_hits:
            row = general_by_norm[norm_name(name)]
            d = gdetails.get(row["public_id"]) or {}
            if d.get("canonical_smiles"):
                overlay[name] = {
                    "smiles": d["canonical_smiles"],
                    "pubchem_cid": d.get("pubchem_cid"), "chembl_id": d.get("chembl_id"),
                    "formula": d.get("molecular_formula"), "mw": _num(d.get("molecular_weight")),
                    "source": "pvdcdb_general", "source_id": row["public_id"]}
    print(f"overlay after PVDCDB general match: {len(overlay)}")

    # 3c. PubChem name lookup for the remainder ------------------------------
    retry = [n for n in unresolved if n not in overlay]
    print(f"PubChem name retry candidates: {len(retry)}")
    found = 0
    for i, name in enumerate(retry, 1):
        rec = pubchem_lookup(name, session)
        if rec and rec.get("smiles"):
            overlay[name] = rec
            found += 1
        time.sleep(0.22)  # ~4.5 req/s, under PubChem's 5 req/s limit
        if i % 40 == 0:
            print(f"  pubchem {i}/{len(retry)} · found={found}", flush=True)
    print(f"overlay after PubChem retry: {len(overlay)} (+{found})")

    # 4. Write outputs --------------------------------------------------------
    generated = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    DATA.mkdir(parents=True, exist_ok=True)
    OUT_COMPOUNDS.write_text(json.dumps({
        "generated": generated,
        "source": {
            "name": "PlantVirDisConDB (PVDCDB) plant antiviral compound layer",
            "url": "https://dpai.ccnu.edu.cn/PVDCDB/",
            "api": f"{API}/{_PLANT}",
            "note": ("Imported with canonical SMILES, PubChem CID / ChEMBL ID, formula, "
                     "MW and target organisms; attribution to PVDCDB (CCNU)."),
        },
        "count": len(plant),
        "compounds": plant,
    }, ensure_ascii=False, indent=1), encoding="utf-8")

    by_source = {}
    for v in overlay.values():
        by_source[v["source"]] = by_source.get(v["source"], 0) + 1
    OUT_OVERLAY.write_text(json.dumps({
        "generated": generated,
        "note": ("Structure enrichment for existing /genes/chem/ names, matched from "
                 "PVDCDB (PubChem/ChEMBL) or PubChem name lookup."),
        "stats": {"matched": len(overlay), **by_source},
        "compounds": overlay,
    }, ensure_ascii=False, indent=1), encoding="utf-8")

    CACHE.parent.mkdir(parents=True, exist_ok=True)
    CACHE.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
    print(f"wrote {OUT_COMPOUNDS} ({len(plant)})")
    print(f"wrote {OUT_OVERLAY} ({len(overlay)}): {by_source}")


if __name__ == "__main__":
    main()
