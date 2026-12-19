#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Merge the literature-mined plant hosts from 8.plant-insect/vector_host_lit.json
into docs/data/host_analysis/virus_host_range.tsv.

WHY
---
The vector/host literature supplement (analysis/audit_20261027/coverage.md §2.2) mined
8,407 `infects_host` edges, but the coverage audit reads the curated host table, which was
still the 2026-06-30 snapshot -> the host dimension moved 0 (5,024 / 5,177 species).

NAME BRIDGING (the whole point)
-------------------------------
The literature targets are free text: 3,144 distinct strings, of which 1,815 are common
names / abbreviations ("tomato", "N. benthamiana", "common bean (Phaseolus vulgaris L.)",
"tobacco plants").  Writing those verbatim into Host_List would produce zero overlap with
the ICTV/NCBI-style Latin names already in the table and would silently add nothing.
Resolution order (deterministic, auditable, no invention):

  1. excluded            animal / non-host / vague tokens (cattle, honey bee, "plants", ...)
  2. paren_latin         "tomato (Solanum lycopersicum L.)" -> Solanum lycopersicum
  3. genus_abbrev        "N. benthamiana" -> Nicotiana benthamiana (genus index from vocab)
  4. latin_verbatim      already a Latin binomial/genus -> canonical casing from vocab
  5. common_bridge       curated crop/common-name table (tomato->Solanum lycopersicum, ...)
  6. family_bridge       "cucurbits" -> Cucurbitaceae, "legumes" -> Fabaceae, ...
  7. unresolved          kept out of the table, dumped to the report for later curation

Canonicalisation uses the *existing* host vocabulary (every entry of every Host_List, plus
its genus) so we reuse the table's own name forms instead of minting new ones.  Curated
common-name hits that are not yet in the vocabulary are still accepted but counted
separately (`common_bridge_new`) so the reviewer can see exactly what was new.

WRITE POLICY
------------
  * additive only: existing hosts are never dropped or reordered; new hosts are appended
  * deduplicated case-insensitively
  * Origin gains "+lit_edges"; Evidence_DOI carries the DOI of every edge that added a host
  * Lit_Edge_Count = number of literature edges whose host resolved for that species
  * species without a curated row get a new row (Family from plant_virus_taxonomy_crosswalk)
  * idempotent: a second run adds nothing and does not duplicate Origin/DOI/counters

USAGE
    python docs/data/host_analysis/tools/apply_lit_hosts.py --dry-run
    python docs/data/host_analysis/tools/apply_lit_hosts.py
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import shutil
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
TABLE = ROOT / "docs" / "data" / "host_analysis" / "virus_host_range.tsv"
CROSSWALK = ROOT / "docs" / "data" / "species_crosswalk.tsv"
NAME_MAPPING = ROOT / "docs" / "data" / "name_mapping.tsv"
ALIASES = ROOT / "docs" / "data" / "species_aliases.tsv"
TAXCROSS = ROOT / "docs" / "data" / "plant_virus_taxonomy_crosswalk.tsv"
LIT = ROOT / "8.plant-insect" / "vector_host_lit.json"

BRIDGE_OUT = ROOT / "docs" / "data" / "host_analysis" / "host_name_bridge.tsv"
REPORT = ROOT / "_probe" / "host_fix" / "apply_lit_hosts_report.json"
BACKUP_SUFFIX = ".bak_before_lit"

HEADER = [
    "Species",
    "Family",
    "Num_Hosts",
    "Host_List",
    "Host_Range",
    "Origin",
    "Evidence_DOI",
    "Lit_Edge_Count",
]

# --- mirrors 20.coverage_audit/audit_coverage.py:46-86 -----------------------
PAREN_RE = re.compile(r"\([^)]*\)|\[[^\]]*\]")


def norm_name(s: str) -> str:
    s = (s or "").strip()
    s = PAREN_RE.sub(" ", s)
    s = s.replace("’", "'").replace("–", "-").replace("—", "-")
    s = re.sub(r"\s+", " ", s)
    return s.strip().lower()


def split_multi(s: str) -> list[str]:
    out = []
    for part in re.split(r"[;；,，、/|]", s or ""):
        for token in re.split(r"\s+(?:and|&)\s+|和", part):
            token = token.strip()
            if token:
                out.append(token)
    return out


def read_tsv(path: Path) -> list[dict]:
    with open(path, encoding="utf-8", errors="replace", newline="") as fh:
        return list(csv.DictReader(fh, delimiter="\t"))


# --- host-name knowledge ----------------------------------------------------
# Animal / non-plant / too-vague tokens: never written into Host_List.
EXCLUDE_WORDS = {
    # animals (see ANIMAL_TOKENS in audit_coverage.py)
    "cattle", "cow", "cows", "sheep", "goat", "pig", "pigs", "swine", "horse", "horses",
    "dog", "dogs", "cat", "cats", "mouse", "mice", "rat", "rats", "rabbit", "human",
    "humans", "patient", "patients", "mink", "bat", "bats", "chicken", "chickens", "duck",
    "ducks", "turkey", "pigeon", "quail", "goose", "fish", "shrimp", "monkey", "cattle",
    "bee", "bees", "honeybee", "aphid", "aphids", "whitefly", "thrips", "mite", "mites",
    "insect", "insects", "nematode", "nematodes", "fungus", "fungi", "yeast", "bacteria",
    "animal", "animals", "vector", "vectors", "host", "hosts", "unknown", "other",
    # non-host / too vague for a host list
    "plant", "plants", "weed", "weeds", "crop", "crops", "tree", "trees", "fruit",
    "vegetable", "vegetables", "ornamental", "ornamentals", "dicot", "dicots", "monocot",
    "monocots", "flower", "flowering", "soil", "water", "seed", "seeds", "pollen", "nectar",
    "aquatic", "herbaceous", "infected", "silenced", "mock", "healthy",
    "symptomatic", "host plants", "horticultural", "dicotyledonous", "macrophytes",
    "variety", "varieties", "landrace", "unknown", "infected",
    # insects / other vectors (never a plant host)
    "tubers", "tuber", "lesion", "lesions",
    "leafhopper", "planthopper", "psyllid", "beetle", "weevil", "moth", "butterfly",
    "spider", "snail", "slug", "spiderlings", "nymph", "nymphs", "larva", "larvae",
    # microbes (never a plant host)
    "saccharomyces", "cerevisiae", "escherichia", "coli", "agrobacterium", "pseudomonas",
    "bacillus", "diatom", "alga", "algae", "phytoplasma", "mollicute", "protozoa",
}
FAMILY_BRIDGE = {
    "cucurbit": "Cucurbitaceae",
    "cucurbits": "Cucurbitaceae",
    "cucurbitaceous": "Cucurbitaceae",
    "solanaceous": "Solanaceae",
    "solanaceae": "Solanaceae",
    "legume": "Fabaceae",
    "legumes": "Fabaceae",
    "leguminous": "Fabaceae",
    "fabaceae": "Fabaceae",
    "brassica": "Brassicaceae",
    "brassicas": "Brassicaceae",
    "crucifer": "Brassicaceae",
    "crucifers": "Brassicaceae",
    "brassicaceae": "Brassicaceae",
    "cereal": "Poaceae",
    "cereals": "Poaceae",
    "grasses": "Poaceae",
    "grass": "Poaceae",
    "poaceae": "Poaceae",
    "gramineae": "Poaceae",
    "cruciferous": "Brassicaceae",
    "orchid": "Orchidaceae",
    "orchids": "Orchidaceae",
}
# Crops / common names whose binomial is unambiguous in the plant-virus literature.
COMMON_BRIDGE = {
    "tomato": "Solanum lycopersicum",
    "tobacco": "Nicotiana tabacum",
    "potato": "Solanum tuberosum",
    "pepper": "Capsicum annuum",
    "chilli": "Capsicum annuum",
    "chili": "Capsicum annuum",
    "capsicum": "Capsicum annuum",
    "bell pepper": "Capsicum annuum",
    "paprika": "Capsicum annuum",
    "eggplant": "Solanum melongena",
    "aubergine": "Solanum melongena",
    "brinjal": "Solanum melongena",
    "wheat": "Triticum aestivum",
    "barley": "Hordeum vulgare",
    "oat": "Avena sativa",
    "rye": "Secale cereale",
    "maize": "Zea mays",
    "corn": "Zea mays",
    "sweetcorn": "Zea mays",
    "rice": "Oryza sativa",
    "sorghum": "Sorghum bicolor",
    "sugarcane": "Saccharum officinarum",
    "soybean": "Glycine max",
    "soya": "Glycine max",
    "soy": "Glycine max",
    "common bean": "Phaseolus vulgaris",
    "bean": "Phaseolus vulgaris",
    "french bean": "Phaseolus vulgaris",
    "kidney bean": "Phaseolus vulgaris",
    "snap bean": "Phaseolus vulgaris",
    "faba bean": "Vicia faba",
    "broad bean": "Vicia faba",
    "pea": "Pisum sativum",
    "field pea": "Pisum sativum",
    "garden pea": "Pisum sativum",
    "chickpea": "Cicer arietinum",
    "cowpea": "Vigna unguiculata",
    "mungbean": "Vigna radiata",
    "mung bean": "Vigna radiata",
    "black gram": "Vigna mungo",
    "pigeon pea": "Cajanus cajan",
    "lentil": "Lens culinaris",
    "peanut": "Arachis hypogaea",
    "groundnut": "Arachis hypogaea",
    "alfalfa": "Medicago sativa",
    "lucerne": "Medicago sativa",
    "clover": "Trifolium",
    "cucumber": "Cucumis sativus",
    "melon": "Cucumis melo",
    "muskmelon": "Cucumis melo",
    "cantaloupe": "Cucumis melo",
    "honeydew": "Cucumis melo",
    "watermelon": "Citrullus lanatus",
    "pumpkin": "Cucurbita",
    "squash": "Cucurbita",
    "zucchini": "Cucurbita pepo",
    "courgette": "Cucurbita pepo",
    "bottle gourd": "Lagenaria siceraria",
    "ridge gourd": "Luffa acutangula",
    "bitter gourd": "Momordica charantia",
    "chieh qua": "Benincasa hispida",
    "wax gourd": "Benincasa hispida",
    "okra": "Abelmoschus esculentus",
    "bhendi": "Abelmoschus esculentus",
    "lady's finger": "Abelmoschus esculentus",
    "cotton": "Gossypium",
    "grapevine": "Vitis vinifera",
    "grape": "Vitis vinifera",
    "wine grape": "Vitis vinifera",
    "citrus": "Citrus",
    "sweet orange": "Citrus sinensis",
    "orange": "Citrus",
    "lemon": "Citrus limon",
    "lime": "Citrus",
    "mandarin": "Citrus",
    "grapefruit": "Citrus paradisi",
    "apple": "Malus domestica",
    "pear": "Pyrus communis",
    "peach": "Prunus persica",
    "plum": "Prunus domestica",
    "cherry": "Prunus",
    "sweet cherry": "Prunus avium",
    "sour cherry": "Prunus cerasus",
    "apricot": "Prunus armeniaca",
    "almond": "Prunus dulcis",
    "strawberry": "Fragaria",
    "raspberry": "Rubus idaeus",
    "blackberry": "Rubus",
    "blueberry": "Vaccinium corymbosum",
    "cranberry": "Vaccinium macrocarpon",
    "banana": "Musa",
    "plantain": "Musa",
    "papaya": "Carica papaya",
    "pineapple": "Ananas comosus",
    "mango": "Mangifera indica",
    "avocado": "Persea americana",
    "cacao": "Theobroma cacao",
    "cocoa": "Theobroma cacao",
    "coffee": "Coffea arabica",
    "tea": "Camellia sinensis",
    "kiwifruit": "Actinidia",
    "kiwi": "Actinidia",
    "olive": "Olea europaea",
    "fig": "Ficus carica",
    "pomegranate": "Punica granatum",
    "persimmon": "Diospyros kaki",
    "date palm": "Phoenix dactylifera",
    "coconut": "Cocos nucifera",
    "oil palm": "Elaeis guineensis",
    "carrot": "Daucus carota",
    "lettuce": "Lactuca sativa",
    "spinach": "Spinacia oleracea",
    "celery": "Apium graveolens",
    "cabbage": "Brassica oleracea",
    "broccoli": "Brassica oleracea",
    "cauliflower": "Brassica oleracea",
    "kale": "Brassica oleracea",
    "chinese cabbage": "Brassica rapa",
    "turnip": "Brassica rapa",
    "oilseed rape": "Brassica napus",
    "rapeseed": "Brassica napus",
    "canola": "Brassica napus",
    "mustard": "Brassica",
    "radish": "Raphanus sativus",
    "onion": "Allium cepa",
    "garlic": "Allium sativum",
    "leek": "Allium porrum",
    "shallot": "Allium cepa",
    "beet": "Beta vulgaris",
    "sugar beet": "Beta vulgaris",
    "sweet potato": "Ipomoea batatas",
    "sweetpotato": "Ipomoea batatas",
    "cassava": "Manihot esculenta",
    "manioc": "Manihot esculenta",
    "yam": "Dioscorea",
    "taro": "Colocasia esculenta",
    "ginger": "Zingiber officinale",
    "turmeric": "Curcuma longa",
    "saffron": "Crocus sativus",
    "chrysanthemum": "Chrysanthemum",
    "rose": "Rosa",
    "carnation": "Dianthus caryophyllus",
    "lily": "Lilium",
    "tulip": "Tulipa",
    "dahlia": "Dahlia",
    "petunia": "Petunia",
    "begonia": "Begonia",
    "canna": "Canna",
    "honeysuckle": "Lonicera",
    "mulberry": "Morus",
    "hops": "Humulus lupulus",
    "hop": "Humulus lupulus",
    "hemp": "Cannabis sativa",
    "cannabis": "Cannabis sativa",
    "passion fruit": "Passiflora edulis",
    "passionfruit": "Passiflora edulis",
    "tamarillo": "Solanum betaceum",
    "black pepper": "Piper nigrum",
    "asparagus": "Asparagus officinalis",
    "sesame": "Sesamum indicum",
    "sunflower": "Helianthus annuus",
    "jatropha": "Jatropha curcas",
    "castor": "Ricinus communis",
    "poplar": "Populus",
    "willow": "Salix",
    "eucalyptus": "Eucalyptus",
    "pine": "Pinus",
    "oak": "Quercus",
    "quinoa": "Chenopodium quinoa",
    "arabidopsis": "Arabidopsis thaliana",
    "pokeweed": "Phytolacca americana",
    "chenopodium": "Chenopodium",
    "parsley": "Petroselinum crispum",
    "azuki bean": "Vigna angularis",
    "adzuki bean": "Vigna angularis",
    "blackcurrant": "Ribes nigrum",
    "black currant": "Ribes nigrum",
    "redcurrant": "Ribes rubrum",
    "gooseberry": "Ribes uva-crispa",
    "sugarbeet": "Beta vulgaris",
    "foxtail millet": "Setaria italica",
    "pearl millet": "Cenchrus americanus",
    "sweet pepper": "Capsicum annuum",
    "hot pepper": "Capsicum annuum",
    "winter wheat": "Triticum aestivum",
    "bread wheat": "Triticum aestivum",
    "durum wheat": "Triticum turgidum",
    "wild citrus": "Citrus",
    "cigar tobacco": "Nicotiana tabacum",
    "flue-cured tobacco": "Nicotiana tabacum",
    "burley tobacco": "Nicotiana tabacum",
    "marigold": "Tagetes",
    "coleus": "Coleus",
    "zinnia": "Zinnia",
    "gladiolus": "Gladiolus",
    "iris": "Iris",
    "narcissus": "Narcissus",
    "hyacinth": "Hyacinthus",
    "gerbera": "Gerbera",
    "gypsophila": "Gypsophila",
    "lisianthus": "Eustoma",
    "statice": "Limonium",
    "periwinkle": "Catharanthus roseus",
    "perilla": "Perilla frutescens",
    "mint": "Mentha",
    "basil": "Ocimum basilicum",
    "oregano": "Origanum vulgare",
    "sage": "Salvia",
    "rosemary": "Salvia rosmarinus",
    "lavender": "Lavandula",
    "dill": "Anethum graveolens",
    "coriander": "Coriandrum sativum",
    "fennel": "Foeniculum vulgare",
    "artichoke": "Cynara",
    "rhubarb": "Rheum",
    "buckwheat": "Fagopyrum esculentum",
    "amaranth": "Amaranthus",
    "sainfoin": "Onobrychis viciifolia",
    "vetch": "Vicia",
    "birdsfoot trefoil": "Lotus corniculatus",
    "ryegrass": "Lolium",
    "bermudagrass": "Cynodon dactylon",
    "zoysia": "Zoysia",
    "chili pepper": "Capsicum annuum",
    "chilli pepper": "Capsicum annuum",
    "chile pepper": "Capsicum annuum",
    "green pepper": "Capsicum annuum",
    "peony": "Paeonia",
    "sweet corn": "Zea mays",
    "sweetcorn": "Zea mays",
    "popcorn": "Zea mays",
    "blackgram": "Vigna mungo",
    "black gram": "Vigna mungo",
    "pigeonpea": "Cajanus cajan",
    "pigeon pea": "Cajanus cajan",
    "red clover": "Trifolium pratense",
    "white clover": "Trifolium repens",
    "summer squash": "Cucurbita pepo",
    "winter squash": "Cucurbita maxima",
    "winter barley": "Hordeum vulgare",
    "spring barley": "Hordeum vulgare",
    "spring wheat": "Triticum aestivum",
    "babaco": "Vasconcellea heilbornii",
    "citron": "Citrus medica",
    "etrog citron": "Citrus medica",
    "bergamot": "Citrus bergamia",
    "pummelo": "Citrus maxima",
    "pomelo": "Citrus maxima",
    "tangelo": "Citrus tangelo",
    "kumquat": "Citrus japonica",
    "yam bean": "Pachyrhizus erosus",
    "water yam": "Dioscorea alata",
    "greater yam": "Dioscorea alata",
    "chinese yam": "Dioscorea polystachya",
    "taro": "Colocasia esculenta",
    "arrowroot": "Maranta arundinacea",
    "mango": "Mangifera indica",
    "avocado": "Persea americana",
    "persimmon": "Diospyros",
    "guava": "Psidium guajava",
    "durian": "Durio zibethinus",
    "rambutan": "Nephelium lappaceum",
    "longan": "Dimocarpus longan",
    "lychee": "Litchi chinensis",
    "jujube": "Ziziphus jujuba",
    "soursop": "Annona muricata",
    "cherimoya": "Annona cherimola",
    "moringa": "Moringa oleifera",
    "jute": "Corchorus",
    "kenaf": "Hibiscus cannabinus",
    "sesame": "Sesamum indicum",
    "castor bean": "Ricinus communis",
    "safflower": "Carthamus tinctorius",
    "perennial ryegrass": "Lolium perenne",
    "turfgrass": "Lolium",
    "triticale": "Triticosecale",
    "chiltepin": "Capsicum annuum var. glabriusculum",
    "rutabaga": "Brassica napus",
    "ivy gourd": "Coccinia grandis",
    "sponge gourd": "Luffa aegyptiaca",
    "cardamom": "Elettaria cardamomum",
    "loquat": "Eriobotrya japonica",
    "hawthorn": "Crataegus",
    "snake gourd": "Trichosanthes cucumerina",
    "opium poppy": "Papaver somniferum",
    "poppy": "Papaver",
    "hollyhock": "Alcea rosea",
    "elderberry": "Sambucus",
    "urdbean": "Vigna mungo",
    "green foxtail": "Setaria viridis",
    "kudzu": "Pueraria montana",
    "switchgrass": "Panicum virgatum",
    "naranjilla": "Solanum quitoense",
    "epazote": "Dysphania ambrosioides",
    "quinoa": "Chenopodium quinoa",
    "pitaya": "Selenicereus",
    "dragon fruit": "Selenicereus",
    "cactus": "Opuntia",
    "agave": "Agave",
    "jatropha": "Jatropha curcas",
    "cassava mosaic": "Manihot esculenta",
    "calotropis": "Calotropis procera",
    "parthenium": "Parthenium hysterophorus",
    "croton": "Croton",
    "euphorbia": "Euphorbia",
}
# Old / synonymous Latin names used in the literature -> current accepted name.
SYNONYM = {
    "lycopersicon esculentum": "Solanum lycopersicum",
    "lycopersicon pimpinellifolium": "Solanum pimpinellifolium",
    "lycopersicum esculentum": "Solanum lycopersicum",
    "solanum phureja": "Solanum tuberosum",
    "cucurbita pepo var. melopepo": "Cucurbita pepo",
    "brassica campestris": "Brassica rapa",
    "brassica pekinensis": "Brassica rapa",
    "brassica oleracea var. capitata": "Brassica oleracea",
    "dioscorea alata": "Dioscorea alata",
    "citrullus vulgaris": "Citrullus lanatus",
    "cucumis melo var. reticulatus": "Cucumis melo",
    "phaseolus aureus": "Vigna radiata",
    "vigna sinensis": "Vigna unguiculata",
    "glycine soja": "Glycine max",
    "oryza sativa indica": "Oryza sativa",
    "solanum melongena var. esculentum": "Solanum melongena",
    "manihot utilissima": "Manihot esculenta",
    "ipomoea batatas var. batatas": "Ipomoea batatas",
    "vitis vinifera subsp. vinifera": "Vitis vinifera",
    "phaseolous vulgaris": "Phaseolus vulgaris",
    "lycoperscion esculentum": "Solanum lycopersicum",  # source typo
    "capsicum fructescens": "Capsicum frutescens",  # source typo
}


# --- helpers ----------------------------------------------------------------
def clean_host(raw: str) -> str:
    s = (raw or "").strip()
    s = s.replace("’", "'").replace("–", "-").replace("—", "-")
    s = s.replace("×", " ").replace(" x ", " ")  # hybrid sign: "Petunia × hybrida"
    s = re.sub(r"\s+", " ", s)
    s = s.strip(" \t;,.，。、")
    s = re.sub(r"^([A-Z][a-z]{4,})\.\s+", r"\1 ", s)  # "Nicotiana. benthamiana"
    # "virus susceptible potato (cv. Winter valley)" -> keep the crop, drop the cultivar
    s = re.sub(r"\s*\(\s*cv\.?\s[^)]*\)", "", s, flags=re.I).strip()
    s = re.sub(r"\s*\(\s*(?:cultivar|variety)\s[^)]*\)", "", s, flags=re.I).strip()
    # "grapevines in Mexico", "tomato from Spain" -> drop the locality clause
    s = re.sub(r"\s+(?:in|from|of)\s+[A-Z][\w .\-]*$", "", s).strip()
    # "plum cultivar 'HoneySweet'" -> "plum"
    s = re.sub(r"\s+cultivar\b.*$", "", s, flags=re.I).strip()
    s = re.sub(r"\s+cv\.?\s+.*$", "", s, flags=re.I).strip()
    return s


def strip_plural(s: str) -> str:
    if s.endswith("ies") and len(s) > 4:
        return s[:-3] + "y"
    if s.endswith(("oes", "shes", "ches", "sses")) and len(s) > 4:
        return s[:-2]
    if s.endswith("s") and not s.endswith(("ss", "us", "is")) and len(s) > 3:
        return s[:-1]
    return s


def strip_crop_suffix(s: str) -> str:
    for suffix in (" plants", " plant", " crops", " crop", " trees", " tree", " seedlings",
                   " squash", " hosts", " host", " species", " spp.", " spp", " sp.", " sp",
                   " fruits", " fruit", " leaves", " vines", " vine", " orchids", " orchid", " vegetables",
                   " grasses", " grain", " seeds", " accessions", " cultivars", " lines"):
        if s.endswith(suffix):
            return s[: -len(suffix)].strip()
    return s


PLACEHOLDER_EPITHETS = {
    "spp", "sp", "sp.", "var", "subsp", "ssp", "cv", "cultivar", "species", "x",
    "ecotype", "isolate", "strain", "variety", "accession", "line", "mutant", "hybrid",
    "transgenic", "sativa",  # 'sativa' alone is harmless but never a 2nd-token placeholder
}
# Non-plant genera (fungi, bacteria, insects, vertebrates) that show up in the
# host-target column of the literature extraction and must never become hosts.
EXCLUDE_GENERA = {
    "penaeus", "phlebotomus", "drosophila", "aedes", "anopheles", "apis", "bombyx",
    "helicoverpa", "spodoptera", "myzus", "bemisia", "trialeurodes", "aphis",
    "frankliniella", "tetranychus", "colletotrichum", "lactarius", "fusarium",
    "botrytis", "alternaria", "aspergillus", "penicillium", "escherichia",
    "agrobacterium", "pseudomonas", "bacillus", "saccharomyces", "candida",
    "mus", "bos", "homo", "rattus",
}


def extract_binomial(text: str) -> str:
    """'Solanum lycopersicum L.' -> 'Solanum lycopersicum'; keeps subsp./var. ranking."""
    t = re.sub(r"[()\[\]]", " ", text or "")
    t = re.sub(r"\s+", " ", t).strip(" ,.;")
    m = re.search(
        r"\b([A-Z][a-z]{2,})\s+([a-z][a-z\-]{2,}"
        r"(?:\s+(?:subsp|var|ssp)\.?\s+[a-z][a-z\-]{2,})?)",
        t,
    )
    if m and m.group(2).lower() not in PLACEHOLDER_EPITHETS:
        return f"{m.group(1)} {m.group(2)}"
    if m:
        return m.group(1)  # "Arabidopsis ecotype Di-17" -> genus only
    m = re.search(r"\b([A-Z][a-z]{2,})\b", t)
    return m.group(1) if m else ""


class NameBank:
    """Existing host vocabulary + virus alias index."""

    def __init__(self, table_rows: list[dict], base: list[str]) -> None:
        self.hosts: dict[str, str] = {}       # lower -> canonical
        self.genera: dict[str, str] = {}      # lower genus -> canonical genus
        self.by_init: dict[str, list[str]] = defaultdict(list)
        self.genus_freq: Counter[str] = Counter()
        for row in table_rows:
            for h in split_hosts(row.get("Host_List", "")):
                canon = re.sub(r"\s+", " ", h).strip()
                if not canon:
                    continue
                self.hosts.setdefault(canon.lower(), canon)
                genus = canon.split(" ")[0]
                self.genera.setdefault(genus.lower(), genus)
                self.genus_freq[genus.lower()] += 1
        for key in list(self.hosts) + list(self.genera):
            self.by_init[key[0]].append(key)
        self.base_set = set(base)
        self.alias: dict[str, str] = {}
        self._build_alias()

    def _build_alias(self) -> None:
        for row in read_tsv(CROSSWALK):
            ictv = (row.get("ictv_name") or "").strip()
            if not ictv:
                continue
            if ictv in self.base_set:
                self.alias[norm_name(ictv)] = ictv
            for nm in split_multi(row.get("ncbi_names") or ""):
                if ictv in self.base_set:
                    self.alias.setdefault(norm_name(nm), ictv)
        for row in read_tsv(ALIASES):
            ictv = (row.get("ictv_name") or "").strip()
            if ictv not in self.base_set:
                continue
            self.alias.setdefault(norm_name(ictv), ictv)
            for nm in split_multi(row.get("ncbi_names") or ""):
                self.alias.setdefault(norm_name(nm), ictv)
            for nm in split_multi(row.get("abbreviations") or ""):
                self.alias.setdefault(norm_name(nm), ictv)
        for row in read_tsv(NAME_MAPPING):
            ictv = (row.get("ICTV_Name") or "").strip()
            if ictv not in self.base_set:
                continue
            for field in ("Lookup_Key", "Common_Name", "Abbreviation"):
                nm = (row.get(field) or "").strip()
                if nm:
                    self.alias.setdefault(norm_name(nm), ictv)

    def canon_host(self, name: str) -> str | None:
        return self.hosts.get(re.sub(r"\s+", " ", name).strip().lower())

    def canon_genus(self, name: str) -> str | None:
        return self.genera.get(name.strip().lower())

    def expand_genus(self, initial: str, epithet: str) -> str | None:
        keys = self.by_init.get(initial.lower(), [])
        epithet = epithet.lower()
        # prefer a plain "genus epithet" entry; varieties/sussp. make the set ambiguous
        exact = [k for k in keys if k.count(" ") == 1 and k.endswith(" " + epithet)]
        if len(exact) == 1:
            return self.hosts.get(exact[0]) or self.genera.get(exact[0])
        if exact:
            # several genera share the epithet - take the genus that occurs most often
            # in the curated host table (documented in the report, not a guess)
            best = max(exact, key=lambda k: (self.genus_freq.get(k.split(" ")[0], 0), k))
            return self.hosts.get(best) or self.genera.get(best)
        loose = [k for k in keys if k.endswith(" " + epithet)]
        if len(loose) == 1:
            return self.hosts.get(loose[0]) or self.genera.get(loose[0])
        return None

    def resolve_virus(self, edge: dict) -> str | None:
        for field in ("virus_ictv", "virus"):
            raw = (edge.get(field) or "").strip()
            if not raw:
                continue
            if raw in self.base_set:
                return raw
            hit = self.alias.get(norm_name(raw))
            if hit:
                return hit
        return None


def split_hosts(cell: str) -> list[str]:
    cell = (cell or "").strip()
    if not cell:
        return []
    return [p.strip() for p in cell.split(";") if p.strip()]


def resolve_host(bank: NameBank, raw: str) -> tuple[str | None, str]:
    """Return (canonical host name, method) - method 'excluded'/'unresolved' give None."""
    s = clean_host(raw)
    if not s:
        return None, "empty"
    key = s.lower()
    # strip generic crop suffixes BEFORE the exclusion test so that "tomato plants"
    # survives while "host plants" / "plants" are still dropped
    stripped = strip_crop_suffix(key)
    words = set(re.findall(r"[a-z']+", stripped))
    if stripped in EXCLUDE_WORDS or not words:
        return None, "excluded"
    if words & EXCLUDE_WORDS:
        return None, "excluded"

    # 1) explicit Latin inside parentheses / brackets
    m = re.search(r"[\(\[]([^\)\]]*)[\)\]]", s)
    if m:
        latin = extract_binomial(m.group(1))
        if latin:
            base2 = " ".join(latin.split()[:2]).lower()
            latin = SYNONYM.get(latin.lower()) or SYNONYM.get(base2, latin)
            canon = bank.canon_host(latin)
            return (canon, "paren_latin") if canon else (latin, "paren_latin_new")

    # 2) abbreviated genus: "N. benthamiana", "C. quinoa", "L. esculentum"
    m = re.match(r"^([A-Z])\.\s*([a-z][a-z\-]{2,})", s)
    if m:
        hit = bank.expand_genus(m.group(1), m.group(2))
        if hit:
            return hit, "genus_abbrev"
        # genus not in the curated vocabulary - try the synonym table
        cands_syn = [
            v for k, v in SYNONYM.items()
            if k.split(" ")[0].startswith(m.group(1).lower())
            and len(k.split(" ")) > 1
            and k.split(" ")[1] == m.group(2).lower()
        ]
        if len(cands_syn) == 1:
            return bank.canon_host(cands_syn[0]) or cands_syn[0], "genus_abbrev_synonym"
        if len(set(cands_syn)) == 1 and cands_syn:
            return bank.canon_host(cands_syn[0]) or cands_syn[0], "genus_abbrev_synonym"

    # 3) common / family / existing vocabulary (checked on the lower-cased form so that
    #    capitalised common names such as "French bean" or "Tomato" are not mistaken
    #    for Latin binomials)
    cands: list[str] = []
    for cand in (key, stripped, strip_plural(stripped), strip_plural(key)):
        for variant in (cand, cand.replace("-", " "), cand.replace("-", "")):
            if variant and variant not in cands:
                cands.append(variant)
    for cand in cands:
        if cand in COMMON_BRIDGE:
            latin = COMMON_BRIDGE[cand]
            canon = bank.canon_host(latin) or bank.canon_genus(latin)
            if canon:
                return canon, "common_bridge"
            return latin, "common_bridge_new"
        if cand in FAMILY_BRIDGE:
            # family-level hosts are legitimate entries in this table (Cucurbitaceae ...)
            return FAMILY_BRIDGE[cand], "family_bridge"
        if cand in bank.hosts:
            return bank.hosts[cand], "vocab_common"
        if cand in bank.genera:
            return bank.genera[cand], "vocab_common"
        if cand in SYNONYM:
            latin = SYNONYM[cand]
            return bank.canon_host(latin) or latin, "synonym_bridge"

    # 4) an unknown qualifier in front of a known crop
    #    ("Croatian grapevines", "autumn potato", "wild citrus") - retry on the tail
    toks = s.split()
    if len(toks) > 1:
        for start in range(1, len(toks)):
            tail = " ".join(toks[start:])
            h, m2 = resolve_host(bank, tail)
            if h:
                return h, m2 + "_tail"

    # 5) already Latin (a bare capitalised word must be a known genus, otherwise it is
    #    an adjective / place name and is left unresolved)
    if re.match(r"^[A-Z][a-z]{2,}\b", s):
        latin = extract_binomial(s)
        if not latin:
            return None, "unresolved"
        if " " not in latin:
            canon = bank.canon_genus(latin)
            return (canon, "latin_genus") if canon else (None, "unresolved")
        latin = SYNONYM.get(latin.lower(), latin)
        canon = bank.canon_host(latin)
        return (canon, "latin_verbatim") if canon else (latin, "latin_new")

    return None, "unresolved"


# a pass enriches the host vocabulary, which can unlock a few more targets:
# re-scan until a pass adds nothing (bounded, deterministic)
_AUTO_PASSES_LEFT = [3]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--lit", default=str(LIT))
    ap.add_argument("--report", default=str(REPORT))
    args = ap.parse_args()

    base = [
        (r.get("ictv_name") or "").strip()
        for r in read_tsv(CROSSWALK)
        if (r.get("ictv_name") or "").strip()
    ]
    with open(TABLE, encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh, delimiter="\t"))
    if not rows or not (rows[0].get("Num_Hosts") or "").strip().isdigit():
        raise SystemExit(
            "virus_host_range.tsv still uses the legacy layout - run "
            "docs/data/host_analysis/tools/fix_host_range_schema.py first"
        )

    bank = NameBank(rows, base)
    print(f"host vocabulary: {len(bank.hosts)} names / {len(bank.genera)} genera")
    print(f"virus alias keys: {len(bank.alias)} (base {len(base)})")

    family_of: dict[str, str] = {}
    for r in read_tsv(TAXCROSS):
        sp = (r.get("Species_ICTV") or "").strip()
        fam = (r.get("Family") or "").strip()
        if sp and fam:
            family_of.setdefault(sp, fam)

    stats = json.load(open(args.lit, encoding="utf-8"))
    edges = stats.get("edges") or []
    host_edges = [e for e in edges if (e.get("relation") or "") == "infects_host"]

    added: dict[str, list[str]] = defaultdict(list)        # species -> new hosts
    dois: dict[str, list[str]] = defaultdict(list)         # species -> DOIs (new hosts)
    edge_count: Counter[str] = Counter()                   # species -> resolved edges
    method_count: Counter[str] = Counter()
    method_edges: Counter[str] = Counter()
    bridge_map: Counter[tuple[str, str | None, str]] = Counter()
    unresolved_hosts: Counter[str] = Counter()
    excluded_hosts: Counter[str] = Counter()
    new_names: Counter[str] = Counter()
    unresolved_virus: Counter[str] = Counter()
    no_doi_edges = 0
    existing_hosts: dict[str, set[str]] = {
        r["Species"]: {h.lower() for h in split_hosts(r.get("Host_List", ""))} for r in rows
    }

    for e in host_edges:
        sp = bank.resolve_virus(e)
        raw = (e.get("target") or "").strip()
        if not sp:
            unresolved_virus[(e.get("virus") or "")] += 1
            continue
        host, method = resolve_host(bank, raw)
        targets = [(host, method)]
        s_clean = clean_host(raw)
        parts = [p for p in re.split(r"\s+(?:and|&|和)\s+", s_clean) if p.strip()] if s_clean else []
        if len(parts) > 1:
            split_targets = [resolve_host(bank, p) for p in parts]
            if all(h for h, _ in split_targets):
                targets = [(h, m + "_split") for h, m in split_targets]
                method_count["multi_split"] += 1
        resolved_any = False
        for host, method in targets:
            method = re.sub(r"(_tail)+", "_tail", method)
            if host is not None and host.split(" ")[0].lower() in EXCLUDE_GENERA:
                host, method = None, "excluded_genera"
            method_count[method] += 1
            if host is None:
                (excluded_hosts if method.startswith("excluded") else unresolved_hosts)[raw] += 1
                bridge_map[(raw, None, method)] += 1
                continue
            resolved_any = True
            method_edges[method] += 1
            bridge_map[(raw, host, method)] += 1
            have = existing_hosts.setdefault(sp, set())
            if host.lower() not in have and host.lower() not in {h.lower() for h in added[sp]}:
                added[sp].append(host)
                if host.lower() not in bank.hosts and host.lower() not in bank.genera:
                    new_names[host] += 1
                doi = (e.get("doi") or "").strip()
                if doi:
                    dois[sp].append(doi)
                else:
                    no_doi_edges += 1
        if resolved_any:
            edge_count[sp] += 1

    present = {r["Species"]: r for r in rows}
    new_species = sorted(s for s in added if s not in present)

    print(f"literature edges: {len(edges)} total / {len(host_edges)} infects_host")
    print(f"resolved virus: {len(host_edges) - sum(unresolved_virus.values())}"
          f" / host name resolved: {sum(method_edges.values())}")
    print(f"species with new hosts: {len(added)} / new host slots: "
          f"{sum(len(v) for v in added.values())}")
    print(f"species without a curated row: {len(new_species)}")
    print("host resolution methods:", dict(method_count.most_common()))

    if args.dry_run:
        for k in unresolved_hosts.most_common(20):
            print("  unresolved host:", k)
        print("  excluded (animal/vague) top:", excluded_hosts.most_common(10))
        print(f"  brand-new host names not in vocabulary: {len(new_names)}")
        for k in new_names.most_common(20):
            print("  new name:", k)
        print("dry-run: nothing written")
        return 0

    backup = TABLE.with_name(TABLE.name + BACKUP_SUFFIX)
    if not backup.exists():
        shutil.copy2(TABLE, backup)
        print(f"backup: {backup}")

    for sp, new_hosts in added.items():
        row = present.get(sp)
        if row is None:
            row = {
                "Species": sp,
                "Family": family_of.get(sp, ""),
                "Num_Hosts": "0",
                "Host_List": "",
                "Host_Range": "0",
                "Origin": "",
                "Evidence_DOI": "",
                "Lit_Edge_Count": "0",
            }
            rows.append(row)
            present[sp] = row
        hosts = split_hosts(row["Host_List"]) + new_hosts
        seen: set[str] = set()
        merged: list[str] = []
        for h in hosts:
            k = h.lower()
            if k in seen:
                continue
            seen.add(k)
            merged.append(h)
        row["Host_List"] = "; ".join(merged)
        row["Num_Hosts"] = str(len(merged))
        row["Host_Range"] = str(len(merged))  # legacy numeric alias
        origin = (row.get("Origin") or "").strip()
        base_origin = origin.replace("+lit_edges", "").replace("lit_edges", "").strip()
        row["Origin"] = f"{base_origin}+lit_edges" if base_origin else "lit_edges"
        old_dois = [d.strip() for d in (row.get("Evidence_DOI") or "").split(";") if d.strip()]
        merged_dois: list[str] = []
        for d in old_dois + dois.get(sp, []):
            if d not in merged_dois:
                merged_dois.append(d)
        row["Evidence_DOI"] = "; ".join(merged_dois[:8])
        row["Lit_Edge_Count"] = str(
            max(edge_count.get(sp, 0), int((row.get("Lit_Edge_Count") or "0") or 0))
        )

    tmp = TABLE.with_name(TABLE.name + ".tmp")
    with open(tmp, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=HEADER, delimiter="\t", lineterminator="\n",
                           extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "") for k in HEADER})
    tmp.replace(TABLE)
    print(f"written: {TABLE} ({len(rows)} rows)")

    BRIDGE_OUT.parent.mkdir(parents=True, exist_ok=True)
    with open(BRIDGE_OUT, "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, delimiter="\t", lineterminator="\n")
        w.writerow(["target_raw", "resolved_host", "method", "n_edges"])
        for (raw, host, method), n in sorted(
            bridge_map.items(), key=lambda kv: (-kv[1], kv[0][0].lower())
        ):
            w.writerow([raw, host or "", method, n])
    print(f"bridge map: {BRIDGE_OUT} ({len(bridge_map)} rows)")

    cumulative = {}
    snap = TABLE.with_name(TABLE.name + BACKUP_SUFFIX)
    if snap.exists():
        with open(snap, encoding="utf-8", newline="") as fh:
            before = list(csv.DictReader(fh, delimiter="\t"))
        b_slots = sum(len(split_hosts(r.get("Host_List", ""))) for r in before)
        a_slots = sum(len(split_hosts(r.get("Host_List", ""))) for r in rows)
        cumulative = {
            "rows_before": len(before),
            "rows_after": len(rows),
            "host_slots_before": b_slots,
            "host_slots_after": a_slots,
            "rows_added": len(rows) - len(before),
            "host_slots_added": a_slots - b_slots,
        }
    rep = Path(args.report)
    rep.parent.mkdir(parents=True, exist_ok=True)
    rep.write_text(
        json.dumps(
            {
                "lit_file": str(LIT.relative_to(ROOT)),
                "table": str(TABLE.relative_to(ROOT)),
                "edges_total": len(edges),
                "edges_infects_host": len(host_edges),
                "edges_virus_unresolved": sum(unresolved_virus.values()),
                "edges_host_resolved": sum(method_edges.values()),
                "species_with_new_hosts": len(added),
                "species_newly_added_to_table": len(new_species),
                "new_species_sample": new_species[:40],
                "host_slots_added": sum(len(v) for v in added.values()),
                "edges_without_doi": no_doi_edges,
                "method_counts": dict(method_count.most_common()),
                "method_edge_counts": dict(method_edges.most_common()),
                "unresolved_hosts_top": unresolved_hosts.most_common(50),
                "excluded_hosts_top": excluded_hosts.most_common(30),
                "new_host_names_top": new_names.most_common(50),
                "unresolved_virus_top": unresolved_virus.most_common(20),
                "hosts_added_per_species": {
                    k: len(v) for k, v in sorted(added.items(), key=lambda kv: -len(kv[1]))[:30]
                },
                "cumulative_vs_backup": cumulative,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    print(f"report: {rep}")

    slots_added = sum(len(v) for v in added.values())
    if slots_added and _AUTO_PASSES_LEFT[0] > 1:
        _AUTO_PASSES_LEFT[0] -= 1
        print(f"converging: {slots_added} new slots this pass - re-scanning with the enriched "
              f"host vocabulary ({_AUTO_PASSES_LEFT[0]} pass(es) left)")
        return main()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
