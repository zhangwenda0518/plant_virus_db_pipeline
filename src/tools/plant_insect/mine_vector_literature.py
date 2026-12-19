#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Mine virus x vector transmission evidence from the literature corpus.

Rule-only extraction (regular expressions + controlled vocabularies).  Every
record carries the complete source sentence and the paper DOI/PMID.  Nothing
is generated, inferred or stitched across sentences: a record exists only when
one sentence contains at least one virus name and at least one biological
vector term, and the sentence itself carries the transmission / detection
claim.

Corpus
------
``src/knowledge/literature_tracker/data/papers.json`` (33,325 titles + abstracts).

Virus names
-----------
Species names come from ``data/site/Plant_Virus_Ref.Info.tsv`` (Species_NCBI
and Species_ICTV, unioned per accession), plus the unambiguous aliases of
``data/site/virus_aliases.json``.  Matching follows src/tools/chemistry/
harvest_compound_papers.py: phrase regexes with ASCII word boundaries
``(?<![0-9a-z])...(?![0-9a-z])``; abbreviations must contain the V of
virus/viroid, are length-gated, and animal abbreviations are discarded.

Vector vocabulary
-----------------
Built in (see VECTOR_VOCAB): whitefly/Bemisia, aphids (Aphididae + genera),
thrips (Thripidae + genera), leafhoppers (Cicadellidae + genera), planthoppers
(Delphacidae + genera), beetles (Chrysomelidae + genera), mites (Tenuipalpidae
/ Eriophyidae + genera), nematodes (Longidoridae / Trichodoridae + genera) and
the fungus vectors Olpidium / Polymyxa / Spongospora.  Seed, mechanical and
graft transmission are *not* collected.

Evidence grading
----------------
transmission_stated
    The sentence contains explicit transmission semantics (transmit*,
    "vector of", acquisition, inoculation, "persisted in the vector",
    "retained in", acquisition access period, "vectored by") in the window
    between the virus and the vector mention.
detection_only
    The sentence only says the virus was "detected / found / identified in"
    the vector.  Detection is not transmission; these edges form a separate
    class and are never counted as transmission evidence.
rejected
    Negation ("no", "not", "negative for", "absence", "does not", "cannot",
    "unable", "free of"), comparison ("compared", "whereas", "unlike",
    "than"), a question mark, or a virus mention that survives only inside a
    longer mention of a *different* virus (G1 masking, as in the disease
    layer) -> not output.

Attribution
-----------
The nearest unmasked virus within 120 characters of a vector mention is the
attribution target.  A sentence with exactly one virus species yields
evidence_status=supported (attribution=direct).  A sentence with two or more
virus species yields one row per qualifying virus, each marked
evidence_status=candidate (attribution=shared_sentence).  Pairs farther than
120 characters apart are dropped.

Outputs
-------
data/site/vector_literature.json                  published layer
src/tools/plant_insect/data/vector_literature.json        working copy
src/tools/plant_insect/data/vector_lit_audit.tsv          top-300 edge audit
src/tools/plant_insect/data/vector_lit_sample.tsv         seeded 60-edge audit sample
src/tools/plant_insect/data/vector_lit_selfaudit.tsv      60 rows with verdicts

Usage
-----
    C:/Python312/python.exe -I src/tools/plant_insect/mine_vector_literature.py
    C:/Python312/python.exe -I src/tools/plant_insect/mine_vector_literature.py \
        --sample 60
    C:/Python312/python.exe -I src/tools/plant_insect/mine_vector_literature.py \
        --verdicts src/tools/plant_insect/data/vector_lit_selfaudit.tsv
"""

from __future__ import annotations

import argparse
import collections
import csv
import datetime as _dt
import hashlib
import io
import json
import os
import random
import re
import sys
import tempfile
import unicodedata

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".."))
PAPERS_JSON = os.path.join(ROOT, "src/knowledge/literature_tracker", "data", "papers.json")
REF_INFO = os.path.join(ROOT, "data", "site", "Plant_Virus_Ref.Info.tsv")
VIRUS_ALIASES = os.path.join(ROOT, "data", "site", "virus_aliases.json")
NETWORK_JSON = os.path.join(ROOT, "src/web/site", "network", "network.json")

OUT_JSON = os.path.join(ROOT, "data", "site", "vector_literature.json")
DATA_DIR = os.path.join(ROOT, "src/tools/plant_insect", "data")
OUT_COPY = os.path.join(DATA_DIR, "vector_literature.json")
OUT_TSV = os.path.join(DATA_DIR, "vector_lit_audit.tsv")
OUT_SAMPLE = os.path.join(DATA_DIR, "vector_lit_sample.tsv")
OUT_SELFAUDIT = os.path.join(DATA_DIR, "vector_lit_selfaudit.tsv")

SEED = 20261103
TOKEN_RE = re.compile(r"[0-9a-z]+")
SENT_RE = re.compile(r"[.!?](?=\s|$)")
ABBREV_TAIL = {"al", "sp", "spp", "vs", "cf", "fig", "figs", "no", "nos",
               "approx", "etc"}
BOUND_L = r"(?<![0-9a-z])"
BOUND_R = r"(?![0-9a-z])"
MAX_PAIR_DISTANCE = 120
MARKER_SLACK = 40

# --------------------------------------------------------------------------- #
# Vector vocabulary
# --------------------------------------------------------------------------- #
def _v(term, pattern, vtype, genus=None):
    return {"term": term, "pattern": pattern, "type": vtype, "genus": genus}


VECTOR_VOCAB = [
    # -- whiteflies (Aleyrodidae) -----------------------------------------
    _v("whitefly", r"white\s*fl(?:y|ies)", "whitefly"),
    _v("Aleyrodidae", r"aleyrodidae", "whitefly"),
    _v("Bemisia", r"bemisia", "whitefly", "Bemisia"),
    _v("Bemisia tabaci", r"bemisia\s+tabaci", "whitefly", "Bemisia"),
    _v("Trialeurodes", r"trialeurodes", "whitefly", "Trialeurodes"),
    _v("Trialeurodes vaporariorum", r"trialeurodes\s+vaporariorum", "whitefly",
       "Trialeurodes"),
    _v("Aleurodicus", r"aleurodicus", "whitefly", "Aleurodicus"),
    _v("Aleurothrixus", r"aleurothrixus", "whitefly", "Aleurothrixus"),
    _v("Dialeurodes", r"dialeurodes", "whitefly", "Dialeurodes"),
    # -- aphids (Aphididae) ------------------------------------------------
    _v("aphid", r"aphids?", "aphid"),
    _v("Aphididae", r"aphididae", "aphid"),
    _v("Myzus", r"myzus", "aphid", "Myzus"),
    _v("Myzus persicae", r"myzus\s+persicae", "aphid", "Myzus"),
    _v("Aphis", r"aphis", "aphid", "Aphis"),
    _v("Aphis gossypii", r"aphis\s+gossypii", "aphid", "Aphis"),
    _v("Aphis craccivora", r"aphis\s+craccivora", "aphid", "Aphis"),
    _v("Aphis fabae", r"aphis\s+fabae", "aphid", "Aphis"),
    _v("Aphis glycines", r"aphis\s+glycines", "aphid", "Aphis"),
    _v("Macrosiphum", r"macrosiphum", "aphid", "Macrosiphum"),
    _v("Macrosiphum euphorbiae", r"macrosiphum\s+euphorbiae", "aphid",
       "Macrosiphum"),
    _v("Rhopalosiphum", r"rhopalosiphum", "aphid", "Rhopalosiphum"),
    _v("Rhopalosiphum padi", r"rhopalosiphum\s+padi", "aphid", "Rhopalosiphum"),
    _v("Schizaphis", r"schizaphis", "aphid", "Schizaphis"),
    _v("Schizaphis graminum", r"schizaphis\s+graminum", "aphid", "Schizaphis"),
    _v("Sitobion", r"sitobion", "aphid", "Sitobion"),
    _v("Sitobion avenae", r"sitobion\s+avenae", "aphid", "Sitobion"),
    _v("Toxoptera", r"toxoptera", "aphid", "Toxoptera"),
    _v("Toxoptera citricida", r"toxoptera\s+citricida", "aphid", "Toxoptera"),
    _v("Acyrthosiphon", r"acyrthosiphon", "aphid", "Acyrthosiphon"),
    _v("Acyrthosiphon pisum", r"acyrthosiphon\s+pisum", "aphid", "Acyrthosiphon"),
    _v("Diuraphis", r"diuraphis", "aphid", "Diuraphis"),
    _v("Diuraphis noxia", r"diuraphis\s+noxia", "aphid", "Diuraphis"),
    _v("Cavariella", r"cavariella", "aphid", "Cavariella"),
    _v("Aulacorthum", r"aulacorthum", "aphid", "Aulacorthum"),
    _v("Aulacorthum solani", r"aulacorthum\s+solani", "aphid", "Aulacorthum"),
    _v("Nasonovia", r"nasonovia", "aphid", "Nasonovia"),
    _v("Brevicoryne", r"brevicoryne", "aphid", "Brevicoryne"),
    _v("Brevicoryne brassicae", r"brevicoryne\s+brassicae", "aphid",
       "Brevicoryne"),
    _v("Hyperomyzus", r"hyperomyzus", "aphid", "Hyperomyzus"),
    _v("Amphorophora", r"amphorophora", "aphid", "Amphorophora"),
    _v("Phorodon", r"phorodon", "aphid", "Phorodon"),
    _v("Phorodon humuli", r"phorodon\s+humuli", "aphid", "Phorodon"),
    _v("Cryptomyzus", r"cryptomyzus", "aphid", "Cryptomyzus"),
    _v("Pentalonia", r"pentalonia", "aphid", "Pentalonia"),
    _v("Pentalonia nigronervosa", r"pentalonia\s+nigronervosa", "aphid",
       "Pentalonia"),
    _v("Hysteroneura", r"hysteroneura", "aphid", "Hysteroneura"),
    _v("Chaetosiphon", r"chaetosiphon", "aphid", "Chaetosiphon"),
    _v("Therioaphis", r"therioaphis", "aphid", "Therioaphis"),
    _v("Metopolophium", r"metopolophium", "aphid", "Metopolophium"),
    _v("Melanaphis", r"melanaphis", "aphid", "Melanaphis"),
    _v("Melanaphis sacchari", r"melanaphis\s+sacchari", "aphid", "Melanaphis"),
    _v("Brachycaudus", r"brachycaudus", "aphid", "Brachycaudus"),
    _v("Dysaphis", r"dysaphis", "aphid", "Dysaphis"),
    # -- thrips (Thripidae) ------------------------------------------------
    _v("thrips", r"thrips", "thrips"),
    _v("Thripidae", r"thripidae", "thrips"),
    _v("Frankliniella", r"frankliniella", "thrips", "Frankliniella"),
    _v("Frankliniella occidentalis", r"frankliniella\s+occidentalis", "thrips",
       "Frankliniella"),
    _v("Frankliniella fusca", r"frankliniella\s+fusca", "thrips",
       "Frankliniella"),
    _v("Frankliniella schultzei", r"frankliniella\s+schultzei", "thrips",
       "Frankliniella"),
    _v("Thrips tabaci", r"thrips\s+tabaci", "thrips", "Thrips"),
    _v("Thrips palmi", r"thrips\s+palmi", "thrips", "Thrips"),
    _v("Thrips parvispinus", r"thrips\s+parvispinus", "thrips", "Thrips"),
    _v("Scirtothrips", r"scirtothrips", "thrips", "Scirtothrips"),
    _v("Scirtothrips dorsalis", r"scirtothrips\s+dorsalis", "thrips",
       "Scirtothrips"),
    _v("Ceratothripoides", r"ceratothripoides", "thrips", "Ceratothripoides"),
    # -- leafhoppers (Cicadellidae) ---------------------------------------
    _v("leafhopper", r"leaf\s*hoppers?", "leafhopper"),
    _v("Cicadellidae", r"cicadellidae", "leafhopper"),
    _v("Dalbulus", r"dalbulus", "leafhopper", "Dalbulus"),
    _v("Dalbulus maidis", r"dalbulus\s+maidis", "leafhopper", "Dalbulus"),
    _v("Macrosteles", r"macrosteles", "leafhopper", "Macrosteles"),
    _v("Macrosteles quadrilineatus", r"macrosteles\s+quadrilineatus",
       "leafhopper", "Macrosteles"),
    _v("Nephotettix", r"nephotettix", "leafhopper", "Nephotettix"),
    _v("Nephotettix cincticeps", r"nephotettix\s+cincticeps", "leafhopper",
       "Nephotettix"),
    _v("Nephotettix virescens", r"nephotettix\s+virescens", "leafhopper",
       "Nephotettix"),
    _v("Empoasca", r"empoasca", "leafhopper", "Empoasca"),
    _v("Empoasca fabae", r"empoasca\s+fabae", "leafhopper", "Empoasca"),
    _v("Circulifer", r"circulifer", "leafhopper", "Circulifer"),
    _v("Circulifer tenellus", r"circulifer\s+tenellus", "leafhopper",
       "Circulifer"),
    _v("Euscelidius", r"euscelidius", "leafhopper", "Euscelidius"),
    _v("Euscelidius variegatus", r"euscelidius\s+variegatus", "leafhopper",
       "Euscelidius"),
    _v("Psammotettix", r"psammotettix", "leafhopper", "Psammotettix"),
    _v("Psammotettix alienus", r"psammotettix\s+alienus", "leafhopper",
       "Psammotettix"),
    _v("Colladonus", r"colladonus", "leafhopper", "Colladonus"),
    _v("Graminella", r"graminella", "leafhopper", "Graminella"),
    _v("Draeculacephala", r"draeculacephala", "leafhopper", "Draeculacephala"),
    _v("Homalodisca", r"homalodisca", "leafhopper", "Homalodisca"),
    _v("Homalodisca vitripennis", r"homalodisca\s+vitripennis", "leafhopper",
       "Homalodisca"),
    _v("Agallia", r"agallia", "leafhopper", "Agallia"),
    _v("Agalliopsis", r"agalliopsis", "leafhopper", "Agalliopsis"),
    _v("Austroagallia", r"austroagallia", "leafhopper", "Austroagallia"),
    _v("Cicadulina", r"cicadulina", "leafhopper", "Cicadulina"),
    _v("Cicadulina mbila", r"cicadulina\s+mbila", "leafhopper", "Cicadulina"),
    _v("Cofana", r"cofana", "leafhopper", "Cofana"),
    # -- planthoppers (Delphacidae) ---------------------------------------
    _v("planthopper", r"planthoppers?", "planthopper"),
    _v("Delphacidae", r"delphacidae", "planthopper"),
    _v("Laodelphax", r"laodelphax", "planthopper", "Laodelphax"),
    _v("Laodelphax striatellus", r"laodelphax\s+striatellus", "planthopper",
       "Laodelphax"),
    _v("Delphacodes", r"delphacodes", "planthopper", "Delphacodes"),
    _v("Delphacodes kuscheli", r"delphacodes\s+kuscheli", "planthopper",
       "Delphacodes"),
    _v("Nilaparvata", r"nilaparvata", "planthopper", "Nilaparvata"),
    _v("Nilaparvata lugens", r"nilaparvata\s+lugens", "planthopper",
       "Nilaparvata"),
    _v("Sogatella", r"sogatella", "planthopper", "Sogatella"),
    _v("Sogatella furcifera", r"sogatella\s+furcifera", "planthopper",
       "Sogatella"),
    _v("Perkinsiella", r"perkinsiella", "planthopper", "Perkinsiella"),
    _v("Perkinsiella saccharicida", r"perkinsiella\s+saccharicida",
       "planthopper", "Perkinsiella"),
    _v("Peregrinus", r"peregrinus", "planthopper", "Peregrinus"),
    _v("Peregrinus maidis", r"peregrinus\s+maidis", "planthopper",
       "Peregrinus"),
    _v("Javesella", r"javesella", "planthopper", "Javesella"),
    _v("Javesella pellucida", r"javesella\s+pellucida", "planthopper",
       "Javesella"),
    _v("Muellerianella", r"muellerianella", "planthopper", "Muellerianella"),
    # -- beetles (Chrysomelidae and other beetle vectors) ------------------
    _v("beetle", r"beetles?", "beetle"),
    _v("leaf beetle", r"leaf\s+beetles?", "beetle"),
    _v("flea beetle", r"flea\s+beetles?", "beetle"),
    _v("Chrysomelidae", r"chrysomelidae", "beetle"),
    _v("Diabrotica", r"diabrotica", "beetle", "Diabrotica"),
    _v("Diabrotica virgifera", r"diabrotica\s+virgifera", "beetle", "Diabrotica"),
    _v("Diabrotica undecimpunctata", r"diabrotica\s+undecimpunctata", "beetle",
       "Diabrotica"),
    _v("Cerotoma", r"cerotoma", "beetle", "Cerotoma"),
    _v("Cerotoma trifurcata", r"cerotoma\s+trifurcata", "beetle", "Cerotoma"),
    _v("Acalymma", r"acalymma", "beetle", "Acalymma"),
    _v("Acalymma vittatum", r"acalymma\s+vittatum", "beetle", "Acalymma"),
    _v("Phaedon", r"phaedon", "beetle", "Phaedon"),
    _v("Phaedon cochleariae", r"phaedon\s+cochleariae", "beetle", "Phaedon"),
    _v("Psylliodes", r"psylliodes", "beetle", "Psylliodes"),
    _v("Psylliodes chrysocephala", r"psylliodes\s+chrysocephala", "beetle",
       "Psylliodes"),
    _v("Chaetocnema", r"chaetocnema", "beetle", "Chaetocnema"),
    _v("Chaetocnema pulicaria", r"chaetocnema\s+pulicaria", "beetle",
       "Chaetocnema"),
    _v("Epilachna", r"epilachna", "beetle", "Epilachna"),
    _v("Epitrix", r"epitrix", "beetle", "Epitrix"),
    _v("Epitrix hirtipennis", r"epitrix\s+hirtipennis", "beetle", "Epitrix"),
    # -- mites (Tenuipalpidae / Eriophyidae) -------------------------------
    _v("mite", r"mites?", "mite"),
    _v("Tenuipalpidae", r"tenuipalpidae", "mite"),
    _v("Eriophyidae", r"eriophyidae", "mite"),
    _v("Brevipalpus", r"brevipalpus", "mite", "Brevipalpus"),
    _v("Brevipalpus phoenicis", r"brevipalpus\s+phoenicis", "mite",
       "Brevipalpus"),
    _v("Brevipalpus californicus", r"brevipalpus\s+californicus", "mite",
       "Brevipalpus"),
    _v("Brevipalpus yothersi", r"brevipalpus\s+yothersi", "mite", "Brevipalpus"),
    _v("Brevipalpus obovatus", r"brevipalpus\s+obovatus", "mite", "Brevipalpus"),
    _v("Aceria", r"aceria", "mite", "Aceria"),
    _v("Aceria tosichella", r"aceria\s+tosichella", "mite", "Aceria"),
    _v("Eriophyes", r"eriophyes", "mite", "Eriophyes"),
    _v("Colomerus", r"colomerus", "mite", "Colomerus"),
    _v("Aculus", r"aculus", "mite", "Aculus"),
    _v("Aculus schlechtendali", r"aculus\s+schlechtendali", "mite", "Aculus"),
    _v("Aculops", r"aculops", "mite", "Aculops"),
    _v("Abacarus", r"abacarus", "mite", "Abacarus"),
    _v("Vasates", r"vasates", "mite", "Vasates"),
    _v("Calepitrimerus", r"calepitrimerus", "mite", "Calepitrimerus"),
    # -- nematodes (Longidoridae / Trichodoridae) --------------------------
    _v("nematode", r"nematodes?", "nematode"),
    _v("Nematoda", r"nematoda", "nematode"),
    _v("Longidoridae", r"longidoridae", "nematode"),
    _v("Trichodoridae", r"trichodoridae", "nematode"),
    _v("Xiphinema", r"xiphinema", "nematode", "Xiphinema"),
    _v("Longidorus", r"longidorus", "nematode", "Longidorus"),
    _v("Paralongidorus", r"paralongidorus", "nematode", "Paralongidorus"),
    _v("Trichodorus", r"trichodorus", "nematode", "Trichodorus"),
    _v("Paratrichodorus", r"paratrichodorus", "nematode", "Paratrichodorus"),
    _v("Nanidorus", r"nanidorus", "nematode", "Nanidorus"),
    # -- fungus vectors ----------------------------------------------------
    _v("Olpidium", r"olpidium", "fungus", "Olpidium"),
    _v("Olpidium brassicae", r"olpidium\s+brassicae", "fungus", "Olpidium"),
    _v("Olpidium virulentus", r"olpidium\s+virulentus", "fungus", "Olpidium"),
    _v("Polymyxa", r"polymyxa", "fungus", "Polymyxa"),
    _v("Polymyxa graminis", r"polymyxa\s+graminis", "fungus", "Polymyxa"),
    _v("Polymyxa betae", r"polymyxa\s+betae", "fungus", "Polymyxa"),
    _v("Spongospora", r"spongospora", "fungus", "Spongospora"),
    _v("Spongospora subterranea", r"spongospora\s+subterranea", "fungus",
       "Spongospora"),
]


def build_vector_vocab():
    vocab = []
    for entry in VECTOR_VOCAB:
        pattern = BOUND_L + entry["pattern"] + BOUND_R
        vocab.append({
            "term": entry["term"],
            "term_norm": entry["pattern"],
            "type": entry["type"],
            "genus": entry["genus"],
            "rx": re.compile(pattern),
            "body": pattern,
        })
    return vocab


VECTOR_VOCAB_C = build_vector_vocab()
VECTOR_ANY_RX = re.compile("|".join("(?:%s)" % v["body"] for v in VECTOR_VOCAB_C))
VECTOR_TERM_TYPE = {v["term"].lower(): v["type"] for v in VECTOR_VOCAB_C}
VECTOR_GENUS_TYPE = {v["genus"].lower(): v["type"]
                     for v in VECTOR_VOCAB_C if v["genus"]}
VECTOR_GENUS_TERM = {v["genus"].lower(): v["term"]
                     for v in VECTOR_VOCAB_C if v["genus"]}

# --------------------------------------------------------------------------- #
# Evidence / rejection patterns
# --------------------------------------------------------------------------- #
TRANSMIT_RX = re.compile(
    r"\btransmi(?:t|ts|tted|tting|ssion|ssions|ssible|ssibility|ssive)\b"
    r"|\bvector(?:s)?\s+of\b"
    r"|\bacquisition\b"
    r"|\binoculat(?:e|es|ed|ing|ion|ions)\b"
    r"|\bpersisted\s+in\b"
    r"|\bretained\s+in\b"
    r"|\b(?:acquisition\s+)?access\s+(?:period|periods|feeding)\b"
    r"|\bvectored\s+by\b",
    re.I,
)
DETECT_RX = re.compile(r"\b(?:detected|found|identified)\s+(?:in|on|from|within)\b",
                       re.I)
NEGATION_RX = re.compile(
    r"\b(?:no|not|never|neither|nor|none|absence|absent|failed?|failure|"
    r"unable|cannot|can't|doesn't|didn't|isn't|aren't|wasn't|weren't|without|"
    r"free\s+of|unlikely|unclear|unknown|lack|lacks|lacked|lacking|whether)\b"
    r"|\bnegative\s+(?:for|results?|controls?|samples?)\b",
    re.I,
)
COMPARE_RX = re.compile(r"\b(?:compared|whereas|unlike|than)\b", re.I)
ELECTRON_RX = re.compile(r"^\s*(?:electron|immuno)", re.I)
CLAUSE_BREAK_RX = re.compile(r";|\b(?:but|however)\b", re.I)
ANIMAL_CONTEXT_RE = re.compile(
    r"\b(?:herpes|simplex|cytomegalovirus|rotavirus|enterovirus|coxsackie|"
    r"adenovirus|respiratory syncytial|influenza|hepatitis|immunodeficiency|"
    r"papillomavirus|newcastle|porcine|swine|feline|canine|avian|murine|"
    r"mouse|mice|zika|dengue|ebola|coronavirus|prrs|circovirus|"
    r"calicivirus|encephalomyocarditis|rhesus|vaccinia)\b",
    re.I,
)

# --------------------------------------------------------------------------- #
# Text helpers
# --------------------------------------------------------------------------- #
def vnorm(name: str) -> str:
    """Case/punctuation-insensitive key (same shape as virus_names.norm)."""
    s = unicodedata.normalize("NFKD", str(name or ""))
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = s.casefold()
    s = re.sub(r"[^0-9a-z\u4e00-\u9fff]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def lowkey(name: str) -> str:
    return re.sub(r"\s+", " ", str(name or "").strip().lower())


def _index_key(low: str) -> str:
    runs = TOKEN_RE.findall(low)
    for run in runs:
        if len(run) >= 2:
            return run
    return runs[0] if runs else ""


def _phrase_regex(low: str) -> str:
    toks = [t for t in low.split() if t]
    return BOUND_L + r"\s+".join(re.escape(t) for t in toks) + BOUND_R


def split_sentences(text: str) -> list[str]:
    """Split on sentence punctuation / newlines, keeping the full sentence.

    A period after a single capital letter ("T. tabaci", "E. coli") or after
    a known abbreviation ("sp.", "et al.", "e.g.") is not a sentence boundary,
    so binomials and abbreviations stay inside one sentence.
    """
    out = []
    for line in re.split(r"\n+", text or ""):
        out.extend(_split_sentence_line(line))
    return out


def _split_sentence_line(text: str) -> list[str]:
    parts = []
    start = 0
    for m in SENT_RE.finditer(text):
        i = m.start()
        if text[i] == ".":
            j = i - 1
            while j >= 0 and (text[j].isalnum() or text[j] == "."):
                j -= 1
            word = text[j + 1:i]
            low = word.lower()
            if len(word) == 1 and word.isupper():
                continue
            if low in ABBREV_TAIL:
                continue
            if re.fullmatch(r"[A-Za-z]\.[A-Za-z]\.?", word):
                continue
        end = m.end()
        parts.append(text[start:end])
        start = end
        while start < len(text) and text[start].isspace():
            start += 1
    if start < len(text):
        parts.append(text[start:])
    return [p.strip() for p in parts if p.strip()]


def span_distance(a_start: int, a_end: int, b_start: int, b_end: int) -> int:
    if a_end <= b_start:
        return b_start - a_end
    if b_end <= a_start:
        return a_start - b_end
    return 0


# --------------------------------------------------------------------------- #
# Virus species / alias index
# --------------------------------------------------------------------------- #
STOP_ALIAS_WORDS = {"virus", "viruses", "viroid", "viral", "virion"}
NAME_STOP_RX = re.compile(
    r"\b(?:sp|spp|unclassified|unknown|incertae|cf)\b"
    r"|\b(?:and|or|with|was|were|used|susceptible)\b",
    re.I,
)
NON_PLANT_ABBREVIATIONS = {
    "hsv", "hiv", "hbv", "hcv", "hpv", "ebv", "vzv", "hcmv", "ndv", "prrsv",
    "pcv1", "pcv2", "pcv3", "fcv", "emcv", "sars", "covid", "denv", "zikv",
    "ev71", "cva16", "vsv", "lcmv", "jcv", "bkv", "siv", "fiv", "felv",
    "bvdv", "asfv", "csfv", "fmdv", "tgev", "pedv", "ibdv", "aiv", "avs",
}
# Abbreviations that collide with a non-plant virus: accepted only when the
# paper has no animal-virus context, or spells out the plant species name.
AMBIGUOUS_ABBREVIATIONS = {"cmv", "amv"}
# Abbreviations that collide with another *plant* virus (WMoV: Wasabi mottle
# virus vs Wheat mosaic virus / High plains virus): the full species name must
# occur in the paper.
ALIAS_CONFLICT = {"wmov"}


def clean_virus_name(raw: str) -> str:
    s = str(raw or "").strip()
    s = re.sub(r"\s*-\s*\[[^\]]*\]\s*$", "", s)
    s = re.sub(r"\s*\[[^\]]*\]\s*$", "", s)
    s = re.sub(r"\s+isolate\s+\S+\s*$", "", s, flags=re.I)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def virus_name_ok(name: str) -> bool:
    low = name.lower()
    if not low:
        return False
    if NAME_STOP_RX.search(low):
        return False
    if not any(t in low for t in ("virus", "viroid", "satellite")):
        return False
    key = vnorm(name)
    if len(key) < 3 or key in STOP_ALIAS_WORDS:
        return False
    return True


class SpeciesMap(object):
    def __init__(self):
        self.name2gid: dict[str, int] = {}
        self.gid2name: dict[int, str] = {}
        self.gid2acc: dict[int, str] = {}
        self.gid2names: dict[int, list[str]] = {}

    def resolve(self, raw: str):
        key = vnorm(raw)
        if not key:
            return None
        return self.name2gid.get(key)


def display_name_score(name: str, count: int) -> float:
    """Prefer a clean common name over GenBank organism strings.

    "Potato Virus Y PS" / "Polerovirus PLRV" / "Orthotospovirus tomatomaculae"
    must lose to "Potato virus Y" / "Potato leafroll virus" /
    "Tomato spotted wilt virus": require the name to end in virus/viroid/
    satellite (optionally plus a one-token strain letter), penalise all-caps
    acronym tokens and strain/isolate wording.
    """
    low = name.lower()
    score = 0.0
    if re.search(r"(?:virus|viroid|satellite)(?:\s+[a-z0-9]{1,3})?$", low):
        score += 6.0
    if not re.search(r"\b[A-Z]{2,}\b", name):
        score += 2.0
    if not re.search(r"\b(?:strain|isolate)\b|associated\s+rna", low):
        score += 1.0
    if re.search(r"\s+\d+$", name):
        score -= 0.3
    score += min(count, 5) * 0.1
    score -= len(name) * 0.001
    return score


def load_species(path: str) -> SpeciesMap:
    parent: dict[str, str] = {}
    ncbi_count: collections.Counter = collections.Counter()
    ictv_count: collections.Counter = collections.Counter()
    spelling: dict[str, str] = {}
    accs: dict[str, str] = {}

    def find(x: str) -> str:
        root = x
        while parent[root] != root:
            root = parent[root]
        while parent[x] != root:
            parent[x], x = root, parent[x]
        return root

    def union(a: str, b: str) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    with open(path, encoding="utf-8", errors="ignore", newline="") as fh:
        reader = csv.DictReader(fh, delimiter="\t")
        for row in reader:
            a = clean_virus_name(row.get("Species_NCBI") or "")
            b = clean_virus_name(row.get("Species_ICTV") or "")
            acc = (row.get("Accession") or "").strip()
            if not virus_name_ok(a):
                a = ""
            if not virus_name_ok(b):
                b = ""
            keys = []
            for name, source in ((a, 0), (b, 1)):
                if not name:
                    continue
                key = vnorm(name)
                if not key or key in STOP_ALIAS_WORDS:
                    continue
                parent.setdefault(key, key)
                spelling.setdefault(key, name)
                if acc:
                    accs.setdefault(key, acc)
                if source == 0:
                    ncbi_count[key] += 1
                else:
                    ictv_count[key] += 1
                keys.append(key)
            if len(keys) >= 2:
                union(keys[0], keys[1])

    groups: dict[str, list[str]] = collections.defaultdict(list)
    for key in parent:
        groups[find(key)].append(key)

    sm = SpeciesMap()
    for root, keys in groups.items():
        gid = len(sm.gid2name)
        total = {k: ncbi_count[k] + ictv_count[k] for k in keys}
        display_key = max(
            keys,
            key=lambda k: (display_name_score(spelling.get(k, k), total[k]),
                           total[k], -len(k)))
        display = spelling.get(display_key, display_key)
        sm.gid2name[gid] = display
        sm.gid2acc[gid] = accs.get(display_key, "")
        sm.gid2names[gid] = [spelling.get(k, k) for k in keys]
        for key in keys:
            sm.name2gid[key] = gid
    return sm


def _alias_usable(key: str):
    """Classify an alias key ('abbr' / 'name') or reject it.

    A virus/viroid abbreviation always carries the V of virus/viroid; mined
    word fragments and generic words ("virus") are rejected.
    """
    key = vnorm(key)
    if not key or any(ord(c) > 127 for c in key):
        return None
    if key in STOP_ALIAS_WORDS:
        return None
    if " " in key:
        if len(key) < 8:
            return None
        if re.search(r"\b(?:and|or|with|was|were|used|for|the|from|that|this|"
                     r"two|other|susceptible|genome|primer)\b", key):
            return None
        if "virus" in key or "viroid" in key or "satellite" in key:
            return "name"
        return None
    if len(key) < 3 or len(key) > 8:
        return None
    if not re.fullmatch(r"[a-z]{3,6}\d{0,2}", key):
        return None
    if "v" not in key:
        return None
    return "abbr"


def load_alias_index(path: str, species: SpeciesMap) -> list[dict]:
    try:
        with open(path, encoding="utf-8") as fh:
            doc = json.load(fh)
    except (OSError, ValueError):
        return []
    canon = doc.get("canon") or []
    alias = doc.get("alias") or {}
    out = []
    for key, val in alias.items():
        ids = (val,) if isinstance(val, int) else tuple(val or ())
        gids = set()
        for i in ids:
            if isinstance(i, int) and 0 <= i < len(canon):
                gid = species.resolve(canon[i])
                if gid is not None:
                    gids.add(gid)
        if len(gids) != 1:
            continue
        cls = _alias_usable(key)
        if cls is None:
            continue
        gid = gids.pop()
        if cls == "abbr" and key in NON_PLANT_ABBREVIATIONS:
            continue
        mode = ""
        if cls == "abbr" and key in ALIAS_CONFLICT:
            mode = "fullname"
        elif cls == "abbr" and key in AMBIGUOUS_ABBREVIATIONS:
            mode = "animal"
        out.append({
            "alias": key,
            "gid": gid,
            "ambiguous": mode,
        })
    return out


def build_virus_index(species: SpeciesMap, aliases: list[dict]):
    """Phrase bucket: first token -> entries; ambiguous spellings are dropped."""
    candidates = []  # (needle, gid, display, source, matched, ambiguous)

    def add(name: str, gid: int, source: str, matched: str,
            ambiguous: bool = False) -> None:
        needle = vnorm(name)
        if len(needle) < 3 or needle in STOP_ALIAS_WORDS:
            return
        if not TOKEN_RE.search(needle):
            return
        candidates.append((needle, gid, species.gid2name.get(gid, name),
                           source, matched, ambiguous))

    for gid, names in species.gid2names.items():
        display = species.gid2name[gid]
        for name in names:
            src = "species_ncbi" if vnorm(name) == vnorm(display) else "species_ictv"
            add(name, gid, src, name)
    for item in aliases:
        add(item["alias"], item["gid"], "alias", item["alias"],
            item["ambiguous"])

    gids_by_needle: dict[str, set[int]] = collections.defaultdict(set)
    for needle, gid, _d, _s, _m, _a in candidates:
        gids_by_needle[needle].add(gid)

    index: dict[str, list] = collections.defaultdict(list)
    seen: set[tuple[str, int]] = set()
    priority = {"species_ncbi": 0, "species_ictv": 1, "alias": 2}
    for needle, gid, display, source, matched, ambiguous in candidates:
        if len(gids_by_needle[needle]) != 1:
            continue  # same spelling maps to several species -> unusable
        key = (needle, gid)
        if key in seen:
            continue
        seen.add(key)
        entry = {
            "gid": gid,
            "name": display,
            "source": source,
            "matched": matched,
            "needle": needle,
            "full_low": vnorm(display),
            "ambiguous": ambiguous,
            "rx": re.compile(_phrase_regex(needle)),
            "_priority": priority.get(source, 0),
        }
        index[_index_key(needle)].append(entry)
    return index


def virus_mentions(low: str, tokens: set[str], index: dict,
                   paper_low: str) -> list[dict]:
    best: dict[tuple[int, int, int], dict] = {}
    for token in tokens:
        bucket = index.get(token)
        if not bucket:
            continue
        for entry in bucket:
            if entry["needle"] not in low:
                continue
            if entry["ambiguous"] and entry["full_low"] not in paper_low:
                if (entry["ambiguous"] == "fullname"
                        or (entry["ambiguous"] == "animal"
                            and ANIMAL_CONTEXT_RE.search(paper_low))):
                    continue
            for m in entry["rx"].finditer(low):
                key = (entry["gid"], m.start(), m.end())
                cur = best.get(key)
                if cur is None or entry["_priority"] < cur["_priority"]:
                    best[key] = {
                        "gid": entry["gid"],
                        "name": entry["name"],
                        "matched": m.group(0),
                        "start": m.start(),
                        "end": m.end(),
                        "source": entry["source"],
                        "masked": False,
                        "_priority": entry["_priority"],
                    }
    return list(best.values())


def vector_mentions(low: str) -> list[dict]:
    found = []
    for entry in VECTOR_VOCAB_C:
        if not entry["rx"].search(low):
            continue
        for m in entry["rx"].finditer(low):
            found.append({
                "term": entry["term"],
                "term_norm": vnorm(m.group(0)),
                "type": entry["type"],
                "genus": entry["genus"],
                "start": m.start(),
                "end": m.end(),
            })
    # Longer, more specific terms win over contained shorter ones.
    keep = []
    for i, a in enumerate(found):
        dominated = False
        for j, b in enumerate(found):
            if i == j:
                continue
            if b["start"] <= a["start"] and a["end"] <= b["end"]:
                if (b["end"] - b["start"]) > (a["end"] - a["start"]):
                    dominated = True
                    break
                if ((b["end"] - b["start"]) == (a["end"] - a["start"])
                        and (b["term"], b["start"]) < (a["term"], a["start"])):
                    dominated = True
                    break
        if not dominated:
            keep.append(a)
    # Deduplicate identical spans/terms.
    dedup = {}
    for item in keep:
        dedup[(item["start"], item["end"], item["term"])] = item
    return sorted(dedup.values(), key=lambda x: (x["start"], x["end"]))


def apply_masking(mentions: list[dict]) -> None:
    for m in mentions:
        for n in mentions:
            if n is m or n["gid"] == m["gid"]:
                continue
            if (n["start"] <= m["start"] and m["end"] <= n["end"]
                    and (n["end"] - n["start"]) > (m["end"] - m["start"])):
                m["masked"] = True
                break


# --------------------------------------------------------------------------- #
# Marker helpers
# --------------------------------------------------------------------------- #
def markers_between(mark, v_start: int, v_end: int,
                    m_start: int, m_end: int) -> bool:
    lo = min(v_start, m_start) - MARKER_SLACK
    hi = max(v_end, m_end) + MARKER_SLACK
    return mark[0] >= lo and mark[1] <= hi


def detection_near_vector(mark, v_start: int) -> bool:
    return v_start - 60 <= mark[0] <= v_start + 20


def clause_break_between(low: str, a_start: int, a_end: int,
                         b_start: int, b_end: int) -> bool:
    lo = min(a_end, b_end)
    hi = max(a_start, b_start)
    if lo >= hi:
        return False
    return bool(CLAUSE_BREAK_RX.search(low[lo:hi]))


def collect_markers(low: str, rx):
    out = []
    for m in rx.finditer(low):
        if rx is TRANSMIT_RX and ELECTRON_RX.match(low[m.end():m.end() + 12]):
            continue  # transmission electron microscopy is not transmission
        out.append((m.start(), m.end()))
    return out


# --------------------------------------------------------------------------- #
# Corpus
# --------------------------------------------------------------------------- #
def load_papers(path: str, limit: int = 0) -> list[dict]:
    with open(path, encoding="utf-8") as fh:
        doc = json.load(fh)
    papers = doc.get("papers") if isinstance(doc, dict) else doc
    if not isinstance(papers, list):
        return []
    return papers[:limit] if limit else papers


def paper_sentences(paper: dict) -> list[tuple[str, str]]:
    out = []
    for source_kind in ("title", "abstract"):
        text = re.sub(r"\s+", " ", str(paper.get(source_kind) or "")).strip()
        if not text:
            continue
        for sent in split_sentences(text):
            if sent:
                out.append((sent, source_kind))
    return out


# --------------------------------------------------------------------------- #
# Mining
# --------------------------------------------------------------------------- #
def mine(papers: list[dict], species: SpeciesMap, aliases: list[dict]):
    virus_index = build_virus_index(species, aliases)
    edges: list[dict] = []
    seen_edges: set[str] = set()

    stats = collections.Counter()
    stats["papers_scanned"] = len(papers)
    stats["sentences_scanned"] = 0
    stats["sentences_with_vector"] = 0
    stats["sentence_hits"] = 0
    stats["rejected_negation"] = 0
    stats["rejected_masking"] = 0
    stats["rejected_ambiguous"] = 0
    stats["rejected_clause"] = 0
    stats["rejected_no_marker"] = 0
    stats["rejected_over_120"] = 0
    stats["masked_virus_mentions"] = 0

    for paper in papers:
        title = str(paper.get("title") or "")
        abstract = str(paper.get("abstract") or "")
        paper_low = vnorm(title + " " + abstract)
        doi = str(paper.get("doi") or "").strip()
        pmid = str(paper.get("pmid") or "").strip()

        for sentence, source_kind in paper_sentences(paper):
            stats["sentences_scanned"] += 1
            low = re.sub(r"\s+", " ", sentence.lower()).strip()
            if not low or not VECTOR_ANY_RX.search(low):
                continue
            stats["sentences_with_vector"] += 1

            vecs = vector_mentions(low)
            if not vecs:
                continue
            tokens = set(TOKEN_RE.findall(low))
            vmentions = virus_mentions(low, tokens, virus_index, paper_low)
            if not vmentions:
                continue

            apply_masking(vmentions)
            masked = [m for m in vmentions if m["masked"]]
            stats["masked_virus_mentions"] += len(masked)
            if masked:
                stats["rejected_masking"] += 1
            unmasked = [m for m in vmentions if not m["masked"]]
            if not unmasked:
                continue

            if ("?" in sentence or NEGATION_RX.search(low)
                    or COMPARE_RX.search(low)):
                stats["rejected_negation"] += 1
                continue

            # A vector word inside a virus name ("Psammotettix alienus
            # reovirus", "Bemisia tabaci-associated virus") is part of the
            # virus name, not evidence of the insect.
            vecs = [
                v for v in vecs
                if not any(m["start"] <= v["start"] and v["end"] <= m["end"]
                           for m in vmentions)
            ]
            if not vecs:
                continue

            distinct_gids = {m["gid"] for m in unmasked}
            multi_virus = len(distinct_gids) >= 2
            vector_types = {v["type"] for v in vecs}
            # "A and B were transmitted by X and Y, respectively" cannot be
            # resolved by proximity alone.
            if multi_virus and len(vector_types) >= 2 and "respectively" in low:
                stats["rejected_ambiguous"] += 1
                continue

            tmarks = collect_markers(low, TRANSMIT_RX)
            dmarks = collect_markers(low, DETECT_RX)

            pair_best: dict[tuple[int, str, str], dict] = {}
            emitted_any = False
            saw_candidate_too_far = False
            saw_virus_without_marker = False
            saw_clause_break = False

            for vec in vecs:
                # "an aphid-transmitted polerovirus, CABYV": the vector
                # adjective modifies the virus name that follows, not a virus
                # listed earlier in the sentence.
                tail = low[vec["end"]:vec["end"] + 120]
                article_before = re.search(
                    r"\b(?:a|an)\s+$",
                    low[max(0, vec["start"] - 24):vec["start"]])
                adjective = bool(
                    article_before
                    and re.match(r"\s*(?:-\s*)?transmitted\s+"
                                 r"(?:[a-z][a-z-]*virus(?:es)?|viroid|satellite)\b",
                                 tail))
                following = []
                if adjective:
                    following = [m for m in unmasked
                                 if m["start"] >= vec["end"]
                                 and m["start"] - vec["end"] <= 120]
                pool = following if (adjective and following) else unmasked

                cands = []
                for m in pool:
                    dist = span_distance(m["start"], m["end"],
                                         vec["start"], vec["end"])
                    if dist > MAX_PAIR_DISTANCE:
                        saw_candidate_too_far = True
                        continue
                    if clause_break_between(low, m["start"], m["end"],
                                            vec["start"], vec["end"]):
                        saw_clause_break = True
                        continue
                    tmatch = any(markers_between(mk, vec["start"], vec["end"],
                                                 m["start"], m["end"])
                                 for mk in tmarks)
                    dmatch = any(detection_near_vector(mk, vec["start"])
                                 for mk in dmarks)
                    if not tmatch and not dmatch:
                        saw_virus_without_marker = True
                        continue
                    cands.append((m, dist, "transmission_stated" if tmatch
                                  else "detection_only"))

                if not cands:
                    continue
                cands.sort(key=lambda c: (c[1], -(c[0]["end"] - c[0]["start"]),
                                          c[0]["start"]))
                nearest = cands[0]
                selected = [nearest]
                # Coordinated virus lists ("TYLCV and TYLCSV are transmitted
                # by Bemisia tabaci") keep every adjacent virus.  A marker, a
                # vector mention or a clause break between the two viruses
                # means they are not a coordinated list.
                for cand in cands[1:]:
                    if cand[2] != nearest[2]:
                        continue
                    m, nm = cand[0], nearest[0]
                    if span_distance(m["start"], m["end"],
                                     nm["start"], nm["end"]) > 60:
                        continue
                    lo = min(m["start"], nm["start"])
                    hi = max(m["end"], nm["end"])
                    if any(v2["start"] >= lo and v2["end"] <= hi for v2 in vecs):
                        continue
                    if any(lo <= mk[0] and mk[1] <= hi
                           for mk in tmarks + dmarks):
                        continue
                    if clause_break_between(low, m["start"], m["end"],
                                            nm["start"], nm["end"]):
                        continue
                    selected.append(cand)

                for m, dist, evidence_class in selected:
                    key = (m["gid"], vec["term_norm"], evidence_class)
                    cur = pair_best.get(key)
                    if cur is None or dist < cur["_dist"]:
                        pair_best[key] = {
                            "gid": m["gid"],
                            "virus": m["name"],
                            "matched": m["matched"],
                            "start": m["start"],
                            "end": m["end"],
                            "vector_term": vec["term"],
                            "vector_term_norm": vec["term_norm"],
                            "vector_genus": vec["genus"],
                            "vector_type": vec["type"],
                            "evidence_class": evidence_class,
                            "_dist": dist,
                        }
                    emitted_any = True

            if not emitted_any:
                if saw_candidate_too_far and not saw_virus_without_marker:
                    stats["rejected_over_120"] += 1
                elif saw_clause_break and not saw_virus_without_marker:
                    stats["rejected_clause"] += 1
                else:
                    stats["rejected_no_marker"] += 1
                continue

            stats["sentence_hits"] += 1
            for key, rec in pair_best.items():
                status = "candidate" if multi_virus else "supported"
                attribution = "shared_sentence" if multi_virus else "direct"
                sentence_hash = hashlib.sha1(
                    ("|".join([rec["virus"], rec["vector_term"], doi, pmid,
                               sentence])).encode("utf-8")
                ).hexdigest()[:16]
                edge_id = "VLIT-" + sentence_hash
                if edge_id in seen_edges:
                    continue
                seen_edges.add(edge_id)
                edges.append({
                    "edge_id": edge_id,
                    "virus": rec["virus"],
                    "virus_acc": species.gid2acc.get(rec["gid"]) or None,
                    "vector_term": rec["vector_term"],
                    "vector_genus": rec["vector_genus"],
                    "vector_type": rec["vector_type"],
                    "evidence_class": rec["evidence_class"],
                    "evidence_status": status,
                    "attribution": attribution,
                    "sentence": sentence,
                    "doi": doi,
                    "pmid": pmid,
                    "source_kind": source_kind,
                    "_gid": rec["gid"],
                })

    edges.sort(key=lambda e: (
        0 if e["evidence_class"] == "transmission_stated" else 1,
        0 if e["evidence_status"] == "supported" else 1,
        e["virus"].lower(), e["vector_type"], e["vector_term"].lower(),
        e["doi"], e["pmid"], e["sentence"],
    ))

    stats["hits"] = len(edges)
    stats["transmission_stated"] = sum(
        1 for e in edges if e["evidence_class"] == "transmission_stated")
    stats["detection_only"] = sum(
        1 for e in edges if e["evidence_class"] == "detection_only")
    stats["edges_supported"] = sum(
        1 for e in edges if e["evidence_status"] == "supported")
    stats["edges_candidate"] = sum(
        1 for e in edges if e["evidence_status"] == "candidate")
    stats["viruses"] = len({e["_gid"] for e in edges})
    type_counts = collections.Counter(e["vector_type"] for e in edges)
    stats["vector_types"] = len(type_counts)
    stats["vector_type_counts"] = dict(sorted(type_counts.items()))
    stats["unique_virus_vector_pairs"] = len(
        {(e["_gid"], e["vector_type"], e["vector_term"].lower()) for e in edges})
    return edges, stats


# --------------------------------------------------------------------------- #
# Network overlap (report only; the literature layer stays independent)
# --------------------------------------------------------------------------- #
def clean_network_name(raw: str) -> str:
    s = str(raw or "").strip()
    s = re.sub(r"\s*-\s*\[[^\]]*\]\s*$", "", s)
    s = re.sub(r"\s*\[[^\]]*\]\s*$", "", s)
    return re.sub(r"\s+", " ", s).strip()


def resolve_network_virus(raw: str, species: SpeciesMap,
                          alias_gid: dict[str, int]):
    cleaned = clean_network_name(raw)
    gid = species.resolve(cleaned)
    if gid is not None:
        return gid
    m = re.match(r"^(.*?)\s+\d+$", cleaned)
    if m:
        gid = species.resolve(m.group(1))
        if gid is not None:
            return gid
    last = cleaned.split()[-1].lower() if cleaned.split() else ""
    if last in alias_gid:
        return alias_gid[last]
    return None


def net_vector_type(name: str):
    low = vnorm(name)
    if not low:
        return None
    if low in VECTOR_TERM_TYPE:
        return VECTOR_TERM_TYPE[low]
    first = low.split()[0]
    return VECTOR_GENUS_TYPE.get(first)


def overlap_network(path: str, edges: list[dict], species: SpeciesMap,
                    aliases: list[dict]) -> dict:
    if not os.path.exists(path):
        return {"available": False}
    try:
        with open(path, encoding="utf-8") as fh:
            doc = json.load(fh)
    except (OSError, ValueError):
        return {"available": False}
    vh = doc.get("vh") or []
    alias_gid = {a["alias"]: a["gid"] for a in aliases if " " not in a["alias"]}

    net_pairs_species = set()
    net_pairs_genus = set()
    net_pairs_type = set()
    net_virus_gids = set()
    unresolved_viruses = set()
    untyped_vectors = set()
    for row in vh:
        if not isinstance(row, (list, tuple)) or len(row) < 2:
            continue
        virus_name, vector_name = str(row[0]), str(row[1])
        gid = resolve_network_virus(virus_name, species, alias_gid)
        if gid is None:
            vkey = ("name", vnorm(virus_name))
            unresolved_viruses.add(vnorm(virus_name))
        else:
            vkey = ("gid", gid)
            net_virus_gids.add(gid)
        vec_norm = vnorm(vector_name)
        genus = vec_norm.split()[0] if vec_norm else ""
        net_pairs_species.add((vkey, vec_norm))
        if genus:
            net_pairs_genus.add((vkey, genus))
        vtype = net_vector_type(vector_name)
        if vtype:
            net_pairs_type.add((vkey, vtype))
        else:
            untyped_vectors.add(vector_name)

    our_pairs_species = set()
    our_pairs_genus = set()
    our_pairs_type = set()
    our_virus_gids = set()
    for e in edges:
        gid = e["_gid"]
        our_virus_gids.add(gid)
        vkey = ("gid", gid)
        our_pairs_species.add((vkey, vnorm(e["vector_term"])))
        if e["vector_genus"]:
            our_pairs_genus.add((vkey, e["vector_genus"].lower()))
        our_pairs_type.add((vkey, e["vector_type"]))

    def pct(a, b):
        return round(100.0 * a / b, 2) if b else 0.0

    return {
        "available": True,
        "network_triplets": len(vh),
        "network_unique_virus_vector_pairs": len(net_pairs_species),
        "network_unique_viruses": len({k for k, _ in net_pairs_species}),
        "network_viruses_resolved_to_species": len(net_virus_gids),
        "network_viruses_unresolved": len(unresolved_viruses),
        "network_vectors_untyped_by_our_vocabulary": len(untyped_vectors),
        "our_edges": len(edges),
        "our_unique_viruses": len(our_virus_gids),
        "virus_set_overlap": len(our_virus_gids & net_virus_gids),
        "pair_overlap_species_level": len(our_pairs_species & net_pairs_species),
        "pair_overlap_genus_level": len(our_pairs_genus & net_pairs_genus),
        "pair_overlap_type_level": len(our_pairs_type & net_pairs_type),
        "network_pairs_covered_species_pct":
            pct(len(our_pairs_species & net_pairs_species), len(net_pairs_species)),
        "network_pairs_covered_genus_pct":
            pct(len(our_pairs_genus & net_pairs_genus), len(net_pairs_genus)),
        "network_pairs_covered_type_pct":
            pct(len(our_pairs_type & net_pairs_type), len(net_pairs_type)),
        "network_viruses_missing_from_our_layer": len(
            net_virus_gids - our_virus_gids),
        "our_viruses_missing_from_network": len(
            our_virus_gids - net_virus_gids),
    }


# --------------------------------------------------------------------------- #
# Self-audit
# --------------------------------------------------------------------------- #
def sample_edges(edges: list[dict], n: int) -> list[dict]:
    if not edges or n <= 0:
        return []
    ordered = sorted(range(len(edges)), key=lambda i: edges[i]["edge_id"])
    rng = random.Random(SEED)
    picks = rng.sample(ordered, min(n, len(ordered)))
    return [edges[i] for i in picks]


def read_verdicts(path: str) -> dict[str, dict]:
    out = {}
    if not path or not os.path.exists(path):
        return out
    with open(path, encoding="utf-8", newline="") as fh:
        for row in csv.DictReader(fh, delimiter="\t"):
            edge_id = (row.get("edge_id") or "").strip()
            verdict = (row.get("verdict") or "").strip().lower()
            if edge_id and verdict in {"true", "weak", "wrong"}:
                out[edge_id] = {
                    "verdict": verdict,
                    "note": (row.get("note") or "").strip(),
                }
    return out


def build_self_audit(edges: list[dict], n: int, verdicts: dict[str, dict],
                     verdicts_path: str, rounds_path: str) -> tuple[dict, list]:
    sample = sample_edges(edges, n)
    rows = []
    counts = collections.Counter()
    for idx, edge in enumerate(sample, 1):
        v = verdicts.get(edge["edge_id"], {})
        verdict = v.get("verdict", "")
        if verdict:
            counts[verdict] += 1
        rows.append({
            "sample_idx": idx,
            "edge_id": edge["edge_id"],
            "virus": edge["virus"],
            "vector_term": edge["vector_term"],
            "vector_type": edge["vector_type"],
            "evidence_class": edge["evidence_class"],
            "evidence_status": edge["evidence_status"],
            "verdict": verdict,
            "note": v.get("note", ""),
            "sentence": edge["sentence"],
        })
    checked = counts["true"] + counts["weak"] + counts["wrong"]
    strict = round(counts["true"] / checked, 4) if checked else None
    lenient = round((counts["true"] + counts["weak"]) / checked, 4) if checked else None
    rounds = []
    if rounds_path and os.path.exists(rounds_path):
        try:
            with open(rounds_path, encoding="utf-8") as fh:
                rounds = json.load(fh)
        except (OSError, ValueError):
            rounds = []
    audit = {
        "seed": SEED,
        "sample_size": len(sample),
        "verdict_file": verdicts_path or None,
        "checked": checked,
        "counts": {k: counts[k] for k in ("true", "weak", "wrong")},
        "precision_strict": strict,
        "precision_lenient": lenient,
        "definition": ("strict precision = true / (true + weak + wrong); "
                       "weak counts as a miss. lenient = (true + weak) / n."),
        "rounds": rounds,
    }
    return audit, rows


# --------------------------------------------------------------------------- #
# Output
# --------------------------------------------------------------------------- #
def atomic_write(path: str, text: str) -> None:
    directory = os.path.dirname(path)
    os.makedirs(directory, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=directory, prefix=".tmp_vec_", suffix=".part")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as fh:
            fh.write(text)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass


def tsv_text(rows: list[dict], columns: list[str]) -> str:
    buf = io.StringIO()
    writer = csv.writer(buf, delimiter="\t", lineterminator="\n")
    writer.writerow(columns)
    for row in rows:
        cleaned = []
        for col in columns:
            value = row.get(col, "")
            if value is None:
                value = ""
            value = str(value).replace("\t", " ").replace("\r", " ").replace("\n", " ")
            cleaned.append(value)
        writer.writerow(cleaned)
    return buf.getvalue()


def edge_columns() -> list[str]:
    return ["edge_id", "virus", "virus_acc", "vector_term", "vector_genus",
            "vector_type", "evidence_class", "evidence_status", "attribution",
            "doi", "pmid", "source_kind", "sentence"]


def public_edges(edges: list[dict]) -> list[dict]:
    cols = edge_columns()
    return [{k: e.get(k) for k in cols} for e in edges]


def write_json(path: str, doc: dict) -> None:
    atomic_write(path, json.dumps(doc, ensure_ascii=False, indent=1) + "\n")


def build_provenance() -> dict:
    return {
        "extraction": "rule-only (regular expressions + controlled vocabularies)",
        "no_inference": ("a record requires one sentence containing a virus name, "
                         "a biological vector term and an explicit transmission or "
                         "detection marker; no cross-sentence joining"),
        "virus_names": [
            "species groups from Plant_Virus_Ref.Info.tsv (Species_NCBI + Species_ICTV)",
            "unambiguous aliases from data/site/virus_aliases.json",
            "ASCII word boundaries (?<![0-9a-z])...(?![0-9a-z])",
            "abbreviations must contain v, be 3-8 chars, and are dropped when in the animal-abbreviation blacklist",
            "CMV/AMV are dropped only in an animal-virus context unless the plant name is spelled out; WMoV requires the full species name",
            "a spelling shared by two species is discarded",
            "display name prefers a clean common name over a GenBank organism string or a trailing-number synonym",
        ],
        "vector_vocabulary": [
            "whitefly/Bemisia/Aleyrodidae",
            "aphid + Aphididae + Myzus/Aphis/Macrosiphum/Rhopalosiphum/... genera",
            "thrips + Thripidae + Frankliniella/Thrips/Scirtothrips/... genera",
            "leafhopper + Cicadellidae + Dalbulus/Macrosteles/Nephotettix/... genera",
            "planthopper + Delphacidae + Laodelphax/Nilaparvata/Sogatella/... genera",
            "beetle + Chrysomelidae + Diabrotica/Cerotoma/Acalymma/... genera",
            "mite + Tenuipalpidae/Eriophyidae + Brevipalpus/Aceria/Eriophyes/... genera",
            "nematode + Longidoridae/Trichodoridae + Xiphinema/Longidorus/Trichodorus/... genera",
            "fungus vectors Olpidium/Polymyxa/Spongospora",
            "seed, mechanical and graft transmission are not collected",
        ],
        "evidence_classes": {
            "transmission_stated": (
                "explicit transmission semantics in the virus-vector window: "
                "transmit*/transmission, vector of, acquisition, inoculation, "
                "persisted in, retained in, acquisition access period, vectored by"),
            "detection_only": (
                "only detected/found/identified in the vector; detection is not "
                "transmission and these edges are reported separately"),
        },
        "attribution": (
            "nearest unmasked virus within %d characters of a vector mention; "
            "coordinated virus lists (no marker/vector/clause break between the "
            "two names) keep every adjacent virus; one virus species -> "
            "supported/direct; two or more virus species -> one row per "
            "qualifying virus, candidate/shared_sentence" % MAX_PAIR_DISTANCE),
        "rejection": [
            "negation: no/not/never/neither/nor/none/absence/absent/fail/failure/"
            "unable/cannot/without/free of/negative for/lack/whether",
            "comparison: compared/whereas/unlike/than",
            "question mark",
            "G1 masking: a virus mention that survives only inside a longer "
            "mention of a different virus",
            "vector word inside a virus name (e.g. 'Psammotettix alienus reovirus')",
            "clause break (semicolon, but, however) between the virus and the vector",
            "'respectively' with several viruses and several vector types",
            "no marker in the virus-vector window, or pair distance > %d"
            % MAX_PAIR_DISTANCE,
        ],
        "stats_definitions": {
            "hits": "edges written (one per virus x vector_term x evidence class)",
            "sentence_hits": "sentences that produced at least one edge",
            "rejected_masking": "sentences where at least one virus attribution was discarded by G1 masking",
            "rejected_negation": "sentences rejected for negation/comparison/question",
            "rejected_no_marker": "virus+vector sentences with no transmission or detection marker",
            "rejected_over_120": "virus+vector sentences where every pair was farther than 120 characters",
            "rejected_clause": "virus+vector sentences where every pair crossed a clause break",
            "rejected_ambiguous": "sentences dropped because 'respectively' made the mapping ambiguous",
        },
        "self_audit": ("manual sentence-level verdicts on a seeded random sample "
                       "of supported + candidate edges; precision = true / n"),
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--limit", type=int, default=0,
                    help="debug: scan only the first N papers")
    ap.add_argument("--sample", type=int, default=0,
                    help="write a seeded audit sample of N edges")
    ap.add_argument("--verdicts", default="",
                    help="TSV with edge_id/verdict/note manual verdicts")
    ap.add_argument("--rounds", default="",
                    help="JSON with self-audit round history")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args(argv)

    papers = load_papers(PAPERS_JSON, args.limit)
    species = load_species(REF_INFO)
    aliases = load_alias_index(VIRUS_ALIASES, species)
    edges, stats = mine(papers, species, aliases)
    overlap = overlap_network(NETWORK_JSON, edges, species, aliases)

    verdicts = read_verdicts(args.verdicts) if args.verdicts else {}
    audit, audit_rows = build_self_audit(
        edges, args.sample or 60, verdicts, args.verdicts, args.rounds)
    stats["self_audit_precision"] = audit["precision_strict"]

    doc = {
        "generated": _dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "sources": {
            "papers": os.path.relpath(PAPERS_JSON, ROOT).replace("\\", "/"),
            "papers_scanned": len(papers),
            "virus_species_table":
                os.path.relpath(REF_INFO, ROOT).replace("\\", "/"),
            "virus_species_groups": len(species.gid2name),
            "virus_alias_index":
                os.path.relpath(VIRUS_ALIASES, ROOT).replace("\\", "/"),
            "vector_reference":
                os.path.relpath(NETWORK_JSON, ROOT).replace("\\", "/"),
        },
        "provenance": build_provenance(),
        "stats": stats,
        "self_audit": audit,
        "overlap_with_network": overlap,
        "edges": public_edges(edges),
    }
    write_json(OUT_JSON, doc)
    write_json(OUT_COPY, doc)
    atomic_write(OUT_TSV, tsv_text(public_edges(edges)[:300], edge_columns()))

    if args.sample:
        sample_rows = [{
            "sample_idx": i + 1,
            "edge_id": e["edge_id"],
            "virus": e["virus"],
            "vector_term": e["vector_term"],
            "vector_type": e["vector_type"],
            "evidence_class": e["evidence_class"],
            "evidence_status": e["evidence_status"],
            "sentence": e["sentence"],
        } for i, e in enumerate(sample_edges(edges, args.sample))]
        atomic_write(OUT_SAMPLE, tsv_text(
            sample_rows,
            ["sample_idx", "edge_id", "virus", "vector_term", "vector_type",
             "evidence_class", "evidence_status", "sentence"]))

    if args.verdicts:
        atomic_write(OUT_SELFAUDIT, tsv_text(
            audit_rows,
            ["sample_idx", "edge_id", "virus", "vector_term", "vector_type",
             "evidence_class", "evidence_status", "verdict", "note",
             "sentence"]))

    if not args.quiet:
        print(json.dumps({
            "hits": stats["hits"],
            "transmission_stated": stats["transmission_stated"],
            "detection_only": stats["detection_only"],
            "supported": stats["edges_supported"],
            "candidate": stats["edges_candidate"],
            "viruses": stats["viruses"],
            "vector_types": stats["vector_types"],
            "self_audit_precision": stats["self_audit_precision"],
            "overlap": overlap,
        }, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
