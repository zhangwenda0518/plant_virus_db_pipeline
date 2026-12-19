#!/usr/bin/env python3
"""Build the disease-entity layer (disease names + virus-disease links).

Extension round (2026-11-03)
----------------------------
The first build (agent F) scanned only ``X disease`` in DPV and used the
946 pv_texts as its literature path: 185 names / 580 links.  This round:

A. DPV deep scan (363 local markdown descriptions, no network)
   * every ``### ...`` section is scanned, not just one ``X disease`` hit;
   * the ``### Main Diseases`` section is parsed in full and counted
     separately (``stats.main_diseases_hits``);
   * naming forms: ``X disease``, ``X yellows``, ``infectious X``;
   * the old noise rules stay: catalogue words ("main disease", "the
     disease"), book titles (text inside *italics*), cultivar names, and the
     ``X disease virus`` suffix are rejected;
   * cross-validation: a name is a *confident* entity when it appears in
     >= 2 independent md files or >= 2 times; a single hit is kept as
     ``needs_review`` instead of being discarded.

B. Literature corpus widened to the whole local library
   * ``src/knowledge/literature_tracker/data/papers.json`` (33,325 title+abstract rows)
     replaces the old 946 pv_texts path;
   * a name is linked only when the same sentence (``match: sentence``) or
     the same abstract (``match: document``) also names a known plant virus;
   * the virus matcher is a token-bucketed phrase index in the spirit of
     ``src/tools/chemistry/harvest_compound_papers.py`` and reuses
     ``data/site/virus_aliases.json`` abbreviations (unambiguous keys only,
     non-plant acronyms blocked);
   * DOI/PMID and a <=200 character snippet are kept for every link.

C. Merge and de-duplication
   * names are normalised (lower-case, hyphens -> spaces, whitespace
     collapsed) and merged across DPV / EPPO_gallery / literature;
   * when ``data/site/disease_eppo.json`` exists (produced by the EPPO
     agent), its disease records are merged under ``source='EPPO'`` with
     ``eppo_code`` / ``eppo_url``.  When absent the run records
     ``eppo_merge = skipped_file_absent`` and continues.

Honesty contract
----------------
Every disease name written here is a literal substring of a source sentence
(DPV description, DPV/EPPO photo caption, antivirals evidence sentence, or a
paper title/abstract).  No name is synthesised and none is reverse-inferred
from a symptom table.  Every link keeps the sentence it came from plus
DOI/PMID where the source provides one, so any row can be audited by hand.

Usage
-----
    python src/knowledge/disease_entities/build_diseases.py            # full run
    python src/knowledge/disease_entities/build_diseases.py --no-supplement
    python src/knowledge/disease_entities/build_diseases.py --report  # stats only
"""

from __future__ import annotations

import argparse
import collections
import csv
import datetime as _dt
import glob
import json
import os
import re
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1].parent.parent

DPV_MD_GLOB = "src/knowledge/rag/databases/dpv_md/*.md"
DPV_GALLERY = "data/site/dpv_gallery.json"
EPPO_GALLERY = "data/site/eppo_gallery.json"
EPPO_DISEASE = "data/site/disease_eppo.json"
ANTIVIRALS = "data/site/antivirals.json"
SYMPTOM_TABLE = "data/site/symptom_table.json"
VIRUS_REF_INFO = "data/site/Plant_Virus_Ref.Info.tsv"
VIRUS_ALIASES = "data/site/virus_aliases.json"
PAPERS = "src/knowledge/literature_tracker/data/papers.json"

OUT_DOCS = "data/site/disease_index.json"
OUT_COPY = "src/knowledge/disease_entities/data/disease_index.json"

# --------------------------------------------------------------------------
# vocabularies
# --------------------------------------------------------------------------

# words that can never be part of a disease name
FUNC = {
    "the", "a", "an", "of", "for", "in", "on", "with", "from", "to", "by",
    "and", "or", "but", "as", "at", "is", "are", "was", "were", "be", "been",
    "being", "this", "that", "these", "those", "its", "their", "it", "which",
    "who", "whom", "whose", "than", "then", "into", "during", "after",
    "before", "under", "over", "about", "between", "among", "per", "via",
    "not", "no", "also", "more", "most", "less", "least", "very", "so",
    "such", "can", "may", "might", "must", "should", "could", "will", "would",
    "has", "have", "had", "do", "does", "did", "when", "where", "while", "if",
    "because", "however", "thus", "therefore", "within", "without", "upon",
    "against", "towards", "toward", "through", "throughout", "across",
    "although", "though", "whereas", "since", "unless", "despite", "whether",
    "another", "both", "either", "neither", "nor", "yet",
    "especially", "particularly", "notably", "mainly", "primarily", "namely",
    "overall", "additionally", "furthermore", "moreover", "finally",
    "firstly", "secondly", "currently", "previously", "subsequently",
    "consequently", "recently", "here", "there", "hence", "instead",
}

ADJ = {
    "severe", "mild", "serious", "similar", "other", "same", "major", "minor",
    "new", "unnamed", "unknown", "different", "various", "several", "typical",
    "unusual", "characteristic", "distinct", "specific", "single", "two",
    "three", "four", "five", "one", "some", "many", "few", "all", "any",
    "each", "every", "entire", "whole", "large", "small", "great",
    "considerable", "economically", "important", "common", "widespread",
    "natural", "experimental", "artificial", "primary", "secondary", "initial",
    "early", "late", "first", "second", "third", "true", "likely", "possible",
    "probable", "apparent", "observed", "reported", "described", "following",
    "above", "below", "latter", "former", "respective", "related",
    "associated", "caused", "causing", "induced", "inducing", "produced",
    "producing", "infected", "diseased", "healthy", "systemic", "local",
    "latent", "often", "sometimes", "usually", "generally", "only", "just",
    "even", "still", "yet", "already", "almost", "nearly", "approximately",
    "viral", "emerging", "devastating", "destructive", "novel", "prevalent",
    "bright", "dark", "pale", "light", "dense", "strong", "weak", "high",
    "low", "broad", "narrow", "long", "short", "double", "single", "mixed",
    "complex", "simple", "acute", "chronic", "contagious", "reemerging",
    "threatening", "damaging", "yield", "yield-limiting", "life-threatening",
    "fatal", "benign", "harmful", "potential", "putative", "enhanced",
    "increased", "decreased", "reduced", "elevated", "improved",
    "significant", "substantial", "integrated", "moderate", "slight",
    "resistant", "susceptible", "tolerant", "sensitive", "mediated",
    "dependent", "independent", "delayed", "attenuated", "highest", "lowest",
    "reducing", "emergent", "increasing", "decreasing", "alleviated",
    "suppressed", "blocked", "future", "notorious", "infamous", "incurable",
    "foreign", "emerged", "broad-spectrum", "soil-borne", "seed-borne",
    "vector-borne", "aphid-transmitted", "postharvest", "quantitative",
    "qualitative", "cultural", "chemical", "biological", "genetic",
    "molecular", "cellular", "infectious", "lethal", "ancient", "modern",
    "multiple", "monopartite", "bipartite", "multipartite", "atypical",
}

VERB = {
    "causes", "cause", "caused", "causing", "induces", "induce", "induced",
    "inducing", "produces", "produce", "produced", "producing", "shows",
    "show", "showed", "shown", "showing", "gives", "give", "gave", "given",
    "results", "result", "resulted", "leading", "leads", "lead", "led",
    "makes", "make", "made", "provokes", "provoked", "elicits", "elicited",
    "triggers", "triggered", "responsible", "incites", "incited", "records",
    "recorded", "described", "describe", "reported", "report", "observes",
    "observed", "found", "find", "detected", "detect", "identified",
    "identify", "known", "named", "called", "termed", "referred", "regarded",
    "considered", "thought", "believed", "appears", "appear", "seems", "seem",
    "remains", "remain", "becomes", "become", "became", "occurs", "occur",
    "occurred", "exists", "exist", "presents", "present", "includes",
    "include", "included", "including", "consists", "consist", "contains",
    "contain", "affects", "affect", "affected", "infects", "infect",
    "attacks", "attack", "damages", "damage", "reduce", "reduces", "reduced",
    "increase", "increases", "increased", "prevent", "prevents", "prevented",
    "control", "controls", "controlled", "manage", "managed", "exhibits",
    "exhibit", "exhibited", "represents", "represent", "constitutes",
    "allows", "allow", "allowed", "advancing", "advance", "alleviate",
    "alleviates", "alleviated", "ameliorate", "ameliorates", "ameliorated",
    "enhance", "enhances", "improve", "improves", "improved", "promote",
    "promotes", "inhibit", "inhibits", "suppress", "suppresses", "delay",
    "delays", "delayed", "mediate", "mediates", "regulate", "regulates",
    "activate", "activates", "indicate", "indicates", "suggest", "suggests",
    "reveal", "reveals", "demonstrate", "demonstrates", "confirm", "confirms",
    "comprise", "comprises", "resemble", "resembles", "distinguish",
    "distinguishes", "assess", "assesses", "evaluate", "evaluates",
    "mitigate", "mitigates", "elicit", "elicits", "having", "harboring",
    "harbouring", "exhibiting", "facilitate", "facilitates", "facilitated",
    "facilitating", "transmit", "transmits", "transmitted", "transmitting",
    "confer", "confers", "conferred", "conferring", "limit", "limits",
    "limited", "limiting", "resist", "resists", "resisted", "resisting",
    "overcome", "overcomes", "overcame", "overcoming", "break", "breaks",
    "broke", "broken", "breaking", "evolve", "evolves", "evolved",
    "evolving", "target", "targets", "targeted", "targeting", "follow",
    "follows", "followed", "following", "resembled", "resembling",
    "inhibit", "inhibited", "inhibiting", "transmitted", "acquire",
    "acquired", "acquires", "display", "displays", "displayed", "displaying",
}

# generic pathology / document words: they may sit inside a name, but a phrase
# made only of them is not a name
GENERIC = {
    "mosaic", "mottle", "mottling", "ringspot", "ring", "rings", "spots",
    "spot", "streak", "streaks", "stripe", "stripes", "striate", "leaf",
    "leaves", "yellow", "yellowing", "green", "dwarf", "dwarfing", "bunchy",
    "top", "necrosis", "necrotic", "chlorotic", "chlorosis", "stunting",
    "stunt", "curl", "curly", "vein", "veins", "line", "lines", "pattern",
    "banding", "clearing", "fleck", "flecking", "blister", "puckering",
    "rosette", "shoot", "flower", "fruit", "bark", "stem", "root", "seed",
    "pod", "tuber", "plant", "plants", "crop", "crops", "virus", "viral",
    "infection", "symptom", "symptoms", "syndrome", "disease", "diseases",
    "diseased", "pathogen", "agent", "strain", "isolate", "host", "hosts",
    "field", "fields", "control", "detection", "incidence", "spread",
    "transmission", "loss", "losses", "yield", "type", "types", "form",
    "forms", "kind", "kinds", "name", "names", "term", "terms", "word",
    "words", "case", "cases", "phenomenon", "condition", "conditions",
    "problem", "problems", "damage", "effect", "effects", "response",
    "resistance", "tolerance", "epidemic", "epidemics", "outbreak",
    "outbreaks", "occurrence", "distribution", "record", "records", "report",
    "reports", "study", "studies", "work", "works", "review", "reviews",
    "paper", "papers", "book", "books", "textbook", "textbooks", "compendium",
    "handbook", "manual", "list", "lists", "department", "university",
    "institute", "station", "courtesy", "photograph", "figure", "fig",
    "table", "page", "pages", "see", "main", "chapter", "section", "part",
    "volume", "edition", "press", "journal", "society", "annual",
    "association", "conference", "proceedings", "abstract", "summary",
    "supplement", "index", "cover", "title", "caption", "cultivar",
    "variety", "species", "genus", "family", "group", "isolates",
    "distortion", "pitting", "yellows-type", "virus-like", "whitefly",
    "graft-transmissible", "insect-transmitted", "mechanically",
    "transmitted", "occurring", "naturally-occurring", "newly", "recently",
    "geminivirus", "potyvirus", "begomovirus", "tospovirus", "closterovirus",
    "carlavirus", "fabavirus", "luteovirus", "polerovirus", "nepovirus",
    "trichovirus", "ilarvirus", "mastrevirus", "curtovirus", "topocuvirus",
    "caulimovirus", "badnavirus", "ourmiavirus", "tymovirus", "sobemovirus",
    "comovirus", "cucumovirus", "tobamovirus", "tombusvirus", "tobravirus",
    "hordeivirus", "furovirus", "bymovirus", "nanovirus", "babuvirus",
    "ampelovirus", "velarivirus", "crinivirus", "torradovirus", "sequivirus",
    "waikavirus", "machlomovirus", "panicovirus", "umbravirus",
    "bymoviruses", "begomoviruses", "criniviruses", "potyviruses",
    "tospoviruses", "geminiviruses", "closteroviruses", "carlaviruses",
    "fabaviruses", "luteoviruses", "nepoviruses", "ilarviruses",
    "tobamoviruses", "cucumoviruses", "badnaviruses", "caulimoviruses",
    "sobemoviruses", "tymoviruses", "tombusviruses", "tobraviruses",
    "furoviruses", "nanoviruses", "babuviruses", "dichorhaviruses",
    "bunyavirus", "bunyaviruses", "fijivirus", "fijiviruses", "tenuivirus",
    "tenuiviruses", "marafivirus", "marafiviruses", "capillovirus",
    "capilloviruses", "vitivirus", "vitiviruses", "cilevirus", "cileviruses",
    "higrevirus", "higreviruses", "endornavirus", "endornaviruses",
    "percent", "percentage", "number", "level", "levels", "rate", "rates",
    "factor", "factors", "role", "roles", "mechanism", "mechanisms",
    "pathway", "pathways", "gene", "genes", "protein", "proteins",
    "expression", "accumulation", "activity", "function", "functions",
    "analysis", "data", "result", "results", "finding", "findings",
    "objective", "background", "method", "methods", "conclusion",
    "introduction", "roots", "leaves", "blotch", "blotching", "shrinkage",
    "marbling", "lesion", "lesions", "gall", "tumor", "tumour", "etch",
    "etching", "malformation", "distortion", "deformation", "abnormality",
    "disorder", "injury", "damage", "infectivity", "virulence",
}

# words that signal a *symptom*/pathology
SYMPTOM = {
    "mosaic", "mottle", "mottling", "ringspot", "spot", "spots", "streak",
    "stripe", "striate", "curl", "curly", "leafroll", "leaf-roll", "leaf",
    "vein", "veinbanding", "vein-clearing", "vein-clearing", "chlorosis",
    "chlorotic", "necrosis", "necrotic", "stunt", "stunting", "dwarf",
    "dwarfing", "yellow", "yellowing", "rosette", "bunchy", "top", "clearing",
    "fleck", "blister", "puckering", "banding", "line", "pattern",
    "woodiness", "shoestring", "clump", "twist", "twisting", "crinkle",
    "blight", "wilt", "wilted", "dieback", "decline", "enation", "russet",
    "scar", "grooving", "pitting", "split", "canker", "rot", "mildew", "smut",
    "rust", "scorch", "greening", "swollen", "corky", "dapple", "silvering",
    "blackening", "browning", "reddening", "yellows", "red", "purple",
    "brown", "black", "white", "orange", "pink", "silver", "grey", "gray",
    "violet", "blue", "golden", "bushy", "blotch", "blotching", "shrinkage",
    "marbling", "lesion", "lesions", "gall", "tumor", "etch", "etching",
    "malformation", "distortion", "deformation", "pucker", "filiform",
    "fern", "oak", "buttercup", "aster", "yellowing",
}

# disease-specific terms that are names even without a symptom word
DISTINCTIVE = {
    "sharka", "rhizomania", "tungro", "waika", "cadang-cadang", "tinangaja",
    "fiji", "augusta", "stecklenberg", "alomea", "esca", "stolbur", "hoja",
    "blanca", "phony", "flavescence", "doree", "bois", "noir", "torrado",
    "tristeza", "psorosis", "xyloporosis", "cachexia", "impietratura",
    "cristacortis", "concave", "gumming", "bud-bligh", "bud blight",
    "clump", "enation", "woodiness", "shoestring", "leafroll", "leaf-roll",
    "mealybug", "frogskin", "sterility", "kepala", "padi", "menteh",
}

# common plant hosts (used to recognise "potato disease" as generic)
HOST = {
    "abutilon", "acacia", "agave", "allium", "almond", "aloe", "anthurium",
    "apple", "apricot", "arabidopsis", "arracacha", "artichoke", "ash",
    "asparagus", "avocado", "banana", "barley", "bean", "beet", "begonia",
    "berry", "birch", "blackberry", "blueberry", "brassica", "broccoli",
    "bromeliad", "cabbage", "cactus", "caladium", "canna", "canola",
    "carrot", "cassava", "cauliflower", "celery", "cereal", "cherry",
    "chickpea", "chicory", "chilli", "chili", "citrus", "clover", "cocoa",
    "coconut", "coffee", "colocasia", "corn", "cotton", "cowpea",
    "cranberry", "cucumber", "cucurbit", "curcuma", "cypress", "dahlia",
    "daphne", "date", "dianthus", "elm", "eucalyptus", "faba", "fig",
    "flax", "freesia", "garlic", "geranium", "ginger", "gladiolus",
    "grape", "grapevine", "grass", "groundnut", "guava", "hibiscus",
    "hop", "hordeum", "hyacinth", "iris", "jasmine", "jatropha", "kiwi",
    "lactuca", "legume", "lentil", "lettuce", "lilac", "lily", "lime",
    "lupin", "maize", "mallow", "malus", "mango", "maple", "medicago",
    "melon", "millet", "mint", "mulberry", "mustard", "narcissus",
    "nicotiana", "oak", "oat", "okra", "olive", "onion", "orchid",
    "ornamental", "palm", "papaya", "parsley", "pea", "peach", "peanut",
    "pear", "pepper", "periwinkle", "petunia", "phaseolus", "pine",
    "pineapple", "plum", "poplar", "poppy", "potato", "prunus", "pumpkin",
    "radish", "raspberry", "rice", "rose", "rubus", "rye", "safflower",
    "sorghum", "soybean", "spinach", "squash", "strawberry", "sugarcane",
    "sunflower", "sweet", "taro", "tea", "tobacco", "tomato", "triticale",
    "tulip", "turnip", "vanilla", "vetch", "vigna", "vine", "vitis",
    "walnut", "watermelon", "wheat", "willow", "yam", "zinnia", "zucchini",
    "passion", "passionfruit", "cacao", "jujube", "areca", "pigeonpea",
    "mungbean", "mung", "urdbean", "urd", "blackgram", "greengram",
    "lucerne", "alfalfa", "clover", "ryegrass", "cocksfoot", "brome",
    "johnsongrass", "sugarcane", "carnation", "chrysanthemum", "dianthus",
    "pelargonium", "hydrangea", "camellia", "azalea", "rhododendron",
    "conifer", "spruce", "fir", "cedar", "chestnut", "hazelnut", "pecan",
    "pistachio", "pomegranate", "persimmon", "loquat", "quince", "medlar",
    "gooseberry", "currant", "boysenberry", "loganberry", "acai",
    "plantain", "ensete", "cassava", "taro", "eddoe", "dasheen", "yam",
    "sweetpotato", "sweet", "potato", "tomato", "tomatillo", "eggplant",
    "brinjal", "capsicum", "chilli", "pepper", "physalis", "groundcherry",
    "okra", "kenaf", "jute", "sunhemp", "sunn", "crotalaria", "sesbania",
    "pigeonpea", "cajanus", "vigna", "phaseolus", "glycine", "arachis",
    "lens", "cicer", "pisum", "vicia", "lupinus", "trifolium", "trigonella",
    "fenugreek", "lathyrus", "sesame", "safflower", "carthamus", "linseed",
    "rapeseed", "canola", "mustard", "cabbage", "cauliflower", "broccoli",
    "kale", "radish", "turnip", "rutabaga", "horseradish", "wasabi",
    "celery", "parsnip", "carrot", "fennel", "coriander", "cumin", "dill",
    "anise", "basil", "oregano", "thyme", "rosemary", "sage", "lavender",
    "mint", "melissa", "lemongrass", "ginger", "turmeric", "cardamom",
    "vanilla", "oolong", "cocoa", "coffee",
    "cinnamon", "clove", "nutmeg", "pepper", "vanilla", "sisal", "hemp",
    "cannabis", "opium", "poppy", "tobacco", "nicotiana", "petunia",
    "calibrachoa", "solanum", "lycopersicum", "capsicum", "annuum",
    "esculentum", "tuberosum", "melongena", "vitis", "vinifera", "malus",
    "domestica", "prunus", "persica", "armeniaca", "avium", "cerasus",
    "pyrus", "communis", "citrus", "sinensis", "aurantium", "limon",
    "paradisi", "reticulata", "fragaria", "ananassa", "rubus", "idaeus",
    "vaccinium", "corymbosum", "ribes", "nigrum", "cucumis", "sativus",
    "melo", "cucurbita", "pepo", "maxima", "citrullus", "lanatus",
    "lactuca", "sativa", "brassica", "oleracea", "rapa", "napus",
    "raphanus", "sativus", "daucus", "carota", "apium", "graveolens",
    "pastinaca", "sativa", "allium", "cepa", "sativum", "spinacia",
    "oleracea", "beta", "vulgaris", "helianthus", "annuus", "carthamus",
    "tinctorius", "linum", "usitatissimum", "gossypium", "hirsutum",
    "barbadense", "abelmoschus", "esculentus", "theobroma", "cacao",
    "coffea", "arabica", "canephora", "camellia", "sinensis", "persea",
    "americana", "mangifera", "indica", "carica", "papaya", "cocos",
    "nucifera", "elaeis", "guineensis", "phoenix", "dactylifera", "ficus",
    "carica", "morus", "alba", "ziziphus", "jujuba", "actinidia",
    "deliciosa", "humulus", "lupulus", "cannabis", "sativa", "papaver",
    "somniferum", "catharanthus", "roseus", "begonia", "pelargonium",
    "dianthus", "caryophyllus", "chrysanthemum", "morifolium", "dahlia",
    "gladiolus", "freesia", "iris", "lilium", "tulipa", "canna", "caladium",
    "anthurium", "orchid", "cymbidium", "odontoglossum", "vanilla",
    "alstroemeria", "nerine", "hippeastrum", "hyacinthus", "narcissus",
    "rosa", "viola", "primula", "hydrangea", "lonicera", "jasminum",
    "syringa", "ligustrum", "buxus", "hedera", "pinus", "picea", "abies",
    "quercus", "ulmus", "acer", "fraxinus", "populus", "salix", "betula",
    "eucalyptus", "acacia", "agave", "aloe", "cactus", "succulent",
    "sugarcane", "saccharum", "officinarum", "sorghum", "bicolor", "zea",
    "mays", "oryza", "sativa", "triticum", "aestivum", "hordeum",
    "vulgare", "avena", "sativa", "secale", "cereale", "panicum",
    "miliaceum", "pennisetum", "glaucum", "eleusine", "coracana",
    "eragrostis", "tef", "fagopyrum", "esculentum", "chenopodium",
    "quinoa", "amaranthus", "amaranth", "lupinus", "angustifolius",
    "albus", "luteus", "medicago", "truncatula", "lotus", "japonicus",
    "trifolium", "repens", "pratense", "vicia", "faba", "lens",
    "culinaris", "cicer", "arietinum", "pisum", "sativum", "arachis",
    "hypogaea", "glycine", "max", "vigna", "radiata", "unguiculata",
    "angularis", "mungo", "phaseolus", "vulgaris", "lunatus", "coccineus",
    "cajanus", "cajan", "lathyrus", "sativus", "sesamum", "indicum",
    "helianthus", "carthamus", "linum", "gossypium", "hibiscus",
    "sabdariffa", "abelmoschus", "theobroma", "coffea", "camellia",
    "persea", "mangifera", "carica", "cocos", "elaeis", "phoenix", "ficus",
    "morus", "ziziphus", "actinidia", "humulus", "cannabis", "papaver",
    "catharanthus", "petunia", "begonia", "pelargonium", "dianthus",
    "chrysanthemum", "dahlia", "gladiolus", "freesia", "iris", "lilium",
    "tulipa", "canna", "caladium", "anthurium", "orchid", "cymbidium",
    "odontoglossum", "vanilla", "alstroemeria", "nerine", "hippeastrum",
    "hyacinthus", "narcissus", "rosa", "viola", "primula", "hydrangea",
    "lonicera", "jasminum", "syringa", "ligustrum", "buxus", "hedera",
    "pinus", "picea", "abies", "quercus", "ulmus", "acer", "fraxinus",
    "populus", "salix", "betula", "eucalyptus", "acacia",
}

# non-plant / human-disease vocabulary that must never enter the index
HUMAN = {
    "coronavirus", "covid", "covid-19", "sars", "respiratory", "cardiovascular",
    "alzheimer", "alzheimer's", "inflammatory", "bowel", "liver", "lung",
    "cancer", "tumor", "tumour", "diabetes", "influenza", "zoonotic",
    "pandemic", "human", "patient", "patients", "clinical", "vaccine",
    "immunodeficiency", "hiv", "hepatitis", "encephalitis", "meningitis",
    "rabies", "ebola", "dengue", "zika", "malaria", "tuberculosis",
    "measles", "polio", "cervical", "gastric", "renal", "kidney", "cardiac",
    "neurological", "neoplastic", "autoimmune", "allergy", "asthma",
    "obesity", "stroke", "dementia", "parkinson", "leukemia", "lymphoma",
    "carcinoma", "newcastle", "foot-and-mouth", "bluetongue", "ruminant",
    "sheep", "cattle", "poultry", "chicken", "mouse", "mice", "rat",
    "prion", "cjd", "prawn", "shrimp", "fish", "crab", "insect", "bee",
    "honeybee", "silkworm", "nematode", "mollusc", "snail",
}

# non-viral pathogens: a "Fusarium wilt" or "powdery mildew" found in a plant
# virus paper is not a virus disease and must not become an entity
NONVIRAL = {
    "fusarium", "powdery", "mildew", "rust", "smut", "mold", "mould",
    "bacterial", "bacterium", "bacteria", "fungal", "fungus", "fungi",
    "phytoplasma", "spiroplasma", "nematode", "nematodes", "oomycete",
    "alternaria", "botrytis", "pythium", "rhizoctonia", "sclerotinia",
    "xanthomonas", "pseudomonas", "erwinia", "ralstonia", "agrobacterium",
    "clavibacter", "colletotrichum", "mycosphaerella", "penicillium",
    "aspergillus", "trichoderma", "bacillus", "burkholderia",
    "phytophthora", "plasmodiophora", "verticillium", "erysiphe",
    "podosphaera", "uncinula", "bremia", "peronospora", "plasmopara",
    "thaumetopoea", "liberibacter", "spiroplasma", "candidatus",
}

# literal non-viral disease phrases seen in the plant-virus literature
NONVIRAL_PHRASES = {
    "citrus canker", "late blight", "sheath blight", "stalk rot",
    "root rot", "damping off", "powdery mildew", "downy mildew",
    "anthracnose", "verticillium wilt",
    "fusarium wilt", "bacterial wilt", "black rot", "grey mould",
    "gray mould", "aster yellows", "white tail", "beet black scorch",
    "corky flesh", "bacterial spot", "bacterial blight", "fungal wilt",
    "sclerotinia rot", "botrytis rot", "pythium rot", "citrus greening",
    "huanglongbing", "zebra chip",
}

PLANT_PARTS = {
    "leaf", "leaves", "fruit", "fruits", "flower", "flowers", "bark",
    "stem", "stems", "root", "roots", "seed", "seeds", "pod", "pods",
    "tuber", "tubers", "shoot", "shoots", "vein", "veins", "petiole",
}

# document-structure words that can only be a prefix, never a name
STRUCT = {
    "introduction", "abstract", "background", "results", "discussion",
    "conclusion", "conclusions", "figure", "fig", "table", "summary",
    "keywords", "title", "section", "chapter", "part", "appendix",
    "supplementary", "supplement", "note", "notes", "review",
}

# adjectives that may legitimately sit inside a disease name
NAME_ADJ = {
    "severe", "mild", "common", "lethal", "little", "big", "small", "large",
    "sweet", "sour", "bitter", "wild", "cultivated", "atypical", "typical",
    "american", "african", "asian", "european", "australian", "chinese",
    "indian", "brazilian", "japanese", "korean", "mediterranean", "ugandan",
    "kenyan", "nigerian", "egyptian", "iranian", "turkish", "italian",
    "spanish", "french", "german", "dutch", "polish", "russian", "thai",
    "vietnamese", "indonesian", "malaysian", "philippine", "taiwanese",
    "mexican", "peruvian", "colombian", "venezuelan", "argentinian",
    "chilean", "cuban", "hawaiian", "californian", "floridan", "texas",
    "florida", "california", "hawaii", "ohio", "ontario", "queensland",
    "sicilian", "cretan", "cypriot", "israeli", "jordanian", "saudi",
    "pakistani", "bangladeshi", "nepalese", "burmese", "cambodian",
    "laotian", "mongolian", "tibetan", "siberian", "caucasian", "balkan",
    "alpine", "nordic", "scandinavian", "iberian", "baltic", "crimean",
    "danube", "nile", "amazon", "andean", "patagonian", "caribbean",
    "pacific", "atlantic", "southern", "northern", "eastern", "western",
    "central", "east", "west", "north", "south", "upper", "lower",
    "high", "low", "early", "late", "new", "old", "broad", "narrow",
    "infectious",
}

# disease names that are a literal phrase but carry no host token
PHRASE_NAMES = {
    "curly top", "bushy top", "big vein", "white streak", "top yellows",
    "tip yellows", "little cherry", "sterility mosaic", "mealybug wilt",
    "frog skin", "black streaked dwarf", "leafroll", "yellow speckle",
}

# names that are only a symptom when they stand alone
BAD_PHRASES = {
    "the disease", "this disease", "that disease", "a disease", "main disease",
    "main diseases", "viral disease", "virus disease", "disease symptom",
    "disease symptoms", "disease resistance", "disease management",
    "disease control", "disease triangle", "disease severity",
    "disease incidence", "disease index", "disease development",
    "disease spread", "disease progression", "disease outbreak",
    "disease epidemic", "disease cycle", "disease complex", "disease agent",
    "disease vector", "disease transmission", "disease detection",
    "disease diagnosis", "disease surveillance", "disease monitoring",
    "disease assessment", "disease reaction", "disease phenotype",
    "disease tolerance", "disease susceptibility", "disease expression",
    "disease outcome", "disease status", "disease pressure", "disease threat",
    "disease risk", "disease resistance", "leaf curl", "leaf spot",
    "yellow mosaic", "yellow vein", "yellowing", "mosaic", "mottling",
    "ringspot", "wilt", "blight", "necrosis", "chlorosis", "stunting",
    "dwarfing", "rosette", "canker", "rot", "scorch", "greening", "decline",
    "dieback", "enation", "shoestring", "woodiness", "leafroll",
    "disease", "diseases", "symptoms", "symptom", "infection",
    "golden mosaic", "spotted wilt", "red ringspot", "bushy stunt",
}

# words that are never a name token, even when they appear inside a chunk
EXTRA_BAD = {
    "mechanisms", "underlying", "influence", "display", "combat", "agents",
    "species", "originally", "suggested", "temperature", "counties",
    "figures", "figure", "unlike", "reddish", "extensive", "inner",
    "occasional", "expanding", "purple", "internal", "virginia", "crab",
    "regard", "compare", "perhaps", "authors", "showed", "shows", "showing",
    "affecting", "affected", "caused", "causing", "causes", "includes",
    "including", "named", "called", "known", "found", "identified",
    "described", "reported", "observed", "determined", "revealed",
    "indicated", "associated", "compared", "used", "using", "based",
    "present", "presented", "represents", "contained", "containing",
    "displaying", "reveals", "indicates", "suggests", "suggesting",
    "demonstrates", "constitutes", "comprises", "exhibited", "exhibits",
    "occurred", "occurs", "occurring", "remains", "remain", "appears",
    "appear", "seems", "seem", "becomes", "become", "became", "exists",
    "exist", "presents", "consists", "contains", "affects", "infects",
    "attacks", "damages", "reduce", "reduces", "reduced", "increase",
    "increases", "increased", "prevent", "prevents", "control", "controls",
    "manage", "managed", "allows", "allow", "allowed", "advancing",
    "advance", "alleviate", "alleviates", "ameliorate", "ameliorates",
    "enhance", "enhances", "improve", "improves", "promote", "promotes",
    "inhibit", "inhibits", "suppress", "suppresses", "delay", "delays",
    "mediate", "mediates", "regulate", "regulates", "activate", "activates",
    "indicate", "suggest", "reveal", "demonstrate", "confirm", "confirms",
    "comprise", "resemble", "resembles", "distinguish", "distinguishes",
    "assess", "assesses", "evaluate", "evaluates", "mitigate", "mitigates",
    "elicit", "elicits", "having", "harboring", "harbouring", "exhibiting",
    "like", "unlike", "among", "within", "between", "several", "various",
    "different", "similar", "such", "other", "this", "these", "those",
    "their", "its", "our", "we", "they", "was", "were", "is", "are", "be",
    "been", "being", "has", "have", "had", "do", "does", "did", "not", "no",
    "also", "more", "most", "less", "least", "very", "so", "only", "just",
    "even", "still", "yet", "already", "almost", "nearly", "approximately",
    "monopartite", "bipartite", "multipartite", "laodelphax", "striatellus",
    "atg8", "nanoparticles", "cas9", "microrna", "mirna", "sirna", "dsrna",
    "cdna", "component", "closely", "resembled", "biomolecular",
    "condensates", "limit", "thereby", "inhibiting", "chromatin",
    "accessibility", "following", "wild", "type", "recombinant", "quite",
    "prevalent", "noncirculative", "circulative", "modern", "globally",
    "important", "forecast", "mutant", "deficient", "genetically", "distinct",
    "resist", "overcome", "soilborne", "transmit", "transmitted",
    "transmitting", "sought", "multiple", "ancient", "introduce",
    "introduced", "rx", "sw", "breaks", "breaking", "confer", "evolved",
    "experimentally", "effective", "highly", "targeting", "facilitates",
    "facilitated", "facilitating", "anti", "chimeric", "constitutive",
    "controlling", "distantly", "engineered", "icosahedral", "modified",
    "pararetrovirus", "related", "vectored", "working", "stage", "rod",
    "shaped", "early-stage", "thermally", "denatured", "crucifer-infecting",
}

QUOTE_CHARS = "\"'\u2018\u2019\u201c\u201d`\u00b4"
PUNCT_EDGE = " \t\r\n,;:.!?()[]{}<>" + QUOTE_CHARS

# domain suffixes that cannot be part of a name
BAD_SUFFIX = {
    "plant", "plants", "crop", "crops", "field", "fields", "host", "hosts",
    "control", "detection", "management", "severity", "incidence", "index",
    "progression", "development", "resistance", "tolerance", "epidemic",
    "epidemics", "outbreak", "outbreaks", "loss", "losses", "yield",
    "response", "symptom", "symptoms", "infection", "spread", "transmission",
    "occurrence", "distribution", "study", "research", "review", "report",
    "reports", "paper", "book", "textbook", "compendium", "handbook",
    "manual", "list", "index", "title", "caption", "figure", "table",
    "page", "department", "university", "institute", "station", "press",
    "journal", "society", "conference", "proceedings", "abstract", "summary",
    "supplement", "virus", "viral", "viroid", "satellite", "pathogen",
    "agent", "strain", "isolate", "sequence", "rna", "dna",
}

VIRUS_TAXA = {
    "geminivirus", "potyvirus", "begomovirus", "tospovirus", "closterovirus",
    "carlavirus", "fabavirus", "luteovirus", "polerovirus", "nepovirus",
    "trichovirus", "ilarvirus", "mastrevirus", "curtovirus", "topocuvirus",
    "caulimovirus", "badnavirus", "ourmiavirus", "tymovirus", "sobemovirus",
    "comovirus", "cucumovirus", "tobamovirus", "tombusvirus", "tobravirus",
    "hordeivirus", "furovirus", "bymovirus", "nanovirus", "babuvirus",
    "ampelovirus", "velarivirus", "crinivirus", "torradovirus", "sequivirus",
    "waikavirus", "machlomovirus", "panicovirus", "umbravirus",
    "bymoviruses", "begomoviruses", "criniviruses", "potyviruses",
    "tospoviruses", "geminiviruses", "closteroviruses", "carlaviruses",
    "fabaviruses", "luteoviruses", "nepoviruses", "ilarviruses",
    "tobamoviruses", "cucumoviruses", "badnaviruses", "caulimoviruses",
    "sobemoviruses", "tymoviruses", "tombusviruses", "tobraviruses",
    "furoviruses", "nanoviruses", "babuviruses",
}

FORBIDDEN = {"resistance", "management", "control", "triangle"}

HEAD = {
    "mosaic", "mottle", "mottling", "ringspot", "streak", "stripe", "striate",
    "curl", "leafroll", "leaf-roll", "yellowing", "yellows", "chlorosis",
    "necrosis", "stunt", "stunting", "dwarf", "dwarfing", "rosette",
    "clearing", "fleck", "flecking", "blister", "puckering", "banding",
    "woodiness", "shoestring", "twist", "twisting", "crinkle", "blight",
    "wilt", "dieback", "decline", "enation", "russet", "scar", "grooving",
    "pitting", "canker", "rot", "scorch", "greening", "corky", "dapple",
    "silvering", "blackening", "browning", "reddening", "spot", "spots",
    "pucker", "shrinkage", "marbling", "blotch", "blotching", "lesion",
    "lesions", "gall", "tumor", "etch", "etching", "malformation",
    "distortion", "deformation", "filiform", "fern", "oak", "buttercup",
}

NAME_RX = re.compile(
    r"(?<![A-Za-z0-9])"
    r"([A-Za-z][A-Za-z0-9'\u2019\-]*(?:[ \t]+[A-Za-z0-9'\u2019\-]+){0,5})"
    r"[ \t]+disease\b",
    re.IGNORECASE,
)
SENT_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[A-Z(\[“‘])")
TOKEN_RE = re.compile(r"[A-Za-z][A-Za-z0-9'\u2019\-]*|\d+|[^\sA-Za-z0-9]")
WORD_RE = re.compile(r"[A-Za-z][A-Za-z0-9'\u2019\-]*")
SECTION_RE = re.compile(r"(?m)^###\s+(.+?)\s*$")
TRIGGER_RE = re.compile(
    r"\b(?:disease|diseases|yellows|infectious|mosaic|mottle|mottling|"
    r"ringspot|streak|stripe|striate|curl|leafroll|chlorosis|necrosis|"
    r"stunt|stunting|dwarf|dwarfing|rosette|clearing|fleck|blister|"
    r"puckering|banding|woodiness|shoestring|twist|crinkle|blight|wilt|"
    r"dieback|decline|enation|russet|scar|grooving|pitting|canker|rot|"
    r"scorch|greening|corky|dapple|silvering|blotch|lesion|gall|tumor|"
    r"etch|malformation|distortion)\b",
    re.IGNORECASE,
)


# --------------------------------------------------------------------------
# small helpers
# --------------------------------------------------------------------------

def _clean_token(tok: str) -> str:
    return tok.lower().strip(PUNCT_EDGE + "*_*").replace("\u2019", "'")


def _tokens(phrase: str) -> list[str]:
    return [t for t in (_clean_token(t) for t in phrase.split()) if t]


def _in(tok: str, vocab: set[str]) -> bool:
    """Membership that understands hyphenated compounds (vein-yellowing)."""
    if tok in vocab:
        return True
    if "-" in tok:
        return any(part in vocab for part in tok.split("-") if part)
    return False


def _merge_key_fixed(name: str) -> str:
    key = name.lower().replace("\u2019", "'")
    key = re.sub(r"[\-\u2010\u2011\u2012\u2013\u2014_/]+", " ", key)
    key = re.sub(r"[^a-z0-9 ]+", "", key)
    return re.sub(r"\s+", " ", key).strip()


_DISTINCTIVE_KEYS = {_merge_key_fixed(x) for x in DISTINCTIVE}


def _trim(phrase: str) -> str:
    """Keep the noun phrase that ends in 'disease'.

    First cut everything after the last function word / verb: in
    "incidence of apple scar skin disease" the name is "apple scar skin".
    Then drop leading determiners / adjectives.
    """
    parts = phrase.split()
    cut = 0
    for i, p in enumerate(parts):
        tok = _clean_token(p)
        if tok in FUNC or tok in VERB:
            cut = i + 1
    if cut:
        parts = parts[cut:]
    while parts:
        tok = _clean_token(parts[0])
        if (not tok or tok in FUNC or tok in ADJ or tok in VERB
                or tok in STRUCT or tok.isdigit()
                or (re.match(r"^[a-z\-]+(ing|ed)$", tok) and not _in(tok, SYMPTOM))):
            parts.pop(0)
        else:
            break
    return " ".join(parts)


def normalise_name(phrase: str) -> str:
    name = phrase.replace("\u2019", "'").replace("\u2018", "'")
    name = re.sub(r"\s+", " ", name).strip(PUNCT_EDGE + "*_")
    if not name:
        return ""
    return name[0].upper() + name[1:]


def merge_key(name: str) -> str:
    key = name.lower().replace("\u2019", "'")
    key = re.sub(r"[\-\u2010\u2011\u2012\u2013\u2014_/]+", " ", key)
    key = re.sub(r"[^a-z0-9 ]+", "", key)
    key = re.sub(r"\s+", " ", key).strip()
    if key.endswith(" diseases"):
        key = key[: -len(" diseases")]
    if key.endswith(" disease"):
        key = key[: -len(" disease")]
    return key


def normalise_virus(name: str) -> str:
    return re.sub(r"\s+", " ", name.lower().replace("\u2019", "'")).strip()


def clip(text: str, limit: int = 200) -> str:
    text = re.sub(r"\s+", " ", (text or "").strip())
    return text[:limit]


def clean_source_text(text: str) -> str:
    """Strip markdown emphasis/links/citations so phrases do not span markup."""
    text = text.replace("\r\n", "\n")
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", text)          # images
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)        # links
    text = re.sub(r"\[\^[^\]]*\]", " ", text)
    text = re.sub(r"\*{1,3}([^*]+)\*{1,3}", r"\1", text)        # emphasis
    text = re.sub(r"`([^`]*)`", r"\1", text)
    text = re.sub(r"[ \t]+", " ", text)
    return text


def split_sentences(text: str) -> list[str]:
    out = []
    for para in re.split(r"\n\s*\n|\n", text):
        para = para.strip()
        if not para:
            continue
        out.extend(s.strip() for s in SENT_SPLIT.split(para) if s.strip())
    return out


def read_json(path: Path):
    with path.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def write_json_atomic(path: Path, payload) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=1)
            fh.write("\n")
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def italic_spans(text: str) -> set[str]:
    """Lower-cased text inside *...* / _..._ (book titles, host Latin names)."""
    spans: set[str] = set()
    for rx in (r"(?<!\*)\*([^*\n]{1,300})\*(?!\*)",
               r"(?<!_)_([^_\n]{1,300})_(?!_)"):
        for m in re.finditer(rx, text):
            spans.add(m.group(1).strip().lower())
    return spans


def inside_italic(phrase: str, spans: set[str]) -> bool:
    low = phrase.lower()
    return any(low in s for s in spans)


# --------------------------------------------------------------------------
# name classification
# --------------------------------------------------------------------------

class BlockLog:
    def __init__(self):
        self.reasons = collections.Counter()
        self.phrases = collections.Counter()

    def note(self, reason: str, phrase: str) -> None:
        self.reasons[reason] += 1
        self.phrases[phrase.strip().lower()] += 1


def name_ok(phrase: str, bare: bool, block: BlockLog | None = None,
            force_distinctive: bool = False) -> bool:
    """Decide whether a literal phrase is a disease name.

    The rule is deliberately conservative: a name must carry a
    symptom/pathology word, or a disease-specific term, or be a capitalised
    proper name.  ``bare`` additionally requires the last token to be a
    symptom head and the phrase to carry a host / distinctive term, so
    "yellow mosaic" and "leaf curl" never become entities.
    """
    toks = _tokens(phrase)
    key = merge_key(normalise_name(phrase))

    def reject(reason: str) -> bool:
        if block is not None and (bare or phrase):
            block.note(reason, phrase)
        return False

    if not toks or len(toks) > 6:
        return reject("length")
    if any(not t for t in toks):
        return reject("empty_token")
    if any(t in FUNC or t in VERB or t in STRUCT for t in toks):
        return reject("function_or_verb")
    if any(_in(t, HUMAN) for t in toks):
        return reject("human_or_animal")
    if any(_in(t, NONVIRAL) for t in toks):
        return reject("nonviral_pathogen")
    if any(_in(t, FORBIDDEN) for t in toks):
        return reject("forbidden_topic")
    if any(_in(t, VIRUS_TAXA) for t in toks):
        return reject("virus_taxon")
    if any(_in(t, EXTRA_BAD) for t in toks):
        return reject("blacklisted_token")
    if any(t.isdigit() or len(t) < 2 for t in toks):
        return reject("numeric_or_short")
    if re.search(r"\b[A-Z]{2,6}\b", phrase):
        return reject("abbreviation")
    if toks[-1] in BAD_SUFFIX or toks[-1] in ("virus", "viruses", "viroid", "satellite"):
        return reject("bad_suffix")
    if any(t in BAD_SUFFIX and t not in ("virus", "viral", "viroid", "satellite")
           for t in toks[:-1]):
        return reject("bad_internal_suffix")
    if any(any(p in ("strain", "isolate", "variant", "pathotype")
               for p in t.split("-")) for t in toks):
        return reject("strain_or_isolate")
    if key in BAD_PHRASES:
        return reject("generic_phrase")
    if any(p in key for p in NONVIRAL_PHRASES):
        return reject("nonviral_disease_phrase")

    specific = [t for t in toks if not _in(t, GENERIC)]
    if not specific:
        return reject("all_generic")
    if len(toks) == 1 and not (_in(toks[0], DISTINCTIVE) or key in PHRASE_NAMES):
        return reject("single_generic")

    host_count = sum(1 for t in toks if _in(t, HOST))
    if host_count >= 3:
        return reject("too_many_hosts")
    has_host = host_count > 0
    has_sym = any(_in(t, SYMPTOM) or _in(t, HEAD) for t in toks)
    has_dist = (any(_in(t, DISTINCTIVE) for t in toks)
                or key in PHRASE_NAMES
                or key in _DISTINCTIVE_KEYS)
    if force_distinctive:
        has_dist = True

    if all(_in(t, HOST) for t in toks):
        return reject("host_only")
    if all(_in(t, HOST) or _in(t, PLANT_PARTS) for t in toks):
        return reject("host_plant_part")

    adj = [t for t in toks if _in(t, ADJ)]
    if adj and not force_distinctive and not (has_host and has_sym):
        return reject("adjective_without_host_symptom")

    if bare:
        if toks[-1] not in HEAD:
            return reject("bare_not_symptom_head")
        if not (has_host or has_dist):
            return reject("bare_without_host")
    else:
        if not (has_host or has_dist or has_sym):
            return reject("no_specificity")

    if has_dist or has_sym:
        return True
    words = WORD_RE.findall(phrase)
    if words and all(w[0].isupper() for w in words) and len(toks) <= 4:
        return True
    return reject("no_specificity")


def iter_chunks(sentence: str):
    """Yield (tokens, terminator) where terminator is 'disease'/'yellows'/None."""
    toks = []
    for m in TOKEN_RE.finditer(sentence):
        w = m.group(0)
        toks.append(("p", w) if re.fullmatch(r"[^\sA-Za-z0-9]", w) else ("w", w))
    cur: list[str] = []
    for kind, w in toks:
        low = _clean_token(w)
        if kind == "p":
            if cur:
                yield cur, None
                cur = []
            continue
        if low in ("disease", "diseases"):
            if cur:
                yield cur, "disease"
            cur = []
            continue
        if low in _STOP:
            if cur:
                yield cur, None
            cur = []
            continue
        cur.append(w)
    if cur:
        yield cur, None


_STOP = FUNC | VERB | STRUCT | {
    "virus", "viruses", "viroid", "satellite", "infection", "infected",
    "infecting", "symptom", "symptoms", "symptomatic", "plant", "plants",
    "crop", "crops", "host", "hosts", "isolate", "isolates", "strain",
    "strains", "spp", "sp", "cv", "cultivar", "variety",
}
_STOP.discard("disease")
_BAD_START = {"the", "a", "an", "this", "that", "these", "those", "its",
              "their", "our", "we", "it", "they", "he", "she", "i", "you",
              "there", "here"}


def trim_chunk(tokens: list[str]) -> list[str]:
    toks = list(tokens)
    while toks and (_clean_token(toks[0]) in ADJ | FUNC | VERB | STRUCT | _BAD_START
                    or _clean_token(toks[0]).isdigit()):
        toks.pop(0)
    while toks and _clean_token(toks[-1]) in FUNC | ADJ | VERB:
        toks.pop()
    return toks


def extract_candidates(sentence: str, block: BlockLog | None = None,
                       allow_bare: bool = False):
    """Return [(phrase, is_bare, terminator)] for one sentence.

    ``allow_bare`` is only set for the literature path: DPV / gallery /
    antivirals use the named forms (X disease, X yellows, infectious X), so
    a bare virus-name stem such as "narcissus mosaic" cannot become an
    entity there.
    """
    out = []
    for tokens, term in iter_chunks(sentence):
        toks = trim_chunk(tokens)
        if not toks or len(toks) > 6:
            continue
        low = [_clean_token(t) for t in toks]
        if not low or any(not t for t in low):
            continue
        phrase = " ".join(toks)

        if term == "disease":
            if name_ok(phrase, bare=False, block=block):
                out.append((phrase, False, "disease"))
            continue

        if term == "yellows":
            if low[-1] == "yellows" and name_ok(phrase, bare=True, block=block):
                out.append((phrase, False, "yellows"))
            continue

        if low[0] == "infectious" and len(low) >= 2 and low[-1] in HEAD:
            if name_ok(phrase, bare=True, block=block, force_distinctive=True):
                out.append((phrase, False, "infectious"))
            continue

        # bare symptom form: "tomato yellow leaf curl", "cassava brown streak"
        if allow_bare and low[-1] in HEAD and name_ok(phrase, bare=True, block=block):
            out.append((phrase, True, "symptom"))
    return out


def disease_virus_suffix(sentence: str, phrase: str) -> bool:
    low = sentence.lower()
    needle = phrase.lower()
    idx = low.find(needle)
    while idx >= 0:
        tail = low[idx + len(needle): idx + len(needle) + 32]
        if re.match(r"\s*diseases?\s+virus\b", tail):
            return True
        idx = low.find(needle, idx + 1)
    return False


# --------------------------------------------------------------------------
# virus lexicon (plant viruses only)
# --------------------------------------------------------------------------

def _clean_virus_name(name: str) -> str:
    n = re.sub(r"\s+", " ", name or "").strip()
    n = re.sub(r"\s*-\s*\[.*$", "", n)
    n = re.sub(r"\s+(strain|isolate|variant|pathotype)\b.*$", "", n, flags=re.I)
    n = re.sub(r"\s*\(.*?\)\s*$", "", n)
    return n.strip(" ,;")


def _usable_alias_name(key: str) -> bool:
    if not key or any(ord(c) > 127 for c in key):
        return False
    low = key.lower()
    if " " not in low:
        return False
    if any(t in {"and", "or", "used", "was", "were", "with", "for", "of",
                 "the", "in", "to", "by", "from", "as", "is", "are", "be",
                 "this", "that", "these", "those", "a", "an", "on", "at"}
           for t in low.split()):
        return False
    return bool(re.search(r"\b(virus|viroid|satellite)\b", low))


def build_virus_lexicon(root: Path):
    """Return (spellings, abbreviations) for plant viruses.

    spellings: display strings (DPV H1 + symptom_table + Ref.Info.tsv +
    gated multi-word aliases).
    abbreviations: lower-case abbreviation -> cleaned display name, built
    from the shared alias index; ambiguous and non-plant acronyms are dropped.
    """
    spellings: set[str] = set()
    for path in sorted(glob.glob(str(root / DPV_MD_GLOB))):
        head = Path(path).read_text(encoding="utf-8", errors="replace")
        m = re.search(r"^#\s+(.+)$", head, re.MULTILINE)
        if m:
            spellings.add(m.group(1).strip())
    sym_path = root / SYMPTOM_TABLE
    if sym_path.exists():
        for row in read_json(sym_path):
            v = (row.get("virus") or "").strip()
            if v:
                spellings.add(v)

    ref_rows = []
    ref_path = root / VIRUS_REF_INFO
    ictv2ncbi: dict[str, str] = {}
    if ref_path.exists():
        with ref_path.open("r", encoding="utf-8", errors="replace", newline="") as fh:
            for row in csv.DictReader(fh, delimiter="\t"):
                ref_rows.append(row)
                a = _clean_virus_name(row.get("Species_NCBI") or "")
                b = _clean_virus_name(row.get("Species_ICTV") or "").lower()
                if a and b:
                    ictv2ncbi.setdefault(b, a)
        for row in ref_rows:
            for col in ("Species_NCBI", "Species_ICTV", "Species_Canonical",
                        "Virus name(s)"):
                v = _clean_virus_name(row.get(col) or "")
                if (len(v) >= 8 and not any(ord(c) > 127 for c in v)
                        and re.search(r"\b(virus|viroid|satellite)\b", v, re.I)):
                    spellings.add(v)

    alias_path = root / VIRUS_ALIASES
    abbreviations: dict[str, str] = {}
    # Acronyms that mean a human/veterinary virus in a general corpus.
    # They are never used as plant-virus abbreviations here.
    non_plant_abbr = {
        "hsv", "ndv", "hiv", "hbv", "hcv", "hpv", "ebv", "cmv", "vzv",
        "rsv", "sars", "mers", "jev", "wnv", "fiv", "bvdv", "prrsv", "ibv",
        "ibdv", "mdv", "alv", "blv", "felv", "siv", "shiv", "hhv", "kshv",
        "mcv", "tgev", "pedv", "ppv", "csv", "pcv", "asfv", "fmdv", "vsv",
        "bv",
    }
    if alias_path.exists():
        doc = read_json(alias_path)
        canon = doc.get("canon") or []
        alias = doc.get("alias") or {}
        for key, val in alias.items():
            k = str(key).strip()
            if not k or any(ord(c) > 127 for c in k):
                continue
            ids = val if isinstance(val, list) else [val]
            targets = [canon[i] for i in ids
                       if isinstance(i, int) and 0 <= i < len(canon)]
            # Multi-word alias keys are mostly mined fragments ("AMV and
            # beet curly top virus"); they are not used as spellings.  Only
            # abbreviations go through the gated branch below.
            # abbreviation: 3-8 chars, must carry the V of virus/viroid,
            # unambiguous target, plant-virus target only
            low = k.lower()
            if low in non_plant_abbr:
                continue
            if " " in low or not (3 <= len(low) <= 8) or "v" not in low:
                continue
            if not re.fullmatch(r"[a-z]{2,6}\d{0,2}", low):
                continue
            names = set()
            for t in targets:
                n = ictv2ncbi.get(str(t).lower())
                if (n and "disease" not in n.lower()
                        and re.search(r"\b(virus|viroid|satellite)\b", n, re.I)):
                    names.add(n)
            if len(names) == 1:
                abbreviations[low] = names.pop()

    # drop parser residue from DPV titles / symptom table
    noise = {
        "and", "or", "healthy", "infected", "inoculated", "symptom",
        "symptoms", "isolate", "isolates", "recombinant", "showing", "both",
        "more", "with", "when", "plants", "plant", "infection", "assay",
        "protein", "gene", "sequence", "family", "group", "sp.", "spp.",
        "unclassified", "unknown", "none", "virus-like", "and potato virus",
        "used", "was", "were", "this", "that",
    }
    usable = []
    for n in spellings:
        key = normalise_virus(n)
        if len(key) < 8 or len(key.split()) < 2:
            continue
        if "disease" in key or "diseases" in key:
            continue  # a disease name is not a virus label
        if any(t in noise for t in key.replace(".", ". ").split()):
            continue
        if key.endswith((" viridae", "viridae", "virales", " family", " group")):
            continue
        if key.startswith(("and ", "or ", "the ")):
            continue
        usable.append(n)
    return sorted(set(usable), key=lambda s: (len(s), s)), abbreviations


class VirusMatcher:
    """Token-bucketed phrase index (the harvest_compound_papers pattern)."""

    def __init__(self, spellings, abbreviations: dict[str, str] | None = None):
        self.index: dict[str, list] = collections.defaultdict(list)
        self.display: dict[str, str] = {}
        self.keys: set[str] = set()
        seen = set()
        for name in spellings:
            low = normalise_virus(name)
            if not low or low in seen or len(low) < 8:
                continue
            seen.add(low)
            self.keys.add(low)
            self.display.setdefault(low, name)
            bucket = self._index_key(low)
            if bucket:
                self.index[bucket].append((re.compile(self._phrase_regex(low)), low))
        self.abbr = dict(abbreviations or {})
        self.abbr_words = set(self.abbr)

    @staticmethod
    def _phrase_regex(low: str) -> str:
        body = r"\s+".join(re.escape(t) for t in low.split() if t)
        return r"(?<![0-9a-z])" + body + r"(?![0-9a-z])"

    @staticmethod
    def _index_key(low: str) -> str:
        for run in re.findall(r"[0-9a-z]+", low):
            if len(run) >= 2:
                return run
        return ""

    def find(self, text: str) -> dict[str, str]:
        """Return {normalized spelling: display} for every known virus hit.

        The result is sorted (full names before abbreviation hits) so a
        ``[:3]`` slice in the callers is reproducible across processes.
        """
        low = text.lower()
        hits: dict[str, str] = {}
        for token in sorted(set(re.findall(r"[0-9a-z]+", low))):
            for rx, key in self.index.get(token, ()):
                if key in hits:
                    continue
                m = rx.search(low)
                if m:
                    hits[key] = self.display.get(key, m.group(0))
        full_displays = set(hits.values())
        for m in re.finditer(r"(?<![A-Za-z0-9])[A-Za-z]{2,8}(?![A-Za-z0-9])", text):
            key = m.group(0).lower()
            if key not in self.abbr_words:
                continue
            display = self.abbr[key]
            if display in full_displays:
                continue
            hits.setdefault("abbr:" + key, display)
        return dict(sorted(hits.items(),
                           key=lambda kv: (kv[0].startswith("abbr:"), kv[0])))

    def find_display(self, text: str, limit: int = 3) -> list[str]:
        return list(self.find(text).values())[:limit]

    def contains_other_than(self, text: str, virus: str) -> bool:
        own = normalise_virus(virus)
        for key in self.find(text):
            if key != own and key != "abbr:" + own:
                return True
        return False


# --------------------------------------------------------------------------
# collector
# --------------------------------------------------------------------------

class Collector:
    def __init__(self):
        self.records: dict[str, dict] = {}
        self.stats = collections.Counter()
        self.unique_by_source: dict[str, set] = collections.defaultdict(set)
        self.viruses: set[str] = set()
        self.block = BlockLog()

    def _record(self, name: str) -> dict:
        key = merge_key(name)
        rec = self.records.get(key)
        if rec is None:
            rec = {
                "name": name,
                "count": 0,
                "variants": collections.Counter(),
                "links": {},
                "first_seen": None,
                "sources": set(),
                "evidence": set(),
                "dpv_refs": set(),
                "dpv_mentions": 0,
                "eppo_code": "",
                "eppo_url": "",
            }
            self.records[key] = rec
        return rec

    def add_entity(self, name: str, source: str, snippet: str, ref: str = "",
                   doi: str = "", pmid: str = "", eppo_code: str = "",
                   eppo_url: str = "") -> bool:
        name = normalise_name(name)
        key = merge_key(name)
        if not key or len(key) < 4:
            return False
        rec = self._record(name)
        rec["count"] += 1
        rec["variants"][name] += 1
        rec["sources"].add(source)
        rec["evidence"].add((source, ref or eppo_code or name))
        self.unique_by_source[source].add(key)
        if eppo_code:
            rec["eppo_code"] = rec["eppo_code"] or eppo_code
        if eppo_url:
            rec["eppo_url"] = rec["eppo_url"] or eppo_url
        if rec["first_seen"] is None:
            rec["first_seen"] = {
                "source": source,
                "ref": ref or eppo_code or "",
                "snippet": clip(snippet),
                **({"doi": doi} if doi else {}),
                **({"pmid": pmid} if pmid else {}),
            }
        return True

    def add(self, phrase: str, virus: str, source: str, snippet: str,
            ref: str = "", doi: str = "", pmid: str = "",
            match: str = "sentence", eppo_code: str = "",
            eppo_url: str = "") -> bool:
        name = normalise_name(phrase)
        key = merge_key(name)
        if not key or len(key) < 4 or not virus:
            return False
        rec = self._record(name)
        rec["count"] += 1
        rec["variants"][name] += 1
        rec["sources"].add(source)
        rec["evidence"].add((source, ref or doi or pmid or name))
        if source == "DPV" and ref:
            rec["dpv_refs"].add(ref)
            rec["dpv_mentions"] += 1
        link_key = (normalise_virus(virus), source, ref)
        if link_key not in rec["links"]:
            link = {
                "virus": virus,
                "source": source,
                "match": match,
                "doi": doi or "",
                "pmid": pmid or "",
                "ref": ref or "",
                "snippet": clip(snippet),
            }
            if eppo_code:
                link["eppo_code"] = eppo_code
            if eppo_url:
                link["eppo_url"] = eppo_url
            rec["links"][link_key] = link
        if rec["first_seen"] is None:
            rec["first_seen"] = {
                "source": source,
                "ref": ref or "",
                "snippet": clip(snippet),
                **({"doi": doi} if doi else {}),
                **({"pmid": pmid} if pmid else {}),
            }
        self.stats[f"mentions:{source}"] += 1
        self.unique_by_source[source].add(key)
        self.viruses.add(virus)
        return True


# --------------------------------------------------------------------------
# collectors
# --------------------------------------------------------------------------

def collect_dpv(col: Collector, root: Path, pats: VirusMatcher) -> int:
    files = sorted(glob.glob(str(root / DPV_MD_GLOB)))
    scanned = 0
    for path in files:
        p = Path(path)
        text = p.read_text(encoding="utf-8", errors="replace")
        m = re.search(r"^#\s+(.+)$", text, re.MULTILINE)
        if not m:
            continue
        virus = m.group(1).strip()
        # a genus/group page is not a virus species; its "disease" mentions
        # are cross-references, not links to one causal agent
        if re.search(r"\b(group|genus|family|unassigned)\b", virus, re.I):
            continue
        scanned += 1
        # drop the reference list: it is full of book titles
        raw = re.sub(r"#{2,3}\s*References?.*\Z", " ", text, flags=re.I | re.S)
        raw = re.sub(r"\n?References? list for DPV.*\Z", " ", raw, flags=re.I | re.S)

        parts = SECTION_RE.split(raw)
        sections = [("(front)", parts[0])]
        for i in range(1, len(parts), 2):
            if i + 1 < len(parts):
                sections.append((parts[i].strip(), parts[i + 1]))

        for section_name, section_text in sections:
            if section_name == "(front)":
                # H1 + "Species: ... | Acronym: ..." metadata; the title is a
                # virus name, not a disease provenance sentence.
                continue
            spans = italic_spans(section_text)
            body = clean_source_text(section_text)
            for sent in split_sentences(body):
                if not TRIGGER_RE.search(sent):
                    continue
                in_main = section_name.lower().startswith("main diseases")
                # Outside Main Diseases, a sentence that names another virus
                # is usually a comparison / cross-reference.  Even when it
                # does not name another virus, the page's own virus must be
                # present for a link; otherwise the name is kept as a
                # name-only entity (needs_review) and no false link is made.
                cross = not in_main and pats.contains_other_than(sent, virus)
                own = normalise_virus(virus)
                own_mentioned = own in normalise_virus(sent)
                reference_like = any(k in section_name.lower()
                                     for k in ("relationships", "notes", "figures"))
                # In Relationships / Notes / figure captions the page compares
                # other viruses, so a link needs the page virus in the same
                # sentence.  In subject sections (Introduction, Host Range,
                # ...) the file virus is the topic even when the sentence uses
                # a pronoun.
                allow_link = (in_main or own_mentioned
                              or (not reference_like and not cross))
                cands = extract_candidates(sent, col.block)
                for phrase, _bare, term in cands:
                    if inside_italic(phrase, spans):
                        col.block.note("italic_book_title", phrase)
                        continue
                    if term == "disease" and disease_virus_suffix(sent, phrase):
                        col.block.note("disease_virus_suffix", phrase)
                        continue
                    if cross or not allow_link:
                        if term in ("disease", "yellows", "infectious"):
                            col.add_entity(phrase, "DPV", sent, ref=p.name)
                        continue
                    col.add(phrase, virus, "DPV", sent, ref=p.name, match="document")
                    if in_main:
                        col.stats["dpv_main_diseases_hits"] += 1
    col.stats["documents:DPV_md"] = scanned
    return scanned


def collect_gallery(col: Collector, root: Path, rel_path: str, source: str) -> int:
    path = root / rel_path
    if not path.exists():
        return 0
    rows = read_json(path)
    scanned = 0
    for row in rows:
        cap = (row.get("caption") or "").strip()
        virus = (row.get("virus") or "").strip()
        if not cap or not virus or not TRIGGER_RE.search(cap):
            continue
        scanned += 1
        spans = italic_spans(cap)
        for sent in split_sentences(clean_source_text(cap)):
            for phrase, _bare, term in extract_candidates(sent, col.block):
                if inside_italic(phrase, spans):
                    col.block.note("italic_book_title", phrase)
                    continue
                if term == "disease" and disease_virus_suffix(sent, phrase):
                    col.block.note("disease_virus_suffix", phrase)
                    continue
                col.add(phrase, virus, source, sent,
                        ref=f"{source.lower()}:{row.get('photo_id', '')}",
                        match="document")
    col.stats[f"documents:{source}"] = scanned
    return scanned


def collect_antivirals(col: Collector, root: Path) -> int:
    path = root / ANTIVIRALS
    if not path.exists():
        return 0
    data = read_json(path)
    scanned = 0
    for comp in data.get("compounds", []):
        for row in comp.get("viruses", []):
            ev = (row.get("evidence") or "").strip()
            virus = (row.get("virus") or "").strip()
            if not ev or not virus or not TRIGGER_RE.search(ev):
                continue
            scanned += 1
            for sent in split_sentences(clean_source_text(ev)):
                for phrase, _bare, term in extract_candidates(sent, col.block):
                    if term == "disease" and disease_virus_suffix(sent, phrase):
                        col.block.note("disease_virus_suffix", phrase)
                        continue
                    col.add(phrase, virus, "literature", sent,
                            ref=comp.get("name", ""),
                            doi=row.get("doi", "") or "",
                            pmid=row.get("pmid", "") or "",
                            match="sentence")
    col.stats["documents:antivirals"] = scanned
    return scanned


def parse_virus_name_field(value: str) -> list[str]:
    """English/Latin virus names out of the AI annotation field.

    Rows look like ``烟草花叶病毒 (Tobacco mosaic virus, TMV)`` or
    ``Cucumber mosaic virus (CMV)``; the Chinese part is ignored because the
    virus matcher is Latin-only.
    """
    if not value or len(value) > 600:
        return []
    out: list[str] = []
    for m in re.finditer(r"\(([^)]*[A-Za-z]{4,}[^)]*)\)", value):
        for part in re.split(r"[,;，；/]", m.group(1)):
            part = part.strip()
            if re.search(r"[A-Za-z]{4}", part):
                out.append(part)
    head = re.sub(r"\([^)]*\)", " ", value)
    for part in re.split(r"[,;，；/]", head):
        part = part.strip()
        if re.search(r"[A-Za-z]{4}", part):
            out.append(part)
    return out[:6]


def collect_papers(col: Collector, root: Path, pats: VirusMatcher) -> int:
    path = root / PAPERS
    if not path.exists():
        return 0
    try:
        doc = read_json(path)
    except Exception:
        return 0
    rows = doc.get("papers", []) if isinstance(doc, dict) else doc
    if not isinstance(rows, list):
        return 0
    col.stats["documents:papers_scanned"] = len(rows)
    scanned = 0
    pending = []
    primary_keys: set[str] = set()
    bare_refs: dict[str, set[str]] = collections.defaultdict(set)

    for idx, row in enumerate(rows):
        if not isinstance(row, dict):
            continue
        text = ((row.get("title") or "") + ". " + (row.get("abstract") or "")).strip()
        if len(text) < 120 or not TRIGGER_RE.search(text):
            continue
        text = clean_source_text(text)
        doc_viruses = pats.find(text)
        if not doc_viruses:
            continue
        scanned += 1
        pmid = str(row.get("pmid") or "")
        doi = str(row.get("doi") or "")
        ref = pmid or doi or f"paper:{idx}"
        # document-level links are only safe when the abstract names exactly
        # one plant virus; a review listing 2-3 viruses would otherwise link
        # every disease name in it to every virus.
        doc_level_ok = len(doc_viruses) == 1

        for sent in split_sentences(text):
            if len(sent) > 1000 or not TRIGGER_RE.search(sent):
                continue
            cands = extract_candidates(sent, col.block, allow_bare=True)
            if not cands:
                continue
            sent_viruses = pats.find(sent)
            for phrase, bare, term in cands:
                if term == "disease" and disease_virus_suffix(sent, phrase):
                    col.block.note("disease_virus_suffix", phrase)
                    continue
                key = merge_key(normalise_name(phrase))
                if not key:
                    continue
                if not bare:
                    primary_keys.add(key)
                elif ref:
                    bare_refs[key].add(ref)
                pending.append({
                    "key": key,
                    "phrase": phrase,
                    "bare": bare,
                    "sent": sent,
                    "ref": ref,
                    "doi": doi,
                    "pmid": pmid,
                    "doc_viruses": doc_viruses,
                    "sent_viruses": sent_viruses,
                    "doc_level_ok": doc_level_ok,
                })

    # A bare symptom phrase is admitted only when the same name is also
    # attested with a disease/yellows word (primary_keys), already known from
    # DPV/EPPO/gallery, or appears in >= 2 independent papers.  A single
    # unvalidated bare phrase stays out: that is where "transmit grapevine
    # red blotch" / "leaf curl" style fragments come from.
    known = primary_keys | set(col.records.keys())
    for p in pending:
        if p["bare"] and p["key"] not in known and len(bare_refs[p["key"]]) < 2:
            col.block.note("bare_unvalidated", p["phrase"])
            continue
        sent_viruses = p["sent_viruses"]
        if sent_viruses:
            viruses = list(sent_viruses.values())[:3]
            match = "sentence"
        elif p["doc_level_ok"]:
            viruses = list(p["doc_viruses"].values())[:3]
            match = "document"
        else:
            continue
        for virus in viruses:
            col.add(p["phrase"], virus, "literature_pvtext", p["sent"],
                    ref=p["ref"], doi=p["doi"], pmid=p["pmid"], match=match)
    col.stats["documents:papers"] = scanned
    return scanned


def collect_eppo_diseases(col: Collector, root: Path) -> str:
    path = root / EPPO_DISEASE
    if not path.exists():
        return "skipped_file_absent"
    try:
        doc = read_json(path)
    except Exception:
        return "skipped_unreadable"
    rows = []
    if isinstance(doc, dict):
        for key in ("diseases", "items", "data", "results"):
            if isinstance(doc.get(key), list):
                rows = doc[key]
                break
    elif isinstance(doc, list):
        rows = doc
    merged = 0
    for row in rows:
        if not isinstance(row, dict):
            continue
        name = (row.get("disease_name") or row.get("name")
                or row.get("disease") or row.get("diseaseName") or "").strip()
        if not name:
            continue
        # EPPO stores "Banana streak disease"; the index uses the stem
        # ("Banana streak"), the same normalisation as DPV/literature.
        name = re.sub(r"\s+diseases?$", "", name, flags=re.I).strip()
        code = (row.get("eppo_code") or row.get("code") or "").strip()
        url = (row.get("eppo_url") or row.get("url") or "").strip()
        snippet = (row.get("snippet") or row.get("caption") or name).strip()
        links = row.get("virus_links") or row.get("viruses") or []
        if isinstance(links, str):
            links = [links]
        added_link = False
        for item in links if isinstance(links, list) else []:
            if isinstance(item, dict):
                virus = (item.get("virus") or item.get("virus_name")
                         or item.get("name") or "").strip()
            else:
                virus = str(item).strip()
            if not virus:
                continue
            col.add(name, virus, "EPPO", snippet, ref=code or url,
                    match="record", eppo_code=code, eppo_url=url)
            added_link = True
        if not added_link:
            col.add_entity(name, "EPPO", snippet, ref=code or url,
                           eppo_code=code, eppo_url=url)
        merged += 1
    col.stats["eppo_diseases_merged"] = merged
    return f"merged:{merged}"


# --------------------------------------------------------------------------
# assembly
# --------------------------------------------------------------------------

def pick_display(rec: dict) -> str:
    variants = rec["variants"]
    if not variants:
        return rec["name"]
    best = max(variants.items(),
               key=lambda kv: (kv[1], sum(c.isupper() for c in kv[0])))
    return best[0]


def confidence_of(rec: dict) -> str:
    sources = rec["sources"]
    if "EPPO" in sources or "EPPO_gallery" in sources:
        return "confident"
    dpv_refs = rec["dpv_refs"]
    if len(dpv_refs) >= 2 or rec["dpv_mentions"] >= 2:
        return "confident"
    lit_refs = {ref for source, ref in rec["evidence"]
                if source in ("literature", "literature_pvtext") and ref}
    if len(lit_refs) >= 2:
        return "confident"
    if "DPV" in sources and lit_refs:
        return "confident"
    if len(rec["evidence"]) >= 2:
        return "confident"
    return "needs_review"


def build(root: Path, with_supplement: bool) -> dict:
    col = Collector()
    usable, abbreviations = build_virus_lexicon(root)
    pats = VirusMatcher(usable, abbreviations)
    col.stats["virus_lexicon_spellings"] = len(pats.keys)
    col.stats["virus_abbreviations"] = len(pats.abbr)

    collect_dpv(col, root, pats)
    collect_gallery(col, root, DPV_GALLERY, "DPV")
    collect_gallery(col, root, EPPO_GALLERY, "EPPO_gallery")
    collect_antivirals(col, root)
    eppo_merge = collect_eppo_diseases(col, root)
    if with_supplement:
        collect_papers(col, root, pats)

    items = sorted(col.records.items(), key=lambda kv: kv[0])
    diseases = []
    total_links = 0
    confident = 0
    review = 0
    for idx, (key, rec) in enumerate(items, 1):
        links = sorted(
            rec["links"].values(),
            key=lambda l: (l["source"], l["virus"].lower(), l["ref"], l["snippet"]),
        )
        total_links += len(links)
        conf = confidence_of(rec)
        if conf == "confident":
            confident += 1
        else:
            review += 1
        entry = {
            "disease_id": f"PVDB-D{idx:05d}",
            "name": pick_display(rec),
            "confidence": conf,
            "first_seen": rec["first_seen"] or {},
            "viruses": [
                {
                    "virus": l["virus"],
                    "source": l["source"],
                    "match": l["match"],
                    **({"doi": l["doi"]} if l["doi"] else {}),
                    **({"pmid": l["pmid"]} if l["pmid"] else {}),
                    **({"ref": l["ref"]} if l["ref"] else {}),
                    **({"eppo_code": l["eppo_code"]} if l.get("eppo_code") else {}),
                    **({"eppo_url": l["eppo_url"]} if l.get("eppo_url") else {}),
                    "snippet": l["snippet"],
                }
                for l in links
            ],
        }
        if rec.get("eppo_code"):
            entry["eppo_code"] = rec["eppo_code"]
        if rec.get("eppo_url"):
            entry["eppo_url"] = rec["eppo_url"]
        diseases.append(entry)

    by_source = collections.Counter()
    for d in diseases:
        for v in d["viruses"]:
            by_source[v["source"]] += 1

    sources = ["DPV", "EPPO_gallery", "literature", "EPPO"]
    if with_supplement:
        sources.append("literature_pvtext")

    blocked_total = sum(col.block.reasons.values())
    stats = {
        "diseases": len(diseases),
        "virus_disease_links": total_links,
        "by_source": dict(sorted(by_source.items())),
        "unique_names_by_source": {
            s: len(keys) for s, keys in sorted(col.unique_by_source.items())
        },
        "unique_viruses": len(col.viruses),
        "documents_scanned": {
            k.split(":", 1)[1]: v
            for k, v in sorted(col.stats.items())
            if k.startswith("documents:")
        },
        "raw_mentions": {
            k.split(":", 1)[1]: v
            for k, v in sorted(col.stats.items())
            if k.startswith("mentions:")
        },
        "supplement_enabled": with_supplement,
        "papers_scanned": col.stats.get("documents:papers_scanned", 0),
        "confident_vs_review": {
            "confident": confident,
            "needs_review": review,
        },
        "eppo_merge": eppo_merge,
        "dpv_main_diseases_hits": col.stats.get("dpv_main_diseases_hits", 0),
        "virus_lexicon_spellings": col.stats.get("virus_lexicon_spellings", 0),
        "virus_abbreviations": col.stats.get("virus_abbreviations", 0),
        "blacklist_blocked_total": blocked_total,
        "blacklist_blocked_top5": [
            [reason, count] for reason, count in col.block.reasons.most_common(5)
        ],
        "blacklist_blocked_phrases_top5": [
            [phrase, count] for phrase, count in col.block.phrases.most_common(5)
        ],
        "notes": [
            "disease_id is stable within one build: IDs are assigned by sorted "
            "normalized name (PVDB-D00001...) and will shift when the corpus "
            "or the blacklist changes.",
            "match='sentence' means the name and the virus occur in the same "
            "sentence; match='document' means the same DPV file / paper / "
            "caption, not a causal claim.",
        ],
    }
    payload = {
        "generated": _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "sources": sources,
        "stats": stats,
        "diseases": diseases,
    }
    return payload


def print_report(payload: dict, show_samples: int = 5) -> None:
    st = payload["stats"]
    print("=" * 72)
    print("disease_index: build report (extension round)")
    print("=" * 72)
    print(f"diseases            : {st['diseases']}")
    print(f"virus-disease links : {st['virus_disease_links']}")
    print(f"unique viruses      : {st['unique_viruses']}")
    print(f"by_source           : {st['by_source']}")
    print(f"unique names/source : {st['unique_names_by_source']}")
    print(f"confident/review    : {st['confident_vs_review']}")
    print(f"documents_scanned   : {st['documents_scanned']}")
    print(f"raw mentions        : {st['raw_mentions']}")
    print(f"papers_scanned      : {st['papers_scanned']}")
    print(f"eppo_merge          : {st['eppo_merge']}")
    print(f"main diseases hits  : {st['dpv_main_diseases_hits']}")
    print(f"virus lexicon       : {st['virus_lexicon_spellings']} spellings / "
          f"{st['virus_abbreviations']} abbreviations")
    print(f"blacklist blocked   : {st['blacklist_blocked_total']}")
    print(f"blocked top5        : {st['blacklist_blocked_top5']}")
    print(f"blocked phrases top5: {st['blacklist_blocked_phrases_top5']}")
    print(f"supplement enabled  : {st['supplement_enabled']}")
    print("-" * 72)

    diseases = payload["diseases"]
    if not diseases:
        print("no diseases")
        print("=" * 72)
        return
    confident = [d for d in diseases if d.get("confidence") == "confident"]
    review = [d for d in diseases if d.get("confidence") == "needs_review"]
    sentence_backed = [d for d in confident
                       if any(v.get("match") == "sentence" for v in d.get("viruses", []))]
    pool = sentence_backed or confident
    picks = []
    if pool:
        step = max(1, len(pool) // max(1, show_samples - 1)) if show_samples > 1 else 1
        picks = pool[::step][: max(1, show_samples - 1)]
    review_pick = next((d for d in review if not d.get("viruses")), None)
    if review_pick is None and review:
        review_pick = review[0]
    if review_pick is not None:
        picks.append(review_pick)
    elif show_samples > len(picks):
        picks.extend(diseases[: show_samples - len(picks)])
    print(f"samples ({len(picks)}; needs_review included when available):")
    for d in picks:
        v = d["viruses"][0] if d["viruses"] else {}
        print(f"  {d['disease_id']}  {d['name']}  [{d['confidence']}]")
        if v:
            print(f"      -> {v.get('virus','')} [{v.get('source','')}] "
                  f"{v.get('doi') or v.get('pmid') or v.get('ref','')}")
            print(f"      \"{v.get('snippet','')[:130]}\"")
        else:
            print(f"      (no virus link; first_seen={d.get('first_seen',{})})")
    print("=" * 72)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", default=str(REPO_ROOT), help="repository root")
    ap.add_argument("--no-supplement", action="store_true",
                    help="disable the papers.json literature path")
    ap.add_argument("--report", action="store_true",
                    help="print stats without writing files")
    ap.add_argument("--samples", type=int, default=5)
    args = ap.parse_args(argv)

    root = Path(args.root).resolve()
    payload = build(root, with_supplement=not args.no_supplement)
    print_report(payload, args.samples)
    if not args.report:
        write_json_atomic(root / OUT_DOCS, payload)
        write_json_atomic(root / OUT_COPY, payload)
        print(f"wrote {root / OUT_DOCS}")
        print(f"wrote {root / OUT_COPY}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
