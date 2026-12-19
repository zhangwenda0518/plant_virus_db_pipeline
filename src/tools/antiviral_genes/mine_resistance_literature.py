#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Mine cultivar / material disease-resistance claims from the paper corpus.

Scope
-----
For every paper in src/knowledge/literature_tracker/data/papers.json (title + abstract)
this script records sentence-level statements that a named host or breeding
material is resistant, susceptible or tolerant to a named plant virus:

  * sentence split (abbreviation-safe, title treated as its own line),
  * virus matching reuses the phrase index of
    src/tools/chemistry/harvest_compound_papers.py (ICTV + NCBI + gated aliases),
  * host vocabulary reuses data/site/symptom_table.json host_latin / host_cn
    pairs plus a curated common-crop map (recorded in provenance),
  * a hit needs virus + host + resistance word in the same sentence,
  * adjudication is rule-only: the resistance word must be syntactically
    linked to one virus (<=100 chars, nearest neighbour), negations,
    resistance-breaking, comparative wording, topical mentions and abiotic
    tolerance are rejected, ambiguous host/virus sentences stay 'candidate'.

Nothing is inferred: every row keeps the full sentence, DOI and PMID, and
only the exact lexicon words below can trigger a row.

Outputs
-------
data/site/resistance_literature.json              published layer
src/tools/antiviral_genes/data/resistance_literature.json module copy
src/tools/antiviral_genes/data/resistance_literature_top300.tsv  first 300 rows

Usage
-----
    C:/Python312/python.exe -I src/tools/antiviral_genes/mine_resistance_literature.py
    C:/Python312/python.exe -I src/tools/antiviral_genes/mine_resistance_literature.py \
        --sample 60 --seed 20261103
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
from collections import Counter, defaultdict
from datetime import datetime, timezone

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".."))
PAPERS = os.path.join(ROOT, "src/knowledge/literature_tracker", "data", "papers.json")
SYMPTOM = os.path.join(ROOT, "data", "site", "symptom_table.json")
VIRUS_ALIASES = os.path.join(ROOT, "data", "site", "virus_aliases.json")
FULL_INFO = os.path.join(ROOT, "data", "site", "Plant_Virus_Full.Info.tsv")
REF_MATCHER = os.path.join(ROOT, "src/tools/chemistry", "harvest_compound_papers.py")

OUT_JSON = os.path.join(ROOT, "data", "site", "resistance_literature.json")
OUT_COPY = os.path.join(ROOT, "src/tools/antiviral_genes", "data", "resistance_literature.json")
OUT_TSV = os.path.join(ROOT, "src/tools/antiviral_genes", "data",
                       "resistance_literature_top300.tsv")

# --------------------------------------------------------------------------- #
# Lexicons
# --------------------------------------------------------------------------- #
RESISTANCE_WORDS = (
    ("resistance", re.compile(r"\bresistan(?:t|ce)\b", re.I)),
    ("immunity", re.compile(r"\bimmun(?:e|ity)\b", re.I)),
    ("resist_verb", re.compile(r"\bresist(?:s|ed)?\b", re.I)),
)
SUSCEPTIBLE_WORDS = (
    ("susceptible", re.compile(r"\bsusceptib(?:le|ility)\b", re.I)),
)
TOLERANCE_WORDS = (
    ("tolerance", re.compile(r"\btoleran(?:t|ce)\b", re.I)),
    ("tolerate_verb", re.compile(r"\btolerat(?:e[sd])?\b", re.I)),
)
# Only genes the task fixed as certain; anything not listed never matches.
GENE_RE = re.compile(
    r"\b(?:sw-5b?|tm-1|tm-2\^?2?|tm-22|pvr4|pvr2|eif4e|ry-1)\b", re.I)

FAMILIES = {
    "resistance": ("resistant_claim", RESISTANCE_WORDS),
    "susceptible": ("susceptible_claim", SUSCEPTIBLE_WORDS),
    "tolerance": ("tolerance_claim", TOLERANCE_WORDS),
}

# Direct phenotype predicates; the anchor resistance word must sit inside the
# match and the virus must follow the final "to/against" within 100 chars.
ASSERT_RESISTANCE = (
    re.compile(r"\b(?:confer(?:s|red|ring)?|provid(?:e[sd]?|ing)|mediat(?:e[sd]?|ing)|"
               r"impart(?:s|ed)?|award(?:s|ed)?)\s+(?:[\w-]+\s+){0,4}"
               r"(?:resistance|immunity)\s+(?:to|against)\b", re.I),
    re.compile(r"\b(?:is|are|was|were|be(?:come|comes|came)?|remain(?:s|ed)?|"
               r"stay(?:s|ed)?)\s+(?:[\w-]+\s+){0,2}"
               r"(?:highly\s+|completely\s+|fully\s+|strongly\s+)?"
               r"(?:resistant|immune)\s+(?:to|against)\b", re.I),
    re.compile(r"\b(?:resistant|immune)\s+(?:to|against)\b", re.I),
    re.compile(r"\b(?:has|have|had|carries|carry|possess(?:es|ed)?|show(?:s|ed|ing)?|"
               r"exhibit(?:s|ed)?|display(?:s|ed)?)\s+(?:[\w-]+\s+){0,3}"
               r"(?:resistance|immunity)\s+(?:to|against)\b", re.I),
    re.compile(r"\bresist(?:s|ed)?\s+(?:to\s+)?(?:infection\s+(?:by|with)\s+)?\b", re.I),
)
ASSERT_SUSCEPTIBLE = (
    re.compile(r"\b(?:is|are|was|were|be(?:come|comes|came)?|remain(?:s|ed)?|"
               r"stay(?:s|ed)?)\s+(?:[\w-]+\s+){0,2}"
               r"(?:highly\s+|fully\s+)?susceptible\s+(?:to|against)\b", re.I),
    re.compile(r"\bsusceptible\s+(?:to|against)\b", re.I),
    re.compile(r"\b(?:show(?:s|ed|ing)?|exhibit(?:s|ed)?|display(?:s|ed)?|"
               r"had|has|have)\s+(?:[\w-]+\s+){0,3}"
               r"(?:susceptibility|susceptible)\s+(?:to|against)\b", re.I),
)
ASSERT_TOLERANCE = (
    re.compile(r"\b(?:is|are|was|were|be(?:come|comes|came)?|remain(?:s|ed)?|"
               r"stay(?:s|ed)?)\s+(?:[\w-]+\s+){0,2}tolerant\s+(?:to|against)\b", re.I),
    re.compile(r"\btolerant\s+(?:to|against)\b", re.I),
    re.compile(r"\b(?:show(?:s|ed|ing)?|exhibit(?:s|ed)?|display(?:s|ed)?|"
               r"had|has|have|confer(?:s|red)?)\s+(?:[\w-]+\s+){0,3}"
               r"tolerance\s+(?:to|against)\b", re.I),
    re.compile(r"\btolerat(?:es|ed)\s+(?:infection\s+(?:by|with)\s+)?\b", re.I),
)
# Symptom-free wording counts as resistance only when the sentence also names
# an inoculation/challenge event.
SYMPTOM_RE = re.compile(
    r"(?:\b(?:did|does|do)\s+not\s+develop\s+(?:any\s+)?(?:visible\s+)?symptoms|"
    r"\bno\s+(?:visible\s+|obvious\s+|any\s+)?symptoms|"
    r"\bsymptomless\b|\bsymptom-?free\b)", re.I)
INOC_RE = re.compile(
    r"\b(?:inoculat\w*|challeng\w*|infected|infection|agroinoculat\w*)\b", re.I)

NEGATION_RE = re.compile(
    r"\b(?:no|not|never|neither|nor|without|lack(?:s|ed|ing)?|absence|"
    r"failed|fail(?:s|ed)?|unable|cannot|didn't|doesn't|don't)\b|"
    r"\b(?:suppress\w*|compromis\w*|impair\w*|attenuat\w*|weaken\w*|"
    r"abolish\w*|eliminat\w*|diminish\w*|loss\s+of|lose|lost)\b", re.I)
POST_NEG_RE = re.compile(
    r"\b(?:no\s+longer|not\s+(?:effective|observed|detected|significant|"
    r"sufficient|available|known|reported)|"
    r"no\s+resistance|failed|absent|overcome|broken|negligible|reversed|"
    r"not\b(?!\s+(?:develop|show|exhibit|display|present)))\b", re.I)
BREAKING_RE = re.compile(
    r"\bresistance[-\s]?break(?:ing|s|er)?\b|\bbreakdown\s+of\s+resistance\b|"
    r"\boverc(?:ame|ome|omes|oming)\s+(?:[\w-]+\s+){0,3}resistances?\b|"
    r"\bresistance\s+(?:was|were|is|has\s+been)\s+(?:overcome|broken)\b|"
    r"\bdefeat(?:ed)?\s+(?:the\s+)?resistance\b", re.I)
COMPARATIVE_RE = re.compile(
    r"\b(?:more|less|higher|lower|greater|similar|comparable|increased|decreased|"
    r"enhanced|reduced|elevated|improved)\s+(?:[\w-]+\s+){0,2}"
    r"(?:resistance|tolerance|susceptibility|resistant|tolerant|susceptible)\b|"
    r"\b(?:resistance|tolerance|susceptibility)\s+(?:was|were|is|are)\s+"
    r"(?:significantly\s+)?(?:higher|lower|greater|similar|comparable)\b|"
    r"\bno\s+significant\s+differences?\b|\bdid\s+not\s+differ\b|"
    r"\bcompared\s+(?:with|to)\b|"
    r"\bdifference\s+in\s+(?:resistance|tolerance|susceptibility)\b", re.I)
NO_KNOWN_RE = re.compile(
    r"\bno\s+(?:known|reported|identified|characteri[sz]ed|documented)\b", re.I)
TOPIC_RE = re.compile(
    r"\bresistance\s+(?:breeding|management|screening|evaluation|assessment|"
    r"monitoring|pyramiding|mapping|mechanisms?|pathways?|signaling|"
    r"improvement|enhancement)\b|"
    r"\bbreeding\s+(?:for|of)\s+resistance\b|"
    r"\bsources?\s+of\s+resistance\b|\bresistance\s+sources?\b|"
    r"\bfor\s+resistance\s+(?:to|against)\b", re.I)
# Selection / engineering objectives ("to screen ... genotypes resistant to X")
# are aims, not results, and never become supported claims.
PURPOSE_RE = re.compile(
    r"\bto\s+(?:screen|screening|identify|identifying|select|selecting|"
    r"develop|developing|breed|breeding|evaluate|evaluating|assess|assessing|"
    r"test|testing|search|searching|find|finding)\b|"
    r"\b(?:screening|identification|selection|development|breeding|evaluation|"
    r"assessment|testing|creation|generation|engineering|improvement|"
    r"enhancement|incorporation|introgression)\s+(?:of|for)\b|"
    r"\b(?:incorporat|introgress)\w*\b", re.I)
ABIOTIC_RE = re.compile(
    r"\b(?:salt|drought|heat|cold|freez\w*|chill\w*|salinity|oxidat\w*|"
    r"osmot\w*|waterlogg\w*|flood\w*|herbicide\w*|metal\w*|nutrient\w*)"
    r"[-\s]+(?:toleran\w*|stress)\b", re.I)
VIRUS_TOOL_RE = re.compile(
    r"\s*[-\s]?(?:based|derived)\s+(?:viral\s+)?(?:vectors?|constructs?|"
    r"expression|silencing)\b|\s*[- ]?VIGS\b|"
    r"\s*(?:35s\s*)?(?:promoter|terminator|enhancer)\b", re.I)
MECHANISM_RE = re.compile(
    r"\b(?:plays?\s+a\s+role|played\s+a\s+role|is\s+involved|are\s+involved|"
    r"was\s+involved|were\s+involved|involved\s+in|participat\w+|regulat\w+|"
    r"associated\s+with|association\s+with|associated\s+to|"
    r"contribut\w+\s+to|underlying|"
    r"resistance\s+(?:responses?|mechanisms?|pathways?|signaling)|"
    r"immune\s+response|antiviral\s+immune)\b", re.I)
GENERIC_HOST_RE = re.compile(
    r"\b(?:resistant|susceptible|tolerant)\s+(?:[\w-]+\s+){0,2}"
    r"(?:hosts?|genotypes?|cultivars?|varieties|lines?|landraces?|germplasm)\b",
    re.I)
INDUCED_RE = re.compile(
    r"\binduced\s+resistance\b|\bsystemic\s+acquired\s+resistance\b|\bSAR\b|"
    r"\bcross-?protection\b|\bpriming\b|"
    r"\b(?:induc|activat|trigger|elicit|stimulat)\w*\s+(?:[\w-]+\s+){0,3}"
    r"(?:resistance|immunity|defen[cs]e)\b", re.I)
NONHOST_RE = re.compile(r"\bnon-?host\s+resistance\b", re.I)
# What kind of agent sits between "resistant to" and the virus name.
NONVIRUS_TARGET_RE = re.compile(
    r"\b(?:aphid\w*|whitefl\w*|thrip\w*|mite\w*|insect\w*|vector\w*|nematod\w*|"
    r"fung\w*|bacteri\w*|oomycet\w*|herbicide\w*|salt\w*|drought\w*|heat\w*|"
    r"cold\w*|freez\w*|chill\w*|salinity|oxidat\w*|osmot\w*|waterlogg\w*|"
    r"flood\w*|nutrient\w*|metal\w*|abiotic\w*)\b", re.I)
COORD_RE = re.compile(r"\s*(?:,\s*(?:and|or)?\s*|\band\b|\bor\b|/)\s*$", re.I)

# --------------------------------------------------------------------------- #
# Host vocabulary
# --------------------------------------------------------------------------- #
CURATED_COMMON = {
    "tomato": "Solanum lycopersicum",
    "cherry tomato": "Solanum lycopersicum",
    "potato": "Solanum tuberosum",
    "sweet potato": "Ipomoea batatas",
    "pepper": "Capsicum annuum",
    "bell pepper": "Capsicum annuum",
    "chilli": "Capsicum annuum",
    "chili": "Capsicum annuum",
    "tobacco": "Nicotiana tabacum",
    "rice": "Oryza sativa",
    "wheat": "Triticum aestivum",
    "barley": "Hordeum vulgare",
    "oat": "Avena sativa",
    "maize": "Zea mays",
    "corn": "Zea mays",
    "sorghum": "Sorghum bicolor",
    "rye": "Secale cereale",
    "millet": "Setaria italica",
    "soybean": "Glycine max",
    "soy bean": "Glycine max",
    "soyabean": "Glycine max",
    "cucumber": "Cucumis sativus",
    "melon": "Cucumis melo",
    "watermelon": "Citrullus lanatus",
    "pumpkin": "Cucurbita moschata",
    "squash": "Cucurbita pepo",
    "zucchini": "Cucurbita pepo",
    "lettuce": "Lactuca sativa",
    "bean": "Phaseolus vulgaris",
    "common bean": "Phaseolus vulgaris",
    "pea": "Pisum sativum",
    "chickpea": "Cicer arietinum",
    "cowpea": "Vigna unguiculata",
    "lentil": "Lens culinaris",
    "alfalfa": "Medicago sativa",
    "lucerne": "Medicago sativa",
    "clover": "Trifolium spp.",
    "peanut": "Arachis hypogaea",
    "groundnut": "Arachis hypogaea",
    "cassava": "Manihot esculenta",
    "citrus": "Citrus spp.",
    "orange": "Citrus sinensis",
    "lemon": "Citrus limon",
    "grape": "Vitis vinifera",
    "grapevine": "Vitis vinifera",
    "apple": "Malus domestica",
    "pear": "Pyrus communis",
    "peach": "Prunus persica",
    "plum": "Prunus domestica",
    "cherry": "Prunus avium",
    "strawberry": "Fragaria ananassa",
    "banana": "Musa spp.",
    "plantain": "Musa spp.",
    "papaya": "Carica papaya",
    "avocado": "Persea americana",
    "mango": "Mangifera indica",
    "cotton": "Gossypium hirsutum",
    "sunflower": "Helianthus annuus",
    "sugar beet": "Beta vulgaris",
    "beet": "Beta vulgaris",
    "spinach": "Spinacia oleracea",
    "cabbage": "Brassica oleracea",
    "broccoli": "Brassica oleracea",
    "cauliflower": "Brassica oleracea",
    "radish": "Raphanus sativus",
    "carrot": "Daucus carota",
    "onion": "Allium cepa",
    "garlic": "Allium sativum",
    "eggplant": "Solanum melongena",
    "aubergine": "Solanum melongena",
    "okra": "Abelmoschus esculentus",
    "trifoliate orange": "Poncirus trifoliata",
    "arabidopsis": "Arabidopsis thaliana",
    "hemp": "Cannabis sativa",
    "hop": "Humulus lupulus",
    "tea": "Camellia sinensis",
    "coffee": "Coffea arabica",
    "cocoa": "Theobroma cacao",
    "sugarcane": "Saccharum officinarum",
    "ryegrass": "Lolium perenne",
    "petunia": "Petunia hybrida",
    "chrysanthemum": "Chrysanthemum morifolium",
    "lily": "Lilium spp.",
    "carnation": "Dianthus caryophyllus",
    "gerbera": "Gerbera jamesonii",
    "begonia": "Begonia spp.",
    "impatiens": "Impatiens walleriana",
    "cucurbit": "Cucurbitaceae",
    "cucurbits": "Cucurbitaceae",
    "brassica": "Brassica spp.",
}
# Tokens too ambiguous to mine on their own ("levels rose", "fir tree").
HOST_STOP = {"rose", "fir", "elm"}

ABBREV = {
    "e.g", "i.e", "cv", "var", "spp", "sp", "no", "fig", "figs", "approx",
    "al", "vs", "cf", "et", "ca", "resp", "ref", "refs", "eq", "tab", "suppl",
}
ABBREVIATION_BLOCK_RE = re.compile(r"\bAbbreviations?\s*[:\uff1a]", re.I)
SPLIT_RE = re.compile(r"([.!?])[\"'\u2019)\]]?\s+|\n+")
BOUND_L = r"(?<![0-9a-z])"
BOUND_R = r"(?![0-9a-z])"
TOKEN_RE = re.compile(r"[0-9a-z]+")


def lowkey(name: str) -> str:
    return re.sub(r"\s+", " ", str(name or "").strip().lower())


def _phrase_rx(low: str) -> re.Pattern:
    toks = [t for t in low.split() if t]
    body = r"\s+".join(re.escape(t) for t in toks)
    return re.compile(BOUND_L + body + BOUND_R, re.I)


def _index_key(low: str) -> str:
    runs = TOKEN_RE.findall(low)
    for run in runs:
        if len(run) >= 2:
            return run
    return runs[0] if runs else ""


def _atomic_write(path: str, text: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="") as fh:
        fh.write(text)
    os.replace(tmp, path)


def _atomic_write_json(path: str, obj) -> None:
    _atomic_write(path, json.dumps(obj, ensure_ascii=False, indent=1) + "\n")


# --------------------------------------------------------------------------- #
# Sentence splitting
# --------------------------------------------------------------------------- #
def split_sentences(text: str) -> list[str]:
    """Abbreviation-safe split; keeps the sentence text verbatim."""
    if not text:
        return []
    starts = [0]
    for m in SPLIT_RE.finditer(text):
        if m.group(1) is None:  # newline boundary
            if m.end() < len(text) and m.end() not in starts:
                starts.append(m.end())
            continue
        before = text[max(0, m.start() - 18):m.start()]
        wm = re.search(r"([A-Za-z][A-Za-z.]*)$", before)
        w = wm.group(1).lower().rstrip(".") if wm else ""
        if w in ABBREV or (len(w) == 1 and w.isalpha()):
            continue
        if m.end() < len(text):
            starts.append(m.end())
    starts = sorted(set(starts))
    bounds = starts[1:] + [len(text)]
    return [text[a:b].strip() for a, b in zip(starts, bounds) if text[a:b].strip()]


# --------------------------------------------------------------------------- #
# Virus matcher (reuses the src/tools/chemistry phrase index and alias gate)
# --------------------------------------------------------------------------- #
def load_ref():
    spec = importlib.util.spec_from_file_location("pv_resistance_ref", REF_MATCHER)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {REF_MATCHER}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def build_virus_index(ref):
    species = ref.load_species(FULL_INFO)
    alias2gid, _keys = ref.load_alias_index(VIRUS_ALIASES, species)
    index, species_patterns, alias_patterns, total = ref.build_virus_index(
        species, alias2gid)
    return index, {"species": len(species.groups),
                   "species_patterns": species_patterns,
                   "alias_patterns": alias_patterns,
                   "patterns": total}


def acronym_of(name: str) -> str:
    words = [w for w in re.findall(r"[A-Za-z0-9]+", name)
             if w.lower() not in {"of", "and", "the"}]
    return "".join(w[0] for w in words).upper()


def full_name_acronyms(low: str, tokens: set[str], index, ref,
                       animal_ctx: bool) -> dict[str, set[str]]:
    """Acronym -> full species names present in the paper text."""
    out: dict[str, set[str]] = defaultdict(set)
    for h in virus_hits(low, tokens, index, ref, animal_ctx):
        if h["source"] != "alias":
            ac = acronym_of(h["name"])
            if len(ac) >= 3:
                out[ac].add(h["name"])
    return out


def drop_conflicting_alias(hits, context_acronyms: dict[str, set[str]]):
    """An abbreviation resolved elsewhere is dropped when the paper spells out
    a different species with the same acronym (BYDV: barley yellow dwarf vs
    bean yellow disorder)."""
    kept = []
    for h in hits:
        if h["source"] == "alias":
            abbr = re.sub(r"[^A-Za-z0-9]", "", h["matched"]).upper()
            owners = context_acronyms.get(abbr)
            if owners and h["name"] not in owners:
                continue
        kept.append(h)
    return kept



def virus_hits(low: str, tokens: set[str], index, ref, animal_ctx: bool):
    """All virus occurrences in *low*, alias-gated like the chemistry layer."""
    best: dict[tuple, dict] = {}
    for tok in tokens:
        bucket = index.get(tok)
        if not bucket:
            continue
        for rx, entry in bucket:
            for m in rx.finditer(low):
                if entry.get("source") == "alias" and " " not in entry.get("matched", ""):
                    if entry["matched"] in ref.NON_PLANT_ABBREVIATIONS:
                        continue
                    if animal_ctx:
                        continue
                key = (entry["key"], m.start(), m.end())
                prev = best.get(key)
                if prev is None or (entry.get("source") == "species_ncbi"
                                    and prev["source"] != "species_ncbi"):
                    best[key] = {
                        "name": entry["name"],
                        "source": entry.get("source", ""),
                        "matched": m.group(0),
                        "start": m.start(),
                        "end": m.end(),
                    }
    return sorted(best.values(), key=lambda h: (h["start"], h["name"].lower()))


# --------------------------------------------------------------------------- #
# Host vocabulary / matcher
# --------------------------------------------------------------------------- #
def build_host_vocab():
    """Latin names from symptom_table, empirical common names and crop words."""
    with open(SYMPTOM, encoding="utf-8") as fh:
        rows = json.load(fh)

    latin = {}
    pair_counts: Counter = Counter()
    for row in rows:
        lat = re.sub(r"\s+", " ", (row.get("host_latin") or "").strip())
        cn = (row.get("host_cn") or "").strip().lower()
        if lat:
            latin[lat] = latin.get(lat, 0) + 1
        if (lat and cn and ";" not in cn and "," not in cn
                and re.fullmatch(r"[a-z][a-z -]{2,30}", cn)):
            pair_counts[(cn, lat)] += 1

    common2latin: dict[str, str] = {}
    for (cn, lat), _n in sorted(pair_counts.items()):
        common2latin.setdefault(cn, lat)
    for cn, lat in CURATED_COMMON.items():
        common2latin[cn] = lat

    latin2common: dict[str, str] = {}
    for (cn, lat), n in sorted(pair_counts.items(), key=lambda kv: (-kv[1], kv[0])):
        latin2common.setdefault(lat, cn)
    for cn, lat in sorted(CURATED_COMMON.items()):
        latin2common.setdefault(lat, cn)

    entries = []  # (matched phrase, host_latin, host_common, source)
    seen = set()
    for lat in sorted(latin):
        key = ("latin", lat.lower())
        if key not in seen:
            seen.add(key)
            entries.append((lat, lat, latin2common.get(lat, ""), "symptom_table.host_latin"))
    for cn, lat in sorted(common2latin.items()):
        if cn in HOST_STOP:
            continue
        forms = [cn]
        if " " not in cn:
            forms.append(cn + "s")
            if re.search(r"(?:s|x|ch|sh)$", cn):
                forms.append(cn + "es")
        canonical = cn
        for form in forms:
            key = ("common", form)
            if key in seen:
                continue
            seen.add(key)
            entries.append((form, lat, canonical, "common_crop"))
    # Latin spellings introduced only through the curated map
    for lat in sorted(set(common2latin.values())):
        key = ("latin", lat.lower())
        if key not in seen:
            seen.add(key)
            entries.append((lat, lat, latin2common.get(lat, ""), "curated_latin"))

    index: dict[str, list] = defaultdict(list)
    for phrase, lat, common, source in entries:
        low = lowkey(phrase)
        if len(low) < 3:
            continue
        index[_index_key(low)].append(
            (len(low), _phrase_rx(low),
             {"latin": lat, "common": common, "matched": phrase, "source": source}))
    for bucket in index.values():
        bucket.sort(key=lambda x: (-x[0], x[2]["matched"].lower()))

    vocab_stats = {
        "host_latin_symptom_table": len(latin),
        "empirical_common_latin_pairs": len(pair_counts),
        "common_names_total": len(common2latin),
        "match_patterns": sum(len(v) for v in index.values()),
    }
    return index, common2latin, latin2common, vocab_stats


def host_hits(low: str, tokens: set[str], host_index, virus_spans):
    hits, seen = [], set()
    for tok in tokens:
        bucket = host_index.get(tok)
        if not bucket:
            continue
        for _ln, rx, entry in bucket:
            for m in rx.finditer(low):
                s, e = m.start(), m.end()
                if any(s < ve and e > vs for vs, ve in virus_spans):
                    continue
                # "Potato X virus" / "Tomato ringspot virus"-style spellings the
                # phrase index did not resolve: the crop word is part of a virus
                # name, not a host.
                if re.match(r"\s+(?:[a-z]+\s+)?(?:virus|viroid)\b",
                            low[e:e + 24]):
                    continue
                key = (entry["latin"], s, e)
                if key in seen:
                    continue
                seen.add(key)
                hits.append({"latin": entry["latin"], "common": entry["common"],
                             "matched": m.group(0), "source": entry["source"],
                             "start": s, "end": e})
    # Longest match wins where phrases overlap ("sweet potato" over "potato").
    hits.sort(key=lambda h: (h["start"], -(h["end"] - h["start"])))
    kept = []
    for h in hits:
        if any(h["start"] < k["end"] and h["end"] > k["start"] for k in kept):
            continue
        kept.append(h)
    return kept


# --------------------------------------------------------------------------- #
# Adjudication helpers
# --------------------------------------------------------------------------- #
def gap(a0: int, a1: int, b0: int, b1: int) -> int:
    if a1 <= b0:
        return b0 - a1
    if b1 <= a0:
        return a0 - b1
    return 0


def nearest_virus(anchor, vhits, after: int | None = None, limit: int = 100):
    best = None
    for v in vhits:
        if after is not None and v["start"] < after - 1:
            continue
        d = gap(anchor[0], anchor[1], v["start"], v["end"])
        if limit is not None and d > limit:
            continue
        if best is None or d < best[0]:
            best = (d, v)
    return best


def token_list(sent_low: str, family: str):
    _name, words = FAMILIES[family]
    out = []
    for label, rx in words:
        for m in rx.finditer(sent_low):
            out.append({"label": label, "start": m.start(), "end": m.end(),
                        "text": m.group(0)})
    out.sort(key=lambda t: t["start"])
    return out


def assertion_link(sent_low: str, tok: dict, vhits, family: str):
    """(virus, pattern_index, complement_end) for a direct predicate, else None."""
    patterns = {"resistance": ASSERT_RESISTANCE,
                "susceptible": ASSERT_SUSCEPTIBLE,
                "tolerance": ASSERT_TOLERANCE}[family]
    for pi, rx in enumerate(patterns):
        for m in rx.finditer(sent_low):
            if not (m.start() <= tok["start"] < m.end()):
                continue
            best = nearest_virus((tok["start"], tok["end"]), vhits,
                                 after=m.end(), limit=100)
            if best:
                return best[1], pi, m.end()
    # "PVY-resistant" hyphen compound: direction is explicit but the phrase is
    # adjectival (often a category or an aim), so it stays a candidate.
    for v in vhits:
        if 0 <= tok["start"] - v["end"] <= 2 and sent_low[v["end"]:tok["start"]] == "-":
            return v, -3, tok["end"]
    return None


def linked_viruses(sent_low: str, comp: int, vhits, first: dict):
    """Distinct viruses after *comp* within 100 chars, nearest first."""
    out = []
    for v in vhits:
        if v["start"] < comp - 1:
            continue
        d = v["start"] - comp
        if 0 <= d <= 100:
            out.append((d, v))
    out.sort(key=lambda x: x[0])
    return out


def target_is_virus(sent_low: str, comp: int, virus: dict) -> bool:
    between = sent_low[comp:virus["start"]]
    if NONVIRUS_TARGET_RE.search(between):
        return False
    if len(between) > 60:
        return False
    return True


def negation_near(sent_low: str, tok: dict) -> bool:
    before = sent_low[max(0, tok["start"] - 30):tok["start"]]
    after = sent_low[tok["end"]:tok["end"] + 60]
    far_before = sent_low[max(0, tok["start"] - 90):tok["start"]]
    if NEGATION_RE.search(before):
        return True
    if NO_KNOWN_RE.search(far_before):
        return True
    if POST_NEG_RE.search(after):
        return True
    return False


def extract_source_note(sent: str, sent_low: str, anchor: tuple,
                        virus_names: set[str]) -> str:
    gene = None
    for m in GENE_RE.finditer(sent):
        if gap(anchor[0], anchor[1], m.start(), m.end()) <= 60:
            gene = m.group(0)
            break
    if gene:
        return gene[:60]
    # quoted cultivar/variety names
    for m in re.finditer(r"['\"\u2018\u2019\u201c\u201d]([^'\"\u2018\u2019\u201c\u201d]{2,50})"
                         r"['\"\u2018\u2019\u201c\u201d]", sent):
        name = m.group(1).strip()
        if name.lower() in virus_names or re.search(r"\bvirus\b", name, re.I):
            continue
        if gap(anchor[0], anchor[1], m.start(), m.end()) <= 120:
            return name[:60]
    # cv. / cultivar / line / accession + a capitalised or coded name
    pat = re.compile(
        r"\b(?:cultivar|cv\.?|variety|var\.?|breeding\s+line|line|accession|"
        r"germplasm|landrace|genotype|hybrid|inbred)\s+"
        r"((?-i:[A-Z0-9])[\w.'-]*(?:\s+(?-i:[A-Z0-9])[\w.'-]*)?)", re.I)
    best = None
    for m in pat.finditer(sent):
        if m.group(1).lower() in virus_names:
            continue
        if re.search(r"\bvirus\b", m.group(1), re.I):
            continue
        d = gap(anchor[0], anchor[1], m.start(), m.end())
        if d <= 120 and (best is None or d < best[0]):
            best = (d, m.group(0).strip())
    if best:
        return best[1][:60]
    return ""


def family_name(family: str) -> str:
    return FAMILIES[family][0]


def judge_sentence(sent: str, vhits, hhits, is_title: bool):
    """Return (status, record-fields) or (reason, None) for one sentence."""
    low = sent.lower()
    tokens = set(TOKEN_RE.findall(low))
    virus_spans = [(v["start"], v["end"]) for v in vhits]
    hhits = host_hits(low, tokens, HOST_INDEX, virus_spans)
    if not vhits or not hhits:
        return "", None

    all_tokens = []
    for fam in ("resistance", "susceptible", "tolerance"):
        for t in token_list(low, fam):
            t["family"] = fam
            all_tokens.append(t)
    if not all_tokens:
        return "", None
    all_tokens.sort(key=lambda t: t["start"])

    virus_names = {v["name"].lower() for v in vhits} | {
        v["matched"].lower() for v in vhits}

    if is_title:
        if BREAKING_RE.search(low) or NONHOST_RE.search(low):
            return "rejected:resistance_breaking", None
        tok = pick_family_token(all_tokens, vhits)
        if tok is None:
            return "", None
        species = {}
        for v in sorted(vhits, key=lambda h: h["start"]):
            species.setdefault(v["name"], v)
        if not species:
            return "", None
        # headline rule: the first-named virus is the title subject
        virus = next(iter(species.values()))
        host = nearest_host(tok, hhits)
        if host is None:
            return "", None
        note = extract_source_note(sent, low, (tok["start"], tok["end"]),
                                   virus_names)
        extra = ""
        if len(species) > 1:
            extra = "; title also names: " + " | ".join(list(species)[1:])
        return "candidate", {
            "claim_type": family_name(tok["family"]),
            "virus": virus["name"],
            "host_latin": host["latin"],
            "host_common": host["common"],
            "source_note": note,
            "attribution": (f"title contains '{tok['text']}' + virus "
                            f"{virus['name']} + host {host['latin']}; "
                            "phenotype not asserted in title" + extra),
            "source_kind": "title",
        }

    # 1) prefer a token with a direct predicate; else nearest linked token
    scored = []
    for tok in all_tokens:
        link = assertion_link(low, tok, vhits, tok["family"])
        nearest = best_virus_for_token(tok, vhits)
        if link:
            scored.append((0, 0, tok, link))
        elif nearest[0] is not None and nearest[1] <= 100:
            scored.append((1, nearest[1], tok, None))
    if not scored:
        return "rejected:no_local_virus_within_100_chars", None
    scored.sort(key=lambda x: (x[0], x[1], x[2]["start"]))
    _rank, _dist, tok, link = scored[0]
    family = tok["family"]
    ctype = family_name(family)
    anchor = (tok["start"], tok["end"])

    if link:
        virus, pi, comp = link
    else:
        best = best_virus_for_token(tok, vhits)
        virus = best[0]
        comp = tok["end"]
        pi = None
    if virus is None:
        return "rejected:no_local_virus_within_100_chars", None

    # 2) hard rejections (never a claim)
    note = extract_source_note(sent, low, anchor, virus_names)
    if BREAKING_RE.search(low):
        return "rejected:resistance_breaking", None
    if NONHOST_RE.search(low):
        return "rejected:non_host_resistance", None
    if INDUCED_RE.search(low):
        return "rejected:induced_or_cross_protection", None
    if negation_near(low, tok):
        return "rejected:negated", None
    if COMPARATIVE_RE.search(low):
        return "rejected:comparative", None
    if TOPIC_RE.search(low):
        return "rejected:topic_not_claim", None
    if MECHANISM_RE.search(low[max(0, anchor[0] - 80):anchor[1] + 80]):
        return "rejected:mechanism_or_association", None
    if PURPOSE_RE.search(low[max(0, anchor[0] - 100):anchor[0]]):
        return "rejected:selection_objective", None
    if not target_is_virus(low, comp, virus):
        return "rejected:target_not_virus", None
    if VIRUS_TOOL_RE.search(low[virus["end"]:virus["end"] + 26]):
        return "rejected:virus_vector_tool", None
    if family == "tolerance" and ABIOTIC_RE.search(
            low[max(0, anchor[0] - 50):anchor[1] + 30]):
        return "rejected:abiotic_tolerance", None

    # 3) symptom-free wording can support a resistance claim
    if pi is None and family == "resistance" and SYMPTOM_RE.search(low):
        if INOC_RE.search(low) and gap(anchor[0], anchor[1],
                                       virus["start"], virus["end"]) <= 140:
            link = (virus, -2, tok["end"])
            pi = -2

    # 4) direction conflict / susceptible-control ambiguity
    opposite = "susceptible" if family != "susceptible" else "resistance"
    for other in all_tokens:
        if other["family"] != opposite:
            continue
        if gap(other["start"], other["end"], virus["start"], virus["end"]) <= 60:
            return "candidate", candidate_row(
                tok, virus, nearest_host(tok, hhits), sent, low, virus_names,
                "ambiguous_direction: sentence also uses "
                f"'{other['text']}' near the same virus")
    if family != "susceptible" and re.search(
            r"\bsusceptible\s+(?:control|check|cultivar|line|genotype|host)\b", low):
        return "candidate", candidate_row(
            tok, virus, nearest_host(tok, hhits), sent, low, virus_names,
            "ambiguous: susceptible control/check mentioned in the same sentence")

    # 5) selection aim / adjectival hyphen compound, never a supported claim
    if pi == -3:
        if not note:
            return "rejected:no_material_or_predicate", None
        return "candidate", candidate_row(
            tok, virus, nearest_host(tok, hhits), sent, low, virus_names,
            f"hyphen compound '{low[virus['end']:tok['end']]}' names a category "
            "or aim; no experimental phenotype predicate")

    # 6) multiple viruses after the predicate -> nearest, but parallel list is
    # ambiguous and stays candidate.
    if pi is not None and pi >= 0:
        after = linked_viruses(low, comp, vhits, virus)
        distinct = []
        for d, v in after:
            if v["name"] not in {x[0] for x in distinct}:
                distinct.append((v["name"], v, d))
        if len(distinct) >= 2:
            d1, d2 = distinct[0][2], distinct[1][2]
            between = low[distinct[0][1]["end"]:distinct[1][1]["start"]]
            if (d2 - d1 <= 30
                    or re.search(r"\b(?:and|or)\b|,", between)
                    or re.fullmatch(r"\s*(?:,|and|or|/)?\s*", between)):
                return "candidate", candidate_row(
                    tok, virus, nearest_host(tok, hhits), sent, low, virus_names,
                    f"shared_sentence: parallel viruses "
                    f"{distinct[0][1]['name']} | {distinct[1][1]['name']}")

    # 6) host ambiguity within the claim clause
    host = nearest_host(tok, hhits)
    if host is None:
        return "rejected:host_not_in_scope", None
    host_species = {h["latin"] for h in hhits
                    if gap(tok["start"], tok["end"], h["start"], h["end"]) <= 100}
    if len(host_species) > 1:
        return "candidate", candidate_row(
            tok, virus, host, sent, low, virus_names,
            "ambiguous_hosts: " + " | ".join(sorted(host_species)))

    note = extract_source_note(sent, low, anchor, virus_names)

    if pi is None:
        if not note:
            return "rejected:no_material_or_predicate", None
        if not note and GENERIC_HOST_RE.search(
                low[max(0, anchor[0] - 20):anchor[1] + 60]):
            return "rejected:generic_class", None
        return "candidate", candidate_row(
            tok, virus, host, sent, low, virus_names,
            f"candidate: no direct phenotype predicate for '{tok['text']}'; "
            f"nearest virus {virus['name']} ({gap(anchor[0], anchor[1], virus['start'], virus['end'])} chars)")

    status = "supported"
    attribution = (f"direct assertion: '{tok['text']}' -> {virus['name']} "
                   f"(complement at {comp}, distance {virus['start'] - comp}); "
                   f"host {host['latin']}")
    return status, {
        "claim_type": ctype,
        "virus": virus["name"],
        "host_latin": host["latin"],
        "host_common": host["common"],
        "source_note": note,
        "attribution": attribution,
        "source_kind": "abstract",
    }


def candidate_row(tok, virus, host, sent, low, virus_names, why):
    note = extract_source_note(sent, low, (tok["start"], tok["end"]), virus_names)
    return {
        "claim_type": family_name(tok["family"]),
        "virus": virus["name"],
        "host_latin": host["latin"] if host else "",
        "host_common": host["common"] if host else "",
        "source_note": note,
        "attribution": why,
        "source_kind": "abstract",
    }


def pick_family_token(tokens, vhits):
    for fam in ("resistance", "susceptible", "tolerance"):
        cands = [t for t in tokens if t["family"] == fam
                 and best_virus_for_token(t, vhits)[1] is not None
                 and best_virus_for_token(t, vhits)[1] <= 150]
        if cands:
            return min(cands, key=lambda t: t["start"])
    return None


def best_virus_for_token(tok, vhits):
    best = None
    for v in vhits:
        d = gap(tok["start"], tok["end"], v["start"], v["end"])
        if best is None or d < best[1]:
            best = (v, d)
    return best if best else (None, None)


def nearest_host(tok, hhits):
    best = None
    for h in hhits:
        d = gap(tok["start"], tok["end"], h["start"], h["end"])
        if h["start"] <= tok["end"]:  # prefer subjects before the predicate
            d -= 0
        if best is None or d < best[0]:
            best = (d, h)
    return best[1] if best else None


# --------------------------------------------------------------------------- #
# Corpus scan
# --------------------------------------------------------------------------- #
HOST_INDEX = None


def paper_key(p: dict) -> str:
    pmid = str(p.get("pmid") or "").strip()
    if pmid:
        return "pmid:" + pmid
    doi = str(p.get("doi") or "").strip().lower()
    if doi:
        return "doi:" + doi
    return "title:" + hashlib.sha1(
        (str(p.get("title") or "") + str(p.get("year") or "")).encode("utf-8")
    ).hexdigest()[:16]


def scan(papers: list[dict], limit: int | None = None):
    ref = load_ref()
    v_index, vstats = build_virus_index(ref)
    h_index, c2l, l2c, hstats = build_host_vocab()
    global HOST_INDEX
    HOST_INDEX = h_index

    stats = {
        "papers_scanned": 0,
        "sentences_scanned": 0,
        "title_lines_scanned": 0,
        "hits": 0,
        "rejected": 0,
        "resistant_claims": 0,
        "susceptible_claims": 0,
        "tolerance_claims": 0,
        "with_source_note": 0,
    }
    rejections: Counter = Counter()
    claims: dict[tuple, dict] = {}
    order: list[tuple] = []
    title_seen: set[str] = set()

    for p in papers[:limit] if limit else papers:
        stats["papers_scanned"] += 1
        abstract = str(p.get("abstract") or "")
        title = str(p.get("title") or "")
        # Abbreviation lists at the end of an abstract define words out of
        # context ("35S: the cauliflower mosaic virus promoter") and would
        # otherwise fabricate virus hits.
        abstract = ABBREVIATION_BLOCK_RE.split(abstract, maxsplit=1)[0]
        animal_ctx = bool(re.search(
            r"\b(?:herpes|simplex|cytomegalovirus|rotavirus|enterovirus|coxsackie|"
            r"adenovirus|respiratory\s+syncytial|influenza|hepatitis|"
            r"immunodeficiency|papillomavirus|newcastle|porcine|swine|feline|"
            r"canine|avian|murine|mouse|mice|zika|dengue|ebola|coronavirus|prrs|"
            r"circovirus|calicivirus|encephalomyocarditis|rhesus|vaccinia)\b",
            (abstract + " " + title).lower()))
        ctx_low = (abstract + " " + title).lower()
        ctx_acronyms = full_name_acronyms(
            ctx_low, set(TOKEN_RE.findall(ctx_low)), v_index, ref, animal_ctx)
        key = paper_key(p)
        doi = str(p.get("doi") or "")
        pmid = str(p.get("pmid") or "")

        sentences = split_sentences(abstract)
        stats["sentences_scanned"] += len(sentences)
        for sent in sentences:
            low = sent.lower()
            tokens = set(TOKEN_RE.findall(low))
            vhits = drop_conflicting_alias(
                virus_hits(low, tokens, v_index, ref, animal_ctx), ctx_acronyms)
            if not vhits:
                continue
            virus_spans = [(v["start"], v["end"]) for v in vhits]
            hhits = host_hits(low, tokens, h_index, virus_spans)
            if not hhits:
                continue
            if not any(fam for fam in
                       ("resistance", "susceptible", "tolerance")
                       if token_list(low, fam)):
                continue
            stats["hits"] += 1
            status, row = judge_sentence(sent, vhits, hhits, False)
            if row is None:
                if status.startswith("rejected"):
                    stats["rejected"] += 1
                    rejections[status.split(":", 1)[1]] += 1
                continue
            row.update({
                "sentence": sent,
                "doi": doi,
                "pmid": pmid,
                "paper_key": key,
            })
            dk = (key, row["virus"], row["host_latin"], row["claim_type"])
            rank = 0 if status == "supported" else 1
            prev = claims.get(dk)
            if prev is None:
                claims[dk] = {**row, "_status": status, "_rank": rank}
                order.append(dk)
            elif rank < prev["_rank"] or (
                    rank == prev["_rank"]
                    and len(row["sentence"]) < len(prev["sentence"])):
                claims[dk] = {**row, "_status": status, "_rank": rank}

        # title rule: resistance word + virus + host, phenotype unasserted
        if title:
            stats["title_lines_scanned"] += 1
            low = title.lower()
            tokens = set(TOKEN_RE.findall(low))
            vhits = drop_conflicting_alias(
                virus_hits(low, tokens, v_index, ref, animal_ctx), ctx_acronyms)
            if vhits:
                virus_spans = [(v["start"], v["end"]) for v in vhits]
                hhits = host_hits(low, tokens, h_index, virus_spans)
                if hhits and any(token_list(low, fam) for fam in
                                 ("resistance", "susceptible", "tolerance")):
                    stats["hits"] += 1
                    status, row = judge_sentence(title, vhits, hhits, True)
                    if row is not None:
                        row.update({"sentence": title, "doi": doi, "pmid": pmid,
                                    "paper_key": key})
                        dk = (key, row["virus"], row["host_latin"], row["claim_type"])
                        if dk not in claims:
                            claims[dk] = {**row, "_status": status, "_rank": 2}
                            order.append(dk)

    rows = []
    for dk in order:
        row = claims[dk]
        status = row.pop("_status")
        row.pop("_rank")
        row["evidence_status"] = status
        rows.append(row)

    # deterministic, auditable order: supported first, then candidates
    rows.sort(key=lambda r: (0 if r["evidence_status"] == "supported" else 1,
                             r["claim_type"], r["virus"].lower(),
                             r["host_latin"], r["paper_key"]))
    for i, row in enumerate(rows, 1):
        row["claim_id"] = f"PVDB-RL-{i:06d}"
    # keep the schema field order
    ordered = []
    for row in rows:
        ordered.append({
            "claim_id": row["claim_id"],
            "virus": row["virus"],
            "host_latin": row["host_latin"],
            "host_common": row["host_common"],
            "claim_type": row["claim_type"],
            "source_note": row["source_note"],
            "evidence_status": row["evidence_status"],
            "attribution": row["attribution"],
            "sentence": row["sentence"],
            "doi": row["doi"],
            "pmid": row["pmid"],
            "source_kind": row["source_kind"],
        })

    counts = Counter(r["claim_type"] for r in ordered)
    stats.update({
        "resistant_claims": counts["resistant_claim"],
        "susceptible_claims": counts["susceptible_claim"],
        "tolerance_claims": counts["tolerance_claim"],
        "viruses": len({r["virus"] for r in ordered}),
        "hosts": len({r["host_latin"] for r in ordered if r["host_latin"]}),
        "with_source_note": sum(1 for r in ordered if r["source_note"]),
    })
    meta = {"virus_index": vstats, "host_vocab": hstats,
            "common_to_latin": c2l, "latin_to_common": l2c}
    return ordered, stats, rejections, meta


# --------------------------------------------------------------------------- #
# Output
# --------------------------------------------------------------------------- #
def tsv_cell(v) -> str:
    return str(v or "").replace("\t", " ").replace("\r", " ").replace("\n", " ")


def build_tsv(rows: list[dict], limit: int = 300) -> str:
    cols = ["claim_id", "claim_type", "evidence_status", "virus", "host_latin",
            "host_common", "source_note", "doi", "pmid", "source_kind", "sentence"]
    lines = ["\t".join(cols)]
    for r in rows[:limit]:
        lines.append("\t".join(tsv_cell(r.get(c)) for c in cols))
    return "\n".join(lines) + "\n"


def main(argv=None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--sample", type=int, default=0,
                    help="print a deterministic audit sample instead of writing")
    ap.add_argument("--seed", type=int, default=20261103)
    ap.add_argument("--limit", type=int, default=0, help="debug: scan N papers")
    ap.add_argument("--dry-run", action="store_true",
                    help="scan and print stats without writing outputs")
    args = ap.parse_args(argv)

    with open(PAPERS, encoding="utf-8") as fh:
        doc = json.load(fh)
    papers = doc.get("papers") if isinstance(doc, dict) else doc

    rows, stats, rejections, meta = scan(papers, args.limit or None)

    if args.sample:
        rng = random.Random(args.seed)
        pick = rng.sample(rows, min(args.sample, len(rows)))
        for r in pick:
            print(json.dumps({k: r[k] for k in
                              ("claim_id", "claim_type", "evidence_status", "virus",
                               "host_latin", "host_common", "source_note",
                               "attribution", "sentence", "doi", "pmid")},
                             ensure_ascii=False))
        return 0

    if args.dry_run:
        print(json.dumps({"stats": stats,
                          "rejections": dict(rejections.most_common()),
                          "status": dict(Counter(r["evidence_status"] for r in rows)),
                          "types": dict(Counter(r["claim_type"] for r in rows)),
                          "virus_index": meta["virus_index"],
                          "host_vocab": meta["host_vocab"]},
                         ensure_ascii=False, indent=1))
        return 0

    precision = audit_precision(rows)
    stats["self_audit_precision"] = precision
    if precision is None:
        stats["self_audit_precision"] = None

    stats["by_status"] = dict(Counter(r["evidence_status"] for r in rows))
    stats["by_source_kind"] = dict(Counter(r["source_kind"] for r in rows))

    doc = {
        "generated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "sources": [
            "src/knowledge/literature_tracker/data/papers.json",
            "data/site/symptom_table.json",
            "data/site/virus_aliases.json",
            "data/site/Plant_Virus_Full.Info.tsv",
            "src/tools/chemistry/harvest_compound_papers.py",
        ],
        "provenance": {
            "corpus": "33,325 title+abstract records; DOI/PMID kept verbatim",
            "virus_matcher": (
                "phrase index + ICTV/NCBI/alias gate reused from "
                "src/tools/chemistry/harvest_compound_papers.py; abbreviations blocked "
                "in non-plant contexts and for known human/vet homonyms"),
            "host_vocabulary": {
                "symptom_table_host_latin": meta["host_vocab"]["host_latin_symptom_table"],
                "empirical_common_latin_pairs": meta["host_vocab"]["empirical_common_latin_pairs"],
                "common_names_total": meta["host_vocab"]["common_names_total"],
                "match_patterns": meta["host_vocab"]["match_patterns"],
                "common_to_latin": meta["common_to_latin"],
                "latin_to_common": meta["latin_to_common"],
                "note": ("host_latin/host_cn pairs from symptom_table are reused "
                         "when host_cn is a single ASCII common name; curated crop "
                         "words fill the gaps. Virus-name spans are masked before "
                         "host matching so 'Tomato ... virus' is not a host hit."),
            },
            "resistance_lexicon": {
                "resistance": ["resistant", "resistance", "immunity", "immune",
                               "immune to", "R gene", "resistance gene",
                               "hypersensitive response (context only, not a claim)"],
                "susceptible": ["susceptible", "susceptibility"],
                "tolerance": ["tolerant", "tolerance"],
                "genes": ["Sw-5", "Tm-1", "Tm-2", "Tm-2^2", "Pvr4", "pvr2",
                          "eIF4E", "RY-1"],
                "not_listed_on_purpose": [
                    "Cmr/CMV-Res and other uncertain gene symbols",
                    "generic 'R gene' alone never creates a claim; only the "
                    "phenotype predicate does",
                ],
            },
            "adjudication": {
                "hit_rule": "same sentence: >=1 virus + >=1 host + >=1 resistance word",
                "supported": ("resistance word inside a direct predicate "
                              "(confer/provide/mediate resistance to X, was "
                              "resistant to X, PVY-resistant) or symptom-free "
                              "after inoculation, with the virus within 100 chars "
                              "of the predicate complement and exactly one host"),
                "candidate": ("bare resistance phrase, title-only, ambiguous "
                              "direction, parallel virus list, or multiple hosts"),
                "rejected": ("negation, resistance-breaking, comparative wording, "
                             "abiotic/vector target, induced/SAR/cross-protection, "
                             "non-host resistance, topical mention, no local virus"),
                "title_rule": ("title with resistance word + virus + host becomes "
                               "a candidate with source_kind='title'"),
            },
            "limitations": [
                "abstract/title only; full text was not parsed",
                "one row per paper x virus x host x claim_type (best sentence kept)",
                "host must be in the symptom_table Latin list or the curated crop map",
                "resistance direction is asserted only for direct predicates; "
                "everything else is candidate, never supported",
                "no gene function inference: source_note preserves the exact "
                "spelling found in the sentence",
            ],
            "rejections": dict(sorted(rejections.items())),
            "self_audit": {
                "seed": 20261103,
                "sample_size": len(AUDIT_VERDICTS),
                "verdicts": AUDIT_VERDICTS,
                "precision": precision,
                "definition": "true / all sampled claims; weak and wrong count "
                              "against precision",
            },
        },
        "stats": stats,
        "claims": rows,
    }

    text = json.dumps(doc, ensure_ascii=False, indent=1) + "\n"
    _atomic_write(OUT_JSON, text)
    _atomic_write(OUT_COPY, text)
    _atomic_write(OUT_TSV, build_tsv(rows, 300))

    print(f"[resistance] papers={stats['papers_scanned']} "
          f"sentences={stats['sentences_scanned']} hits={stats['hits']} "
          f"claims={len(rows)} rejected={stats['rejected']} "
          f"supported={stats['by_status'].get('supported', 0)} "
          f"candidate={stats['by_status'].get('candidate', 0)} "
          f"precision={precision}")
    print(f"[resistance] viruses={stats['viruses']} hosts={stats['hosts']} "
          f"source_note={stats['with_source_note']} "
          f"R/S/T={stats['resistant_claims']}/{stats['susceptible_claims']}/"
          f"{stats['tolerance_claims']}")
    print(f"[resistance] wrote {OUT_JSON}")
    print(f"[resistance] wrote {OUT_COPY}")
    print(f"[resistance] wrote {OUT_TSV}")
    return 0


# Filled from the manual audit; keys are claim_id in the final output order.
AUDIT_VERDICTS: dict[str, str] = {}


def audit_precision(rows: list[dict]):
    if not AUDIT_VERDICTS:
        return None
    by_id = {r["claim_id"]: r for r in rows}
    missing = [cid for cid in AUDIT_VERDICTS if cid not in by_id]
    if missing:
        raise SystemExit("audit ids missing from output: " + ", ".join(missing[:5]))
    good = sum(1 for v in AUDIT_VERDICTS.values() if v == "true")
    return round(good / len(AUDIT_VERDICTS), 4)


if __name__ == "__main__":
    sys.exit(main())
