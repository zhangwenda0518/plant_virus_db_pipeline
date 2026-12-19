#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Mine virus x host associations from the plant-virus literature corpus.

Input
-----
src/knowledge/literature_tracker/data/papers.json         33,325 title+abstract records
data/site/Plant_Virus_Full.Info.tsv           virus species (NCBI + ICTV)
data/site/virus_aliases.json                  alias -> species index
data/site/eppo_gallery.json                   EPPO photo gallery host triples
data/site/symptom_table.json                  symptom table host_latin/host_cn pairs
src/web/site/association/associations.json            independent GenBank layer (kept apart)

Method
------
Pure rule-based extraction.  Every edge carries the complete source sentence
and its DOI/PMID; nothing is inferred.  A sentence is a candidate when it
contains at least one virus name AND at least one host word that survives
masking every virus mention (rule G1 of the disease layer).  Evidence is then
tiered by explicit linguistic cues, in this priority order:

  natural_infection          field context + detection/infection verb
  experimental_inoculation   inoculation / agroinfiltration / infectious clone
  detection_only             detected / found / identified and nothing else

Negation, resistance/tolerance and comparison contexts are rejected, as are
host/virus pairs that sit in different clauses or are farther than 80
characters apart.  Multi-host or multi-virus sentences keep only mutually
nearest pairs and are labelled candidate (attribution=shared_sentence).

Outputs
-------
data/site/host_literature.json                              published layer
src/db_builder/prepare/data/host_literature.json    working copy
src/db_builder/prepare/data/host_literature_top300.tsv
src/db_builder/prepare/data/host_literature_audit_sample.json
src/db_builder/prepare/data/host_literature_audit.tsv

Usage
-----
    C:/Python312/python.exe -I src/db_builder/prepare/mine_host_literature.py
    ... --max-papers 2000          # smoke test on a prefix of the corpus
    ... --sample-only              # rewrite the 60-edge audit sample only
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import random
import re
import sys
import time
from collections import Counter, defaultdict

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".."))
PAPERS_JSON = os.path.join(ROOT, "src/knowledge/literature_tracker", "data", "papers.json")
EPPO_JSON = os.path.join(ROOT, "data", "site", "eppo_gallery.json")
SYMPTOM_JSON = os.path.join(ROOT, "data", "site", "symptom_table.json")
FULL_INFO = os.path.join(ROOT, "data", "site", "Plant_Virus_Full.Info.tsv")
VIRUS_ALIASES = os.path.join(ROOT, "data", "site", "virus_aliases.json")
ASSOCIATIONS = os.path.join(ROOT, "src/web/site", "association", "associations.json")
REF_HARVEST = os.path.join(ROOT, "src/tools/chemistry", "harvest_compound_papers.py")

OUT_JSON = os.path.join(ROOT, "data", "site", "host_literature.json")
OUT_DIR = os.path.join(ROOT, "src/db_builder/prepare", "data")
OUT_COPY = os.path.join(OUT_DIR, "host_literature.json")
OUT_TSV = os.path.join(OUT_DIR, "host_literature_top300.tsv")
OUT_AUDIT_SAMPLE = os.path.join(OUT_DIR, "host_literature_audit_sample.json")
OUT_AUDIT_TSV = os.path.join(OUT_DIR, "host_literature_audit.tsv")

AUDIT_SEED = 20261103
AUDIT_N = 60
NEAREST_CHARS = 80
SCHEMA_VERSION = 1

# --------------------------------------------------------------------------- #
# Crop / common-name layer  (explicit mapping, written into provenance)
# --------------------------------------------------------------------------- #
# Common crop words that the two EPPO-derived tables do not necessarily carry.
# Every entry maps to a real Latin name; genus-level entries use the "spp."
# convention already used by the source tables.
CROP_MAP = {
    "tomato": "Solanum lycopersicum",
    "potato": "Solanum tuberosum",
    "pepper": "Capsicum annuum",
    "capsicum": "Capsicum annuum",
    "chilli": "Capsicum annuum",
    "chili": "Capsicum annuum",
    "tobacco": "Nicotiana tabacum",
    "rice": "Oryza sativa",
    "wheat": "Triticum aestivum",
    "maize": "Zea mays",
    "corn": "Zea mays",
    "soybean": "Glycine max",
    "soya bean": "Glycine max",
    "cotton": "Gossypium hirsutum",
    "melon": "Cucumis melo",
    "watermelon": "Citrullus lanatus",
    "cucumber": "Cucumis sativus",
    "squash": "Cucurbita pepo",
    "pumpkin": "Cucurbita moschata",
    "zucchini": "Cucurbita pepo",
    "gourd": "Lagenaria siceraria",
    "lettuce": "Lactuca sativa",
    "cassava": "Manihot esculenta",
    "sweet potato": "Ipomoea batatas",
    "banana": "Musa acuminata",
    "plantain": "Musa acuminata",
    "citrus": "Citrus spp.",
    "grape": "Vitis vinifera",
    "grapevine": "Vitis vinifera",
    "apple": "Malus domestica",
    "pear": "Pyrus communis",
    "peach": "Prunus persica",
    "plum": "Prunus domestica",
    "cherry": "Prunus avium",
    "strawberry": "Fragaria ananassa",
    "brassica": "Brassica spp.",
    "cabbage": "Brassica oleracea",
    "carrot": "Daucus carota",
    "onion": "Allium cepa",
    "garlic": "Allium sativum",
    "bean": "Phaseolus vulgaris",
    "pea": "Pisum sativum",
    "chickpea": "Cicer arietinum",
    "peanut": "Arachis hypogaea",
    "groundnut": "Arachis hypogaea",
    "sunflower": "Helianthus annuus",
    "sugarcane": "Saccharum officinarum",
    "sugar cane": "Saccharum officinarum",
    "papaya": "Carica papaya",
    "mango": "Mangifera indica",
    "eggplant": "Solanum melongena",
    "aubergine": "Solanum melongena",
    "cowpea": "Vigna unguiculata",
    "raspberry": "Rubus idaeus",
    "blueberry": "Vaccinium corymbosum",
    "avocado": "Persea americana",
    "coconut": "Cocos nucifera",
    "oil palm": "Elaeis guineensis",
    "tea": "Camellia sinensis",
    "hop": "Humulus lupulus",
    "rose": "Rosa spp.",
    "begonia": "Begonia spp.",
    "impatiens": "Impatiens walleriana",
    "chrysanthemum": "Chrysanthemum morifolium",
    "hydrangea": "Hydrangea macrophylla",
    "pine": "Pinus spp.",
    "fir": "Abies spp.",
    "oak": "Quercus spp.",
    "elm": "Ulmus spp.",
    "poplar": "Populus spp.",
    "rubber": "Hevea brasiliensis",
    "sorghum": "Sorghum bicolor",
    "barley": "Hordeum vulgare",
    "oat": "Avena sativa",
    "rye": "Secale cereale",
    "millet": "Setaria italica",
    "lentil": "Lens culinaris",
    "alfalfa": "Medicago sativa",
    "clover": "Trifolium spp.",
    "sugar beet": "Beta vulgaris",
    "beet": "Beta vulgaris",
    "spinach": "Spinacia oleracea",
    "celery": "Apium graveolens",
    "radish": "Raphanus sativus",
    "turnip": "Brassica rapa",
    "mustard": "Brassica juncea",
    "okra": "Abelmoschus esculentus",
    "ginger": "Zingiber officinale",
    "sesame": "Sesamum indicum",
    "castor": "Ricinus communis",
    "jatropha": "Jatropha curcas",
    "cacao": "Theobroma cacao",
    "coffee": "Coffea arabica",
    "vanilla": "Vanilla planifolia",
    "orchid": "Orchidaceae spp.",
    "carnation": "Dianthus caryophyllus",
    "petunia": "Petunia hybrida",
    "dahlia": "Dahlia pinnata",
    "lily": "Lilium spp.",
    "tulip": "Tulipa gesneriana",
    "poinsettia": "Euphorbia pulcherrima",
    "kale": "Brassica oleracea",
    "cauliflower": "Brassica oleracea",
    "broccoli": "Brassica oleracea",
    "pumpkin squash": "Cucurbita pepo",
}

# Common words that also have a colour / verb / material sense.  They are only
# accepted when a plant-context word is nearby (checked over the sentence).
AMBIGUOUS_COMMON = {
    "orange", "lime", "lemon", "rose", "rubber", "bean", "squash",
    "cherry", "apple", "tea", "corn", "pea", "hop", "pumpkin",
}
PLANT_CONTEXT_RX = re.compile(
    r"\b(?:plant|plants|leaf|leaves|fruit|fruits|flower|flowers|root|roots|"
    r"seed|seeds|seedling|seedlings|cultivar|cultivars|variety|varieties|cv|"
    r"tree|trees|bush|bushes|orchard|orchards|field|fields|crop|crops|host|"
    r"hosts|garden|greenhouse|greenhouses|plantation|plantations|species|"
    r"spp|grown|growing|production|yield|flesh|skin|peel|juice|planted|"
    r"nursery|nurseries|vineyard|vineyards|hedge|hedges|hedgerow|ornamental|"
    r"landrace|genotype|genotypes|accession|accessions)\b",
    re.I,
)
# "infecting apple", "detected in rose", "pathogen of citrus": a host object
# of a verb or preposition is a host claim even without a plant noun nearby.
HOST_OBJECT_RX = re.compile(
    r"\b(?:in|on|from|of|to|into|infecting|infected|infects|colonizing|"
    r"colonized|attacking|pathogen\s+of|host\s+of|susceptible)\s+$",
    re.I,
)
COLOR_ORANGE_RX = re.compile(
    r"(?:\b(?:yellow|red|deep|bright|dark|pale|light|green|golden)[\-\s]+orange\b"
    r"|\borange[\-\s]+(?:red|yellow|brown|colou?red|pigment|pigments|flesh)\b)",
    re.I,
)
CHERRY_TOMATO_RX = re.compile(r"\bcherry[\s\-]+(?:tomato|tomatoes|pepper|peppers)\b", re.I)
BEAN_SHAPE_RX = re.compile(r"\bbean[\s\-]+(?:shaped|like|forming)\b", re.I)
APPLE_OTHER_RX = re.compile(
    r"\b(?:custard|sugar|star|wood|pine|rose|cashew|thorn)[\s\-]+apple\b", re.I)
LIME_OTHER_RX = re.compile(
    r"\b(?:calcium|quick|slaked|hydrated|chloride|sulphate|sulfate)[\s\-]+lime\b|"
    r"\blime[\s\-]+(?:stone|kiln|wash|mortar)\b", re.I)
TEA_OTHER_RX = re.compile(r"\btea[\s\-]+(?:bag|bags|cup|cups|spoon|spoons|extract|extracts|polyphenol|polyphenols)\b", re.I)
# A host word directly naming a vector/pest ("brown citrus aphid", "tobacco
# whitefly") is an insect name, not a host-plant claim in that position.
VECTOR_NEXT_RX = re.compile(
    r"^[\s\-]*(?:[a-z]+[\s\-]+)?"
    r"(?:aphids?|whitefl(?:y|ies)|thrips|leafhoppers?|planthoppers?|psyllids?|"
    r"mites?|beetles?|weevils?|mealybugs?|nematodes?|flies|fly|moths?|bugs?)\b",
    re.I,
)
# Genus-level Latin patterns must not fire inside a longer binomial
# ("Rosa" inside "Hibiscus rosa-sinensis") or a hyphenated epithet.
GENUS_PREFIX_RX = re.compile(r"[A-Z][a-z]+\s+$")
# Common names that are also used for a different plant when prefixed.
PREFIX_BLOCK = {
    "cucumber": {"creeping", "wild", "bur", "squirting", "exploding", "african"},
    "peanut": {"pinto"},
    "melon": {"bitter", "musk"},
    "orange": {"mock"},
    "apple": {"custard", "sugar", "star", "wood"},
    "bean": {"vanilla", "cocoa", "cacao", "castor", "mung", "adzuki", "locust",
             "tonka", "winged", "coffee"},
    "pepper": {"black", "white", "pink", "long", "sichuan", "szechuan"},
    "potato": {"air"},
    "plum": {"japanese", "cherry"},
    "pear": {"japanese", "prickly"},
    "cherry": {"japanese", "sour"},
}
TOBACCO_PRODUCT_RX = re.compile(
    r"\btobacco[\s\-]+(?:products?|cigarettes?|smokeless|smoke|industry|"
    r"company|companies|market|consumption)\b", re.I)


NAME_WORD = r"[A-Za-z][A-Za-z\-]*"
VIRUS_TAIL_RX = re.compile(
    r"^[\s\-]*((?:" + NAME_WORD + r"[\s\-]+){0,7})"
    r"((?:[A-Za-z\-]+)?(?:viruses|viroids|satellites|virus|viroid|satellite))\b",
    re.I,
)
VIRUS_TAIL_BAD_WORDS = {
    "showing", "showed", "shows", "infected", "infecting", "detected", "causing",
    "having", "with", "of", "the", "a", "an", "in", "on", "and", "or", "by",
    "for", "from", "that", "which", "were", "was", "is", "are", "be", "been",
}
MOLECULE_NEXT_RX = re.compile(
    r"^\s*(?:[A-Za-z0-9\-']+\s+){0,2}"
    r"(?:element|transposon|gene|genes|promoter|protein|proteins|construct|"
    r"vector|vectors|sequence|sequences|genome|genomes|chromosome)\b", re.I)
EPITHET_NEXT_RX = re.compile(r"^\s+([a-z]{2,})\b")
PLANT_NOUNS = {
    "plant", "plants", "leaf", "leaves", "fruit", "fruits", "flower", "flowers",
    "root", "roots", "seed", "seeds", "seedling", "seedlings", "cultivar",
    "cultivars", "variety", "varieties", "tree", "trees", "field", "fields",
    "crop", "crops", "production", "sample", "samples", "tissue", "tissues",
    "line", "lines", "genotype", "genotypes", "accession", "accessions",
    "nursery", "nurseries", "orchard", "orchards", "greenhouse", "greenhouses",
}


def _looks_like_binomial(sentence: str, start: int, end: int) -> bool:
    """'Chrysanthemum indicum' is a Latin binomial, not the mapped crop."""
    if not sentence[start:start + 1].isupper():
        return False
    m = EPITHET_NEXT_RX.match(sentence[end:end + 40])
    return bool(m and m.group(1).lower() not in PLANT_NOUNS)


def _in_virus_name(masked: str, end: int) -> bool:
    """True when the host word starts an unrecognised virus name.

    The masked text keeps spelling variants of known names ("Potato leaf roll
    virus" for "Potato leafroll virus") visible; a name-like run of at most
    seven words ending in a virus/viroid head is treated as a virus name.
    Verb phrases ("plants showing virus symptoms") are not names.
    """
    m = VIRUS_TAIL_RX.match(masked[end:end + 110])
    if not m:
        return False
    reps = [w.lower() for w in re.findall(NAME_WORD, m.group(1))]
    head = m.group(2).lower()
    if head in ("virus", "viroid", "satellite") and not reps:
        return False
    if any(w in VIRUS_TAIL_BAD_WORDS for w in reps):
        return False
    return True


def _prefixed_with_other_plant(sentence: str, start: int, name: str) -> bool:
    blocked = PREFIX_BLOCK.get(name.lower())
    if not blocked:
        return False
    prev = re.search(r"([A-Za-z]+)[\s\-]+$", sentence[max(0, start - 24):start])
    return bool(prev and prev.group(1).lower() in blocked)

# Junk common names that the source tables also carry.
COMMON_STOPWORDS = {
    "from", "with", "and", "the", "of", "spp", "sp", "var", "cv", "blight",
    "disease", "virus", "viroid", "complex", "unknown", "none", "spp.",
}

# --------------------------------------------------------------------------- #
# Evidence lexicons
# --------------------------------------------------------------------------- #
# Field / natural-occurrence context.  "commercial" only counts together with a
# crop/field noun, so "commercial kit" does not make a field claim.  Symptom
# wording alone is NOT field context (the specification requires a field word
# next to it), otherwise every "showing symptoms" sentence becomes natural.
FIELD_RX = re.compile(
    r"\b(?:field|fields|field[\s\-]grown|field[\s\-]collected|field[\s\-]survey|"
    r"field[\s\-]experiments?|in\s+the\s+field|open[\s\-]field|"
    r"naturally\s+infect(?:ed|ion|ions)?|"
    r"natural\s+infect(?:ion|ions)|naturally\s+occurring|"
    r"survey(?:s|ed|ing)?|collected\s+from|samples?\s+from|"
    r"commercial\s+(?:fields?|orchards?|greenhouses?|crops?|plantings?|farms?|"
    r"growers?|production)|orchards?|epidemic|outbreak)\b",
    re.I,
)
# Detection / infection predicates used for the natural tier.
DETECT_RX = re.compile(
    r"\b(?:detected|detection|found|identified|infect(?:ed|s|ing|ion|ions)?|"
    r"occur(?:s|red|ring)?|presen(?:t|ce)|observed|confirmed|recorded)\b",
    re.I,
)
# Strict detection-only predicates (the specification's three verbs).
DETECTION_ONLY_RX = re.compile(r"\b(?:detected|found|identified)\b", re.I)
EXPERIMENTAL_RX = re.compile(
    r"\b(?:mechanically\s+inoculat\w*|mechanical\s+inoculat\w*|inoculat\w*|"
    r"agroinfiltrat\w*|agro-infiltrat\w*|infectious\s+clones?|protoplasts?|"
    r"sap\s+inoculat\w*|graft\s+inoculat\w*|biolistic\w*)\b"
    r"|\binfect(?:ed|s|ing)?\s+into\b",
    re.I,
)
# Negation / absence / resistance / comparison.  Resistance and tolerance are
# out of scope here (proxy M4); a sentence whose main claim is resistance or
# non-infection is rejected.
NEG_RX = re.compile(
    r"\b(?:not\s+detected|not\s+found|not\s+present|not\s+associated|"
    r"not\s+caused|not\s+infected|not\s+observed|not\s+tested|"
    r"did\s+not|does\s+not|do\s+not|was\s+not|were\s+not|is\s+not|are\s+not|"
    r"cannot|can\s+not|none|absence|absent|free\s+of|negative\s+for|"
    r"prevent(?:s|ed|ing|ion|ions)?|"
    r"no\s+(?:symptoms?|infection|virus|viruses|detection|evidence|signs?))\b"
    r"|\bno\b(?!\.)"
    r"|\bnegative\b(?!\s*[\-\u2013]|\s+(?:stranded|sense|strand|ssrna|dsrna))",
    re.I,
)
# Non-observational framing: functional-response experiments, not detection.
CONTEXT_RX = re.compile(
    r"\b(?:respons(?:e|es|ive|iveness)\s+to|respond(?:s|ed|ing)?\s+to)\b", re.I)
# Speculative / non-observational wording is not infection evidence.
SPECULATION_RX = re.compile(
    r"\b(?:probability\s+that|would\s+be\s+found|likely\s+to\s+be|"
    r"might\s+be\s+found|may\s+be\s+found|presumably|"
    r"found\s+that|found\s+to\s+exhibit)\b",
    re.I,
)
RESIST_RX = re.compile(
    r"\b(?:resistan\w*|toleran\w*|immun\w*|non[\s\-]?host|"
    r"susceptib\w*|sensitiv\w*|protect(?:s|ed|ing|ion|ions)?|"
    r"defen[cs]e|defend\w*|asymptomatic\s+carrier)\b",
    re.I,
)
COMPARE_RX = re.compile(
    r"\b(?:compared\s+(?:with|to)|whereas|unlike|in\s+contrast|similar\s+to|"
    r"related\s+to|closely\s+related|distinct\s+from|different\s+from|"
    r"divergent\s+from|phylogen\w*|sequence\s+(?:identity|similarity))\b",
    re.I,
)
CLAUSE_SPLIT_RX = re.compile(r";|\b(?:but|however|whereas|although)\b", re.I)
ABBREV_END_RX = re.compile(
    r"(?:\b(?:cv|spp|sp|var|subsp|ssp|vs|e\.g|i\.e|et\s+al|no|fig|figs|"
    r"approx|cf|etc|al|ca|prof|dr|inc|ltd)\.|\b[A-Z]\.)$",
    re.I,
)
SENT_SPLIT_RX = re.compile(r"(?<=[.!?])\s+")

# Low-value host claims that are still real species but almost never evidence
# of a virus-host relationship in an abstract.
BLOCKED_HOST_LATIN = {
    "Orchidaceae spp.",  # family-level, not a host species
}

# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def atomic_write(path: str, text: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="") as fh:
        fh.write(text)
    os.replace(tmp, path)


def atomic_write_json(path: str, obj) -> None:
    atomic_write(path, json.dumps(obj, ensure_ascii=False, indent=1) + "\n")


def norm_ws(text: str) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip()


def sentence_key(text: str) -> str:
    return norm_ws(text.lower())


def split_sentences(raw: str) -> list[str]:
    """Sentence split that does not cut after cv./spp./et al./single initials."""
    parts = SENT_SPLIT_RX.split(raw or "")
    out, buf = [], ""
    for part in parts:
        buf = (buf + " " + part).strip() if buf else part
        if ABBREV_END_RX.search(buf.strip()):
            continue  # keep accumulating
        out.append(buf.strip())
        buf = ""
    if buf.strip():
        out.append(buf.strip())
    return [s for s in out if s]


def split_clauses(sentence: str) -> list[tuple[int, int]]:
    """Character ranges of clauses; separators stay outside every range."""
    ranges, start = [], 0
    for m in CLAUSE_SPLIT_RX.finditer(sentence):
        if m.start() > start:
            ranges.append((start, m.start()))
        start = m.end()
    if start < len(sentence):
        ranges.append((start, len(sentence)))
    return ranges or [(0, len(sentence))]


def clause_index(ranges: list[tuple[int, int]], pos: int) -> int:
    for i, (a, b) in enumerate(ranges):
        if a <= pos < b:
            return i
    return -1


def span_gap(a0: int, a1: int, b0: int, b1: int) -> int:
    if a1 <= b0:
        return b0 - a1
    if b1 <= a0:
        return a0 - b1
    return 0


def load_reference():
    """Reuse src/tools/chemistry virus matcher (species map, aliases, phrase index)."""
    spec = importlib.util.spec_from_file_location("pv_harvest_ref", REF_HARVEST)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load reference matcher: {REF_HARVEST}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# --------------------------------------------------------------------------- #
# Host vocabulary
# --------------------------------------------------------------------------- #
COMMON_RX = re.compile(r"^[a-z][a-z\s\-]{1,40}$")


def _common_ok(name: str) -> bool:
    low = norm_ws(name).lower()
    if not low or not COMMON_RX.fullmatch(low):
        return False
    toks = low.split()
    if not toks or len(toks) > 3:
        return False
    if toks[-1] in COMMON_STOPWORDS or toks[0] in COMMON_STOPWORDS:
        return False
    if any(t in COMMON_STOPWORDS for t in toks):
        return False
    if any(ord(c) > 127 for c in low):
        return False
    return True


def _latin_ok(name: str) -> bool:
    text = norm_ws(name)
    if not text or any(ord(c) > 127 for c in text):
        return False
    if not re.match(r"^[A-Z][a-z]+(?:\s+[a-z][a-z\-]+)*", text):
        return False
    return len(text.split()) >= 2


def _latin_genus(latin: str) -> str:
    return latin.split()[0]


def build_host_vocab() -> tuple[dict, dict, dict]:
    """Return (common->latin map, latin->common map, source stats)."""
    pair_counts: Counter = Counter()
    sources = {
        "eppo_gallery": {"rows": 0, "host_triples": 0, "ascii_pairs": 0},
        "symptom_table": {"rows": 0, "host_pairs": 0, "ascii_pairs": 0},
    }

    with open(EPPO_JSON, encoding="utf-8") as fh:
        gallery = json.load(fh)
    for row in gallery:
        sources["eppo_gallery"]["rows"] += 1
        hosts = [norm_ws(x) for x in (row.get("hosts") or [])]
        latins = [norm_ws(x) for x in (row.get("hosts_latin") or [])]
        if not hosts or len(hosts) != len(latins):
            continue
        for common, latin in zip(hosts, latins):
            sources["eppo_gallery"]["host_triples"] += 1
            if _common_ok(common) and _latin_ok(latin):
                pair_counts[(latin, common.lower())] += 1
                sources["eppo_gallery"]["ascii_pairs"] += 1

    with open(SYMPTOM_JSON, encoding="utf-8") as fh:
        symptom = json.load(fh)
    for row in symptom:
        sources["symptom_table"]["rows"] += 1
        latins = [norm_ws(x) for x in re.split(r";", row.get("host_latin") or "")]
        commons = [norm_ws(x) for x in re.split(r";", row.get("host_cn") or "")]
        latins = [x for x in latins if x]
        commons = [x for x in commons if x]
        if not latins or len(latins) != len(commons):
            continue
        for common, latin in zip(commons, latins):
            sources["symptom_table"]["host_pairs"] += 1
            if _common_ok(common) and _latin_ok(latin):
                pair_counts[(latin, common.lower())] += 1
                sources["symptom_table"]["ascii_pairs"] += 1

    for common, latin in CROP_MAP.items():
        if _common_ok(common) and _latin_ok(latin):
            pair_counts[(latin, common)] += 1

    # Most frequent spelling of the same Latin name (double spaces etc.).
    latin_display: dict[str, Counter] = defaultdict(Counter)
    for (latin, common), n in pair_counts.items():
        latin_display[norm_ws(latin)][latin] += n
    canonical_latin = {k: v.most_common(1)[0][0] for k, v in latin_display.items()}

    common2latin: dict[str, Counter] = defaultdict(Counter)
    for (latin, common), n in pair_counts.items():
        common2latin[common][canonical_latin[latin]] += n

    # One Latin name per common word: frequency wins, species beats genus on ties.
    cmap: dict[str, str] = {}
    ambiguous: dict[str, list] = {}
    for common in sorted(common2latin):
        ranked = common2latin[common].most_common()
        if len(ranked) > 1 and ranked[0][1] == ranked[1][1]:
            ranked.sort(key=lambda kv: (kv[1], 0 if "spp." not in kv[0] else -1),
                        reverse=True)
        cmap[common] = ranked[0][0]
        if len(ranked) > 1:
            ambiguous[common] = [
                {"latin": latin, "count": n} for latin, n in ranked[:4]
            ]

    # Latin -> canonical English common name (most frequent).
    latin2common: dict[str, str] = {}
    latin_common_counts: dict[str, Counter] = defaultdict(Counter)
    for (latin, common), n in pair_counts.items():
        latin_common_counts[canonical_latin[latin]][common] += n
    for latin, counts in latin_common_counts.items():
        latin2common[latin] = counts.most_common(1)[0][0]

    stats = {
        "sources": sources,
        "crop_map_entries": len(CROP_MAP),
        "latin_names": len(canonical_latin),
        "common_names": len(cmap),
        "ambiguous_common": {k: v for k, v in sorted(ambiguous.items())},
    }
    return cmap, latin2common, stats


def _token_variants(tok: str) -> set[str]:
    """Token plus its singular forms, so plural host names hit the bucket."""
    out = {tok}
    if len(tok) > 3 and tok.endswith("s"):
        out.add(tok[:-1])
        if len(tok) > 4 and tok.endswith("es"):
            out.add(tok[:-2])
    return out


def _bucket_keys(low: str) -> list[str]:
    toks = [t for t in low.split() if t]
    if not toks:
        return []
    return sorted(_token_variants(toks[0]))


def match_hosts(text_low: str, text_tokens: set[str], index: dict,
                ref) -> list[tuple[dict, int, str]]:
    """match_index over a plural-aware host bucket index."""
    tokens: set[str] = set()
    for tok in text_tokens:
        tokens |= _token_variants(tok)
    return ref.match_index(text_low, tokens, index)


def _common_phrase_regex(low: str) -> str:
    """Word-bounded common-name phrase with an optional plural on the last word."""
    toks = [t for t in low.split() if t]
    if not toks:
        return ""
    body = r"\s+".join(re.escape(t) for t in toks[:-1])
    last = re.escape(toks[-1]) + r"(?:s|es)?"
    body = (body + r"\s+" + last) if body else last
    return r"(?<![0-9a-z])" + body + r"(?![0-9a-z])"


def build_host_index(cmap: dict, latin2common: dict, ref):
    """Phrase index over Latin binomials and English common names.

    Entry key is the Latin name, so two spellings of the same host collapse to
    one claim; the matched surface is kept for diagnostics.
    """
    index: dict[str, list] = defaultdict(list)
    seen: set[str] = set()

    def add(pattern: str, latin: str, source: str, common: str,
            plural: bool = False) -> bool:
        low = ref.lowkey(pattern)
        if not low or len(low) < 3 or low in seen:
            return False
        seen.add(low)
        entry = {
            "key": latin,
            "name": latin,
            "host_common": common or None,
            "source": source,
            "matched": pattern,
        }
        if source == "latin_genus":
            entry["genus"] = True
        rx_text = _common_phrase_regex(low) if plural else ref._phrase_regex(low)
        rx = re.compile(rx_text)
        for bucket in _bucket_keys(low):
            index[bucket].append((rx, entry))
        return True

    n_latin = n_genus = n_common = 0
    for latin in sorted(latin2common):
        if latin in BLOCKED_HOST_LATIN:
            continue
        common = latin2common.get(latin) or ""
        if add(latin, latin, "latin_binomial", common):
            n_latin += 1
        if " spp." in latin:
            genus = _latin_genus(latin)
            if add(genus, latin, "latin_genus", common):
                n_genus += 1
    for common in sorted(cmap):
        latin = cmap[common]
        if latin in BLOCKED_HOST_LATIN:
            continue
        if add(common, latin, "common_name", common, plural=True):
            n_common += 1

    stats = {
        "latin_patterns": n_latin,
        "genus_patterns": n_genus,
        "common_patterns": n_common,
        "patterns_total": len(seen),
    }
    return index, stats


# --------------------------------------------------------------------------- #
# Host claim post-processing
# --------------------------------------------------------------------------- #
def _span_allowed(sentence: str, masked: str, name: str, start: int, end: int,
                  genus: bool = False, source: str = "") -> bool:
    """Reject colour/verb/vector senses and genus matches inside a binomial.

    ``masked`` is the sentence with every recognised virus mention blanked;
    the unrecognised-name guard must run on it, otherwise a valid host in
    front of a recognised virus name ("tomato plants infected with CMV")
    would be rejected.
    """
    if genus:
        before = sentence[max(0, start - 24):start]
        after = sentence[end:end + 2]
        if GENUS_PREFIX_RX.search(before) or after.startswith("-"):
            return False
    # "citrus aphid" / "tobacco whitefly": the word names the vector.
    if VECTOR_NEXT_RX.search(sentence[end:end + 30]):
        return False
    if _prefixed_with_other_plant(sentence, start, name):
        return False
    if _in_virus_name(masked, end):
        return False
    # A common word that heads a Latin binomial ("Chrysanthemum indicum") is
    # the genus of another species, not the mapped crop.
    if source == "common_name" and _looks_like_binomial(sentence, start, end):
        return False
    # "maize Ds element", "tomato DCL2 gene": a molecular entity, not a host.
    if MOLECULE_NEXT_RX.match(masked[end:end + 60]):
        return False
    low = name.lower()
    if low == "tobacco" and TOBACCO_PRODUCT_RX.search(sentence[end:end + 60]):
        return False
    if low not in AMBIGUOUS_COMMON:
        return True
    surface = sentence[start:end].lower()
    window = sentence[max(0, start - 45):min(len(sentence), end + 45)]
    if low == "orange" and COLOR_ORANGE_RX.search(window):
        return False
    if low == "cherry" and CHERRY_TOMATO_RX.search(
            sentence[max(0, start):min(len(sentence), end + 20)]):
        return False
    if low == "bean" and BEAN_SHAPE_RX.search(window):
        return False
    if low == "apple" and APPLE_OTHER_RX.search(window):
        return False
    if low == "lime" and LIME_OTHER_RX.search(window):
        return False
    if low == "tea" and TEA_OTHER_RX.search(window):
        return False
    # Generic plant-context requirement for the remaining ambiguous words.
    if PLANT_CONTEXT_RX.search(window):
        return True
    return bool(HOST_OBJECT_RX.search(sentence[max(0, start - 28):start]))


def claims_from_hits(sentence: str, masked: str, hits: list, ref) -> list[dict]:
    """Deduplicate overlapping host patterns, longest match wins."""
    ordered = sorted(hits, key=lambda h: (h[1], -(h[1] + len(h[2]))), )
    kept: list[dict] = []
    for entry, pos, surface in ordered:
        end = pos + len(surface)
        if any(pos < k["end"] and end > k["start"] for k in kept):
            continue
        if not _span_allowed(sentence, masked, entry["matched"], pos, end,
                             bool(entry.get("genus")),
                             str(entry.get("source") or "")):
            continue
        kept.append({
            "latin": entry["name"],
            "common": entry.get("host_common"),
            "start": pos,
            "end": end,
            "surface": surface,
        })
    kept.sort(key=lambda k: (k["start"], k["end"]))
    return kept


def mention_span(entry: dict, pos: int, surface: str) -> dict:
    return {
        "virus": entry["name"],
        "start": pos,
        "end": pos + len(surface),
        "surface": surface,
    }


# --------------------------------------------------------------------------- #
# Evidence classification
# --------------------------------------------------------------------------- #
def classify_clause(text: str) -> str | None:
    """Return one of the three evidence classes, or None (unclassifiable)."""
    # Inoculation is checked first: a sentence that describes an inoculation
    # must never be published as a natural infection.
    if EXPERIMENTAL_RX.search(text):
        return "experimental_inoculation"
    if FIELD_RX.search(text) and DETECT_RX.search(text):
        return "natural_infection"
    if DETECTION_ONLY_RX.search(text):
        return "detection_only"
    return None


def rejection_reason(text: str) -> str | None:
    if NEG_RX.search(text):
        return "negation"
    if RESIST_RX.search(text):
        return "resistance"
    if COMPARE_RX.search(text):
        return "comparison"
    if SPECULATION_RX.search(text):
        return "speculation"
    if CONTEXT_RX.search(text):
        return "context"
    return None


# --------------------------------------------------------------------------- #
# Virus matcher wrapper
# --------------------------------------------------------------------------- #
ACRONYM_STOP = {"of", "the", "and", "in", "on", "for", "with", "a", "an"}


def _letters(text: str) -> str:
    return re.sub(r"[^a-z]", "", (text or "").lower())


def _is_subsequence(short: str, long: str) -> bool:
    i = 0
    for ch in long:
        if i < len(short) and short[i] == ch:
            i += 1
    return i == len(short)


def naive_acronym(name: str) -> str:
    """Initial-letters acronym of a virus species name ("CMV", "TYLCV")."""
    text = re.sub(r"\([^)]*\)", "", name or "").replace("-", " ")
    toks = [t for t in re.findall(r"[A-Za-z]+", text)
            if t.lower() not in ACRONYM_STOP]
    if len(toks) >= 2 and re.fullmatch(r"[A-Z]{2,4}", toks[-1]):
        toks = toks[:-1]  # strain suffix such as "-PAV"
    return "".join(t[0] for t in toks).lower() if toks else ""


class VirusMatcher(object):
    """Species-name matcher with controlled abbreviation resolution.

    The shared mined alias index contains two kinds of hazard for this layer:
    long "name" aliases that attach a new/synonym name to the wrong species
    (e.g. a tentative begomovirus name resolving to Hibiscus vein enation
    virus), and acronyms that expand to several species (BYDV = Barley yellow
    dwarf virus and Bean yellow disorder virus).  Rules:

      * multi-word aliases are dropped (species + ICTV spellings already cover
        real names);
      * an acronym with one naive expansion is kept only when the alias index
        agrees with that expansion;
      * an acronym with several expansions is accepted only when exactly one
        candidate's full name occurs in the same paper; otherwise dropped;
      * acronyms with no naive expansion keep the index mapping (custom
        abbreviations such as ToMV / PepMV cannot be rebuilt from initials).
    """

    def __init__(self, ref):
        self.ref = ref
        self.species = ref.load_species(FULL_INFO)
        alias_all, self.alias_keys = ref.load_alias_index(
            VIRUS_ALIASES, self.species)
        self.alias2gid = {k: v for k, v in alias_all.items()
                          if ref._alias_usable(k) == "abbr"}
        (self.index, self.n_species_patterns,
         self.n_alias_patterns, self.n_patterns) = ref.build_virus_index(
            self.species, self.alias2gid)
        self.name2gid = {ref.lowkey(info["name"]): gid
                         for gid, info in self.species.groups.items()}
        self.gid_name = {gid: info["name"]
                         for gid, info in self.species.groups.items()}
        self.cand: dict[str, set] = defaultdict(set)
        for gid, info in self.species.groups.items():
            acr = naive_acronym(info["name"])
            if acr:
                self.cand[acr].add(gid)
        self._rx: dict[int, re.Pattern] = {}
        self.alias_stats: Counter = Counter()
        # Filled by main(): host common/genus words, used to reject a species
        # name that is only the suffix of a longer novel virus name
        # ("eggplant yellow mosaic virus" must not yield "Yellow mosaic virus").
        self.host_words: set[str] = set()

    def _abbrev_plausible(self, key: str, gid: int) -> bool:
        """The alias letters must occur in order in one of the species names."""
        letters = _letters(key)
        if not letters:
            return False
        info = self.species.groups.get(gid)
        if not info:
            return False
        return any(_is_subsequence(letters, _letters(n)) for n in info["names"])

    def _species_rx(self, gid: int) -> re.Pattern:
        rx = self._rx.get(gid)
        if rx is None:
            name = self.gid_name[gid]
            rx = re.compile(self.ref._phrase_regex(self.ref.lowkey(name)), re.I)
            self._rx[gid] = rx
        return rx

    def _host_prefixed(self, sentence: str, start: int) -> bool:
        """True when the match is the tail of a '<host> ... virus' name."""
        m = re.search(r"([A-Za-z][A-Za-z\-]*)\s+$", sentence[:start])
        if not m:
            return False
        return m.group(1).lower() in self.host_words

    def matches(self, sentence: str, paper_text: str) -> list[dict]:
        low = sentence.lower()
        tokens = set(self.ref.TOKEN_RE.findall(low))
        hits = self.ref.match_index(low, tokens, self.index)
        out: list[dict] = []
        for entry, pos, surface in hits:
            if self.host_words and self._host_prefixed(sentence, pos):
                self.alias_stats["host_prefixed_name_dropped"] += 1
                continue
            if entry.get("source") != "alias":
                out.append(mention_span(entry, pos, surface))
                continue
            gid = self.name2gid.get(self.ref.lowkey(entry["name"]))
            candidates = self.cand.get(surface.lower(), set())
            if gid is None:
                continue
            if not candidates:
                if self._abbrev_plausible(surface, gid):
                    self.alias_stats["zero_candidate_kept"] += 1
                    out.append(mention_span(entry, pos, surface))
                else:
                    self.alias_stats["implausible_alias_dropped"] += 1
                continue
            if len(candidates) == 1:
                if next(iter(candidates)) == gid and \
                        self._abbrev_plausible(surface, gid):
                    out.append(mention_span(entry, pos, surface))
                else:
                    self.alias_stats["single_candidate_mismatch_dropped"] += 1
                continue
            present = [g for g in candidates
                       if self._abbrev_plausible(surface, g)
                       and self._species_rx(g).search(paper_text)]
            if len(present) == 1:
                self.alias_stats["multi_candidate_resolved"] += 1
                resolved = dict(entry)
                resolved["name"] = self.gid_name[present[0]]
                out.append(mention_span(resolved, pos, surface))
            else:
                self.alias_stats["multi_candidate_dropped"] += 1
        # one mention per species (a spelled-out name plus its abbreviation).
        best: dict[str, dict] = {}
        for m in out:
            cur = best.get(m["virus"])
            if cur is None or m["start"] < cur["start"]:
                best[m["virus"]] = m
        return sorted(best.values(), key=lambda m: (m["start"], m["end"]))


# --------------------------------------------------------------------------- #
# Corpus
# --------------------------------------------------------------------------- #
def load_papers(max_papers: int | None = None) -> list[dict]:
    with open(PAPERS_JSON, encoding="utf-8") as fh:
        doc = json.load(fh)
    papers = doc.get("papers") or []
    if max_papers:
        papers = papers[:max_papers]
    out = []
    for rec in papers:
        if not isinstance(rec, dict):
            continue
        title = norm_ws(rec.get("title"))
        abstract = norm_ws(rec.get("abstract"))
        out.append({
            "pmid": str(rec.get("pmid") or "").strip(),
            "doi": str(rec.get("doi") or "").strip(),
            "title": title,
            "abstract": abstract,
        })
    return out


def paper_sentences(paper: dict) -> list[tuple[str, str]]:
    """(sentence, source_kind) pairs; title first, then abstract."""
    out = []
    seen = set()
    for kind, text in (("title", paper["title"]), ("abstract", paper["abstract"])):
        if not text:
            continue
        for sent in split_sentences(text):
            key = sentence_key(sent)
            if not key or key in seen:
                continue
            seen.add(key)
            out.append((sent, kind))
    return out


# --------------------------------------------------------------------------- #
# Scan
# --------------------------------------------------------------------------- #
DEBUG_SAMPLES: dict[str, list[str]] = defaultdict(list)


def _dbg(category: str, sentence: str, limit: int = 4) -> None:
    if len(DEBUG_SAMPLES[category]) < limit:
        DEBUG_SAMPLES[category].append(norm_ws(sentence)[:420])


def scan(papers: list[dict], vm: VirusMatcher, h_index: dict, ref,
         stats: Counter, reject: Counter) -> list[dict]:
    edges: list[dict] = []
    seen_edge: set[str] = set()

    for paper in papers:
        stats["papers_scanned"] += 1
        paper_text = (paper["title"] + " " + paper["abstract"]).strip()
        for sentence, source_kind in paper_sentences(paper):
            stats["sentences_scanned"] += 1
            mentions = vm.matches(sentence, paper_text)
            if not mentions:
                continue
            stats["sentences_with_virus"] += 1

            # G1: blank every virus mention before looking for a host claim.
            chars = list(sentence)
            for m in mentions:
                for i in range(max(0, m["start"]), min(len(chars), m["end"])):
                    chars[i] = " "
            masked = "".join(chars)
            low = masked.lower()
            tokens = set(ref.TOKEN_RE.findall(low))
            raw_host_hits = match_hosts(low, tokens, h_index, ref)
            if not raw_host_hits:
                # Did a host word exist only inside a virus name?
                raw_low = sentence.lower()
                raw_tokens = set(ref.TOKEN_RE.findall(raw_low))
                if match_hosts(raw_low, raw_tokens, h_index, ref):
                    reject["masking"] += 1
                    _dbg("masking", sentence)
                continue

            claims = claims_from_hits(sentence, masked, raw_host_hits, ref)
            if not claims:
                reject["host_context_guard"] += 1
                _dbg("host_context_guard", sentence)
                continue
            stats["sentences_with_virus_and_host"] += 1

            # Attribution: clause-local, mutually nearest within 80 chars.
            clauses = split_clauses(sentence)
            pairs = []
            for claim in claims:
                ci = clause_index(clauses, claim["start"])
                if ci < 0:
                    continue
                for mention in mentions:
                    if clause_index(clauses, mention["start"]) != ci:
                        continue
                    gap = span_gap(claim["start"], claim["end"],
                                   mention["start"], mention["end"])
                    if gap <= NEAREST_CHARS:
                        pairs.append((claim, mention, gap))
            if not pairs:
                reject["attribution"] += 1
                _dbg("attribution", sentence)
                continue

            multi = (len(claims) > 1 or len(mentions) > 1)
            if multi:
                # Mutual nearest only: a pair survives when each side is the
                # other's closest partner inside the same clause.
                by_claim: dict[int, tuple] = {}
                by_virus: dict[int, tuple] = {}
                for idx, (claim, mention, gap) in enumerate(pairs):
                    ckey = (claim["start"], claim["end"])
                    vkey = (mention["start"], mention["end"])
                    if ckey not in by_claim or gap < by_claim[ckey][2]:
                        by_claim[ckey] = (claim, mention, gap, idx)
                    if vkey not in by_virus or gap < by_virus[vkey][2]:
                        by_virus[vkey] = (claim, mention, gap, idx)
                keep_idx = set()
                for claim, mention, gap, idx in by_claim.values():
                    vkey = (mention["start"], mention["end"])
                    ckey = (claim["start"], claim["end"])
                    if by_virus.get(vkey) and by_virus[vkey][0] is claim \
                            and by_virus[vkey][2] == gap:
                        keep_idx.add(idx)
                    elif by_virus.get(vkey) and \
                            (by_virus[vkey][0]["start"], by_virus[vkey][0]["end"]) == ckey:
                        keep_idx.add(idx)
                pairs = [p for i, p in enumerate(pairs) if i in keep_idx]
                if not pairs:
                    reject["attribution"] += 1
                    _dbg("attribution", sentence)
                    continue
                attribution = "shared_sentence"
                evidence_status = "candidate"
            else:
                attribution = "supported"
                evidence_status = "supported"

            emitted_for_sentence = 0
            for claim, mention, gap in pairs:
                ci = clause_index(clauses, claim["start"])
                a, b = clauses[ci]
                clause_text = sentence[a:b]
                reason = rejection_reason(clause_text)
                if reason:
                    reject[reason] += 1
                    _dbg(reason, sentence)
                    continue
                evidence_class = classify_clause(clause_text)
                if evidence_class is None:
                    reject["no_class"] += 1
                    _dbg("no_class", sentence)
                    continue

                key = "|".join((
                    mention["virus"].lower(), claim["latin"].lower(),
                    sentence_key(sentence), paper["doi"].lower(), paper["pmid"],
                ))
                if key in seen_edge:
                    continue
                seen_edge.add(key)
                edge_id = "HLIT-" + hashlib.sha1(key.encode("utf-8")).hexdigest()[:12]
                stats["hits"] += 1
                stats["class:" + evidence_class] += 1
                stats["attr:" + attribution] += 1
                emitted_for_sentence += 1
                edges.append({
                    "edge_id": edge_id,
                    "virus": mention["virus"],
                    "host_latin": claim["latin"],
                    "host_common": claim["common"],
                    "evidence_class": evidence_class,
                    "evidence_status": evidence_status,
                    "attribution": attribution,
                    "sentence": sentence,
                    "doi": paper["doi"],
                    "pmid": paper["pmid"],
                    "source_kind": source_kind,
                    "_year": 0,
                    "_gap": gap,
                })
            if emitted_for_sentence:
                stats["sentences_with_hit"] += 1

    return edges


# --------------------------------------------------------------------------- #
# Association layer overlap (report only; never merged)
# --------------------------------------------------------------------------- #
def association_overlap(edges: list[dict], vm: VirusMatcher, ref) -> dict:
    if not os.path.exists(ASSOCIATIONS):
        return {"available": False}
    with open(ASSOCIATIONS, encoding="utf-8") as fh:
        doc = json.load(fh)
    pairs = doc.get("pairs") or []
    assoc: set[tuple[str, str]] = set()
    unresolved = 0
    for row in pairs:
        if not isinstance(row, list) or len(row) < 2:
            continue
        virus, host = str(row[0]), str(row[1])
        resolved = ref.resolve_virus(virus, vm.species, vm.alias2gid)
        if not resolved:
            unresolved += 1
            continue
        assoc.add((resolved.lower(), norm_ws(host).lower()))

    ours = {(e["virus"].lower(), e["host_latin"].lower()) for e in edges}
    overlap = ours & assoc
    edge_hit = sum(1 for e in edges
                   if (e["virus"].lower(), e["host_latin"].lower()) in assoc)
    return {
        "available": True,
        "association_pairs_total": len(pairs),
        "association_pairs_resolved": len(assoc),
        "association_pairs_unresolved": unresolved,
        "our_pairs_distinct": len(ours),
        "overlap_pairs": len(overlap),
        "overlap_pair_ratio": round(len(overlap) / len(ours), 4) if ours else 0.0,
        "our_edges_covered_by_associations": edge_hit,
        "our_edges_covered_ratio": round(edge_hit / len(edges), 4) if edges else 0.0,
        "note": ("coverage estimate only; the GenBank association layer is an "
                 "independent stratum and is not merged into these edges"),
    }


# --------------------------------------------------------------------------- #
# Audit
# --------------------------------------------------------------------------- #
def sample_audit(edges: list[dict]) -> list[dict]:
    rng = random.Random(AUDIT_SEED)
    if len(edges) <= AUDIT_N:
        idxs = list(range(len(edges)))
    else:
        idxs = sorted(rng.sample(range(len(edges)), AUDIT_N))
    return [edges[i] for i in idxs]


def load_audit_labels(edge_ids: list[str]) -> dict | None:
    if not os.path.exists(OUT_AUDIT_SAMPLE):
        return None
    try:
        with open(OUT_AUDIT_SAMPLE, encoding="utf-8") as fh:
            doc = json.load(fh)
    except (OSError, ValueError):
        return None
    labels = doc.get("labels") or []
    if len(labels) < len(edge_ids):
        return None
    got = [str(x.get("edge_id")) for x in labels]
    if got != edge_ids:
        return None
    return doc


def audit_precision(labels: list[dict]) -> dict:
    n = len(labels)
    counts = Counter(str(x.get("label", "")).lower() for x in labels)
    true_n = counts.get("true", 0)
    weak_n = counts.get("weak", 0)
    wrong_n = counts.get("wrong", 0)
    return {
        "seed": AUDIT_SEED,
        "n": n,
        "true": true_n,
        "weak": weak_n,
        "wrong": wrong_n,
        "precision": round(true_n / n, 4) if n else None,
        "precision_including_weak": round((true_n + weak_n) / n, 4) if n else None,
        "gate": 0.80,
        "passed": (true_n / n) >= 0.80 if n else False,
    }


def write_audit_tsv(labels: list[dict]) -> None:
    head = ["n", "edge_id", "label", "virus", "host_latin", "host_common",
            "evidence_class", "evidence_status", "attribution", "pmid", "doi",
            "sentence", "note"]
    lines = ["\t".join(head)]
    for i, row in enumerate(labels, 1):
        vals = [
            str(i), str(row.get("edge_id", "")), str(row.get("label", "")),
            str(row.get("virus", "")), str(row.get("host_latin", "")),
            str(row.get("host_common") or ""), str(row.get("evidence_class", "")),
            str(row.get("evidence_status", "")), str(row.get("attribution", "")),
            str(row.get("pmid", "")), str(row.get("doi", "")),
            str(row.get("sentence", "")).replace("\t", " ").replace("\n", " "),
            str(row.get("note", "")).replace("\t", " ").replace("\n", " "),
        ]
        lines.append("\t".join(vals))
    atomic_write(OUT_AUDIT_TSV, "\n".join(lines) + "\n")


def edge_sort_key(edge: dict) -> tuple:
    order = {"natural_infection": 0, "experimental_inoculation": 1,
             "detection_only": 2}
    return (order.get(edge["evidence_class"], 9), edge["virus"].lower(),
            edge["host_latin"].lower(), edge["pmid"], edge["edge_id"])


# --------------------------------------------------------------------------- #
# Main
# --------------------------------------------------------------------------- #
def main(argv: list[str] | None = None) -> int:
    t0 = time.time()
    ap = argparse.ArgumentParser()
    ap.add_argument("--max-papers", type=int, default=None)
    ap.add_argument("--sample-only", action="store_true")
    ap.add_argument("--debug", action="store_true")
    args = ap.parse_args(argv)

    if args.sample_only:
        with open(OUT_JSON, encoding="utf-8") as fh:
            doc = json.load(fh)
        edges = doc.get("edges") or []
        sample = sample_audit(edges)
        rows = [{
            "edge_id": e["edge_id"], "virus": e["virus"],
            "host_latin": e["host_latin"], "host_common": e["host_common"],
            "evidence_class": e["evidence_class"],
            "evidence_status": e["evidence_status"],
            "attribution": e["attribution"], "pmid": e["pmid"],
            "doi": e["doi"], "source_kind": e["source_kind"],
            "sentence": e["sentence"],
        } for e in sample]
        atomic_write_json(OUT_AUDIT_SAMPLE, {
            "seed": AUDIT_SEED, "n": len(rows), "labels": rows})
        print(f"wrote {OUT_AUDIT_SAMPLE} ({len(rows)} edges)")
        return 0

    ref = load_reference()
    cmap, latin2common, vocab_stats = build_host_vocab()
    h_index, host_index_stats = build_host_index(cmap, latin2common, ref)
    vm = VirusMatcher(ref)
    vm.host_words = set(cmap) | {
        _latin_genus(latin) for latin in latin2common if " spp." in latin}

    papers = load_papers(args.max_papers)
    stats: Counter = Counter()
    reject: Counter = Counter()
    edges = scan(papers, vm, h_index, ref, stats, reject)
    edges.sort(key=edge_sort_key)

    audit = None
    audit_doc = load_audit_labels([e["edge_id"] for e in sample_audit(edges)])
    if audit_doc:
        labels = audit_doc.get("labels") or []
        only = [x for x in labels if str(x.get("label", "")).lower()
                in ("true", "weak", "wrong")]
        if len(only) == len(labels):
            audit = audit_precision(labels)
            write_audit_tsv(labels)

    by_class = {
        "natural_infection": stats["class:natural_infection"],
        "experimental_inoculation": stats["class:experimental_inoculation"],
        "detection_only": stats["class:detection_only"],
    }
    stat_doc = {
        "papers_scanned": stats["papers_scanned"],
        "sentences_scanned": stats["sentences_scanned"],
        "sentences_with_virus": stats["sentences_with_virus"],
        "sentences_with_virus_and_host": stats["sentences_with_virus_and_host"],
        "hits": len(edges),
        "by_evidence_class": by_class,
        "by_attribution": {
            "supported": stats["attr:supported"],
            "shared_sentence": stats["attr:shared_sentence"],
        },
        "rejected_negation": reject["negation"] + reject["resistance"]
        + reject["comparison"],
        "rejected_negation_detail": {
            "negation": reject["negation"],
            "resistance": reject["resistance"],
            "comparison": reject["comparison"],
        },
        "rejected_masking": reject["masking"],
        "rejected_attribution": reject["attribution"],
        "rejected_no_evidence_class": reject["no_class"],
        "rejected_host_context_guard": reject["host_context_guard"],
        "rejected_speculation": reject["speculation"],
        "rejected_functional_context": reject["context"],
        "viruses": len({e["virus"] for e in edges}),
        "hosts_latin": len({e["host_latin"] for e in edges}),
        "hosts_common": len({e["host_common"] for e in edges
                             if e["host_common"]}),
        "self_audit_precision": audit["precision"] if audit else None,
    }

    overlap = association_overlap(edges, vm, ref)

    provenance = {
        "schema_version": SCHEMA_VERSION,
        "host_vocabulary": {
            "sources": vocab_stats["sources"],
            "crop_map_entries": vocab_stats["crop_map_entries"],
            "latin_names": vocab_stats["latin_names"],
            "common_names": vocab_stats["common_names"],
            "patterns": host_index_stats,
            "common_to_latin": dict(sorted(cmap.items())),
            "latin_to_common": dict(sorted(latin2common.items())),
            "ambiguous_common": vocab_stats["ambiguous_common"],
            "matching": (
                "Latin binomials are matched as word-bounded phrases; entries "
                "ending in 'spp.' also match the bare genus (e.g. Citrus). "
                "English common names are matched as word-bounded phrases and "
                "mapped to one Latin name by source frequency. Overlapping "
                "matches keep the longest span (sweet potato beats potato). "
                "Ambiguous common words (colour/verb/material senses) require "
                "a plant-context word within 45 characters."
            ),
        },
        "virus_matcher": {
            "reference": "src/tools/chemistry/harvest_compound_papers.py",
            "species_groups": len(vm.species.groups),
            "species_name_patterns": vm.n_species_patterns,
            "alias_patterns": vm.n_alias_patterns,
            "patterns_total": vm.n_patterns,
            "rules": ("NCBI/ICTV species spellings plus controlled single-token "
                      "abbreviations (multi-word mined aliases dropped). An "
                      "acronym expanding to several species is accepted only "
                      "when exactly one candidate's full name occurs in the "
                      "same paper; otherwise the alias hit is dropped."),
            "alias_resolution": dict(sorted(vm.alias_stats.items())),
        },
        "evidence_definitions": {
            "natural_infection": (
                "同一从句含田间语境词（field/field-grown/naturally infected/"
                "naturally occurring/survey/collected from/samples from/"
                "commercial+作物/orchard/epidemic/outbreak）且含检出或感染谓词"
                "（detected/found/infected/infects/occurs/identified 等）。"),
            "experimental_inoculation": (
                "同一从句含接种线索：mechanical(ly) inoculat*/inoculated/"
                "inoculation/agroinfiltrat*/infectious clone/protoplast/"
                "sap 或 graft inoculation。接种优先于田间判定，避免把人工接种"
                "误报成自然感染。"),
            "detection_only": (
                "同一从句仅含 detected/found/identified，且无田间语境词、无接种"
                "线索。"),
        },
        "rejection_rules": {
            "negation": ("no/not/negative/absence/absent/free of/did not/"
                         "was not/none/not detected 等否定语境。"),
            "resistance": ("resistan*/toleran*/immun*/non-host/susceptib* 等"
                           "抗性或不感染语义（抗性条目属代理 M4，不并入本层）。"),
            "comparison": ("compared with/to、whereas、unlike、in contrast、"
                           "similar to、related to、phylogenetic、sequence "
                           "identity 等比较/系统发育语境。"),
            "masking": ("宿主词只出现在病毒名内部（先用全部病毒名 mention 遮挡，"
                        "再找宿主；G1 规则）。"),
            "clause": ("宿主与病毒分属不同从句（; / but / however / whereas / "
                       "although 分隔）时不输出。"),
            "attribution": ("宿主与病毒跨度超过 80 字符，或在一句多实体时不是"
                            "彼此最近邻，不输出。"),
            "no_evidence_class": ("有病毒名与独立宿主词，但三类证据线索均不出现。"),
        },
        "attribution": {
            "supported": "句中只有一个病毒和一个宿主，且距离 ≤ 80 字符。",
            "shared_sentence": ("句中存在多个病毒或宿主；仅保留互为最近邻"
                                "（≤80 字符）的配对，标为 candidate。"),
            "nearest_chars": NEAREST_CHARS,
        },
        "sentence_split": (
            "在 . ! ? 后切句，但不在 cv./spp./sp./var./subsp./et al./单个"
            "大写首字母后切断；标题与摘要分别切句。"),
        "source_kind": ("title = 标题句；abstract = 摘要句。两者都保留原句，"
                        "不截断。"),
        "independent_layer": (
            "src/web/site/association/associations.json（15,197 对 GenBank 关联）"
            "仅用于覆盖率报告，不参与抽取、不与本层合并。"),
    }

    doc = {
        "generated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "sources": {
            "corpus": "src/knowledge/literature_tracker/data/papers.json",
            "corpus_records": len(papers),
            "host_vocabulary": [
                "data/site/eppo_gallery.json hosts/hosts_latin",
                "data/site/symptom_table.json host_latin/host_cn",
                "built-in crop map (see provenance.host_vocabulary.crop_map_entries)",
            ],
            "virus_names": [
                "data/site/Plant_Virus_Full.Info.tsv",
                "data/site/virus_aliases.json",
            ],
            "independent_association_layer": "src/web/site/association/associations.json",
        },
        "provenance": provenance,
        "stats": stat_doc,
        "self_audit": audit or {
            "seed": AUDIT_SEED,
            "n": 0,
            "precision": None,
            "gate": 0.80,
            "passed": False,
            "note": "labels pending; run --sample-only, label 60 edges, rerun",
        },
        "association_overlap": overlap,
        "edges": edges,
    }

    atomic_write_json(OUT_JSON, doc)
    atomic_write_json(OUT_COPY, doc)

    # Top-300 TSV
    head = ["edge_id", "virus", "host_latin", "host_common", "evidence_class",
            "evidence_status", "attribution", "doi", "pmid", "sentence"]
    lines = ["\t".join(head)]
    for e in edges[:300]:
        vals = [e["edge_id"], e["virus"], e["host_latin"],
                e["host_common"] or "", e["evidence_class"],
                e["evidence_status"], e["attribution"], e["doi"], e["pmid"],
                e["sentence"].replace("\t", " ").replace("\n", " ")]
        lines.append("\t".join(vals))
    atomic_write(OUT_TSV, "\n".join(lines) + "\n")

    # Audit sample (without labels, unless labels were loaded above).
    if not audit_doc:
        sample = sample_audit(edges)
        rows = [{
            "edge_id": e["edge_id"], "virus": e["virus"],
            "host_latin": e["host_latin"], "host_common": e["host_common"],
            "evidence_class": e["evidence_class"],
            "evidence_status": e["evidence_status"],
            "attribution": e["attribution"], "pmid": e["pmid"],
            "doi": e["doi"], "source_kind": e["source_kind"],
            "sentence": e["sentence"], "label": "", "note": "",
        } for e in sample]
        atomic_write_json(OUT_AUDIT_SAMPLE, {
            "seed": AUDIT_SEED, "n": len(rows), "labels": rows})

    if args.debug:
        for cat in ("masking", "host_context_guard", "attribution", "negation",
                    "resistance", "comparison", "speculation", "context",
                    "no_class"):
            print(f"\n--- {cat} ---")
            for sample in DEBUG_SAMPLES.get(cat, []):
                print("  *", sample)

    print(json.dumps(stat_doc, ensure_ascii=False, indent=2))
    print("host vocab:", json.dumps(host_index_stats, ensure_ascii=False))
    print("overlap:", json.dumps(overlap, ensure_ascii=False))
    print(f"wrote {OUT_JSON}")
    print(f"wrote {OUT_COPY}")
    print(f"wrote {OUT_TSV}")
    print(f"elapsed {time.time() - t0:.1f}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
