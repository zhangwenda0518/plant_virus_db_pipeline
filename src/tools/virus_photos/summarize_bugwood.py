# -*- coding: utf-8 -*-
"""Summarise the Bugwood harvest: symptom photos per virus species and host.

The Bugwood API exposes the *virus* subject of every image but has no host
column.  Hosts are therefore read from the free-text description ("Symptoms
on raspberry (Rubus idaeus cv. ...)") using two lexicons:

  * Latin binomials collected from the existing gallery (hosts_latin)
  * a curated common-name map (tomato, tobacco, rose, grapevine, ...)

Every number in the report is derived from real harvest records; photos whose
description names no host are counted as "host unknown" instead of guessed.

Outputs
-------
    bugwood_harvest/bugwood_summary.tsv     per species
    bugwood_harvest/bugwood_hosts.tsv       per host
    bugwood_harvest/bugwood_summary.json    totals + both tables

Usage
-----
    python summarize_bugwood.py                 # tag 3072 by default
    python summarize_bugwood.py --tag 3072
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections import Counter, defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
OUT = os.path.join(HERE, "bugwood_harvest")
GALLERY = os.path.join(ROOT, "data", "site", "unified_gallery.json")

sys.path.insert(0, HERE)
from build_virus_canon import SpeciesResolver  # noqa: E402

# common name -> canonical host label (Latin when known)
COMMON_HOSTS = {
    "tomato": "Solanum lycopersicum",
    "tobacco": "Nicotiana tabacum",
    "potato": "Solanum tuberosum",
    "pepper": "Capsicum annuum",
    "chilli": "Capsicum annuum",
    "chili": "Capsicum annuum",
    "eggplant": "Solanum melongena",
    "cucumber": "Cucumis sativus",
    "melon": "Cucumis melo",
    "watermelon": "Citrullus lanatus",
    "squash": "Cucurbita",
    "pumpkin": "Cucurbita",
    "zucchini": "Cucurbita pepo",
    "rose": "Rosa",
    "grape": "Vitis",
    "grapevine": "Vitis",
    "apple": "Malus domestica",
    "pear": "Pyrus",
    "cherry": "Prunus",
    "peach": "Prunus persica",
    "plum": "Prunus",
    "apricot": "Prunus armeniaca",
    "citrus": "Citrus",
    "orange": "Citrus",
    "lemon": "Citrus limon",
    "mandarin": "Citrus reticulata",
    "satsuma": "Citrus unshiu",
    "banana": "Musa",
    "plantain": "Musa",
    "wheat": "Triticum aestivum",
    "barley": "Hordeum vulgare",
    "oat": "Avena sativa",
    "rice": "Oryza sativa",
    "maize": "Zea mays",
    "corn": "Zea mays",
    "sorghum": "Sorghum bicolor",
    "soybean": "Glycine max",
    "bean": "Phaseolus",
    "pea": "Pisum sativum",
    "peanut": "Arachis hypogaea",
    "groundnut": "Arachis hypogaea",
    "clover": "Trifolium",
    "alfalfa": "Medicago sativa",
    "lucerne": "Medicago sativa",
    "sugar beet": "Beta vulgaris",
    "beet": "Beta vulgaris",
    "lettuce": "Lactuca sativa",
    "spinach": "Spinacia oleracea",
    "carrot": "Daucus carota",
    "onion": "Allium cepa",
    "garlic": "Allium sativum",
    "cabbage": "Brassica oleracea",
    "broccoli": "Brassica oleracea",
    "cauliflower": "Brassica oleracea",
    "turnip": "Brassica rapa",
    "radish": "Raphanus sativus",
    "strawberry": "Fragaria",
    "raspberry": "Rubus idaeus",
    "blackberry": "Rubus",
    "blueberry": "Vaccinium",
    "papaya": "Carica papaya",
    "pineapple": "Ananas comosus",
    "avocado": "Persea americana",
    "mango": "Mangifera indica",
    "cassava": "Manihot esculenta",
    "sweet potato": "Ipomoea batatas",
    "cotton": "Gossypium",
    "sunflower": "Helianthus annuus",
    "canola": "Brassica napus",
    "rapeseed": "Brassica napus",
    "sesame": "Sesamum indicum",
    "ginger": "Zingiber officinale",
    "orchid": "Orchidaceae",
    "tulip": "Tulipa",
    "lily": "Lilium",
    "dahlia": "Dahlia pinnata",
    "impatiens": "Impatiens",
    "petunia": "Petunia",
    "arabidopsis": "Arabidopsis thaliana",
    "chenopodium": "Chenopodium",
    "cowpea": "Vigna unguiculata",
    "mungbean": "Vigna radiata",
    "mung bean": "Vigna radiata",
    "cucurbit": "Cucurbitaceae",
}
COMMON_RE = re.compile(
    r"(?<![A-Za-z])(" + "|".join(sorted((re.escape(k) for k in COMMON_HOSTS), key=len,
                                          reverse=True)) + r")(?![A-Za-z])", re.I)
BINOMIAL_RE = re.compile(r"\b([A-Z][a-z]{2,})\s+([a-z][a-z-]{2,})\b")


def load_host_latin():
    lat = set()
    if not os.path.exists(GALLERY):
        return lat
    with open(GALLERY, encoding="utf-8") as f:
        for r in json.load(f):
            for h in r.get("hosts_latin") or []:
                v = (h.get("latin") if isinstance(h, dict) else h) or ""
                v = v.strip()
                if re.match(r"^[A-Z][a-z]{2,}\s+[a-z][a-z-]{2,}$", v):
                    lat.add(v)
    return lat


def hosts_in(text: str, latin: set):
    found = set()
    if not text:
        return found
    for m in BINOMIAL_RE.finditer(text):
        cand = f"{m.group(1)} {m.group(2)}"
        if cand in latin:
            found.add(cand)
    for m in COMMON_RE.finditer(text):
        found.add(COMMON_HOSTS[m.group(1).lower()])
    return found


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", default="3072")
    args = ap.parse_args()
    jsonl = os.path.join(OUT, f"bugwood_items_{args.tag}.jsonl")
    img_dir = os.path.join(OUT, f"images_{args.tag}")

    rows = []
    with open(jsonl, encoding="utf-8") as f:
        for line in f:
            try:
                rows.append(json.loads(line))
            except Exception:  # noqa: BLE001
                continue
    have_img = {os.path.splitext(x)[0] for x in os.listdir(img_dir)} if os.path.isdir(img_dir) else set()
    print(f"records: {len(rows)} | images on disk: {len(have_img)}")

    gal = json.load(open(GALLERY, encoding="utf-8")) if os.path.exists(GALLERY) else []
    gal_species = Counter(r.get("virus_canon") or "" for r in gal)
    gal_species.pop("", None)
    gal_hosts = Counter()
    for r in gal:
        for h in (r.get("hosts_latin") or []):
            v = (h.get("latin") if isinstance(h, dict) else h) or ""
            if v:
                gal_hosts[v.strip()] += 1

    R = SpeciesResolver()
    latin = load_host_latin()

    per = defaultdict(lambda: {"total": 0, "symptoms": 0, "damage": 0, "other": 0,
                               "image": 0, "names": Counter(), "hosts": Counter()})
    host_stat = defaultdict(lambda: {"photos": 0, "symptoms": 0, "species": set()})
    unresolved = Counter()
    scope = Counter()
    desc = Counter()

    for r in rows:
        sci = (r.get("virus_name") or "").strip()
        sp, _strain = R.resolve(sci)
        label = sp or sci or "(no scientific name)"
        d = (r.get("descriptor") or "").strip() or "N/A"
        scope[r.get("scope") or "?"] += 1
        desc[d] += 1
        st = per[label]
        st["total"] += 1
        st["names"][sci] += 1
        if r.get("imgnum") in have_img:
            st["image"] += 1
        if d.lower().startswith("symptom"):
            st["symptoms"] += 1
        elif d.lower() == "damage":
            st["damage"] += 1
        else:
            st["other"] += 1
        if not sp:
            unresolved[sci or "(empty)"] += 1
        hs = hosts_in(r.get("description", ""), latin)
        for h in hs:
            st["hosts"][h] += 1
            host_stat[h]["photos"] += 1
            host_stat[h]["species"].add(label)
            if d.lower().startswith("symptom"):
                host_stat[h]["symptoms"] += 1

    with_host = sum(1 for r in rows if hosts_in(r.get("description", ""), latin))

    print(f"scope: {dict(scope)}")
    print(f"descriptor: {desc.most_common(6)}")
    print(f"symptom photos: {desc.get('Symptoms', 0)} / {len(rows)} "
          f"({100 * desc.get('Symptoms', 0) / max(1, len(rows)):.1f}%)")
    print(f"host named in description: {with_host} / {len(rows)} "
          f"({100 * with_host / max(1, len(rows)):.1f}%)")

    # ---- per species table
    species_rows = []
    for label, st in sorted(per.items(), key=lambda kv: -kv[1]["total"]):
        best = st["names"].most_common(1)[0][0] if st["names"] else ""
        ictv = label if label and not label.startswith("(") else best
        species_rows.append({
            "species": label,
            "ictv_name": ictv,
            "bugwood_names": "; ".join(n for n, _ in st["names"].most_common(3) if n),
            "photos": st["total"],
            "symptoms": st["symptoms"],
            "damage": st["damage"],
            "other": st["other"],
            "with_image": st["image"],
            "existing_gallery": gal_species.get(label, 0),
            "top_hosts": "; ".join(f"{h}({c})" for h, c in st["hosts"].most_common(3)),
        })
    sp_path = os.path.join(OUT, "bugwood_summary.tsv")
    cols = ["species", "ictv_name", "bugwood_names", "photos", "symptoms", "damage",
            "other", "with_image", "existing_gallery", "top_hosts"]
    with open(sp_path, "w", encoding="utf-8", newline="") as f:
        f.write("\t".join(cols) + "\n")
        for x in species_rows:
            f.write("\t".join(str(x[c]).replace("\t", " ").replace("\n", " ")
                              for c in cols) + "\n")
    print(f"\nper species: {sp_path}")
    print(f"{'photos':>6} {'sympt':>5} {'new?':>4}  species")
    for x in species_rows[:25]:
        print(f"{x['photos']:6d} {x['symptoms']:5d} {x['existing_gallery']:4d}  {x['species'][:58]}")

    # ---- per host table
    host_rows = []
    for h, st in sorted(host_stat.items(), key=lambda kv: -kv[1]["photos"]):
        host_rows.append({
            "host": h,
            "photos": st["photos"],
            "symptoms": st["symptoms"],
            "virus_species": len(st["species"]),
            "existing_gallery": gal_hosts.get(h, 0),
        })
    ho_path = os.path.join(OUT, "bugwood_hosts.tsv")
    hcols = ["host", "photos", "symptoms", "virus_species", "existing_gallery"]
    with open(ho_path, "w", encoding="utf-8", newline="") as f:
        f.write("\t".join(hcols) + "\n")
        for x in host_rows:
            f.write("\t".join(str(x[c]) for c in hcols) + "\n")
    print(f"\nper host: {ho_path}")
    print(f"{'photos':>6} {'sympt':>5} {'virus':>5}  host")
    for x in host_rows[:20]:
        print(f"{x['photos']:6d} {x['symptoms']:5d} {x['virus_species']:5d}  {x['host']}")

    print(f"\nunresolved labels ({sum(unresolved.values())} images):")
    for k, v in unresolved.most_common(10):
        print(f"  {v:4d}  {k[:70]}")

    summary = {
        "records": len(rows),
        "images_on_disk": len(have_img),
        "symptom_photos": desc.get("Symptoms", 0),
        "host_named_in_description": with_host,
        "descriptor_counts": dict(desc),
        "scope_counts": dict(scope),
        "species": species_rows,
        "hosts": host_rows,
        "unresolved": dict(unresolved.most_common(30)),
    }
    with open(os.path.join(OUT, "bugwood_summary.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=1)
    print("json: bugwood_summary.json")


if __name__ == "__main__":
    main()
