#!/usr/bin/env python3
"""Build docs/data/disease_layers_index.json.

Cross-layer index that links disease entities to the symptom-photo gallery,
control & detection records and the regulatory registry.

Join strategy
-------------
* virus edges in the disease layer carry both a common name (`virus`) and an
  ICTV species (`ictv_species`);
* photos carry `virus` / `virus_ictv` / `virus_latin`, control records carry
  `virus` (ICTV-style species names), the regulatory registry carries
  `virus_ictv_name` and `virus_name_raw`;
* every name is normalised (lower-case alphanumerics) and canonicalised through
  docs/data/virus_aliases.json before comparison.

The output is deliberately small: only per-disease virus keys, record counts,
symptom keys and a reverse virus index.  Pages still lazy-load the heavy layer
files when they need the actual rows.
"""
from __future__ import annotations

import argparse
import json
import re
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "docs" / "data"


def norm(value: object) -> str:
    return re.sub(r"[^a-z0-9]", "", str(value or "").lower())


def load_json(path: Path):
    with path.open(encoding="utf-8") as fh:
        return json.load(fh)


def build(args: argparse.Namespace) -> dict:
    disease_doc = load_json(DATA / args.disease)
    diseases = disease_doc.get("diseases") or []
    photos = load_json(DATA / args.photos)
    control = load_json(DATA / args.control).get("records") or []
    regulatory = load_json(DATA / args.regulatory)
    alias_doc = load_json(DATA / "virus_aliases.json")

    canon_names = alias_doc.get("canon") or []
    alias_map = alias_doc.get("alias") or {}

    def canon(value: object) -> str:
        key = norm(value)
        if not key:
            return ""
        idx = alias_map.get(key)
        if isinstance(idx, int) and 0 <= idx < len(canon_names):
            return norm(canon_names[idx])
        return key

    # Pre-index the three layers by every name variant we can compare.
    name_map: dict[str, str] = {}

    def remember(value: object) -> str:
        raw = norm(value)
        if not raw:
            return ""
        key = canon(value)
        name_map[raw] = key
        return key

    photo_keys: list[set[str]] = []
    photo_ids: list[str] = []
    for p in photos:
        keys = {remember(p.get("virus_ictv")), remember(p.get("virus")), remember(p.get("virus_latin"))}
        for field in ("virus_list", "virus_common_list", "virus_canon_list"):
            for name in (p.get(field) or []):
                keys.add(remember(name))
        photo_keys.append({k for k in keys if k})
        photo_ids.append(str(p.get("photo_id") or p.get("code") or ""))

    control_keys: list[set[str]] = []
    control_ids: list[str] = []
    for r in control:
        keys = {remember(r.get("virus")), remember(r.get("eppo_code"))}
        control_keys.append({k for k in keys if k})
        control_ids.append(str(r.get("record_id") or ""))

    reg_keys: list[set[str]] = []
    reg_ids: list[str] = []
    for r in regulatory:
        keys = {
            remember(r.get("virus_ictv_name")),
            remember(r.get("virus_name_raw")),
            remember(r.get("eppo_code")),
        }
        reg_keys.append({k for k in keys if k})
        reg_ids.append(str(r.get("status_id") or ""))

    def matched_ids(keys: set[str], layer_keys: list[set[str]], ids: list[str]) -> set[str]:
        if not keys:
            return set()
        return {ids[i] for i, k in enumerate(layer_keys) if k & keys}

    out_diseases: dict[str, dict] = {}
    virus_index: dict[str, dict] = {}
    symptom_labels: dict[str, dict[str, str]] = {}
    stats = {
        "diseases": len(diseases),
        "diseases_with_photos": 0,
        "diseases_with_control": 0,
        "diseases_with_regulatory": 0,
        "photo_links": 0,
        "control_links": 0,
        "regulatory_links": 0,
    }

    for d in diseases:
        did = str(d.get("disease_id") or "")
        if not did:
            continue
        virus_entries = []
        keys: set[str] = set()
        for edge in d.get("viruses") or []:
            if not isinstance(edge, dict):
                continue
            name = str(edge.get("virus") or "").strip()
            ictv = str(edge.get("ictv_species") or "").strip()
            if not (name or ictv):
                continue
            k_ictv = remember(ictv)
            k_name = remember(name)
            edge_keys = {k for k in (k_ictv, k_name) if k}
            keys |= edge_keys
            virus_entries.append(
                {
                    "name": name,
                    "ictv": ictv,
                    "key": ictv or name,
                    "keys": sorted(edge_keys),
                    "family": edge.get("family") or "",
                    "genus": edge.get("genus") or "",
                    "evidence_status": edge.get("evidence_status") or "",
                }
            )

        photo_hits = matched_ids(keys, photo_keys, photo_ids)
        control_hits = matched_ids(keys, control_keys, control_ids)
        reg_hits = matched_ids(keys, reg_keys, reg_ids)

        symptoms = []
        for s in ((d.get("pvdcdb") or {}).get("symptoms") or []):
            skey = s.get("key") or ""
            symptoms.append(
                {
                    "key": skey,
                    "label_en": s.get("label_en") or "",
                    "label_zh": s.get("label_zh") or "",
                }
            )
            if skey:
                symptom_labels.setdefault(
                    skey,
                    {"en": s.get("label_en") or "", "zh": s.get("label_zh") or ""},
                )

        record = {
            "name": d.get("name") or "",
            "confidence": d.get("confidence") or "",
            "viruses": virus_entries,
            "counts": {
                "photos": len(photo_hits),
                "control": len(control_hits),
                "regulatory": len(reg_hits),
                "symptoms": len(symptoms),
            },
            "symptoms": symptoms,
        }
        out_diseases[did] = record

        stats["photo_links"] += len(photo_hits)
        stats["control_links"] += len(control_hits)
        stats["regulatory_links"] += len(reg_hits)
        if photo_hits:
            stats["diseases_with_photos"] += 1
        if control_hits:
            stats["diseases_with_control"] += 1
        if reg_hits:
            stats["diseases_with_regulatory"] += 1

        for v in virus_entries:
            for k in v["keys"]:
                node = virus_index.setdefault(
                    k,
                    {
                        "name": v["name"],
                        "ictv": v["ictv"],
                        "diseases": [],
                        "counts": {"photos": 0, "control": 0, "regulatory": 0},
                    },
                )
                if did not in node["diseases"]:
                    node["diseases"].append(did)

    for k, node in virus_index.items():
        one = {k}
        node["counts"] = {
            "photos": len(matched_ids(one, photo_keys, photo_ids)),
            "control": len(matched_ids(one, control_keys, control_ids)),
            "regulatory": len(matched_ids(one, reg_keys, reg_ids)),
        }

    return {
        "schema": "disease-layers-index/1",
        "generated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "sources": {
            "disease": args.disease,
            "photos": args.photos,
            "control": args.control,
            "regulatory": args.regulatory,
        },
        "stats": stats,
        "symptom_labels": symptom_labels,
        "name_map": name_map,
        "diseases": out_diseases,
        "virus_index": virus_index,
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--disease", default="disease_index_curated_v5.json")
    ap.add_argument("--photos", default="unified_gallery.json")
    ap.add_argument("--control", default="control_index_v2.json")
    ap.add_argument("--regulatory", default="virus_regulatory_status.json")
    ap.add_argument("--out", default="docs/data/disease_layers_index.json")
    args = ap.parse_args()

    doc = build(args)
    out = ROOT / args.out
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(out.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8", newline="\n") as fh:
        json.dump(doc, fh, ensure_ascii=False, separators=(",", ":"))
        fh.write("\n")
    tmp.replace(out)
    print(json.dumps(doc["stats"], ensure_ascii=False))
    print("wrote", out, out.stat().st_size, "bytes")


if __name__ == "__main__":
    main()
