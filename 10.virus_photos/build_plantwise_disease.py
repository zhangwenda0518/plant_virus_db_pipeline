# -*- coding: utf-8 -*-
"""Extract Plantwise photos that describe a virus disease with a clear host but
no resolvable virus species (localized names, disease complexes, typos).

These are kept as a disease-level layer (`virus_level="disease"`): the photo
gets a host and a localized disease label, but no ICTV species chip.

Filtering: the text must mention virus/virosis/mosaic/病毒, name a host in one
of the supported languages, and must not be a vector/pest photo or a negative
control ("damaged by mites, not by ...").

Output: plantwise_harvest/plantwise_disease_images.jsonl
"""
from __future__ import annotations

import json
import os
import re
import sys
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
HARVEST = os.path.join(HERE, "plantwise_harvest")
SRC = os.path.join(HARVEST, "plantwise_images.jsonl")
KEPT = os.path.join(HARVEST, "plantwise_virus_images.jsonl")
OUT = os.path.join(HARVEST, "plantwise_disease_images.jsonl")

HOSTS = {
    "tomate": "Solanum lycopersicum", "tomato": "Solanum lycopersicum",
    "jitomate": "Solanum lycopersicum", "番茄": "Solanum lycopersicum",
    "papa": "Solanum tuberosum", "patata": "Solanum tuberosum",
    "potato": "Solanum tuberosum", "pomme de terre": "Solanum tuberosum",
    "马铃薯": "Solanum tuberosum", "frijol": "Phaseolus", "poroto": "Phaseolus",
    "feijão": "Phaseolus", "haricot": "Phaseolus", "bean": "Phaseolus",
    "菜豆": "Phaseolus", "yuca": "Manihot esculenta", "manioc": "Manihot esculenta",
    "cassava": "Manihot esculenta", "mandioca": "Manihot esculenta",
    "木薯": "Manihot esculenta", "maíz": "Zea mays", "maiz": "Zea mays",
    "mais": "Zea mays", "maize": "Zea mays", "corn": "Zea mays", "玉米": "Zea mays",
    "arroz": "Oryza sativa", "riz": "Oryza sativa", "rice": "Oryza sativa",
    "水稻": "Oryza sativa", "trigo": "Triticum aestivum", "blé": "Triticum aestivum",
    "wheat": "Triticum aestivum", "小麦": "Triticum aestivum",
    "cebolla": "Allium cepa", "oignon": "Allium cepa", "onion": "Allium cepa",
    "洋葱": "Allium cepa", "ajo": "Allium sativum", "ail": "Allium sativum",
    "garlic": "Allium sativum", "大蒜": "Allium sativum",
    "pimiento": "Capsicum", "chile": "Capsicum", "ají": "Capsicum",
    "aji": "Capsicum", "poivron": "Capsicum", "pepper": "Capsicum", "辣椒": "Capsicum",
    "pepino": "Cucumis sativus", "concombre": "Cucumis sativus",
    "cucumber": "Cucumis sativus", "黄瓜": "Cucumis sativus",
    "melón": "Cucumis melo", "melon": "Cucumis melo", "甜瓜": "Cucumis melo",
    "sandía": "Citrullus lanatus", "sandia": "Citrullus lanatus",
    "pastèque": "Citrullus lanatus", "watermelon": "Citrullus lanatus",
    "西瓜": "Citrullus lanatus", "calabaza": "Cucurbita", "courge": "Cucurbita",
    "squash": "Cucurbita", "pumpkin": "Cucurbita", "南瓜": "Cucurbita",
    "repollo": "Brassica oleracea", "chou": "Brassica oleracea",
    "cabbage": "Brassica oleracea", "甘蓝": "Brassica oleracea",
    "白菜": "Brassica rapa", "zanahoria": "Daucus carota",
    "carotte": "Daucus carota", "carrot": "Daucus carota", "胡萝卜": "Daucus carota",
    "lechuga": "Lactuca sativa", "laitue": "Lactuca sativa",
    "lettuce": "Lactuca sativa", "生菜": "Lactuca sativa",
    "caña de azúcar": "Saccharum", "canne à sucre": "Saccharum",
    "sugarcane": "Saccharum", "甘蔗": "Saccharum", "soja": "Glycine max",
    "soya": "Glycine max", "soybean": "Glycine max", "大豆": "Glycine max",
    "maní": "Arachis hypogaea", "mani": "Arachis hypogaea",
    "cacahuete": "Arachis hypogaea", "arachide": "Arachis hypogaea",
    "groundnut": "Arachis hypogaea", "peanut": "Arachis hypogaea",
    "花生": "Arachis hypogaea", "plátano": "Musa", "platano": "Musa",
    "banano": "Musa", "banana": "Musa", "香蕉": "Musa", "cítricos": "Citrus",
    "citricos": "Citrus", "agrumes": "Citrus", "citrus": "Citrus", "柑橘": "Citrus",
    "naranja": "Citrus", "orange": "Citrus", "limón": "Citrus limon",
    "citron": "Citrus limon", "lemon": "Citrus limon", "mango": "Mangifera indica",
    "芒果": "Mangifera indica", "papaya": "Carica papaya", "木瓜": "Carica papaya",
    "aguacate": "Persea americana", "avocat": "Persea americana",
    "avocado": "Persea americana", "vid": "Vitis", "uva": "Vitis",
    "grape": "Vitis", "raisin": "Vitis", "葡萄": "Vitis",
    "manzana": "Malus domestica", "apple": "Malus domestica", "苹果": "Malus domestica",
    "pera": "Pyrus", "poire": "Pyrus", "pear": "Pyrus", "梨": "Pyrus",
    "durazno": "Prunus persica", "melocotón": "Prunus persica",
    "pêche": "Prunus persica", "peach": "Prunus persica", "桃": "Prunus persica",
    "algodón": "Gossypium", "algodon": "Gossypium", "coton": "Gossypium",
    "cotton": "Gossypium", "棉花": "Gossypium", "girasol": "Helianthus annuus",
    "tournesol": "Helianthus annuus", "sunflower": "Helianthus annuus",
    "向日葵": "Helianthus annuus", "tabaco": "Nicotiana tabacum",
    "tabac": "Nicotiana tabacum", "tobacco": "Nicotiana tabacum",
    "烟草": "Nicotiana tabacum", "café": "Coffea", "cafe": "Coffea",
    "coffee": "Coffea", "咖啡": "Coffea", "cacao": "Theobroma cacao",
    "cocoa": "Theobroma cacao", "可可": "Theobroma cacao", "fresa": "Fragaria",
    "fraise": "Fragaria", "strawberry": "Fragaria", "草莓": "Fragaria",
    "berenjena": "Solanum melongena", "aubergine": "Solanum melongena",
    "eggplant": "Solanum melongena", "茄子": "Solanum melongena",
}
HOST_RE = re.compile(
    r"(?<![A-Za-zÀ-ÿ])(" + "|".join(sorted((re.escape(k) for k in HOSTS), key=len,
                                          reverse=True)) + r")(?![A-Za-zÀ-ÿ])", re.I)
VIRUS_RE = re.compile(r"virus|virosis|virose|virosi|viral|mosaico|mosaïque|"
                      r"mosaique|mosaic|病毒", re.I)
BAD_RE = re.compile(r"Bemisia|aphid|whitefly|thrips|mite|mealybug|leafhopper|"
                    r"beetle|caterpillar|moth|\bfly\b|\bbug\b|vector", re.I)
NEG_RE = re.compile(r"not by|damaged by|healthy|no symptoms|sin síntomas|"
                    r"sans sympt", re.I)


def host_of(r):
    text = " ".join([r.get("title") or "", r.get("virus_raw") or "",
                     r.get("caption") or ""])
    m = HOST_RE.search(text)
    return HOSTS[m.group(1).lower()] if m else ""


def main():
    rows = [json.loads(l) for l in open(SRC, encoding="utf-8")]
    kept = {json.loads(l)["doi"] + "|" + json.loads(l)["image"]
            for l in open(KEPT, encoding="utf-8")}
    out = []
    for r in rows:
        if r["doi"] + "|" + r["image"] in kept:
            continue
        text = " ".join([r.get("title") or "", r.get("virus_raw") or "",
                         r.get("caption") or ""])
        host = host_of(r)
        if not host or not VIRUS_RE.search(text):
            continue
        if BAD_RE.search(r.get("virus_raw") or "") or NEG_RE.search(text):
            continue
        cap = (r.get("caption") or "").strip()
        if not cap or cap.lower().startswith("www.plantwise"):
            continue
        rec = dict(r)
        rec["host_latin"] = host
        rec["disease_label"] = (r.get("virus_raw") or r.get("title") or "").strip()
        rec["virus_level"] = "disease"
        out.append(rec)

    with open(OUT, "w", encoding="utf-8") as f:
        for r in out:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(f"disease-level images: {len(out)} | docs: {len({r['doi'] for r in out})}")
    print("hosts:", Counter(r["host_latin"] for r in out).most_common(15))
    print("written:", OUT)


if __name__ == "__main__":
    main()
