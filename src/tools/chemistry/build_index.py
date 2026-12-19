# -*- coding: utf-8 -*-
"""Merge the curated compound list, PubChem chemistry and extracted activities.

Output: data/site/compound_index.json   (single document for API + static page)
        src/tools/chemistry/data/compound_index.json
        src/tools/chemistry/data/compound_index.tsv  (audit view)
"""
from __future__ import annotations

import csv
import json
import os
from datetime import datetime, timezone

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
ANTI = os.path.join(ROOT, "data", "site", "antivirals.json")
CHEM = os.path.join(ROOT, "data", "site", "compound_chem.json")
CHEMBL = os.path.join(ROOT, "data", "site", "compound_chembl.json")
ACT = os.path.join(ROOT, "data", "site", "compound_activity.json")
ACT_FULL = os.path.join(ROOT, "data", "site", "compound_activity_fulltext.json")
INDUCERS = os.path.join(ROOT, "data", "site", "inducer_index.json")
OUT_DIR = os.path.join(ROOT, "src/tools/chemistry", "data")
OUT_PATH = os.path.join(OUT_DIR, "compound_index.json")
PUB_PATH = os.path.join(ROOT, "data", "site", "compound_index.json")
TSV_PATH = os.path.join(OUT_DIR, "compound_index.tsv")


def _load(path):
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def _activity_key(a):
    return (
        str(a.get("compound_name") or "").strip().lower(),
        str(a.get("virus") or "").strip().lower(),
        str(a.get("endpoint") or ""),
        round(float(a.get("value")), 4),
        str(a.get("unit") or "").lower(),
    )


def main() -> int:
    anti = _load(ANTI)
    chem = _load(CHEM).get("compounds") or {}
    chembl_map = _load(CHEMBL).get("map") or {}
    seed_acts = _load(ACT).get("activities") or []
    full_doc = _load(ACT_FULL)
    full_acts = full_doc.get("rows") or []

    # The full-text layer is already seed-deduplicated upstream; repeat the
    # check here so a stale seed file can never double-count a measurement.
    seed_keys = set()
    for a in seed_acts:
        try:
            seed_keys.add(_activity_key(a))
        except (TypeError, ValueError):
            continue
    full_rows = []
    dropped = 0
    for a in full_acts:
        try:
            key = _activity_key(a)
        except (TypeError, ValueError):
            dropped += 1
            continue
        if key in seed_keys:
            dropped += 1
            continue
        row = dict(a)
        row["source"] = "fulltext"
        full_rows.append(row)

    acts = list(seed_acts) + full_rows
    acts_by_name: dict[str, list] = {}
    for a in acts:
        acts_by_name.setdefault(a.get("compound_name"), []).append(a)

    rows = []
    for c in anti.get("compounds") or []:
        name = c.get("name")
        if not name:
            continue
        ch = chem.get(name) or {}
        ok = ch.get("status") == "ok"
        cb = chembl_map.get(name) or {}
        rows.append(
            {
                "compound_id": None,  # assigned after sorting
                "name": name,
                "pubchem_cid": ch.get("pubchem_cid") if ok else None,
                "inchikey": ch.get("inchikey") if ok else None,
                "chembl_id": cb.get("chembl_id"),
                "pref_name": cb.get("pref_name"),
                "smiles": ch.get("smiles") if ok else None,
                "formula": ch.get("formula") if ok else None,
                "mw": ch.get("mw") if ok else None,
                "xlogp": ch.get("xlogp") if ok else None,
                "tpsa": ch.get("tpsa") if ok else None,
                "hbd": ch.get("hbd") if ok else None,
                "hba": ch.get("hba") if ok else None,
                "rotb": ch.get("rotb") if ok else None,
                "chem_status": ch.get("status", "pending"),
                "chem_match": ch.get("match_type"),
                "n_viruses": c.get("n_viruses"),
                "n_pairs": c.get("n_pairs"),
                "n_papers": c.get("n_papers"),
                "viruses": c.get("viruses") or [],
                "activities": acts_by_name.get(name, []),
            }
        )

    rows.sort(key=lambda r: str(r["name"]).lower())
    for i, r in enumerate(rows, 1):
        r["compound_id"] = f"PVDB-C{i:05d}"

    # ---- 免疫诱导剂实体并入主表 -------------------------------------------
    # 只导入"未挂接"且名称不在现有主表的实体；已挂接的（BTH/褪黑素/壳聚糖…）
    # 在 antivirals.json 里本来就有同名行，不重复建。编号接在现有之后，
    # 保证 PVDB-C00001–01670 的稳定性。
    existing_names = {str(r["name"]).strip().lower() for r in rows}
    ind_doc = _load(INDUCERS)
    ent: dict[str, list] = {}
    for rec in ind_doc.get("inducers") or []:
        key = (rec.get("name_canonical") or rec.get("name_zh")
               or rec.get("name_latin") or "").strip().lower()
        if key:
            ent.setdefault(key, []).append(rec)

    imported, skipped_linked = [], 0
    for key, recs in sorted(ent.items()):
        rep = recs[0]
        cand_names = [str(rep.get(k) or "").strip().lower()
                      for k in ("name_latin", "name_canonical", "name_zh")]
        if rep.get("compound_id") or any(n and n in existing_names for n in cand_names):
            skipped_linked += 1
            continue
        pc = rep.get("pubchem") or {}
        pc_ok = pc.get("status") == "ok"
        vir_counts: dict[str, int] = {}
        for rec in recs:
            v = rec.get("virus_species") or rec.get("virus_zh") or "Unknown"
            vir_counts[v] = vir_counts.get(v, 0) + 1
        evidence = next((t for t in (recs[0].get("effect_text") or []) if t), "")
        rows.append(
            {
                "compound_id": None,
                "name": rep.get("name_latin") or rep.get("name_canonical")
                        or rep.get("name_zh"),
                "name_zh": rep.get("name_zh"),
                "entry_kind": "immunity_inducer",
                "inducer_type": rep.get("type"),
                "inducer_type_zh": rep.get("type_zh"),
                "inducer_ids": sorted({r.get("inducer_id") for r in recs if r.get("inducer_id")}),
                "mechanism_tags": sorted({t for r in recs for t in (r.get("mechanism_tags") or [])}),
                "pubchem_cid": pc.get("cid") if pc_ok else None,
                "inchikey": pc.get("inchikey") if pc_ok else None,
                "chembl_id": None,
                "pref_name": None,
                "smiles": pc.get("smiles") if pc_ok else None,
                "formula": pc.get("formula") if pc_ok else None,
                "mw": pc.get("mw") if pc_ok else None,
                "xlogp": None, "tpsa": None, "hbd": None, "hba": None, "rotb": None,
                "chem_status": "ok" if pc_ok else "non_chemical",
                "chem_match": rep.get("pubchem_lookup", {}).get("query") if pc_ok else None,
                "n_viruses": len(vir_counts),
                "n_pairs": len(recs),
                "n_papers": 0,
                "viruses": [
                    {"virus": v, "n": n,
                     "evidence": evidence[:220] if evidence else None,
                     "doi": None, "pmid": None, "years": [],
                     "source": "in-house immunity-inducer Excel"}
                    for v, n in sorted(vir_counts.items())
                ],
                "activities": [],
            }
        )
        imported.append(rep.get("name_latin") or rep.get("name_zh"))

    # 追加段按名称排序、接续编号（现有 PVDB-C00001–01670 不受影响）
    n_base_expected = len(rows) - len(imported)
    imported_rows = rows[n_base_expected:] if imported else []
    base_rows = rows[:n_base_expected] if imported else rows
    imported_rows.sort(key=lambda r: str(r["name"]).lower())
    rows = base_rows + imported_rows
    n_base = len(base_rows)
    for r in base_rows:
        r.setdefault("entry_kind", "chemical")
    for j, r in enumerate(imported_rows, 1):
        r["compound_id"] = f"PVDB-C{n_base + j:05d}"

    stats = {
        "total": len(rows),
        "base_chemicals": n_base,
        "inducer_imports": len(imported_rows),
        "inducer_entities_skipped_linked": skipped_linked,
        "mapped_pubchem": sum(1 for r in rows if r["pubchem_cid"]),
        "mapped_chembl": sum(1 for r in rows if r["chembl_id"]),
        "with_smiles": sum(1 for r in rows if r["smiles"]),
        "with_formula": sum(1 for r in rows if r["formula"]),
        "with_activity": sum(1 for r in rows if r["activities"]),
        "with_activity_fulltext": sum(
            1 for r in rows
            if any(a.get("source") == "fulltext" for a in r["activities"])
        ),
        "activity_rows": sum(len(r["activities"]) for r in rows),
        "activity_rows_seed": len(seed_acts),
        "activity_rows_fulltext": len(full_rows),
        "activity_rows_fulltext_file": len(full_acts),
        "activity_rows_fulltext_dropped": dropped,
        "plant_activity_rows": sum(
            len([a for a in r["activities"] if a.get("virus_scope") == "plant"])
            for r in rows
        ),
        "plant_activity_rows_fulltext": sum(
            len([a for a in r["activities"]
                 if a.get("source") == "fulltext"
                 and a.get("virus_scope") == "plant"])
            for r in rows
        ),
        "virus_links": sum(len(r["viruses"]) for r in rows),
        "viruses": len({v.get("virus") for r in rows for v in r["viruses"]}),
        "papers": len({v.get("pmid") for r in rows for v in r["viruses"] if v.get("pmid")}),
    }

    out = {
        "generated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "sources": {
            "curated": "data/site/antivirals.json",
            "chemistry": "data/site/compound_chem.json (PubChem PUG-REST)",
            "chembl": "data/site/compound_chembl.json (ChEMBL REST, InChIKey match)",
            "activity": "data/site/compound_activity.json (snippet-level)",
            "activity_fulltext": (
                "data/site/compound_activity_fulltext.json "
                "(full-text/abstract level, seed-deduplicated)"),
            "inducers": "data/site/inducer_index.json (in-house Excel; entities not already in the curated list are imported as entry_kind=immunity_inducer)",
        },
        "id_scheme": "PVDB-C + 5 digits, stable within one build",
        "stats": stats,
        "compounds": rows,
    }
    os.makedirs(OUT_DIR, exist_ok=True)
    for path, compact in ((OUT_PATH, False), (PUB_PATH, True)):
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(out, fh, ensure_ascii=False, indent=None if compact else 1,
                      separators=(",", ":") if compact else None, sort_keys=True)
        os.replace(tmp, path)

    with open(TSV_PATH, "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, delimiter="\t")
        w.writerow([
            "compound_id", "name", "pubchem_cid", "inchikey", "chembl_id",
            "pref_name", "formula", "mw", "xlogp", "tpsa", "hbd", "hba",
            "rotb", "chem_status", "n_viruses", "n_pairs", "n_papers",
            "n_activities",
        ])
        for r in rows:
            w.writerow([
                r["compound_id"], r["name"], r["pubchem_cid"], r["inchikey"],
                r["chembl_id"], r["pref_name"], r["formula"], r["mw"],
                r["xlogp"], r["tpsa"], r["hbd"], r["hba"], r["rotb"],
                r["chem_status"], r["n_viruses"], r["n_pairs"],
                r["n_papers"], len(r["activities"]),
            ])

    print(json.dumps(stats, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
