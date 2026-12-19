# -*- coding: utf-8 -*-
"""Build the LIT-AUDIT supplement for the existing vector and host views.

The four literature-mining layers are not a new database. For vector and host
they are compared against the curated relation layer, the older 9,958-edge LIT
pass and the GenBank host-range table, then emitted as a supplement:

  - pairs that already exist -> evidence sentence + DOI to attach
  - pairs that do not exist  -> candidate pairs, explicitly flagged

Outputs (lazy-loaded by /vector/ and /relations/hosts/):
  - data/site/litmin_supplement_vector.json
  - data/site/litmin_supplement_host.json

Nothing in the curated source files is modified.

Usage:
  python scripts/build_litmin_supplement.py
"""
from __future__ import annotations

import csv
import json
import os
import re
import sys
import unicodedata
from collections import defaultdict
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DOCS = os.path.join(ROOT, "src/web/site")
DATA = os.path.join(DOCS, "data")

VECTOR_LAYER = os.path.join(DATA, "vector_literature.json")
HOST_LAYER = os.path.join(DATA, "host_literature.json")
NETWORK = os.path.join(DOCS, "network", "network.json")
LEGACY_LIT = os.path.join(ROOT, "src/tools/plant_insect", "vector_host_lit.json")
HOST_RANGE = os.path.join(DATA, "host_analysis", "virus_host_range.tsv")
HOST_BRIDGE = os.path.join(DATA, "host_analysis", "host_name_bridge.tsv")
ENTITY_LOOKUP = os.path.join(DATA, "virus_entity_lookup.json")

OUT_VECTOR = os.path.join(DATA, "litmin_supplement_vector.json")
OUT_HOST = os.path.join(DATA, "litmin_supplement_host.json")


def norm(value: object) -> str:
    s = unicodedata.normalize("NFKD", str(value or ""))
    s = "".join(c for c in s if not unicodedata.combining(c)).lower()
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def strip_parens(value: object) -> str:
    return re.sub(r"\([^)]*\)", "", str(value or ""))


def virus_keys(value: object) -> set[str]:
    out = {norm(value), norm(strip_parens(value))}
    return {x for x in out if x}


def vector_type(value: object) -> str | None:
    s = norm(value)
    rules = [
        ("whitefly", ["whitefly", "bemisia", "trialeurodes", "aleurodicus", "aleyrodes"]),
        ("aphid", ["aphid", "aphis", "myzus", "rhopalosiphum", "macrosiphum", "schizaphis",
                   "acyrthosiphon", "brevicoryne", "toxoptera", "melanaphis", "pentalonia",
                   "cavariella", "dysaphis", "sitobion"]),
        ("thrips", ["thrips", "thripidae", "frankliniella", "scirtothrips"]),
        ("leafhopper", ["leafhopper", "cicadellidae", "empoasca", "circulifer", "nephotettix",
                        "austroagallia", "macrosteles"]),
        ("planthopper", ["planthopper", "delphacidae", "laodelphax", "nilaparvata", "sogatella",
                         "delphacodes", "peregrinus"]),
        ("beetle", ["beetle", "epilachna", "diabrotica", "chaetocnema"]),
        ("mite", ["mite", "aculus", "tetranychus", "brevipalpus", "aceri", "colomerus", "eriophyidae"]),
        ("nematode", ["nematode", "xiphinema", "longidorus", "paratrichodorus", "trichodorus"]),
        ("fungus", ["fungus", "olpidium", "polymyxa", "spongospora"]),
    ]
    for name, needles in rules:
        if any(n in s for n in needles):
            return name
    return None


def load_json(path: str) -> dict:
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def load_host_bridge() -> dict[str, str]:
    out = {}
    if os.path.exists(HOST_BRIDGE):
        with open(HOST_BRIDGE, encoding="utf-8") as fh:
            for row in csv.DictReader(fh, delimiter="\t"):
                raw = norm(row.get("target_raw"))
                resolved = row.get("resolved_host")
                if raw and resolved:
                    out[raw] = norm(resolved)
    return out


def host_key(value: object, bridge: dict[str, str]) -> str:
    k = norm(value)
    return bridge.get(k, k)


def load_entity_alias() -> tuple[dict[str, str], dict[str, str]]:
    """Return (alias_norm -> canonical_norm, canonical_norm -> display name)."""
    alias: dict[str, str] = {}
    display: dict[str, str] = {}
    if not os.path.exists(ENTITY_LOOKUP):
        return alias, display
    doc = load_json(ENTITY_LOOKUP)
    for key, ent in (doc.get("entities") or {}).items():
        canon = norm(ent.get("n") or key)
        if canon:
            display[canon] = ent.get("n") or key
        alias[key] = canon
    for key, target in (doc.get("alias") or {}).items():
        target_norm = norm(target)
        if target_norm:
            alias[key] = target_norm
    return alias, display


def add_evidence(bucket: list, edge: dict) -> None:
    bucket.append({
        "evidence_class": edge.get("evidence_class"),
        "evidence_status": edge.get("evidence_status"),
        "attribution": edge.get("attribution"),
        "doi": edge.get("doi"),
        "pmid": edge.get("pmid"),
        "source_kind": edge.get("source_kind"),
        "sentence": edge.get("sentence"),
    })


def build_vector(alias: dict[str, str], display: dict[str, str]) -> dict:
    layer = load_json(VECTOR_LAYER)
    edges = layer.get("edges") or []

    curated: dict[str, set[str]] = defaultdict(set)
    network = load_json(NETWORK)
    for row in network.get("vh") or []:
        if len(row) < 2:
            continue
        for vk in virus_keys(row[0]):
            curated[vk].add(norm(row[1]))

    legacy: dict[str, set[str]] = defaultdict(set)
    legacy_doc = load_json(LEGACY_LIT) if os.path.exists(LEGACY_LIT) else {"edges": []}
    for edge in legacy_doc.get("edges") or []:
        if edge.get("relation") != "transmitted_by":
            continue
        vks = virus_keys(edge.get("virus")) | virus_keys(edge.get("virus_ictv"))
        for vk in vks:
            legacy[vk].add(norm(edge.get("target")))

    pairs: dict[str, dict] = {}
    by_virus: dict[str, dict] = {}

    for edge in edges:
        virus = edge.get("virus") or ""
        vector = edge.get("vector_term") or ""
        vkey = norm(virus)
        tkey = norm(vector)
        if not vkey or not tkey:
            continue
        pkey = vkey + "|" + tkey
        rec = pairs.get(pkey)
        if rec is None:
            rec = pairs[pkey] = {
                "virus": virus,
                "vector": vector,
                "vector_type": edge.get("vector_type") or vector_type(vector),
                "vector_genus": edge.get("vector_genus"),
                "matched_in": [],
                "match_level": "none",
                "n_edges": 0,
                "evidence": [],
            }
        add_evidence(rec["evidence"], edge)
        rec["n_edges"] += 1

        # canonical alias key, used by /vector/ cards (ICTV/canonical names)
        canon = alias.get(vkey, vkey)
        for ak in {vkey, canon}:
            slot = by_virus.setdefault(ak, {
                "virus": display.get(ak) or virus,
                "n_pairs": 0, "n_edges": 0, "pairs": [],
            })
            if pkey not in slot["pairs"]:
                slot["pairs"].append(pkey)
                slot["n_pairs"] += 1
            slot["n_edges"] += 1

    # classify each pair after collecting, so matched_in is complete
    for pkey, rec in pairs.items():
        vkey, tkey = pkey.split("|", 1)
        canon = alias.get(vkey, vkey)
        vks = {vkey, canon}
        in_curated = any(tkey in curated.get(vk, set()) for vk in vks)
        in_legacy = any(tkey in legacy.get(vk, set()) for vk in vks)
        if in_curated:
            rec["matched_in"].append("curated")
        if in_legacy:
            rec["matched_in"].append("legacy_lit")
        if in_curated or in_legacy:
            rec["match_level"] = "species"
            continue
        # genus: first word of any existing vector term (species names)
        genus = norm(rec.get("vector_genus") or "")
        genus_hit = False
        if genus:
            for source in (curated, legacy):
                for vk in vks:
                    if any(term.split(" ")[0] == genus for term in source.get(vk, set())):
                        genus_hit = True
                        break
                if genus_hit:
                    break
        if genus_hit:
            rec["match_level"] = "genus"
            continue
        # type-level: same virus and same broad vector type
        typ = rec.get("vector_type") or vector_type(rec.get("vector"))
        type_hit = False
        for source in (curated, legacy):
            for vk in vks:
                if typ and any(vector_type(term) == typ for term in source.get(vk, set())):
                    type_hit = True
                    break
            if type_hit:
                break
        rec["match_level"] = "type" if type_hit else "none"

    level_counts = defaultdict(int)
    for rec in pairs.values():
        level_counts[rec["match_level"]] += 1
    matched_any = sum(1 for rec in pairs.values() if rec["matched_in"])
    typeish = sum(1 for rec in pairs.values() if rec["match_level"] in ("species", "genus", "type"))
    novel = sum(1 for rec in pairs.values() if rec["match_level"] == "none")

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "method": "LIT-AUDIT versus curated VH/WUR + the legacy 9,958-edge LIT pass; "
                  "species = same normalized virus×vector term, genus = same vector genus, "
                  "type = same broad vector type (aphid/whitefly/…), none = LIT-AUDIT-only.",
        "stats": {
            "edges": len(edges),
            "unique_pairs": len(pairs),
            "matched_species": level_counts["species"],
            "matched_genus": level_counts["genus"],
            "matched_type": level_counts["type"],
            "matched_any": matched_any,
            "typeish": typeish,
            "novel": novel,
            "curated_species_overlap": sum(1 for r in pairs.values() if "curated" in r["matched_in"]),
            "legacy_lit_species_overlap": sum(1 for r in pairs.values() if "legacy_lit" in r["matched_in"]),
        },
        "by_virus": {k: by_virus[k] for k in sorted(by_virus)},
        "pairs": {k: pairs[k] for k in sorted(pairs)},
    }


def build_host(alias: dict[str, str], display: dict[str, str], bridge: dict[str, str]) -> dict:
    layer = load_json(HOST_LAYER)
    edges = layer.get("edges") or []

    curated: set[tuple[str, str]] = set()
    network = load_json(NETWORK)
    for row in network.get("vh") or []:
        if len(row) < 3:
            continue
        hk = host_key(row[2], bridge)
        for vk in virus_keys(row[0]):
            curated.add((vk, hk))

    legacy: set[tuple[str, str]] = set()
    legacy_doc = load_json(LEGACY_LIT) if os.path.exists(LEGACY_LIT) else {"edges": []}
    for edge in legacy_doc.get("edges") or []:
        if edge.get("relation") != "infects_host":
            continue
        hk = host_key(edge.get("target"), bridge)
        for vk in virus_keys(edge.get("virus")) | virus_keys(edge.get("virus_ictv")):
            legacy.add((vk, hk))

    hostrange: set[tuple[str, str]] = set()
    if os.path.exists(HOST_RANGE):
        with open(HOST_RANGE, encoding="utf-8") as fh:
            for row in csv.DictReader(fh, delimiter="\t"):
                for host in re.split(r"[;,|]", row.get("Host_List") or ""):
                    host = host.strip()
                    if not host:
                        continue
                    hk = host_key(host, bridge)
                    for vk in virus_keys(row.get("Species")):
                        hostrange.add((vk, hk))

    pairs: dict[str, dict] = {}
    by_host: dict[str, dict] = {}
    by_virus: dict[str, dict] = {}

    for edge in edges:
        virus = edge.get("virus") or ""
        host_latin = edge.get("host_latin") or ""
        host_common = edge.get("host_common") or ""
        host_raw = host_latin or host_common
        vkey = norm(virus)
        hk = host_key(host_raw, bridge)
        if not vkey or not hk:
            continue
        pkey = vkey + "|" + hk
        rec = pairs.get(pkey)
        if rec is None:
            rec = pairs[pkey] = {
                "virus": virus,
                "host_latin": host_latin,
                "host_common": host_common,
                "matched_in": [],
                "n_edges": 0,
                "evidence": [],
            }
        add_evidence(rec["evidence"], edge)
        rec["n_edges"] += 1

        canon = alias.get(vkey, vkey)
        for ak in {vkey, canon}:
            slot = by_virus.setdefault(ak, {
                "virus": display.get(ak) or virus,
                "n_pairs": 0, "n_edges": 0, "pairs": [],
            })
            if pkey not in slot["pairs"]:
                slot["pairs"].append(pkey)
                slot["n_pairs"] += 1
            slot["n_edges"] += 1

        hs = by_host.setdefault(hk, {
            "host_latin": host_latin,
            "host_common": host_common,
            "n_pairs": 0, "n_edges": 0, "novel_pairs": 0,
            "viruses": [],
        })
        if pkey not in hs["viruses"]:
            hs["viruses"].append(pkey)
            hs["n_pairs"] += 1
        hs["n_edges"] += 1

    for pkey, rec in pairs.items():
        vkey, hk = pkey.split("|", 1)
        canon = alias.get(vkey, vkey)
        vks = {vkey, canon}
        if any((vk, hk) in curated for vk in vks):
            rec["matched_in"].append("curated")
        if any((vk, hk) in legacy for vk in vks):
            rec["matched_in"].append("legacy_lit")
        if any((vk, hk) in hostrange for vk in vks):
            rec["matched_in"].append("host_range")
        if not rec["matched_in"]:
            hs = by_host.get(hk)
            if hs:
                hs["novel_pairs"] += 1

    for hs in by_host.values():
        hs["viruses"] = sorted(hs["viruses"])

    matched = sum(1 for r in pairs.values() if r["matched_in"])
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "method": "LIT-AUDIT host edges versus curated VH triplets, the legacy 9,958-edge LIT "
                  "pass and the GenBank host-range table; host names resolved through "
                  "host_name_bridge.tsv.",
        "stats": {
            "edges": len(edges),
            "unique_pairs": len(pairs),
            "matched": matched,
            "novel": len(pairs) - matched,
            "by_source": {
                "curated": sum(1 for r in pairs.values() if "curated" in r["matched_in"]),
                "legacy_lit": sum(1 for r in pairs.values() if "legacy_lit" in r["matched_in"]),
                "host_range": sum(1 for r in pairs.values() if "host_range" in r["matched_in"]),
            },
        },
        "by_host": {k: by_host[k] for k in sorted(by_host)},
        "by_virus": {k: by_virus[k] for k in sorted(by_virus)},
        "pairs": {k: pairs[k] for k in sorted(pairs)},
    }


def write_json(path: str, doc: dict) -> None:
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, path)
    print("wrote %s (%.0f KB)" % (os.path.relpath(path, ROOT), os.path.getsize(path) / 1024))


def main() -> int:
    alias, display = load_entity_alias()
    bridge = load_host_bridge()
    vector = build_vector(alias, display)
    host = build_host(alias, display, bridge)
    write_json(OUT_VECTOR, vector)
    write_json(OUT_HOST, host)
    print("vector:", json.dumps(vector["stats"], ensure_ascii=False))
    print("host:  ", json.dumps(host["stats"], ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
