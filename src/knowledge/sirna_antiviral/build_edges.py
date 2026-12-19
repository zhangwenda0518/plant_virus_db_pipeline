# -*- coding: utf-8 -*-
"""Build siRNA <-> plant-virus association tables from the harvested corpus.

Pipeline
--------
1. lexicon   : plant-virus species, common names and abbreviations come from the
               platform's own reference tables — ICTV ``data/site/VMR_MSL41.txt``
               (authoritative names + abbreviations) restricted to the species in
               ``data/site/Plant_Virus_Ref.Info.tsv``; NCBI synonyms from
               ``data/site/species_aliases.tsv``.
2. gate      : a paper is kept only if title+abstract carry BOTH an siRNA-family
               term and a plant term.
3. extract   : per paper we detect virus species (full/common name or
               abbreviation), host plant, siRNA modality, RNAi pathway gene, VSR
               protein and the effect verb; every detection keeps its sentence.
4. classify  : evidence tier per paper, confidence per edge.
5. write     : data/sirna_literature.tsv, data/sirna_virus_edges.tsv,
               data/sirna_pathway_edges.tsv, data/abbrev_resolution.json,
               out/sirna_by_virus.tsv, out/summary.json

Rules (deterministic, no model call)
------------------------------------
TIER
  experimental_intervention : engineered/exogenous siRNA modality + effect verb
                              + virus
  mechanistic               : pathway gene or VSR protein + virus + silencing words
  profiling                 : vsiRNA + sequencing/profile terms
  review                    : pub_type/title says review/perspective/advances
  mention                   : siRNA + virus only

CONFIDENCE (per edge)
  high   : virus full/common name co-occurs with the siRNA sentence
  medium : abbreviation in a paper whose tier >= profiling
  low    : abbreviation only in the mention tier

ABBREVIATION CONFLICTS
  65 abbreviations map to >1 ICTV species (e.g. both *Cucumovirus CMV* and
  *Caulimovirus tessellobrassicae* are abbreviated CMV in VMR).  A conflicting
  abbreviation is resolved by (a) genus name present in the sentence, (b) genus
  name present in the document, (c) a small literature-priority table.  Anything
  still unresolved is dropped and counted — never guessed.
"""
from __future__ import annotations

import csv
import json
import os
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone

MODULE = os.path.abspath(os.path.dirname(__file__))
ROOT = os.path.abspath(os.path.join(MODULE, "..", "..", ".."))
RAW = os.path.join(MODULE, "data", "raw")
DATA = os.path.join(MODULE, "data")
OUT = os.path.join(MODULE, "out")

REF_INFO = os.path.join(ROOT, "data", "site", "Plant_Virus_Ref.Info.tsv")
ALIASES = os.path.join(ROOT, "data", "site", "species_aliases.tsv")
VMR = os.path.join(ROOT, "data", "site", "VMR_MSL41.txt")

# Abbreviations used in the literature for the *dominant* species when the
# context gives no clue (kept deliberately short; everything else is dropped).
PREFERRED = {
    "CMV": "Cucumovirus CMV",
    "AMV": "Alfamovirus AMV",
    "RYMV": "Sobemovirus RYMV",
    "BPMV": "Comovirus siliquae",
    "CPMV": "Comovirus vignae",
    "PVA": "Potyvirus atuberosi",
    "CLRV": "Nepovirus avii",
    "PMV": "Panicovirus panici",
    "MMV": "Alphanucleorhabdovirus maydis",
    "HLV": "Carlavirus latenshippeastri",
    "PLV": "Carlavirus latenspassiflorae",
    "BBSV": "Comovirus viciae",
    "WYMV": "Bymovirus triticitessellati",
    "MYFV": "Bromovirus MYFV",
    "RYMV_CUE": "",
}
HOST_CUE = {
    "Cucumovirus CMV": ["cucumber", "cucumis", "cucurbit", "melon", "squash"],
    "Caulimovirus tessellobrassicae": ["cauliflower", "brassica", "camv"],
    "Alfamovirus AMV": ["alfalfa", "lucerne", "medicago"],
    "Sobemovirus RYMV": ["rice", "oryza"],
    "Comovirus siliquae": ["bean", "phaseolus"],
    "Comovirus vignae": ["cowpea", "vigna"],
    "Potyvirus atuberosi": ["potato", "solanum tuberosum"],
    "Nepovirus avii": ["citrus", "cherry", "prunus"],
}

STOP_NAME_WORDS = {"the", "a", "an", "and", "or", "of", "in", "on", "for", "with", "from"}

SIRNA_FAMILY = re.compile(
    r"small interfering RNA|siRNA|vsiRNA|RNA silencing|RNA interference|RNAi|"
    r"double-stranded RNA|dsRNA|hairpin RNA|hpRNA|ihpRNA|amiRNA|artificial microRNA|"
    r"virus-derived small RNA|virus-derived siRNA|small RNA|sRNA|"
    r"post-transcriptional gene silencing|PTGS",
    re.I,
)
PLANT_TERM = re.compile(
    r"\bplant(s|ed)?\b|Arabidopsis|Nicotiana|tobacco|tomato|Solanum|rice|Oryza|"
    r"maize|Zea mays|cucumber|Cucumis|melon|Cucurbita|pepper|Capsicum|potato|"
    r"wheat|Triticum|barley|Hordeum|soybean|Glycine max|common bean|Phaseolus|"
    r"cowpea|Vigna|pea|Pisum|grapevine|Vitis|citrus|Citrus|apple|Malus|banana|Musa|"
    r"cassava|Manihot|sugarcane|Saccharum|lettuce|Lactuca|spinach|Spinacia|"
    r"Chenopodium|beet|Beta vulgaris|cotton|Gossypium|orchid|Phalaenopsis|"
    r"petunia|Petunia|canola|Brassica|crop|cultivar|horticultural|weed",
    re.I,
)

MODALITY = {
    "vsiRNA": re.compile(
        r"vsiRNA|viral small interfering RNA|virus-derived small interfering RNA|"
        r"virus-derived siRNA|virus-derived small RNA|viral siRNA|viral small RNA", re.I),
    "synthetic_siRNA": re.compile(
        r"synthetic siRNA|chemically synthesized siRNA|in vitro transcribed siRNA|"
        r"esiRNA|exogenous siRNA|exogenous small interfering RNA|siRNA duplex|"
        r"siRNA treatment|siRNA application|siRNA spray", re.I),
    "exogenous_dsRNA": re.compile(
        r"exogenous dsRNA|dsRNA spray|RNA spray|spray-induced gene silencing|SIGS|"
        r"topical application of dsRNA|dsRNA application|dsRNA treatment|"
        r"foliar spray|root uptake of dsRNA|dsRNA delivery|nanocarrier", re.I),
    "hpRNA_transgene": re.compile(
        r"hairpin RNA|hpRNA|ihpRNA|intron-hairpin|inverted repeat|"
        r"hairpin construct|dsRNA-producing transgene", re.I),
    "amiRNA": re.compile(r"amiRNA|artificial microRNA|artificial miRNA|synthetic microRNA", re.I),
    "siRNA_transgene": re.compile(
        r"siRNA transgenic|transgenic siRNA|siRNA-expressing|siRNA construct|"
        r"small interfering RNA transgene", re.I),
    "pathway_mutant": re.compile(
        r"dcl2|dcl4|dcl2/dcl4|ago1|ago2|ago4|rdr1|rdr6|hen1|sgs3|hst|"
        r"dicer-like|argonaute|rna-dependent rna polymerase", re.I),
}
PATHWAY_GENES = {
    "DCL1": re.compile(r"\bDCL1\b", re.I),
    "DCL2": re.compile(r"\bDCL2\b", re.I),
    "DCL3": re.compile(r"\bDCL3\b", re.I),
    "DCL4": re.compile(r"\bDCL4\b", re.I),
    "AGO1": re.compile(r"\bAGO1\b", re.I),
    "AGO2": re.compile(r"\bAGO2\b", re.I),
    "AGO4": re.compile(r"\bAGO4\b", re.I),
    "AGO7": re.compile(r"\bAGO7\b", re.I),
    "RDR1": re.compile(r"\bRDR1\b", re.I),
    "RDR6": re.compile(r"\bRDR6\b", re.I),
    "HEN1": re.compile(r"\bHEN1\b", re.I),
    "SGS3": re.compile(r"\bSGS3\b", re.I),
    "HST": re.compile(r"\bHST\b|\bHASTY\b", re.I),
    "NRPD1": re.compile(r"\bNRPD1\b|\bPol IV\b", re.I),
    "NRPE1": re.compile(r"\bNRPE1\b|\bPol V\b", re.I),
}
VSR_NAME = re.compile(
    r"\bHC-Pro\b|\bP19\b|\bP0\b|\bP1\b|\bP38\b|\bP69\b|\b2b\b|\b3a\b|\b4b\b|"
    r"\bgamma-?b\b|γb|\bp25\b|\bNSs\b|\bNS3\b|\bAC2\b|\bTrAP\b|\bC2\b|\bV2\b|"
    r"\bβC1\b|\bbetaC1\b|\bP6\b|\bP15\b|\bp27\b", re.I)
VSR_CONTEXT = re.compile(r"silencing suppress|suppressor of RNA silencing|VSR", re.I)

EFFECT = {
    "resistance_conferred": re.compile(
        r"conferr?ed (complete |high[- ]level |broad[- ]spectrum )?(resistance|immunity)|"
        r"resistant plants|resistance was (achieved|obtained|observed)|"
        r"conferred resistance|enhanced resistance|broad[- ]spectrum resistance|"
        r"protected against|protection against", re.I),
    "accumulation_reduced": re.compile(
        r"(virus|viral|accumulation|titre|titer|load)[^.]{0,60}(reduced|decreased|lowered|diminished)|"
        r"reduced (viral|virus|accumulation)|decreased viral|less virus|"
        r"inhibit(ed|s|ion of)? (viral )?(replication|accumulation)", re.I),
    "symptom_attenuated": re.compile(
        r"attenuat|mild(er)? symptom|reduced symptom|symptom(less| reduction)|"
        r"alleviat|delayed symptom", re.I),
    "silencing_suppressed": re.compile(
        r"suppress(es|ed|ion of)? (RNA silencing|gene silencing|silencing|PTGS)|"
        r"counter[- ]defen|block(s|ed)? silencing|inhibit(s|ed)? silencing", re.I),
    "susceptibility_increased": re.compile(
        r"enhanced susceptibility|more susceptible|increased susceptibility|"
        r"compromised resistance", re.I),
}

WORD_RE = re.compile(r"[A-Za-z][A-Za-z0-9'’\-]*")
SENT_SPLIT = re.compile(r"(?<=[.!?])\s+")


def split_sentences(text: str) -> list[str]:
    return [s.strip() for s in SENT_SPLIT.split(text or "") if s.strip()]


# ---------------------------------------------------------------------------
# lexicon
# ---------------------------------------------------------------------------
def load_plant_species() -> dict:
    """species -> {family, genus} from the platform reference table."""
    out = {}
    with open(REF_INFO, encoding="utf-8", errors="replace") as fh:
        for row in csv.DictReader(fh, delimiter="\t"):
            sp = (row.get("Species_ICTV") or "").strip()
            if not sp:
                continue
            ent = out.setdefault(sp, {"family": "", "genus": "", "records": 0})
            ent["family"] = ent["family"] or (row.get("VMR_Family") or "").strip()
            ent["genus"] = ent["genus"] or (row.get("VMR_Genus") or "").strip()
            ent["records"] += 1
    return out


def load_vmr(species: dict) -> None:
    """Attach common names + abbreviations from ICTV VMR (exemplar rows first)."""
    with open(VMR, encoding="utf-8", errors="replace") as fh:
        rd = csv.DictReader(fh, delimiter="\t")
        rows = [r for r in rd]
    # exemplar rows first so their virus name wins as the display name
    rows.sort(key=lambda r: 0 if (r.get("Exemplar or additional isolate") or "").strip() == "E" else 1)
    for r in rows:
        sp = (r.get("Species") or "").strip()
        ent = species.get(sp)
        if not ent:
            continue
        ent.setdefault("common", "")
        ent.setdefault("names", set())
        ent.setdefault("abbrevs", set())
        vname = (r.get("Virus name(s)") or "").strip()
        if vname and not ent["common"]:
            ent["common"] = vname
        if vname and 6 < len(vname) < 90:
            ent["names"].add(vname)
        for a in re.split(r"[;,|]", r.get("Virus name abbreviation(s)") or ""):
            a = a.strip()
            if 2 < len(a) <= 12 and re.fullmatch(r"[A-Za-z0-9\-]+", a):
                ent["abbrevs"].add(a)


def load_aliases(species: dict) -> None:
    with open(ALIASES, encoding="utf-8", errors="replace") as fh:
        for row in csv.DictReader(fh, delimiter="\t"):
            sp = (row.get("ictv_name") or "").strip()
            ent = species.get(sp)
            if not ent:
                continue
            for n in re.split(r"[;|]", row.get("ncbi_names") or ""):
                n = n.strip()
                if 8 < len(n) < 90:
                    ent.setdefault("names", set()).add(n)


def squash(text: str) -> str:
    """Drop case, hyphens and spaces so ICTV/GenBank spelling variants match."""
    return re.sub(r"[^a-z0-9]", "", (text or "").lower())


def build_indexes(species: dict):
    """name -> species for unambiguous names, name -> {species} for collisions.

    Two safeguards against the placeholder-species trap seen in GenBank-only
    labels (e.g. a bare "Yellow mosaic virus" record whose phrase is a suffix of
    dozens of real viruses and would otherwise swallow "zucchini yellow mosaic
    virus"):
      * names that are only a generic suffix shared by >=3 other names are
        dropped unless the species is an ICTV exemplar with a curated name;
      * every remaining name is matched longest-first in find_names().
    """
    all_keys = set()
    for sp, ent in species.items():
        for n in set(ent.get("names", ())) | {sp}:
            key = re.sub(r"\s+", " ", n.strip().lower())
            if len(key) > 4:
                all_keys.add(key)
    suffix_hits = Counter()
    for key in all_keys:
        for other in all_keys:
            if other != key and other.endswith(" " + key):
                suffix_hits[key] += 1

    name2sp, name_amb = {}, defaultdict(set)
    name_sq_all = defaultdict(set)
    abbr2sp = defaultdict(set)
    for sp, ent in species.items():
        curated = bool(ent.get("common"))
        for n in set(ent.get("names", ())) | {sp}:
            key = re.sub(r"\s+", " ", n.strip().lower())
            if len(key) <= 4:
                continue
            if not curated and suffix_hits[key] >= 3 and len(key.split()) <= 4:
                name2sp.pop(key, None)
                name_amb.pop(key, None)
                continue
            if key in name2sp and name2sp[key] != sp:
                name_amb[key].add(name2sp.pop(key))
                name_amb[key].add(sp)
            elif key in name_amb:
                name_amb[key].add(sp)
            else:
                name2sp[key] = sp
                sq = squash(key)
                if len(sq) >= 10:
                    name_sq_all[sq].add(sp)
        for a in ent.get("abbrevs", ()):
            abbr2sp[a].add(sp)
    # a collision on the squashed key makes it unusable as a fallback
    name_sq = {k: next(iter(v)) for k, v in name_sq_all.items() if len(v) == 1}
    return name2sp, name_amb, abbr2sp, name_sq


# ---------------------------------------------------------------------------
# extraction
# ---------------------------------------------------------------------------
def resolve_name(key: str, cands: set, sentence: str, doc: str,
                 species: dict) -> tuple[str | None, str]:
    """Disambiguate a virus name shared by several species (same genus/host cue)."""
    if len(cands) == 1:
        return next(iter(cands)), "unique"
    low_s = sentence.lower()
    for sp in sorted(cands):
        genus = (species[sp].get("genus") or "").lower()
        if genus and genus in low_s:
            return sp, "genus_in_sentence"
    for sp in sorted(cands):
        for cue in HOST_CUE.get(sp, []):
            if cue in low_s:
                return sp, "host_cue_sentence"
    # document-level genus mention is weaker; only use it when a single candidate fits
    low_d = doc.lower()
    fitting = [sp for sp in sorted(cands)
               if (species[sp].get("genus") or "").lower()
               and (species[sp].get("genus") or "").lower() in low_d]
    if len(fitting) == 1:
        return fitting[0], "genus_in_document"
    return None, "unresolved"


def find_names(text: str, name2sp: dict, name_amb: dict, species: dict,
               log: Counter, name_sq: dict | None = None) -> dict:
    """Match species names as lower-cased windows, longest match first."""
    hits = {}
    for sent in split_sentences(text):
        tokens = [t.lower() for t in WORD_RE.findall(sent)]
        i = 0
        while i < len(tokens):
            matched = False
            for n in range(min(8, len(tokens) - i), 1, -1):
                chunk = tokens[i:i + n]
                if chunk[0] in STOP_NAME_WORDS or chunk[-1] in STOP_NAME_WORDS:
                    continue
                key = " ".join(chunk)
                sp = name2sp.get(key)
                if sp is None and name_sq:
                    sp = name_sq.get(squash(key))
                how = "unique"
                if sp is None and key in name_amb:
                    sp, how = resolve_name(key, name_amb[key], sent, text, species)
                    if sp is None:
                        log[f"ambiguous_name:{key}"] += 1
                        continue
                if sp:
                    rec = hits.setdefault(sp, {"full": False, "abbrev": "",
                                               "sentence": "", "name": ""})
                    rec["full"] = True
                    rec["sentence"] = sent
                    rec["name"] = rec["name"] or key
                    if how != "unique":
                        rec.setdefault("resolution", how)
                    i += n
                    matched = True
                    break
            if not matched:
                i += 1
    return hits


def resolve_abbrev(abbr: str, cands: set, sentence: str, doc: str,
                   species: dict) -> tuple[str | None, str]:
    if len(cands) == 1:
        return next(iter(cands)), "unique"
    low_s, low_d = sentence.lower(), doc.lower()
    for sp in sorted(cands):
        genus = (species[sp].get("genus") or "").lower()
        if genus and genus in low_s:
            return sp, "genus_in_sentence"
    for sp in sorted(cands):
        genus = (species[sp].get("genus") or "").lower()
        if genus and genus in low_d:
            return sp, "genus_in_document"
    for sp in sorted(cands):
        for cue in HOST_CUE.get(sp, []):
            if cue in low_s:
                return sp, "host_cue_sentence"
    pref = PREFERRED.get(abbr)
    if pref in cands:
        return pref, "preferred_table"
    return None, "unresolved"


def find_abbrevs(text: str, abbr2sp: dict, species: dict, log: Counter) -> dict:
    hits = {}
    for sent in split_sentences(text):
        for tok in WORD_RE.findall(sent):
            if tok not in abbr2sp or len(tok) < 3:
                continue
            sp, how = resolve_abbrev(tok, abbr2sp[tok], sent, text, species)
            if sp is None:
                log[f"unresolved:{tok}"] += 1
                continue
            rec = hits.setdefault(sp, {"full": False, "abbrev": "", "sentence": ""})
            if not rec["abbrev"]:
                rec["abbrev"] = tok
                rec["sentence"] = sent
            if how != "unique":
                rec.setdefault("resolution", how)
    return hits


HOST_MAP = [
    (r"Nicotiana benthamiana|N\.\s*benthamiana", "Nicotiana benthamiana"),
    (r"Nicotiana tabacum|tobacco", "Nicotiana tabacum"),
    (r"Nicotiana glutinosa|N\.\s*glutinosa", "Nicotiana glutinosa"),
    (r"Nicotiana clevelandii|N\.\s*clevelandii", "Nicotiana clevelandii"),
    (r"Arabidopsis thaliana|A\.\s*thaliana|arabidopsis", "Arabidopsis thaliana"),
    (r"Solanum lycopersicum|Lycopersicon|tomato", "Solanum lycopersicum"),
    (r"Solanum tuberosum|potato", "Solanum tuberosum"),
    (r"Capsicum annuum|pepper", "Capsicum annuum"),
    (r"Oryza sativa|\brice\b", "Oryza sativa"),
    (r"Zea mays|\bmaize\b|\bcorn\b", "Zea mays"),
    (r"Cucumis sativus|\bcucumber\b", "Cucumis sativus"),
    (r"Cucumis melo|\bmelon\b", "Cucumis melo"),
    (r"Citrullus lanatus|watermelon", "Citrullus lanatus"),
    (r"Cucurbita", "Cucurbita spp."),
    (r"Triticum aestivum|\bwheat\b", "Triticum aestivum"),
    (r"Hordeum vulgare|\bbarley\b", "Hordeum vulgare"),
    (r"Glycine max|soybean", "Glycine max"),
    (r"Phaseolus vulgaris|common bean", "Phaseolus vulgaris"),
    (r"Vigna unguiculata|cowpea", "Vigna unguiculata"),
    (r"Pisum sativum|\bpea\b", "Pisum sativum"),
    (r"Vitis vinifera|grapevine", "Vitis vinifera"),
    (r"Citrus", "Citrus spp."),
    (r"Malus domestica|\bapple\b", "Malus domestica"),
    (r"Musa|banana", "Musa spp."),
    (r"Manihot esculenta|cassava", "Manihot esculenta"),
    (r"Saccharum|sugarcane", "Saccharum spp."),
    (r"Lactuca sativa|lettuce", "Lactuca sativa"),
    (r"Spinacia|spinach", "Spinacia oleracea"),
    (r"Chenopodium quinoa|C\.\s*quinoa", "Chenopodium quinoa"),
    (r"Chenopodium amaranticolor|C\.\s*amaranticolor", "Chenopodium amaranticolor"),
    (r"Beta vulgaris|sugar beet", "Beta vulgaris"),
    (r"Gossypium|\bcotton\b", "Gossypium spp."),
    (r"Phalaenopsis|orchid", "Phalaenopsis spp."),
    (r"Petunia", "Petunia spp."),
    (r"Brassica", "Brassica spp."),
    (r"Prunus", "Prunus spp."),
    (r"Fragaria|strawberry", "Fragaria spp."),
    (r"Allium|onion|garlic", "Allium spp."),
    (r"Sorghum", "Sorghum bicolor"),
    (r"Vicia faba|faba bean", "Vicia faba"),
    (r"Medicago", "Medicago spp."),
    (r"Populus|poplar", "Populus spp."),
    (r"Physalis", "Physalis spp."),
    (r"Euphorbia", "Euphorbia spp."),
    (r"Trifolium|clover", "Trifolium spp."),
]
HOST_RE = [(re.compile(p, re.I), name) for p, name in HOST_MAP]


def find_hosts(text: str) -> list[str]:
    return [name for rx, name in HOST_RE if rx.search(text)]


def detect(mods_map, text):
    return [k for k, rx in mods_map.items() if rx.search(text)]


def detect_vsr(text: str) -> list[str]:
    out = []
    for m in VSR_NAME.finditer(text):
        f = m.group(0).strip()
        if f not in out:
            out.append(f)
    return out


def detect_effects(text: str) -> list[str]:
    return [k for k, rx in EFFECT.items() if rx.search(text)]


def _name_variants(name: str) -> list[str]:
    """Squashed forms of a name and of its >=3-token sub-phrases (longest first)."""
    toks = [t for t in re.split(r"[^a-z0-9]+", name.lower()) if t]
    out = []
    for n in range(len(toks), 2, -1):
        for i in range(0, len(toks) - n + 1):
            v = "".join(toks[i:i + n])
            if len(v) >= 12:
                out.append(v)
    return out


def best_sentence_for(sentences, names, abbrs) -> tuple[str, bool]:
    """Pick the most informative sentence that actually names this virus.

    Returns (sentence, modality_or_effect_in_same_sentence). Sentences that do
    not carry the virus name are never used as edge evidence; that keeps every
    quote checkable against the edge it is attached to.
    """
    variants = []
    for n in names:
        if n:
            variants.extend(_name_variants(n))
    abbr_set = {a for a in abbrs if a}
    best, best_score, informative = "", 0.0, False
    for sent in sentences:
        sq_sent = squash(sent)
        if not (any(v in sq_sent for v in variants)
                or any(re.search(rf"(?<![A-Za-z0-9]){re.escape(a)}(?![A-Za-z0-9])", sent)
                       for a in abbr_set)):
            continue
        score = 3.0
        has_mod = bool(SIRNA_FAMILY.search(sent))
        has_effect = any(rx.search(sent) for rx in EFFECT.values())
        if has_mod:
            score += 2
        if has_effect:
            score += 1
        if VSR_NAME.search(sent):
            score += 1
        if score > best_score:
            best, best_score = sent, score
            # "sentence-level evidence" means the quote itself carries an RNAi
            # term; a bare effect verb (resistance, attenuated) is not enough.
            informative = has_mod
    return best, informative


def best_sentence(sentences, virus_names, abbrs) -> str:
    return best_sentence_for(sentences, virus_names, abbrs)[0]


def classify_tier(modalities, pathway, vsr, effects, text, pub_type, title) -> str:
    engineered = {"hpRNA_transgene", "amiRNA", "siRNA_transgene", "synthetic_siRNA", "exogenous_dsRNA"}
    if set(modalities) & engineered and effects:
        return "experimental_intervention"
    if (pathway or vsr) and re.search(r"suppress|silenc|antiviral|resistance|immunity", text, re.I):
        return "mechanistic"
    if "vsiRNA" in modalities and re.search(r"sequencing|deep sequencing|profile|survey|landscape", text, re.I):
        return "profiling"
    if re.search(r"\breview\b|perspective|advances|overview", f"{pub_type} {title}", re.I):
        return "review"
    return "mention"


def axis_for(modalities, pathway, vsr) -> str:
    if vsr:
        return "VSR_counter_defence"
    if set(modalities) & {"hpRNA_transgene", "amiRNA", "siRNA_transgene", "synthetic_siRNA"}:
        return "engineered_siRNA"
    if "exogenous_dsRNA" in modalities:
        return "exogenous_dsRNA_SIGS"
    if "vsiRNA" in modalities or pathway:
        return "natural_vsiRNA_biogenesis"
    return "general_RNAi"


def main() -> int:
    os.makedirs(DATA, exist_ok=True)
    os.makedirs(OUT, exist_ok=True)
    species = load_plant_species()
    load_vmr(species)
    load_aliases(species)
    name2sp, name_amb, abbr2sp, name_sq = build_indexes(species)
    conflicts = {a: sorted(s) for a, s in abbr2sp.items() if len(s) > 1}
    name_conflicts = {n: sorted(s) for n, s in name_amb.items()}
    print(f"[lexicon] species={len(species)} names={len(name2sp)} "
          f"ambiguous_names={len(name_conflicts)} abbrevs={len(abbr2sp)} "
          f"conflicting={len(conflicts)}", flush=True)

    raws = sorted(f for f in os.listdir(RAW) if f.startswith("corpus_merged_"))
    if not raws:
        print("no harvested corpus; run harvest_literature.py first", file=sys.stderr)
        return 2
    corpus_path = os.path.join(RAW, raws[-1])
    papers = [json.loads(line) for line in open(corpus_path, encoding="utf-8")]
    print(f"[corpus] {corpus_path}: {len(papers)} records", flush=True)

    lit_rows, edge_rows, pathway_rows = [], [], []
    edge_seq = 0
    dropped = Counter()
    abbrev_log = Counter()
    resolution_log = Counter()

    for p in papers:
        title = p.get("title") or ""
        abstract = p.get("abstract") or ""
        text = f"{title} . {abstract}"
        if not SIRNA_FAMILY.search(text):
            dropped["no_sirna_term"] += 1
            continue
        hosts = find_hosts(text)
        if not hosts and not PLANT_TERM.search(text):
            dropped["no_plant_term"] += 1
            continue

        viruses = find_names(text, name2sp, name_amb, species, abbrev_log, name_sq)
        for sp, rec in find_abbrevs(text, abbr2sp, species, abbrev_log).items():
            if sp in viruses:
                viruses[sp]["abbrev"] = viruses[sp]["abbrev"] or rec["abbrev"]
                if not viruses[sp]["sentence"]:
                    viruses[sp]["sentence"] = rec["sentence"]
            else:
                viruses[sp] = rec
        if not viruses:
            dropped["no_plant_virus"] += 1
            continue

        mods = detect(MODALITY, text)
        pathway = detect(PATHWAY_GENES, text)
        vsr = detect_vsr(text) if VSR_CONTEXT.search(text) else []
        effects = detect_effects(text)
        tier = classify_tier(mods, pathway, vsr, effects, text, p.get("pub_type") or "", title)
        axis = axis_for(mods, pathway, vsr)
        virus_species = sorted(viruses)
        sentences = split_sentences(abstract or title)
        quote = best_sentence(sentences, set(virus_species), {v["abbrev"] for v in viruses.values() if v["abbrev"]})
        common = {sp: species.get(sp, {}).get("common", "") for sp in virus_species}
        host_str = ";".join(hosts) if hosts else "unspecified"

        lit_rows.append({
            "paper_key": p.get("pmid") or p.get("doi") or title[:60],
            "pmid": p.get("pmid") or "",
            "doi": p.get("doi") or "",
            "year": p.get("year") or "",
            "journal": p.get("journal") or "",
            "title": title,
            "sources": ";".join([p.get("source") or ""] + list(p.get("query_labels") or [])),
            "tier": tier,
            "axis": axis,
            "n_virus": len(virus_species),
            "viruses": ";".join(virus_species),
            "virus_commons": ";".join(common[sp] for sp in virus_species),
            "hosts": host_str,
            "modalities": ";".join(mods),
            "pathway_genes": ";".join(pathway),
            "vsr_proteins": ";".join(vsr),
            "effects": ";".join(effects),
            "evidence_quote": quote,
        })

        for sp in virus_species:
            meta = viruses[sp]
            names = {sp, common[sp]} | ({meta.get("name")} if meta.get("name") else set())
            edge_quote, informative = best_sentence_for(
                sentences, names, {meta["abbrev"]} if meta["abbrev"] else set())
            if not edge_quote:
                # last resort: the sentence the match was actually found in
                edge_quote, informative = meta.get("sentence", ""), False
            edge_seq += 1
            resolution_log[meta.get("resolution", "unique")] += 1
            edge_rows.append({
                "edge_id": f"PVDB-SIRNA-{edge_seq:05d}",
                "pmid": p.get("pmid") or "",
                "doi": p.get("doi") or "",
                "year": p.get("year") or "",
                "journal": p.get("journal") or "",
                "virus_species": sp,
                "virus_common": common[sp],
                "virus_abbrev": meta["abbrev"],
                "virus_family": species.get(sp, {}).get("family", ""),
                "virus_genus": species.get(sp, {}).get("genus", ""),
                "host": host_str,
                "axis": axis,
                "siRNA_modality": ";".join(mods),
                "pathway_genes": ";".join(pathway),
                "vsr_proteins": ";".join(vsr),
                "effect": ";".join(effects),
                "evidence_tier": tier,
                "evidence_scope": "sentence" if informative else "paper",
                "confidence": "high" if meta["full"] else ("medium" if tier != "mention" else "low"),
                "abbrev_resolution": meta.get("resolution", "unique"),
                "matched_name": meta.get("name") or sp,
                "evidence_quote": edge_quote,
            })
            for gene in pathway:
                pathway_rows.append({
                    "virus_species": sp,
                    "virus_common": common[sp],
                    "pathway_gene": gene,
                    "pmid": p.get("pmid") or "",
                    "year": p.get("year") or "",
                    "evidence_tier": tier,
                    "evidence_quote": edge_quote,
                })

    def write_tsv(path, rows, fields):
        with open(path, "w", encoding="utf-8", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=fields, delimiter="\t", extrasaction="ignore")
            w.writeheader()
            for r in rows:
                w.writerow(r)

    write_tsv(os.path.join(DATA, "sirna_literature.tsv"), lit_rows,
              list(lit_rows[0].keys()) if lit_rows else [])
    write_tsv(os.path.join(DATA, "sirna_virus_edges.tsv"), edge_rows,
              list(edge_rows[0].keys()) if edge_rows else [])
    write_tsv(os.path.join(DATA, "sirna_pathway_edges.tsv"), pathway_rows,
              ["virus_species", "virus_common", "pathway_gene", "pmid", "year",
               "evidence_tier", "evidence_quote"])

    with open(os.path.join(DATA, "abbrev_resolution.json"), "w", encoding="utf-8") as fh:
        json.dump({
            "note": "abbreviations mapping to >1 ICTV species; edges resolved by context "
                    "(genus/host cue) or the PREFERRED table, otherwise dropped",
            "abbrev_conflicts": conflicts,
            "name_conflicts": name_conflicts,
            "resolution_counts": dict(resolution_log),
            "dropped_unresolved": {k: v for k, v in abbrev_log.items() if k.startswith("unresolved")},
            "dropped_ambiguous_names": {k: v for k, v in abbrev_log.items()
                                        if k.startswith("ambiguous_name")},
        }, fh, ensure_ascii=False, indent=2)

    by_virus = defaultdict(lambda: {"papers": set(), "hosts": set(), "axes": Counter(),
                                    "tiers": Counter(), "genes": set(), "vsr": set(),
                                    "family": "", "abbrev": "", "common": ""})
    for e in edge_rows:
        v = by_virus[e["virus_species"]]
        v["papers"].add(e["pmid"] or e["doi"])
        v["hosts"].update(h for h in e["host"].split(";") if h and h != "unspecified")
        v["axes"][e["axis"]] += 1
        v["tiers"][e["evidence_tier"]] += 1
        v["genes"].update(g for g in e["pathway_genes"].split(";") if g)
        v["vsr"].update(g for g in e["vsr_proteins"].split(";") if g)
        v["family"] = v["family"] or e["virus_family"]
        v["abbrev"] = v["abbrev"] or e["virus_abbrev"]
        v["common"] = v["common"] or e["virus_common"]
    roll = []
    for sp, v in sorted(by_virus.items(), key=lambda kv: len(kv[1]["papers"]), reverse=True):
        roll.append({
            "virus_species": sp,
            "virus_common": v["common"],
            "virus_abbrev": v["abbrev"],
            "virus_family": v["family"],
            "n_papers": len(v["papers"]),
            "n_hosts": len(v["hosts"]),
            "hosts": ";".join(sorted(v["hosts"])),
            "top_axis": v["axes"].most_common(1)[0][0] if v["axes"] else "",
            "n_experimental": v["tiers"].get("experimental_intervention", 0),
            "n_mechanistic": v["tiers"].get("mechanistic", 0),
            "pathway_genes": ";".join(sorted(v["genes"])),
            "vsr_proteins": ";".join(sorted(v["vsr"])[:8]),
        })
    write_tsv(os.path.join(OUT, "sirna_by_virus.tsv"), roll,
              list(roll[0].keys()) if roll else [])

    summary = {
        "generated_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "corpus_file": os.path.basename(corpus_path),
        "input_records": len(papers),
        "dropped": dict(dropped),
        "papers_kept": len(lit_rows),
        "edges": len(edge_rows),
        "distinct_viruses": len(by_virus),
        "distinct_hosts": len({h for r in lit_rows for h in r["hosts"].split(";")
                               if h and h != "unspecified"}),
        "papers_host_unspecified": sum(1 for r in lit_rows if r["hosts"] == "unspecified"),
        "edges_with_sentence_level_evidence": sum(1 for e in edge_rows
                                                  if e["evidence_scope"] == "sentence"),
        "tiers": dict(Counter(r["tier"] for r in lit_rows)),
        "axes": dict(Counter(r["axis"] for r in lit_rows)),
        "high_confidence_edges": sum(1 for e in edge_rows if e["confidence"] == "high"),
        "medium_confidence_edges": sum(1 for e in edge_rows if e["confidence"] == "medium"),
        "papers_by_year": dict(Counter(r["year"] for r in lit_rows).most_common()),
        "top_viruses": [{"species": r["virus_species"], "common": r["virus_common"],
                         "n_papers": r["n_papers"]} for r in roll[:15]],
    }
    with open(os.path.join(OUT, "summary.json"), "w", encoding="utf-8") as fh:
        json.dump(summary, fh, ensure_ascii=False, indent=2)
    print(json.dumps(summary, ensure_ascii=False, indent=2)[:2500])
    return 0


if __name__ == "__main__":
    sys.exit(main())
