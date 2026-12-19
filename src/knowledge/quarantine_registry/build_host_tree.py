# -*- coding: utf-8 -*-
"""Build a host-plant taxonomy tree for the platform.

Inputs are local:
  data/site/host_analysis/virus_host_range.tsv
  data/site/host_analysis/host_name_bridge.tsv
  data/external/taxdump/{names,nodes}.dmp

Output:
  data/site/host_tree.json

The tree has two top groups: Cultivated (Food crops / Cash crops /
Forage & green manure / Horticultural crops) and Wild / Other. Crop
categories are curated rules (species/genus/family); they are a navigation
aid, not an official crop classification.
"""
from __future__ import annotations

import csv
import json
import os
import re
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
HOST_RANGE = os.path.join(ROOT, "data", "site", "host_analysis", "virus_host_range.tsv")
BRIDGE = os.path.join(ROOT, "data", "site", "host_analysis", "host_name_bridge.tsv")
TAXDUMP = os.path.join(ROOT, "data", "external", "taxdump")
OUT = os.path.join(ROOT, "data", "site", "host_tree.json")

FOOD = "Food crops"
CASH = "Cash crops"
FORAGE = "Forage & green manure"
HORT = "Horticultural crops"
WILD = "Wild / Other"

# Species/genus overrides; family defaults fill the rest.
SPECIES_RULES = {
    "solanum lycopersicum": FOOD, "solanum tuberosum": FOOD, "capsicum annuum": FOOD,
    "solanum melongena": FOOD, "cucumis sativus": FOOD, "cucurbita pepo": FOOD,
    "cucurbita maxima": FOOD, "citrullus lanatus": FOOD, "cucumis melo": FOOD,
    "daucus carota": FOOD, "allium cepa": FOOD, "allium sativum": FOOD,
    "lactuca sativa": FOOD, "spinacia oleracea": FOOD, "beta vulgaris": CASH,
    "brassica oleracea": FOOD, "brassica rapa": FOOD, "raphanus sativus": FOOD,
    "pisum sativum": FOOD, "vicia faba": FOOD, "phaseolus vulgaris": FOOD,
    "glycine max": FOOD, "arachis hypogaea": FOOD, "vigna unguiculata": FOOD,
    "oryza sativa": FOOD, "triticum aestivum": FOOD, "zea mays": FOOD,
    "hordeum vulgare": FOOD, "sorghum bicolor": FOOD, "secale cereale": FOOD,
    "musa acuminata": FOOD, "musa balbisiana": FOOD, "manihot esculenta": FOOD,
    "ipomoea batatas": FOOD, "colocasia esculenta": FOOD, "dioscorea": FOOD,
    "nicotiana tabacum": CASH, "gossypium hirsutum": CASH, "gossypium barbadense": CASH,
    "saccharum officinarum": CASH, "coffea arabica": CASH, "coffea canephora": CASH,
    "theobroma cacao": CASH, "hevea brasiliensis": CASH, "camellia sinensis": CASH,
    "humulus lupulus": CASH, "cannabis sativa": CASH, "elaeis guineensis": CASH,
    "cocos nucifera": CASH, "sesamum indicum": CASH, "carthamus tinctorius": CASH,
    "medicago sativa": FORAGE, "trifolium pratense": FORAGE, "trifolium repens": FORAGE,
    "lolium perenne": FORAGE, "festuca arundinacea": FORAGE, "vicia sativa": FORAGE,
    "malus domestica": HORT, "pyrus communis": HORT, "prunus persica": HORT,
    "prunus armeniaca": HORT, "prunus domestica": HORT, "prunus avium": HORT,
    "prunus dulcis": HORT, "fragaria": HORT, "rubus": HORT, "ribes": HORT,
    "vaccinium": HORT, "vitis vinifera": HORT, "citrus": HORT, "actinidia": HORT,
    "olea europaea": HORT, "ficus carica": HORT, "punica granatum": HORT,
    "rosa": HORT, "chrysanthemum": HORT, "tulipa": HORT, "lilium": HORT,
    "pelargonium": HORT, "begonia": HORT, "hydrangea": HORT, "dahlia": HORT,
}
FAMILY_DEFAULT = {
    "Solanaceae": FOOD, "Cucurbitaceae": FOOD, "Brassicaceae": FOOD,
    "Apiaceae": FOOD, "Amaranthaceae": FOOD, "Amaryllidaceae": FOOD,
    "Poaceae": FOOD, "Fabaceae": FOOD, "Musaceae": FOOD, "Convolvulaceae": FOOD,
    "Araceae": HORT, "Dioscoreaceae": FOOD,
    "Malvaceae": CASH, "Euphorbiaceae": CASH, "Theaceae": CASH,
    "Rubiaceae": CASH, "Arecaceae": CASH, "Pedaliaceae": CASH,
    "Rosaceae": HORT, "Vitaceae": HORT, "Rutaceae": HORT, "Ericaceae": HORT,
    "Actinidiaceae": HORT, "Anacardiaceae": HORT, "Sapindaceae": HORT,
    "Oleaceae": HORT, "Moraceae": HORT, "Lythraceae": HORT,
    "Asteraceae": HORT, "Liliaceae": HORT, "Iridaceae": HORT, "Orchidaceae": HORT,
    "Hydrangeaceae": HORT, "Begoniaceae": HORT, "Geraniaceae": HORT,
}


def read_tsv(path):
    with open(path, "rb") as fh:
        raw = fh.read()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("latin-1")
    yield from csv.DictReader(io_string(text), delimiter="\t")


def io_string(text):
    import io
    return io.StringIO(text, newline="")


def norm(value):
    return re.sub(r"\s+", " ", (value or "").strip().lower())


def clean_host(value):
    text = re.sub(r"\s+", " ", (value or "").strip())
    text = re.sub(r"\([^)]*\)", "", text)
    text = re.split(r"\s+cv\.\s+|\s+var\.\s+|\s+subsp\.\s+", text, flags=re.I)[0]
    return text.strip(" .,;")


def load_bridge():
    bridge = {}
    if not os.path.exists(BRIDGE):
        return bridge
    for r in read_tsv(BRIDGE):
        raw = norm(r.get("target_raw"))
        resolved = (r.get("resolved_host") or "").strip()
        if raw and resolved:
            bridge[raw] = resolved
    return bridge


def classify(host, genus, family):
    key = norm(host)
    if key in SPECIES_RULES:
        return SPECIES_RULES[key]
    genus_key = norm(genus)
    for name, cat in SPECIES_RULES.items():
        if genus_key and name.startswith(genus_key + " "):
            return cat
    if genus_key in SPECIES_RULES:
        return SPECIES_RULES[genus_key]
    return FAMILY_DEFAULT.get(family or "", WILD)


def main():
    import taxopy

    if not os.path.exists(os.path.join(TAXDUMP, "names.dmp")):
        raise SystemExit("missing taxdump: %s" % TAXDUMP)
    t0 = time.time()
    db = taxopy.TaxDb(
        nodes_dmp=os.path.join(TAXDUMP, "nodes.dmp"),
        names_dmp=os.path.join(TAXDUMP, "names.dmp"),
    )
    print("taxdump loaded in %.1fs" % (time.time() - t0))
    name2ids = defaultdict(list)
    for tid, name in db.taxid2name.items():
        if name:
            name2ids[norm(name)].append(tid)
    print("name index: %d names" % len(name2ids))

    bridge = load_bridge()
    host_viruses = defaultdict(set)
    for r in read_tsv(HOST_RANGE):
        sp = (r.get("Species") or "").strip()
        if not sp:
            continue
        for raw in re.split(r"[;|]", r.get("Host_List") or ""):
            host = clean_host(raw)
            if not host or norm(host) in ("unknown", "na", "n/a", "-", "none", "insect"):
                continue
            resolved = bridge.get(norm(host), host)
            resolved = clean_host(resolved) or host
            host_viruses[resolved].add(sp)

    hosts = []
    for host, viruses in host_viruses.items():
        # A name can map to several taxids (e.g. Sida = Malvaceae plant or
        # Sididae water flea); keep the first candidate whose lineage is plant.
        cand_ids = list(name2ids.get(norm(host), ()))
        if not cand_ids and " " in host:
            cand_ids = list(name2ids.get(norm(host.split()[0]), ()))
        family = order = genus = ""
        plant = False
        tid = None
        for cand in cand_ids:
            cur, depth = cand, 0
            fam = ordr = gen = ""
            is_plant = False
            while cur and cur != 1 and depth < 40:
                rank = db.taxid2rank.get(cur)
                name = db.taxid2name.get(cur) or ""
                if rank == "family" and not fam:
                    fam = name
                elif rank == "order" and not ordr:
                    ordr = name
                elif rank == "genus" and not gen:
                    gen = name
                if rank == "kingdom" and name == "Viridiplantae":
                    is_plant = True
                cur = db.taxid2parent.get(cur)
                depth += 1
            if is_plant:
                tid = cand
                family, order, genus, plant = fam, ordr, gen, True
                break
        if not plant:
            continue
        category = classify(host, genus, family)
        hosts.append({
            "host": host,
            "taxid": tid,
            "family": family or "Unclassified",
            "order": order or "Unclassified",
            "genus": genus or "",
            "category": category,
            "virus_count": len(viruses),
            "examples": sorted(viruses)[:5],
        })

    hosts.sort(key=lambda h: (-h["virus_count"], h["host"]))

    # Build nested groups.
    groups = {FOOD: {}, CASH: {}, FORAGE: {}, HORT: {}, WILD: {}}
    for h in hosts:
        cat = h["category"] if h["category"] in groups else WILD
        groups[cat].setdefault(h["family"], []).append(h)

    def family_nodes(mapping):
        out = []
        for fam, items in sorted(mapping.items(), key=lambda kv: (-sum(x["virus_count"] for x in kv[1]), kv[0])):
            out.append({
                "name": fam,
                "host_count": len(items),
                "virus_links": sum(x["virus_count"] for x in items),
                "hosts": [{"name": x["host"], "taxid": x["taxid"],
                           "virus_count": x["virus_count"], "examples": x["examples"]}
                          for x in items],
            })
        return out

    cultivated_children = []
    for cat in (FOOD, CASH, FORAGE, HORT):
        nodes = family_nodes(groups[cat])
        if nodes:
            cultivated_children.append({
                "name": cat,
                "family_count": len(nodes),
                "host_count": sum(n["host_count"] for n in nodes),
                "virus_links": sum(n["virus_links"] for n in nodes),
                "children": nodes,
            })
    wild_children = family_nodes(groups[WILD])

    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "n_hosts": len(hosts),
        "n_families": len({h["family"] for h in hosts}),
        "n_virus_links": sum(h["virus_count"] for h in hosts),
        "groups": [
            {
                "name": "Cultivated",
                "host_count": sum(c["host_count"] for c in cultivated_children),
                "virus_links": sum(c["virus_links"] for c in cultivated_children),
                "children": cultivated_children,
            },
            {
                "name": WILD,
                "host_count": len(wild_children) and sum(n["host_count"] for n in wild_children),
                "virus_links": len(wild_children) and sum(n["virus_links"] for n in wild_children),
                "children": wild_children,
            },
        ],
        "note": (
            "Crop categories are curated navigation rules, not an official crop classification. "
            "Host names are normalized via host_name_bridge and NCBI Taxonomy; every host carries "
            "its NCBI taxid; unresolved names are omitted."
        ),
    }
    tmp = OUT + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(payload, fh, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, OUT)
    print("wrote %s (%.1f KB): %d hosts, %d families, %d virus links"
          % (os.path.relpath(OUT, ROOT), os.path.getsize(OUT) / 1024.0,
             payload["n_hosts"], payload["n_families"], payload["n_virus_links"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
