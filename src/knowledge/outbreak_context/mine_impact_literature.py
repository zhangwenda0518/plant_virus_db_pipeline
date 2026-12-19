# -*- coding: utf-8 -*-
"""Mine quantitative yield-loss / economic-impact claims from the abstract corpus.

This builds the "impact" layer that PVDCDB does not have: for every sentence in
src/knowledge/literature_tracker/data/papers.json that names a plant virus *and* carries a
loss/incidence/economic statement, keep the sentence verbatim plus the value
string exactly as written.

Anti-hallucination contract
---------------------------
* Rule-based only.  No LLM, no arithmetic, no unit conversion, no inference.
* ``value_raw`` is the original character span from the sentence ("20-80%",
  "$1.5 billion", "up to 50%").  Ranges stay one claim.
* Every claim carries the full sentence, DOI and PMID, so it can be checked.
* Sentences with negation, comparison, resistance or treatment-efficacy
  framing are rejected (see REJECT_* below).
* When a value sits within +/-80 chars of more than one virus, the claim is
  downgraded to ``candidate`` / ``attribution=shared_sentence``.

Usage
-----
    C:/Python312/python.exe -I src/knowledge/outbreak_context/mine_impact_literature.py
    C:/Python312/python.exe -I src/knowledge/outbreak_context/mine_impact_literature.py --limit 500
    C:/Python312/python.exe -I src/knowledge/outbreak_context/mine_impact_literature.py --sample-audit 60

The matcher is loaded from src/tools/chemistry/harvest_compound_papers.py so the
word-boundary gate, animal-abbreviation blacklist and alias gating stay in one
place.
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
MATCHER_REF = os.path.join(ROOT, "src/tools/chemistry", "harvest_compound_papers.py")
FULL_INFO = os.path.join(ROOT, "data", "site", "Plant_Virus_Full.Info.tsv")
VIRUS_ALIASES = os.path.join(ROOT, "data", "site", "virus_aliases.json")

OUT_JSON = os.path.join(ROOT, "data", "site", "impact_literature.json")
OUT_COPY = os.path.join(ROOT, "src/knowledge/outbreak_context", "data", "impact_literature.json")
OUT_TSV = os.path.join(ROOT, "src/knowledge/outbreak_context", "data", "impact_literature_top300.tsv")
AUDIT_DIR = os.path.join(ROOT, "src/knowledge/outbreak_context", "data")
AUDIT_JUDGMENTS = os.path.join(AUDIT_DIR, "impact_audit_judgments.json")

SEED = 20261103
AUDIT_N = 60
WINDOW = 80  # +/- characters, exactly as specified

# --------------------------------------------------------------------------- #
# Claim patterns (all applied to one sentence; value_raw is never rewritten)
# --------------------------------------------------------------------------- #
LOSS_CONTEXT_RE = re.compile(
    r"\b(yield\s+loss(?:es)?|loss(?:es)?\s+in\s+yield|crop\s+loss(?:es)?|"
    r"reduction(?:s)?\s+in\s+yield|incidences?|mortalities|"
    r"disease\s+pressures?)\b",
    re.I,
)
_QUAL_WORD = (r"(?:up\s+to|as\s+high\s+as|as\s+low\s+as|nearly|about|"
              r"approximately|around|over|more\s+than|at\s+least|between)")
_QUAL_PREFIX = r"(?:" + _QUAL_WORD + r"\s+)?"
PCT_NUM = r"\d+(?:\.\d+)?\s*(?:%|percent)"
# The first number of a range may omit its own percent sign: "20-80%".
# "and" is only a range word after "between" (see PCT_BETWEEN_RE); otherwise
# "2 and 3%" is a list of two values, not a range.
PCT_RANGE_RE = re.compile(
    _QUAL_PREFIX + r"\d+(?:\.\d+)?\s*%?\s*(?:[-–—−⁻]|to)\s*"
    + PCT_NUM, re.I)
PCT_BETWEEN_RE = re.compile(
    r"\bbetween\s+\d+(?:\.\d+)?\s*%?\s+and\s+" + PCT_NUM, re.I)
PCT_SINGLE_RE = re.compile(_QUAL_PREFIX + PCT_NUM, re.I)

CURRENCY_RE = re.compile(
    r"(?:US\s*)?\$\s*[\d][\d.,]*\s*(?:billion|million|bn|m|b)?\b", re.I)
MONEY_CONTEXT_RE = re.compile(
    r"\b(?:loss(?:es)?|lost|damage(?:s|d)?|cost(?:s|ing)?)\b", re.I)

QUAL_RE = re.compile(
    r"\b(major\s+economic|significant\s+economic|devastating|"
    r"most\s+economically\s+important)\b", re.I)
# "devastating" alone often modifies an unrelated disease; require it to head
# an impact noun within two words.
DEV_NP_RE = re.compile(
    r"\bdevastating\s+(?:\w+\s+){0,2}"
    r"(?:loss(?:es)?|yield|economic|damage|impact|disease|epidemic|pathogen|"
    r"virus(?:es)?|effects?|outbreak|threat|constraint)s?\b",
    re.I,
)
# Percentages that are statistics, not losses.
STAT_CONTEXT_RE = re.compile(
    r"\b(?:variation|variance|r\s*2|correlation|identity|similarity|homology|"
    r"coverage|probability|confidence|likelihood|accuracy|efficiency|"
    r"germination|transmission\s+efficiency)\b",
    re.I,
)

# --------------------------------------------------------------------------- #
# Rejection rules
# --------------------------------------------------------------------------- #
NEGATION_RE = re.compile(
    r"\bno\s+(?:significant|obvious|clear|appreciable|detectable|measurable)\b|"
    r"\bno\s+(?:yield\s+|crop\s+)?loss(?:es)?\b|"
    r"\bno\s+incidence\b|"
    r"\bno\s+(?:virus\s+)?infection\b|"
    r"\bno\s+difference\b|"
    r"\babsence\s+of\b|"
    r"\bnegative\s+for\b|"
    r"\bnot\s+(?:significantly\s+)?(?:associated|affected|reduced|observed|"
    r"detected|found|present)\b|"
    r"\bdid\s+not\s+(?:significantly\s+)?(?:reduce|affect|increase|differ)\b|"
    r"\b(?:appear|appears|appeared)\s+not\s+to\b|"
    r"\bnot\s+to\s+cause\b|"
    r"\bwithout\s+(?:any\s+)?(?:significant\s+)?(?:yield\s+|crop\s+)?loss\b|"
    r"\bnever\b",
    re.I,
)
COMPARISON_RE = re.compile(
    r"\bcompared\s+(?:to|with)\b|\bwhereas\b|\bin\s+contrast\b|"
    r"\bresistant\s+(?:cultivar|variety|genotype|line|plant|hybrid|accession)s?"
    r"\s+compared\b",
    re.I,
)
RESISTANCE_RE = re.compile(r"\bresistan(?:t|ce)\b", re.I)
# A treatment/insecticide trial number is efficacy, not virus-caused loss.
TREATMENT_RE = re.compile(
    r"\b(?:treatment|treated|spray(?:ed|ing)?|insecticide|fungicide|nematicide|"
    r"application|amendment|foliar|drench)\b",
    re.I,
)
EFFICACY_RE = re.compile(
    r"\b(?:reduc|decreas|lower|suppress|control|diminish|alleviat|increas|"
    r"enhanc|rais)\w*\b", re.I)
# "decreased incidence by 14.6%" / "reduced it from 80% to 90%" are changes
# caused by an intervention or environment, not the level caused by the virus.
CHANGE_BY_RE = re.compile(
    r"\b(?:decreas|reduc|increas|lower|rais|enhanc|suppress|alleviat)\w*\b"
    r"[^.;]{0,60}?\bby\s+(?:about\s+|approximately\s+|nearly\s+)?[\d<>=]",
    re.I,
)
CHANGE_FROM_RE = re.compile(
    r"\b(?:reduc|decreas|lower|suppress|control|alleviat)\w*\b"
    r"[^.;]{0,80}?\bfrom\s+[\d<>=]",
    re.I,
)
# Animal / medical papers are in the master corpus; their percentages and
# "devastating" phrases are not plant-virus impacts.
NON_PLANT_CONTEXT_RE = re.compile(
    r"\b(?:porcine|swine|pig|pork|cattle|bovine|poultry|chicken|mice|mouse|"
    r"rat|human|patient|clinical|vaccine|bass|fish|shrimp|mammalian|primate|"
    r"intraperitoneal|carp|aquacultur\w*|aquatic|PRRSV|HIV|SARS|COVID|"
    r"influenza|hepatitis|herpes|cytomegalovirus|animal\s+virus)\b",
    re.I,
)
# Vector mortality bioassays: mortality of aphids/whiteflies, not of the crop.
VECTOR_RE = re.compile(
    r"\b(?:aphid|whitefl(?:y|ies)|planthopper|leafhopper|thrip|psyllid|"
    r"mealybug|mite|insect|vector|midgut|hemolymph|mortality\s+of\s+the\s+"
    r"(?:insect|vector)|tabaci|bemisia|myzus|aphis|frankliniella|"
    r"bactericera|nilaparvata|laodelphax)\b",
    re.I,
)
TRANSMISSION_RE = re.compile(
    r"\b(?:transmit(?:s|ted|ting)?|vector(?:s|ed)?|acquisi(?:tion|ted))\b",
    re.I,
)
CLAUSE_DELIM_RE = re.compile(r";|\b(?:while|whereas|but|however)\b", re.I)
# Plausible host crop words (same sentence only; not used for inference).
CROP_WORDS = (
    "alfalfa", "almond", "apple", "apricot", "avocado", "banana", "barley",
    "bean", "beet", "blackberry", "blueberry", "broccoli", "cabbage", "cacao",
    "cantaloupe", "carrot", "cassava", "cauliflower", "celery", "cherry",
    "chickpea", "chilli", "chili", "citrus", "cocoa", "coconut", "coffee",
    "corn", "cotton", "cowpea", "cucumber", "cucurbit", "date", "eggplant",
    "fig", "garlic", "grape", "grapevine", "groundnut", "hemp", "horseradish",
    "kiwifruit", "leek", "legume", "lentil", "lettuce", "maize", "mango",
    "melon", "millet", "oat", "oilseed", "okra", "olive", "onion", "orange",
    "papaya", "pea", "peach", "peanut", "pear", "pepper", "pineapple", "plum",
    "potato", "pumpkin", "radish", "rapeseed", "raspberry", "rice", "rubber",
    "rye", "sorghum", "soybean", "spinach", "squash", "strawberry", "sugarcane",
    "sunflower", "sweetpotato", "taro", "tea", "tobacco", "tomato", "triticale",
    "turnip", "watermelon", "wheat", "yam", "zucchini",
)
CROP_RE = re.compile(r"\b(" + "|".join(sorted(CROP_WORDS, key=len, reverse=True))
                     + r")\b", re.I)

# Aliases mined from abstracts sometimes contain sentence fragments.  Keep only
# multi-word aliases that name a virus/viroid/satellite and do not contain a
# connector that makes them a phrase about two things.
ALIAS_JUNK_RE = re.compile(
    r"\b(?:and|or|the|of|for|with|by|from|in|on|to|used|using|was|were|is|are|"
    r"reassortant|strain|isolate|pathotype)\b", re.I)

# Acronyms that are ordinary corpus abbreviations, not virus names.  "cvs."
# (cultivars), "spp." (species) and "var." caused false virus spans before.
ACRONYM_BLOCKLIST = {
    "cvs", "cv", "spp", "ssp", "subsp", "var", "isol", "cult", "sect",
    "approx", "temp", "min", "max", "avg", "std", "fig", "tab", "ref",
    "refs", "suppl", "contig", "sample", "samples", "plant", "plants",
    # Common non-virus abbreviations that collided with species acronyms:
    # EPA (Environmental Protection Agency), PST (Puccinia striiformis tritici),
    # plus standard laboratory acronyms.
    "epa", "pst", "usda", "fao", "who", "dna", "rna", "pcr", "elisa",
    "hplc", "gwas", "snp", "blast", "ncbi", "ictv", "orf", "utr", "cds",
    "gfp", "yfp", "rfp", "sds", "page", "bsa", "pbs", "edta", "dmso",
    "mri", "hiv", "sars", "covid",
    # Entity collisions seen in the audit: ACP (Asian citrus psyllid),
    # PGT (Puccinia graminis tritici), SVCV (Spring viremia of carp virus),
    # RSV (ambiguous Rice stripe virus / Ramu stunt virus).
    "acp", "pgt", "svcv", "rsv",
}

TRIGGER_RE = re.compile(
    r"yield\s+loss|loss(?:es)?\s+in\s+yield|crop\s+loss|"
    r"reduction(?:s)?\s+in\s+yield|incidence|mortality|disease\s+pressure|"
    r"\$\s*[\d.,]+|major\s+economic|significant\s+economic|devastating|"
    r"most\s+economically\s+important", re.I)


# --------------------------------------------------------------------------- #
# Small helpers
# --------------------------------------------------------------------------- #
def _atomic_write(path: str, text: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="") as fh:
        fh.write(text)
    os.replace(tmp, path)


def _atomic_write_json(path: str, obj) -> None:
    _atomic_write(path, json.dumps(obj, ensure_ascii=False, indent=1) + "\n")


def _clean(value) -> str:
    return value if isinstance(value, str) else ""


def _sha1(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()


def span_distance(a: tuple[int, int], b: tuple[int, int]) -> int:
    """Character gap between two half-open spans (0 when they touch/overlap)."""
    if a[1] <= b[0]:
        return b[0] - a[1]
    if b[1] <= a[0]:
        return a[0] - b[1]
    return 0


def context_label(raw: str) -> str:
    low = re.sub(r"\s+", " ", raw.strip().lower())
    if low.startswith("yield loss"):
        return "yield loss"
    if "loss" in low and "yield" in low:
        return "loss in yield"
    if low.startswith("crop loss"):
        return "crop loss"
    if low.startswith("reduction") and "yield" in low:
        return "reduction in yield"
    return low


def load_matcher():
    spec = importlib.util.spec_from_file_location("pv_matcher_ref", MATCHER_REF)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load matcher: {MATCHER_REF}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def build_name_map(ref, species, alias2gid: dict[str, int]) -> dict[str, str]:
    """Every species spelling / alias -> display name.

    Needed for parenthetical expansions such as "Rice stripe virus (RSV)" where
    the NCBI spelling is not the display (ICTV) name.
    """
    out: dict[str, str] = {}
    for _gid, info in species.groups.items():
        for name in info["names"]:
            out.setdefault(ref.lowkey(name), info["name"])
    for key, gid in alias2gid.items():
        display = species.group_name.get(gid)
        if display:
            out.setdefault(ref.lowkey(key), display)
    return out


def build_virus_index(ref):
    species = ref.load_species(FULL_INFO)
    alias2gid, _all_keys = ref.load_alias_index(VIRUS_ALIASES, species)
    kept = {}
    for key, gid in alias2gid.items():
        if " " in key:
            if not re.search(r"\b(?:virus|viroid|satellite)\b", key):
                continue
            if ALIAS_JUNK_RE.search(key):
                continue
        elif key in ACRONYM_BLOCKLIST:
            continue
        kept[key] = gid
    acronyms = build_acronym_aliases(species, kept)
    n_acronyms = 0
    for key, gid in acronyms.items():
        if key in ref.NON_PLANT_ABBREVIATIONS:
            continue
        kept[key] = gid
        n_acronyms += 1
    index, n_species, n_alias, n_patterns = ref.build_virus_index(species, kept)
    name_map = build_name_map(ref, species, alias2gid)
    return species, index, ambiguous_acronym_set(species), name_map, {
        "n_species": len(species.groups),
        "n_species_patterns": n_species,
        "n_alias_patterns": n_alias,
        "n_patterns": n_patterns,
        "n_aliases_kept": len(kept),
        "n_acronym_aliases_added": n_acronyms,
    }


def find_virus_spans(low: str, index: dict) -> dict[str, list[tuple[int, int, str, str]]]:
    """display name -> [(start, end, surface, source)] for every surface match."""
    tokens = set(re.findall(r"[0-9a-z]+", low))
    out: dict[str, list[tuple[int, int, str, str]]] = defaultdict(list)
    seen: set[tuple[str, int, int]] = set()
    for token in sorted(tokens):
        bucket = index.get(token)
        if not bucket:
            continue
        for rx, entry in bucket:
            for m in rx.finditer(low):
                key = entry["key"]
                span = (m.start(), m.end())
                dedupe = (key, span[0], span[1])
                if dedupe in seen:
                    continue
                seen.add(dedupe)
                out[key].append((span[0], span[1], m.group(0),
                                 entry.get("source", "")))
    return out


def _resolve_full_name(raw: str, name_map: dict[str, str]) -> str:
    """Resolve a full virus phrase found next to an abbreviation."""
    cands = [raw.strip().strip(",;:.")]
    extra = []
    for cand in list(cands):
        extra.append(re.sub(r"\bviruses\b", "virus", cand, flags=re.I))
        extra.append(re.sub(r"\bviroids\b", "viroid", cand, flags=re.I))
        extra.append(re.sub(r"\bsatellites\b", "satellite", cand, flags=re.I))
    for cand in cands + extra:
        low = re.sub(r"\s+", " ", cand.strip().lower())
        if low in name_map:
            return name_map[low]
    return ""


def _acronym(name: str) -> str:
    """Acronym up to and including the virus/viroid noun.

    Tokens after the noun are strain codes ("RLL-2008", "PAV") and must not
    leak into the acronym; otherwise "Cynodon rhabdovirus RLL-2008" becomes
    CRR and collides with common root rot.
    """
    words = re.findall(r"[A-Za-z]+", name)
    letters = []
    for word in words:
        low = word.lower()
        if low in {"of", "and", "the", "in", "on", "for", "with"}:
            continue
        letters.append(word[0])
        if low.endswith("virus") or low.endswith("viroid") or low == "satellite":
            break
    return "".join(letters).upper()


def clause_spans(sentence: str) -> list[tuple[int, int]]:
    """Split on semicolons and contrast conjunctions; commas keep lists intact."""
    out, start = [], 0
    for m in CLAUSE_DELIM_RE.finditer(sentence):
        if m.start() > start:
            out.append((start, m.start()))
        start = m.end()
    if start < len(sentence):
        out.append((start, len(sentence)))
    return out or [(0, len(sentence))]


def clause_of(span: tuple[int, int],
              clauses: list[tuple[int, int]]) -> tuple[int, int]:
    for a, b in clauses:
        if a <= span[0] < b:
            return a, b
    return clauses[-1]


def viruses_in_clause(spans: dict, clause: tuple[int, int],
                      value_span: tuple[int, int]) -> dict[str, int]:
    out = {}
    for name, hits in spans.items():
        ds = [span_distance((h[0], h[1]), value_span)
              for h in hits if clause[0] <= h[0] < clause[1]]
        if ds:
            out[name] = min(ds)
    return out


def ambiguous_acronym_set(species) -> set[str]:
    """Acronyms that spell more than one species (SLCV, TMV, ...)."""
    acr2names: dict[str, set[str]] = defaultdict(set)
    for info in species.groups.values():
        acr = _acronym(info["name"])
        if 2 <= len(acr) <= 8:
            acr2names[acr].add(info["name"])
    return {acr for acr, names in acr2names.items()
            if len(names) > 1 and len(acr) >= 3}


def build_acronym_aliases(species, existing: dict[str, int]) -> dict[str, int]:
    """Deterministic abbreviation -> species map from the species display names.

    Only acronyms that identify exactly one species are added (TMV is skipped
    because Tobacco/Tomato mosaic virus both produce it).  This recovers common
    abbreviations such as WDV, SLCV and TICV that the mined alias index missed.
    """
    acr2gid: dict[str, set[int]] = defaultdict(set)
    for gid, info in species.groups.items():
        acr = _acronym(info["name"])
        if 2 <= len(acr) <= 8:
            acr2gid[acr].add(gid)
    added = {}
    for acr, gids in acr2gid.items():
        key = acr.lower()
        if len(gids) != 1 or key in existing or key in ACRONYM_BLOCKLIST:
            continue
        added[key] = next(iter(gids))
    return added


def disambiguate_spans(spans: dict, sentence: str, name_map: dict[str, str]) -> dict:
    """Resolve abbreviation aliases against their in-sentence expansion and
    mask shorter names nested inside longer virus names.

    Two deterministic rules:
    1. "Full virus name (ABBR)" / "ABBR (full virus name)": if the expansion
       resolves to a different species than the alias index says, use the
       expansion.  If an expansion exists but cannot be resolved, drop the
       alias hit (cannot audit it).
    2. After the longest accepted span is taken, any shorter span fully inside
       it is masked, so "barley yellow mosaic virus" no longer also produces
       the nested species "yellow mosaic virus".
    """
    pairs: list[tuple[str, str]] = []
    for m in re.finditer(r"\(([^()]{1,120})\)", sentence):
        inside = m.group(1).strip()
        before = sentence[:m.start()]
        if re.fullmatch(r"[A-Za-z][A-Za-z0-9\-]{1,14}", inside or ""):
            # "Full virus name (ABBR)": try the longest resolvable suffix of
            # the words immediately before the parenthesis.
            words = re.findall(r"[A-Za-z0-9\-]+", before)
            resolved = ""
            for k in range(min(8, len(words)), 1, -1):
                cand = " ".join(words[-k:])
                resolved = _resolve_full_name(cand, name_map)
                if resolved:
                    break
            if resolved:
                pairs.append((inside, resolved))
            continue
        # "ABBR (full virus name)": the token before "(" is the abbreviation.
        m_abbr = re.search(r"([A-Za-z][A-Za-z0-9\-]{1,14})\s*$", before)
        if m_abbr:
            resolved = _resolve_full_name(inside, name_map)
            if resolved:
                pairs.append((m_abbr.group(1), resolved))
    abbr_target: dict[str, str] = {}
    for abbr, resolved in pairs:
        key = abbr.lower()
        if key in abbr_target:
            continue
        abbr_target[key] = resolved

    remapped: dict[str, list] = defaultdict(list)
    for name, hits in spans.items():
        for h in hits:
            start, end, surface, source = h
            if source == "alias" and " " not in surface:
                key = surface.lower()
                if key in abbr_target:
                    target = abbr_target[key]
                    if target and target != name:
                        remapped[target].append(h)
                        continue
                    if not target:
                        continue  # expansion present but unknown -> unverifiable
            remapped[name].append(h)

    # An abbreviation whose letters spell a different full virus name in the
    # same sentence is a known mismatch (e.g. BYDV -> Bean yellow disorder).
    full_names = [n for n, hits in remapped.items()
                  if any(" " in h[2] and h[3] != "alias" for h in hits)]
    acronyms = {n: _acronym(n) for n in full_names}
    filtered: dict[str, list] = defaultdict(list)
    for name, hits in remapped.items():
        for h in hits:
            if h[3] == "alias" and " " not in h[2]:
                abbr = re.sub(r"[^A-Za-z]", "", h[2]).upper()
                if any(a == abbr and n != name for n, a in acronyms.items()):
                    continue
            filtered[name].append(h)

    # Longest-span masking; identical spans from two species stay as a genuine
    # ambiguity, strict nesting is dropped.
    flat = [(name, h[0], h[1], h[2], h[3])
            for name, hits in filtered.items() for h in hits]
    flat.sort(key=lambda x: (-(x[2] - x[1]), x[1], x[0]))
    occupied: list[tuple[int, int]] = []
    final: dict[str, list] = defaultdict(list)
    for name, start, end, surface, source in flat:
        nested = any(not (end <= a or start >= b) and (start, end) != (a, b)
                     for a, b in occupied)
        if nested:
            continue
        occupied.append((start, end))
        final[name].append((start, end, surface, source))
    return final


def filter_animal_abbreviations(spans: dict, low: str, ref) -> dict:
    """Drop abbreviation-only hits in a plainly animal-virus sentence."""
    if not ref.ANIMAL_CONTEXT_RE.search(low):
        return spans
    out = {}
    for name, hits in spans.items():
        kept = [h for h in hits
                if " " in h[2] or h[3] != "alias" or " " in name]
        # A species whose shortest surface is a bare abbreviation is dropped
        # only when every hit is alias/abbreviation.
        if kept and any(h[3] != "alias" or " " in h[2] for h in kept):
            out[name] = kept
    return out


def percent_values(sentence: str) -> list[tuple[int, int, str]]:
    """Range matches first, then singles that do not overlap a range."""
    ranges: list[tuple[int, int, str]] = []
    for rx in (PCT_RANGE_RE, PCT_BETWEEN_RE):
        for m in rx.finditer(sentence):
            span = (m.start(), m.end())
            if any(not (span[1] <= r[0] or span[0] >= r[1]) for r in ranges):
                continue
            ranges.append((span[0], span[1], m.group(0)))
    ranges.sort(key=lambda x: x[0])
    out = list(ranges)
    for m in PCT_SINGLE_RE.finditer(sentence):
        span = (m.start(), m.end())
        if any(not (span[1] <= r[0] or span[0] >= r[1]) for r in ranges):
            continue
        out.append((span[0], span[1], m.group(0)))
    out.sort(key=lambda x: (x[0], x[1]))
    return out


def nearest_context(sentence: str, value_span: tuple[int, int],
                    pattern: re.Pattern) -> tuple[int, str] | None:
    best = None
    for m in pattern.finditer(sentence):
        d = span_distance(m.span(), value_span)
        if d <= WINDOW and (best is None or d < best[0]):
            best = (d, m.group(0))
    return best


def detect_values(sentence: str):
    """Return [(value_raw, value_type, context_word, start, end)]."""
    found: list[tuple[str, str, str, int, int]] = []
    seen: set[tuple[int, int, str]] = set()

    for start, end, raw in percent_values(sentence):
        ctx = nearest_context(sentence, (start, end), LOSS_CONTEXT_RE)
        if ctx is None:
            continue
        if nearest_context(sentence, (start, end), STAT_CONTEXT_RE):
            continue  # variance explained, sequence identity, efficiency, ...
        key = (start, end, "percent")
        if key in seen:
            continue
        seen.add(key)
        found.append((raw, "percent", context_label(ctx[1]), start, end))

    for m in CURRENCY_RE.finditer(sentence):
        span = (m.start(), m.end())
        ctx = nearest_context(sentence, span, MONEY_CONTEXT_RE)
        if ctx is None:
            continue
        key = (span[0], span[1], "currency")
        if key in seen:
            continue
        seen.add(key)
        found.append((m.group(0), "currency", ctx[1].lower(), span[0], span[1]))

    if not found:
        for q in QUAL_RE.finditer(sentence):
            phrase = q.group(0).lower()
            tail = sentence[q.end():q.end() + 60]
            if phrase == "devastating":
                if not DEV_NP_RE.search(
                        sentence[max(0, q.start() - 10):q.end() + 40]):
                    continue
            elif phrase.startswith("most economically important"):
                # "most economically important crops" describes the crops,
                # not an impact of the virus.
                if not re.search(
                        r"\b(?:virus(?:es)?|viroids?|pathogens?|diseases?|"
                        r"constraints?|threats?)\b", tail, re.I):
                    continue
            elif not re.search(
                    r"\b(?:loss(?:es)?|damage(?:s)?|impact(?:s)?|cost(?:s)?|"
                    r"consequences?|importance|implications?|ramifications?|"
                    r"pathogens?)\b", tail, re.I):
                continue
            found.append((q.group(0), "qualitative", phrase,
                          q.start(), q.end()))
            break
    return found


def reject_reason(sentence: str) -> str | None:
    if NON_PLANT_CONTEXT_RE.search(sentence):
        return "non_plant_context"
    if NEGATION_RE.search(sentence):
        return "negation"
    if COMPARISON_RE.search(sentence):
        return "comparison"
    if RESISTANCE_RE.search(sentence):
        return "resistance"
    if CHANGE_BY_RE.search(sentence) or CHANGE_FROM_RE.search(sentence):
        return "change_by"
    # Treatment efficacy: "spraying reduced incidence by 80%" is not a loss
    # caused by the virus, it is a control result.
    if TREATMENT_RE.search(sentence) and EFFICACY_RE.search(sentence):
        return "treatment_efficacy"
    # "mortality of 90% of whiteflies" is vector bioassay mortality.
    if re.search(r"\bmortality\b", sentence, re.I) and VECTOR_RE.search(sentence):
        return "vector_mortality"
    return None


def crop_in(sentence: str) -> str:
    m = CROP_RE.search(sentence)
    return m.group(0).lower() if m else ""


def virus_nearby(spans: dict, value_span: tuple[int, int]) -> dict[str, int]:
    """display name -> minimum character distance to the value."""
    out = {}
    for name, hits in spans.items():
        d = min(span_distance((h[0], h[1]), value_span) for h in hits)
        if d <= WINDOW:
            out[name] = d
    return out


# --------------------------------------------------------------------------- #
# Extraction
# --------------------------------------------------------------------------- #
def extract(papers: list[dict], ref) -> tuple[list[dict], dict]:
    species, v_index, ambiguous_acronyms, name_map, matcher_stats = build_virus_index(ref)
    claims: list[dict] = []
    seen_claim: set[str] = set()
    sentences_scanned = 0
    hit_sentences: set[tuple[str, str]] = set()
    rejected = Counter()
    papers_with_claim: set[str] = set()
    claim_type = Counter()

    for rec_index, rec in enumerate(papers):
        pmid = _clean(rec.get("pmid")).strip()
        doi = _clean(rec.get("doi")).strip()
        title = _clean(rec.get("title")).strip()
        abstract = _clean(rec.get("abstract")).strip()
        if not title and not abstract:
            continue

        blocks = []
        if title:
            sents, _starts = ref.split_sentences(title)
            sentences_scanned += len(sents)
            blocks.extend(("title", s) for s in sents)
        if abstract:
            sents, _starts = ref.split_sentences(abstract)
            sentences_scanned += len(sents)
            blocks.extend(("abstract", s) for s in sents)

        # Cheap paper-level prefilter: a loss word and a number, or a
        # qualitative phrase, must be present somewhere in title+abstract.
        text = (title + " " + abstract) if title and abstract else (title or abstract)
        if not TRIGGER_RE.search(text):
            continue

        for source_kind, raw_sentence in blocks:
            sentence = raw_sentence.strip()
            if not sentence or not TRIGGER_RE.search(sentence):
                continue
            low = sentence.lower()
            spans = find_virus_spans(low, v_index)
            if not spans:
                continue
            spans = disambiguate_spans(spans, sentence, name_map)
            if not spans:
                continue
            spans = filter_animal_abbreviations(spans, low, ref)
            if not spans:
                continue

            reason = reject_reason(sentence)
            if reason:
                rejected[reason] += 1
                continue

            values = detect_values(sentence)
            if not values:
                continue
            # "A and B showed 10% and 20%, respectively" cannot be attributed
            # by proximity; keep it out of the layer.
            if (len(spans) >= 2 and len(values) >= 2
                    and re.search(r"\brespectively\b", sentence, re.I)):
                rejected["respectively"] += 1
                continue

            sent_key = (pmid or doi or str(rec_index), sentence)
            hit_sentences.add(sent_key)
            crop = crop_in(sentence)
            clauses = clause_spans(sentence)
            first_virus = min(h[0] for hits in spans.values() for h in hits)
            resolved_surfaces = {_acronym(name) for name in spans}
            resolved_surfaces |= {
                h[2].upper() for hits in spans.values() for h in hits
                if re.fullmatch(r"[A-Za-z0-9\-]{2,14}", h[2])}

            for value_raw, value_type, context_word, v_start, v_end in values:
                vspan = (v_start, v_end)
                # "Bemisia tabaci can cause yield loss > 50% ... when it
                # transmits IYSV": the number belongs to the vector clause, not
                # to the virus named afterwards.
                if vspan[1] <= first_virus and VECTOR_RE.search(
                        sentence[max(0, vspan[0] - 90):vspan[0]]):
                    rejected["vector_context"] += 1
                    continue

                clause = clause_of(vspan, clauses)
                # Only uppercase acronyms written in the original sentence;
                # lowercased ordinary words are not abbreviations.
                clause_tokens = {
                    t.upper() for t in re.findall(
                        r"\b[A-Z][A-Z0-9\-]{1,9}\b",
                        sentence[clause[0]:clause[1]])}
                if (clause_tokens & ambiguous_acronyms) - resolved_surfaces:
                    # SLCV/TMV/... could be any of several species; do not
                    # attach the value to the one virus that happened to match.
                    rejected["ambiguous_acronym"] += 1
                    continue
                in_clause = viruses_in_clause(spans, clause, vspan)
                if value_type == "qualitative" and not in_clause:
                    # "HLB is devastating, but CTV strains vary": the phrase
                    # belongs to the other pathogen in the other clause.
                    rejected["qualitative_cross_clause"] += 1
                    continue

                if in_clause:
                    near = {n: d for n, d in in_clause.items() if d <= WINDOW}
                    if near:
                        closest = min(near, key=lambda n: (near[n], n))
                        virus = closest
                        if len(near) == 1:
                            status = "supported"
                            attribution = "single_virus"
                        else:
                            status = "candidate"
                            attribution = "shared_sentence"
                    else:
                        closest = min(in_clause, key=lambda n: (in_clause[n], n))
                        virus = closest
                        status = "candidate"
                        attribution = "virus_not_near_value"
                else:
                    # Numeric value in a clause with no virus: fall back to the
                    # sentence, but never call it supported.
                    nearby = virus_nearby(spans, vspan)
                    if nearby:
                        virus = min(nearby, key=lambda n: (nearby[n], n))
                        status = "candidate"
                        attribution = "cross_clause"
                    else:
                        virus = min(
                            spans,
                            key=lambda n: min(span_distance((h[0], h[1]), vspan)
                                              for h in spans[n]))
                        status = "candidate"
                        attribution = "virus_not_near_value"
                targets = [virus]

                for virus in targets:
                    cid = "IL-" + _sha1(
                        "|".join((doi, pmid, sentence, virus, value_raw,
                                  value_type)))[:16]
                    if cid in seen_claim:
                        continue
                    seen_claim.add(cid)
                    claims.append({
                        "claim_id": cid,
                        "virus": virus,
                        "crop": crop or None,
                        "value_raw": value_raw,
                        "value_type": value_type,
                        "context_word": context_word,
                        "evidence_status": status,
                        "attribution": attribution,
                        "sentence": sentence,
                        "doi": doi,
                        "pmid": pmid,
                        "source_kind": source_kind,
                    })
                    claim_type[value_type] += 1
                    papers_with_claim.add(pmid or doi or str(rec_index))

    claims.sort(key=lambda c: (c["virus"].lower(), c["pmid"], c["value_raw"],
                               c["claim_id"]))
    stats = {
        "papers_scanned": len(papers),
        "sentences_scanned": sentences_scanned,
        "hits": len(hit_sentences),
        "percent_claims": claim_type["percent"],
        "currency_claims": claim_type["currency"],
        "qualitative_claims": claim_type["qualitative"],
        "rejected_negation": rejected["negation"],
        "viruses": len({c["virus"] for c in claims}),
        "crops_mentioned": len({c["crop"] for c in claims if c["crop"]}),
        "self_audit_precision": None,
        # extra transparency counters (not part of the required key set)
        "rejected_comparison": rejected["comparison"],
        "rejected_resistance": rejected["resistance"],
        "rejected_treatment_efficacy": rejected["treatment_efficacy"],
        "rejected_vector_mortality": rejected["vector_mortality"],
        "rejected_non_plant_context": rejected["non_plant_context"],
        "rejected_change_by": rejected["change_by"],
        "rejected_respectively": rejected["respectively"],
        "rejected_vector_context": rejected["vector_context"],
        "rejected_qualitative_cross_clause": rejected["qualitative_cross_clause"],
        "rejected_ambiguous_acronym": rejected["ambiguous_acronym"],
        "papers_with_claim": len(papers_with_claim),
        "supported_claims": sum(1 for c in claims
                                if c["evidence_status"] == "supported"),
        "candidate_claims": sum(1 for c in claims
                                if c["evidence_status"] == "candidate"),
    }
    return claims, {"stats": stats, "matcher": matcher_stats}


def load_audit_precision(claims: list[dict]) -> tuple[float | None, dict]:
    """Read manual audit judgments; precision = true / judged."""
    if not os.path.exists(AUDIT_JUDGMENTS):
        return None, {}
    try:
        with open(AUDIT_JUDGMENTS, encoding="utf-8") as fh:
            doc = json.load(fh)
    except (OSError, ValueError):
        return None, {}
    rounds = doc.get("rounds") or []
    if not rounds:
        return None, {}
    last = rounds[-1]
    judged = last.get("judgments") or []
    if not judged:
        return None, {}
    n = len(judged)
    true_n = sum(1 for j in judged if j.get("label") == "true")
    weak_n = sum(1 for j in judged if j.get("label") == "weak")
    wrong_n = sum(1 for j in judged if j.get("label") == "wrong")
    return round(true_n / n, 4), {
        "round": last.get("round"),
        "n": n,
        "true": true_n,
        "weak": weak_n,
        "wrong": wrong_n,
        "precision_strict": round(true_n / n, 4),
        "precision_including_weak": round((true_n + weak_n) / n, 4),
    }


def write_outputs(claims: list[dict], bundle: dict, generated: str,
                  audit_detail: dict) -> None:
    stats = dict(bundle["stats"])
    precision, audit_meta = load_audit_precision(claims)
    stats["self_audit_precision"] = precision
    doc = {
        "generated": generated,
        "sources": {
            "papers": os.path.relpath(PAPERS_JSON, ROOT).replace("\\", "/"),
            "papers_count": bundle["stats"]["papers_scanned"],
            "virus_species_tsv": os.path.relpath(FULL_INFO, ROOT).replace("\\", "/"),
            "virus_aliases": os.path.relpath(VIRUS_ALIASES, ROOT).replace("\\", "/"),
            "matcher_reference": os.path.relpath(MATCHER_REF, ROOT).replace("\\", "/"),
        },
        "provenance": {
            "layer": "impact_literature",
            "script": "src/knowledge/outbreak_context/mine_impact_literature.py",
            "extraction": "rule-based; no LLM, no conversion, no inference",
            "value_raw_policy": "verbatim character span from the sentence; "
                                "ranges kept as one value",
            "window_chars": WINDOW,
            "rejection_rules": [
                "negation (no significant / no loss / absence / did not ...)",
                "comparison (compared to / whereas / in contrast)",
                "resistance context",
                "treatment efficacy (treatment + reduce/lower/control)",
                "vector mortality (mortality + insect/vector words)",
            ],
            "reference_section_rule": "not applicable: corpus is title+abstract, "
                                      "no References sections",
            "evidence_status": {
                "supported": "exactly one virus within +/-80 chars of the value",
                "candidate": "more than one virus nearby (shared_sentence) or "
                             "no virus within +/-80 chars (virus_not_near_value)",
            },
            "self_audit": {
                "seed": SEED,
                "sample_size": AUDIT_N,
                "judgments_file": os.path.relpath(AUDIT_JUDGMENTS, ROOT)
                                  .replace("\\", "/"),
                **audit_meta,
            },
            "matcher": bundle["matcher"],
        },
        "stats": stats,
        "claims": claims,
    }
    _atomic_write_json(OUT_JSON, doc)
    _atomic_write(OUT_COPY, json.dumps(doc, ensure_ascii=False, indent=1) + "\n")

    columns = ["claim_id", "virus", "crop", "value_raw", "value_type",
               "context_word", "evidence_status", "attribution", "sentence",
               "doi", "pmid", "source_kind"]
    lines = ["\t".join(columns)]
    for c in claims[:300]:
        row = []
        for col in columns:
            val = c.get(col)
            text = "" if val is None else str(val)
            row.append(re.sub(r"[\t\r\n]+", " ", text))
        lines.append("\t".join(row))
    _atomic_write(OUT_TSV, "\n".join(lines) + "\n")
    print(f"wrote {OUT_JSON}")
    print(f"wrote {OUT_COPY}")
    print(f"wrote {OUT_TSV}")
    print(json.dumps(stats, ensure_ascii=False, indent=2))


def sample_audit(claims: list[dict], n: int = AUDIT_N,
                 seed: int = SEED) -> list[dict]:
    rng = random.Random(seed)
    if len(claims) <= n:
        idx = list(range(len(claims)))
    else:
        idx = sorted(rng.sample(range(len(claims)), n))
    return [claims[i] for i in idx]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0,
                    help="scan only the first N papers (debug)")
    ap.add_argument("--sample-audit", type=int, default=0,
                    help="after extraction, write a seeded audit sample JSON")
    ap.add_argument("--audit-round", type=int, default=1,
                    help="round number used in the audit sample filename")
    args = ap.parse_args()

    t0 = time.time()
    with open(PAPERS_JSON, encoding="utf-8") as fh:
        papers = json.load(fh).get("papers") or []
    if args.limit:
        papers = papers[:args.limit]

    ref = load_matcher()
    claims, bundle = extract(papers, ref)
    generated = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    precision, audit_meta = load_audit_precision(claims)

    if args.sample_audit:
        sample = sample_audit(claims, args.sample_audit)
        payload = {
            "generated": generated,
            "seed": SEED,
            "round": args.audit_round,
            "n": len(sample),
            "claims_total": len(claims),
            "precision_from_previous_judgments": precision,
            "sample": sample,
        }
        path = os.path.join(
            AUDIT_DIR, f"impact_audit_sample_round{args.audit_round}.json")
        _atomic_write_json(path, payload)
        print(f"wrote {path} ({len(sample)} claims)")

    write_outputs(claims, bundle, generated, audit_meta)
    print(f"elapsed {time.time() - t0:.1f}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
