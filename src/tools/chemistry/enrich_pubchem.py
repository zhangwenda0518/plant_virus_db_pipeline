# -*- coding: utf-8 -*-
"""Enrich the curated antiviral compound list with PubChem chemistry fields.

Input : data/site/antivirals.json                  (1,670 named compounds)
Output: src/tools/chemistry/data/compound_chem.json       (resumable cache + final)
        data/site/compound_chem.json               (published copy for the site/API)

For every compound name we query PubChem PUG-REST for CID, InChIKey, SMILES,
formula, molecular weight, XLogP, TPSA, HBD/HBA and rotatable bonds.  The cache
is written every 20 compounds so an interrupted run can resume.

Usage:
    python src/tools/chemistry/enrich_pubchem.py [--limit N] [--sleep 0.34]
    python src/tools/chemistry/enrich_pubchem.py --classify-not-found
    python src/tools/chemistry/enrich_pubchem.py --retry-not-found [--workers 4]

Design notes:
- PubChem asks for <= 5 requests/second; MIN_INTERVAL keeps the *global* rate at
  <= 4 requests/second across all worker threads.
- 404 means "name not found"; we then try normalised variants: salt/hydrate
  suffix stripped, stereo prefixes removed, Greek letters spelled out,
  "A / B" mixtures split, trade names / abbreviations mapped, typos fixed.
- Any HTTP error other than 404 is retried with backoff and left pending.
- --retry-not-found re-queries only entries whose status is "not_found" with the
  deeper variant set, then rewrites both cache copies atomically.
- --classify-not-found writes src/tools/chemistry/data/not_found_classes.tsv with one
  row per not_found name classified as code_name / non_compound / rescueable.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from urllib.parse import quote

import requests

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
IN_PATH = os.path.join(ROOT, "data", "site", "antivirals.json")
OUT_DIR = os.path.join(ROOT, "src/tools/chemistry", "data")
OUT_PATH = os.path.join(OUT_DIR, "compound_chem.json")
PUB_PATH = os.path.join(ROOT, "data", "site", "compound_chem.json")
CLASS_TSV = os.path.join(OUT_DIR, "not_found_classes.tsv")

API = (
    "https://pubchem.ncbi.nlm.nih.gov/rest/pug/compound/name/{name}/property/"
    "MolecularFormula,MolecularWeight,XLogP,TPSA,HBondDonorCount,"
    "HBondAcceptorCount,RotatableBondCount,InChIKey,CanonicalSMILES/JSON"
)

SESSION = requests.Session()
SESSION.headers.update(
    {"User-Agent": "plant-virus-db/1.0 (academic curation; contact: local)"}
)
HEADERS = {"User-Agent": "plant-virus-db/1.0 (academic curation; contact: local)"}

# PubChem's documented ceiling is 5 requests/second.  A single global token
# bucket keeps all worker threads inside that budget (<= 4 req/s).
_RATE_LOCK = threading.Lock()
_LAST_CALL = [0.0]
MIN_INTERVAL = 0.25


def _throttle() -> None:
    with _RATE_LOCK:
        wait = _LAST_CALL[0] + MIN_INTERVAL - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        _LAST_CALL[0] = time.monotonic()


# --------------------------------------------------------------------------- #
# name normalisation
# --------------------------------------------------------------------------- #
GREEK_WORDS = {
    "α": "alpha",
    "β": "beta",
    "γ": "gamma",
    "δ": "delta",
    "ε": "epsilon",
    "ζ": "zeta",
    "η": "eta",
    "θ": "theta",
    "ι": "iota",
    "κ": "kappa",
    "λ": "lambda",
    "μ": "mu",
    "ν": "nu",
    "ξ": "xi",
    "ο": "omicron",
    "π": "pi",
    "ρ": "rho",
    "σ": "sigma",
    "τ": "tau",
    "υ": "upsilon",
    "φ": "phi",
    "χ": "chi",
    "ψ": "psi",
    "ω": "omega",
}
# Capital Greek letters used by some curated names (Β-sitosterol, Λ-cyhalothrin).
GREEK_WORDS.update(
    {
        "Α": "alpha",
        "Β": "beta",
        "Γ": "gamma",
        "Δ": "delta",
        "Ε": "epsilon",
        "Ζ": "zeta",
        "Η": "eta",
        "Θ": "theta",
        "Ι": "iota",
        "Κ": "kappa",
        "Λ": "lambda",
        "Μ": "mu",
        "Ν": "nu",
        "Ξ": "xi",
        "Ο": "omicron",
        "Π": "pi",
        "Ρ": "rho",
        "Σ": "sigma",
        "Τ": "tau",
        "Υ": "upsilon",
        "Φ": "phi",
        "Χ": "chi",
        "Ψ": "psi",
        "Ω": "omega",
    }
)

_SALT_SUFFIXES = (
    " hydrochloride",
    " hydrobromide",
    " hydroiodide",
    " sodium salt",
    " potassium salt",
    " ammonium salt",
    " calcium salt",
    " sodium",
    " potassium",
    " ammonium",
    " sulfate",
    " sulphate",
    " bisulfate",
    " mesylate",
    " besylate",
    " tosylate",
    " citrate",
    " tartrate",
    " fumarate",
    " maleate",
    " succinate",
    " phosphate",
    " nitrate",
    " acetate",
    " chloride",
    " bromide",
    " iodide",
    " hydrate",
    " monohydrate",
    " dihydrate",
    " trihydrate",
    " salt",
)

# Leading stereochemical / configurational prefixes that PubChem does not index.
_STEREO_PREFIX = re.compile(
    r"^\s*\(\s*(?:1[0-9]?[a-z]{1,3}|[0-9]{1,2}[a-z]{1,3}|"
    r"[a-z]{1,3}(?:\s*,\s*[a-z]{1,3})*|r,r|s,s|r,s|e,z|"
    r"\+|-|±|plus|minus)\s*\)\s*[-–]?\s*",
    re.I,
)
_STEREO_WORD = re.compile(r"^(?:dl|d|l|cis|trans|rac|ent)[-\s]+", re.I)

# Trade names, abbreviations and common synonyms -> canonical PubChem name.
# Only unambiguous, chemistry-verified mappings belong here.
NAME_ALIASES = {
    # SAR inducers / plant hormone analogues
    "bth": "acibenzolar-S-methyl",
    "acibenzolar": "acibenzolar-S-methyl",
    "benzothiadiazole": "acibenzolar-S-methyl",
    "cga 245704": "acibenzolar-S-methyl",
    "sa": "salicylic acid",
    "ja": "jasmonic acid",
    "meja": "methyl jasmonate",
    "mja": "methyl jasmonate",
    "asa": "acetylsalicylic acid",
    "ina": "2,6-dichloroisonicotinic acid",
    "baba": "3-aminobutyric acid",
    "aba": "abscisic acid",
    "iaa": "indole-3-acetic acid",
    "2,4-d": "2,4-dichlorophenoxyacetic acid",
    "naa": "1-naphthaleneacetic acid",
    "ga3": "gibberellic acid",
    "6-ba": "6-benzylaminopurine",
    "acc": "1-aminocyclopropanecarboxylic acid",
    "sam": "S-adenosylmethionine",
    "gsh": "glutathione",
    # vitamins / quinones
    "vk3": "menadione",
    "vitamin k3": "menadione",
    "vk1": "phylloquinone",
    "vk2": "menaquinone-4",
    # nucleoside analogues (trade names)
    "virazole": "ribavirin",
    "rebetol": "ribavirin",
    "copegus": "ribavirin",
    "viramidine": "taribavirin",
    # inhibitors / probes / reagents
    "dpi": "diphenyleneiodonium chloride",
    "tempol": "4-hydroxy-TEMPO",
    "difluormethylornithine": "eflornithine",
    "sds": "sodium dodecyl sulfate",
    "dtt": "dithiothreitol",
    "pmsf": "phenylmethanesulfonyl fluoride",
    "edta": "edetic acid",
    "dmso": "dimethyl sulfoxide",
    "tca": "trichloroacetic acid",
    "tris": "tromethamine",
    "mops": "3-(N-morpholino)propanesulfonic acid",
    "hepes": "4-(2-hydroxyethyl)-1-piperazineethanesulfonic acid",
    "tween 20": "polysorbate 20",
    "tween-20": "polysorbate 20",
    "tween 80": "polysorbate 80",
    "triton x-100": "octylphenol ethoxylate",
    "peg": "polyethylene glycol",
    # agrochemical / natural-product synonyms
    "validamycin": "validamycin A",
    "cyclo (l-pro-l-pro)": "cyclo(L-Pro-L-Pro)",
    "cyclo(l-pro-l-pro)": "cyclo(L-Pro-L-Pro)",
    "beta-aminobutyric acid": "3-aminobutyric acid",
    "h2o2": "hydrogen peroxide",
    # molecular formulas written without subscripts
    "(ch3coo)2zn": "zinc acetate",
    "znso4": "zinc sulfate",
    "cuso4": "copper(II) sulfate",
    "feso4": "iron(II) sulfate",
    "cacl2": "calcium chloride",
    "nacl": "sodium chloride",
    "naocl": "sodium hypochlorite",
    "kh2po4": "potassium dihydrogen phosphate",
    "n2o5": "dinitrogen pentoxide",
    "c60": "fullerene",
    "fe3o4": "iron(II,III) oxide",
}

# Hand-checked spelling corrections seen in the curated list.
TYPO_FIXES = {
    "ethantone": "ethanone",
    "difluormethylornithine": "eflornithine",
    "chuglycosides": "chuglycoside",
}

# Queries that PubChem resolves to an unrelated record (name collisions with
# proteins/genes).  Verified by hand; never send these.
BLOCKED_QUERIES = {
    "beta-lactoglobulin",  # -> C20H34ClNO record, not the whey protein
    "tritin",              # -> C19H17NOS record, not the RIP
    "kyp",                 # gene symbol SUVH4/KYP
    "epsilon-pl",          # polymer; small-molecule CID is unrelated
}


def _norm_typography(text: str) -> str:
    """Normalise dashes, quotes, spaces and trailing punctuation."""
    s = text.replace("\u2013", "-").replace("\u2014", "-").replace("\u2011", "-")
    s = s.replace("\u2212", "-").replace("\u00a0", " ")
    s = s.replace("\u2018", "'").replace("\u2019", "'")
    s = s.replace("\u201c", '"').replace("\u201d", '"')
    s = re.sub(r"\s+", " ", s).strip()
    return s.strip(" .,;")


def _greek(text: str) -> str:
    out = "".join(GREEK_WORDS.get(ch, ch) for ch in text)
    return out


def _strip_salt(text: str) -> str | None:
    low = text.lower()
    for suffix in _SALT_SUFFIXES:
        if low.endswith(suffix) and len(text) > len(suffix) + 2:
            return text[: -len(suffix)].strip()
    return None


def _strip_stereo(text: str) -> str | None:
    s = _STEREO_PREFIX.sub("", text).strip()
    if s == text:
        s = _STEREO_WORD.sub("", text).strip()
    return s if s and s != text else None


def _strip_percent(text: str) -> str | None:
    s = re.sub(r"^\s*\d+(?:\.\d+)?\s*[-–]?\s*\d*(?:\.\d+)?\s*%\s*", "", text).strip()
    s = re.sub(r"\s*\(\s*\d+(?:\.\d+)?\s*%\s*\)\s*$", "", s).strip()
    s = re.sub(r"\s*\(\s*\d+(?:\.\d+)?\s*%\s*[a-z0-9.]+\s*\)\s*$", "", s).strip()
    return s if s and s != text else None


def _strip_paren(text: str) -> str | None:
    """Drop a parenthetical qualifier without amputating the whole name."""
    cand = re.sub(r"(?<=[A-Za-z0-9])\([^)]*\)", " ", text)  # attached "(ses-5)"
    m = re.search(r"\s+\([^)]*\)\s*$", cand)
    if m:
        stripped = cand[: m.start()].strip()
        if len(stripped.split()) >= 2:  # never reduce "Cyclo (l-pro-l-pro)" to "Cyclo"
            cand = stripped
    cand = re.sub(r"\s+", " ", cand).strip()
    return cand if cand and cand != text else None


def _fix_spacing(text: str) -> str | None:
    s = text
    s = re.sub(r"\s+([\[\]])", r"\1", s)   # "phenanthro [9,10" -> "phenanthro[9,10"
    s = re.sub(r"([\[])\s+", r"\1", s)
    s = re.sub(r"\s*-\s*", "-", s)
    s = re.sub(r"(?<=\d)-0-(?=[a-z])", "-O-", s)  # 3-0-methyl -> 3-O-methyl
    s = re.sub(r"(?<=\d)0-methyl", "O-methyl", s)
    s = s.replace("sulph", "sulf")
    s = re.sub(r"\s+", " ", s).strip()
    return s if s and s != text else None


def _strip_modifier(text: str) -> str | None:
    """Drop a leading qualifier: 'Exogenous SA' -> 'SA', 'Native lactoferrin'."""
    s = re.sub(
        r"^(?:exogenous|native|purified|synthetic|commercial|standard|crude|"
        r"oxidized|reduced|methylated|recombinant|modified)\s+",
        "",
        text,
        flags=re.I,
    ).strip()
    return s if s and s != text else None


def _alias(text: str) -> str | None:
    key = re.sub(r"\s+", " ", text.strip().lower())
    return NAME_ALIASES.get(key)


def _mixtures(text: str) -> list[str]:
    """'A / B' or 'A/B' labels -> both single components."""
    greek_words = set(GREEK_WORDS.values())
    out = []
    if " / " in text:
        out.extend(p.strip() for p in text.split(" / ") if p.strip())
    elif "/" in text and " " not in text:
        parts = [p.strip() for p in text.split("/") if p.strip()]
        if len(parts) == 2 and all(len(p) >= 3 for p in parts):
            out.extend(parts)
    return [p for p in out if p.lower() not in greek_words]


def _variant_candidates(name: str, deep: bool = False) -> list[tuple[str, str]]:
    """Return ordered (query, reason) pairs for one curated name.

    ``deep`` enables the aggressive rules used by --retry-not-found: stereo
    prefix stripping, alias/trade-name mapping, typo repair, mixture splitting
    and typographic clean-up.  The shallow set stays backwards compatible.
    """
    raw = (name or "").strip()
    if not raw:
        return []
    cands: list[tuple[str, str]] = [(raw, "exact")]

    base = _norm_typography(raw)
    if base != raw:
        cands.append((base, "punctuation"))
    cur = base

    greek = _greek(cur)
    if greek != cur:
        cands.append((greek, "greek"))
        cur = greek

    salt = _strip_salt(cur)
    if salt:
        cands.append((salt, "salt"))
        cur = salt

    no_paren = _strip_paren(cur)
    if no_paren:
        cands.append((no_paren, "parenthetical"))

    if deep:
        # never split "A/B" gene pairs or protein complexes into chemicals
        if not _is_biological(cur):
            for variant in _mixtures(cur):
                if variant.lower() != cur.lower():
                    cands.append((variant, "mixture"))
            for variant in _mixtures(raw):
                if variant.lower() not in {c[0].lower() for c in cands}:
                    cands.append((variant, "mixture"))

        pct = _strip_percent(cur)
        if pct:
            cands.append((pct, "concentration"))
            pct_alias = _alias(pct)
            if pct_alias:
                cands.append((pct_alias, "alias"))

        modifier = _strip_modifier(cur)
        if modifier:
            cands.append((modifier, "modifier"))

        stereo_src = [cur, salt or cur, no_paren or cur]
        for src in stereo_src:
            stripped = _strip_stereo(src)
            if stripped and stripped.lower() != src.lower():
                cands.append((stripped, "stereo"))
                salt2 = _strip_salt(stripped)
                if salt2:
                    cands.append((salt2, "salt"))

        spaced = _fix_spacing(cur)
        if spaced:
            cands.append((spaced, "spacing"))

        for token, fix in TYPO_FIXES.items():
            if token in cur.lower():
                cands.append((re.sub(token, fix, cur, flags=re.I), "typo"))

        # alias lookup on every variant produced so far (plus the raw name)
        for variant, _reason in list(cands):
            alias = _alias(variant)
            if alias:
                cands.append((alias, "alias"))
    else:
        spaced = _fix_spacing(cur)
        if spaced:
            cands.append((spaced, "spacing"))

    seen, uniq = set(), []
    for variant, reason in cands:
        variant = _norm_typography(variant)
        if not variant:
            continue
        key = variant.lower()
        if key in seen or key in BLOCKED_QUERIES:
            continue
        seen.add(key)
        uniq.append((variant, reason))
        if len(uniq) >= (8 if deep else 5):
            break
    return uniq


def _is_biological(text: str) -> bool:
    """True if the name looks like an organism, gene, protein or RNA reagent."""
    return bool(
        _RE_MICROBE.search(text)
        or _RE_PROTEIN.search(text)
        or _RE_GENE.search(text)
        or _RE_RNA.search(text)
    )


def _variants(name: str, deep: bool = False) -> list[str]:
    """Alternative PubChem queries for one curated name (ordered, deduped)."""
    return [v for v, _reason in _variant_candidates(name, deep=deep)]


def _as_float(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _query(name: str, timeout: int = 15) -> dict | None:
    """Return a normalised record for one name, or None on 404."""
    url = API.format(name=quote(name, safe=""))
    _throttle()
    r = requests.get(url, headers=HEADERS, timeout=timeout)
    if r.status_code == 404:
        return None
    if r.status_code == 429 or r.status_code >= 500:
        raise RuntimeError(f"HTTP {r.status_code}")
    r.raise_for_status()
    payload = r.json()
    props = (payload.get("PropertyTable") or {}).get("Properties") or []
    if not props:
        return None
    p = props[0]
    smiles = p.get("CanonicalSMILES") or p.get("ConnectivitySMILES") or p.get("SMILES")
    return {
        "pubchem_cid": p.get("CID"),
        "inchikey": p.get("InChIKey"),
        "smiles": smiles,
        "formula": p.get("MolecularFormula"),
        "mw": _as_float(p.get("MolecularWeight")),
        "xlogp": _as_float(p.get("XLogP")),
        "tpsa": _as_float(p.get("TPSA")),
        "hbd": p.get("HBondDonorCount"),
        "hba": p.get("HBondAcceptorCount"),
        "rotb": p.get("RotatableBondCount"),
    }


def enrich_one(name: str, sleep: float = 0.34, deep: bool = False) -> dict:
    last_err = None
    for attempt in range(3):
        try:
            for q, reason in _variant_candidates(name, deep=deep):
                rec = _query(q)
                if rec:
                    if q == name:
                        match_type = "exact"
                    elif reason == "alias":
                        match_type = "alias"
                    else:
                        match_type = "normalized"
                    rec.update(
                        {
                            "name": name,
                            "query_name": q,
                            "match_type": match_type,
                            "variant_reason": reason,
                            "status": "ok",
                            "source": "PubChem PUG-REST",
                            "fetched_at": datetime.now(timezone.utc).isoformat(
                                timespec="seconds"
                            ),
                        }
                    )
                    return rec
                time.sleep(sleep)
            return {"name": name, "status": "not_found", "source": "PubChem PUG-REST"}
        except Exception as exc:  # network / 5xx: back off and retry
            last_err = str(exc)
            time.sleep(2 + attempt * 3)
    return {"name": name, "status": "error", "error": last_err, "source": "PubChem PUG-REST"}


# --------------------------------------------------------------------------- #
# classification of not_found names
# --------------------------------------------------------------------------- #
CLASS_CODE = "code_name"
CLASS_NON = "non_compound"
CLASS_RESCUE = "rescueable"

_RE_COMPOUND_N = re.compile(r"^compounds?\s+(?:no\.?\s*)?[a-z]?\d", re.I)
_RE_DERIVATIVE_SERIES = re.compile(
    r"\b(?:derivatives?|analogues?|analogs?)\b", re.I
)
_RE_HAS_DIGIT = re.compile(r"\d")

_RE_MICROBE = re.compile(
    r"\b(?:bacillus|streptomyces|pseudomonas|trichoderma|agrobacterium|serratia|isaria|"
    r"pseudozyma|rhodopseudomonas|ganoderma|escherichia|saccharomyces|phytophthora|"
    r"botrytis|colletotrichum|alternaria|xanthomonas|clavibacter|pantoea|burkholderia|"
    r"paenibacillus|brevibacillus|enterobacter|rhanella|rhizobium|mycorrhiza|bacteria|"
    r"bacterium|fungus|fungal|yeast|strain|isolate|sp\.|spp\.|virus|viruses|viroid|"
    r"bacteriophage|phage|klebsiella|azospirillum|lactobacillus|clostridium|"
    r"corynebacterium|erwinia|pectobacterium|dickeya|ralstonia|acidovorax|aspergillus|"
    r"penicillium|fusarium|rhizoctonia|sclerotium|verticillium|ustilago|magnaporthe|"
    r"neurospora|candida|kluyveromyces|chlorella|brucella|micrococcus|fictibacillus|"
    r"niallia|arthrobacter|flavobacterium|parabacteroides|dyella|phoma|mycorrhizal|fungi)"
    r"(?![A-Za-z])",
    re.I,
)
_RE_PROTEIN = re.compile(
    r"\b(?:proteins?|peptides?|enzymes?|antibod(?:y|ies)|nanobodies?|scfv|fab|lectin|"
    r"agglutinin|albumin|lactoferrin|lactoferricin|lactoferrampin|lysozyme|ferritin|"
    r"casein|lactoglobulin|glycoproteins?|tdp-43|condensates?|response factor|nucleolin|"
    r"remorin\w*|akirin|receptors?|co-chaperones?|phosphoproteins?|myosins?|"
    r"kinases?|phosphofructokinases?|helicases?|polymerases?|proteases?|synthetase|synthase|"
    r"oxidase|reductase|transferases?|phosphatase|dismutase|catalase|peroxidase|ubiquitin|"
    r"histones?|actin|tubulin|myosin|coilin|ferredoxin|caspases?|chaperone|ribonuclease|"
    r"rnase|proteasome|calmodulin|thioredoxin|glutaredoxin|immunophilin|calreticulin|"
    r"movement protein|coat protein|suppressor|hc-?pro|replicase|polymerase|"
    r"transcriptional activator|ribosome-inactivating|momorcharin|trichosanthin|dianthin|"
    r"luffin|map30|rmap30|saporin|ricin|beetin|celostatin|pokeweed|psp\d?|pd-l\d|irip|snai|pap|"
    r"methylesterase|esterase|griffithsin|quinoin|single-chain|scfv|fv|fragments?)\b",
    re.I,
)
_RE_GENE = re.compile(
    r"\b(?:ago\d?|dcl\d|rdr\d?|eif[\w-]*|eifiso\d\w*|hsp\d+|hsc\d+|ns\d+|p\d{1,2}|vp\d+|"
    r"atg\d+|snrk1|suvh4|wuschel|prp\d+|g3bp|gbp\d|bip|sgs\d?|vps\d+|snf7|mon1|ccz1|"
    r"rab\d+|sec\d+|xrn\d?p?|ubp\d?|sumo\d|pme|pmr\d?|dna-?a|dna-?b|cp|mp|rep|vpg|nib|"
    r"tgbp\d?|pvr\d|rz\d|tm-?\d+|rsv\d|stv\d+|rf\d[a-z]?|irip|tdns|wstri|genes?|homologs?|nbr\d+|"
    r"prmt\d+|sdn\d+|pepr\d+|cop\d+|14-3-3\w*)\b",
    re.I,
)
# Plant gene names are prefixed with a species abbreviation + capitalised symbol
# (NbHag1, SlLnr1, StSar1a, GmKR3, AtCDA1, OsXRN4, ...).
_RE_GENE_PREFIX = re.compile(
    r"^(?:nb|sl|st|gm|at|os|sf|nt|zm|hs|mm|sc|ce|dm|bj|ds|am|hc|ha|mc|gr|cs|cl)"
    r"[a-z0-9\-]{2,}\d[a-z0-9\-]*$",
    re.I,
)
_RE_RNA = re.compile(
    r"\b(?:rna|dsrna|dsrnas|ds rna|sirna|sirnas|shrna|mirna|mirnas|mir-\d+\w*|lncrna|mrna|"
    r"grna|guide rna|hairpin|hp rna|satellite rna|tasirna|syn-tasir|self-rna|ribozymes?|"
    r"aptamers?|oligonucleotides?|oligos?|amir[\w-]*|antagomirs?|inverted repeat|"
    r"mir\d+[a-z0-9\-]*)\b",
    re.I,
)
_RE_PLANT = re.compile(
    r"\b(?:extracts?|essential oil|hydrosol|rhizomes?|roots?|seeds?|leaves|leaf|fruits?|"
    r"latex|juice|powder|milk|sludge|residue|sap|tissue|culture|supernatant|homogenate|"
    r"lysate|oil|squash|garlic|ginger|turmeric|elderberry|cottonseed|algae|seaweed|"
    r"dianthus|alpinia|amaranthus|celosia|bougainvillea|spinacia|origanum|thymus|"
    r"rosmarinus|haplophyllum|paronychia|mirabilis|phytolacca|pinellia|eranthis|pisum|"
    r"nicotiana|arabidopsis|allium|capsicum|cucumis|solanum|citrus|ginkgo|morus|"
    r"camellia|lonicera|curcuma|zingiber|panax|astragalus|lycium|salvia|mentha|"
    r"lavandula|eucalyptus|melaleuca|cinnamomum|syzygium|psidium|anise|apple|"
    r"proanthocyanidins?|pacs)\b",
    re.I,
)
_RE_SPECIES_ABBREV = re.compile(r"\b[a-z]\.\s+[a-z]{4,}\b", re.I)
_RE_METHOD = re.compile(
    r"\b(?:knockouts?|knockdown|silencing|mutations?|mutants?|deletions?|depletions?|"
    r"disruption|overexpression|transgenic|recombinant|expression|infections?|"
    r"inoculation|feeding|pathways?|signall?ing|treatments?|amendment|applications?|"
    r"spraying|irrigation|temperatures?|plasma|irradiation|transfection|transformation|"
    r"constructs?|vectors?|cas9|cas12|cas13|crispr|sgrna|rnai|vigs|antisense|"
    r"interference|defen[cs]e|resistance|susceptibility|immunity|autophagy|"
    r"ubiquitination|phosphorylation|glycosylation|methylation|acetylation|sumoylation|"
    r"degradation|homeostasis|inhibitors?|inducers?|vaccines?|serum|antibod(?:y|ies)|"
    r"chemical inhibition|potential inhibitors|synergis\w*|antagonis\w*|"
    r"reactive oxygen species|protection|predators?|defen[cs]es?|scavengers?|"
    r"insensitive|dominant negative|cell death|heat stress|stress|propagation|microelements|"
    r"cavitation|knocking|inactivation|senescence|cells?|"
    r"transcriptional silencing|post-transcriptional)\b",
    re.I,
)
_RE_MATERIAL = re.compile(
    r"\b(?:nanoparticles?|nps?|nanotubes?|nanoclay|bioclay|nanostructures?|"
    r"nanocomposites?|nanobiocomposites?|nanofibers?|nanosheets?|fullerenes?|"
    r"carbon dots?|quantum dots?|silica|chitosan|alginate|carrageenan|mannan|dextran|"
    r"polyethylenimine|polylysine|poly-l-lysine|polysaccharides?|polymers?|polymerized|"
    r"liposomes?|micelles?|hydrogel|colloids?|emulsions?|surfactants?|detergent|soap|"
    r"bleach|disinfectants?|formulations?|coatings?|film|textile|biocomposites?|"
    r"composites?|materials?|chromium|titanium dioxide|zinc oxide|graphene|"
    r"magnetic|mesoporous|virocid|virkon\w*|ag fort|nanoclays?|clorox|rhamnolipids?|psk|"
    r"polyvinyl|polycations?|manure|poultry|aqueous solution)\b",
    re.I,
)
_RE_MATERIAL_SUFFIX = re.compile(r"(?:^|[-@\s])nps?$|[a-z]np$", re.I)
_RE_CLASS = re.compile(
    r"\b(?:derivatives?|analogues?|analogs?|alkaloids?|glycosides?|saponins?|flavonoids?|"
    r"terpenoids?|lignans?|polyamines?|fatty acids?|insecticides?|fungicides?|"
    r"phytoalexins?|quinazolinones?|pyrethroids?|compounds?|class|series|family|lipopeptides?|"
    r"tannins?|limonoids?|libraries)\b",
    re.I,
)
_RE_FORMULA = re.compile(r"^(?:\(?[A-Z][a-z]?\d*\)?\d*){2,}$")
ELEMENTS = {
    "H", "B", "C", "N", "O", "F", "Na", "Mg", "Al", "Si", "P", "S", "Cl", "K",
    "Ca", "Ti", "Cr", "Mn", "Fe", "Co", "Ni", "Cu", "Zn", "As", "Se", "Br", "Ag",
    "Cd", "Sn", "I", "Ba", "Hg", "Pb", "Li", "Be", "Rb", "Sr", "Cs", "Mo", "W",
}


def _looks_like_formula(text: str) -> bool:
    """True only for strings that really read as a molecular formula."""
    compact = text.replace(" ", "")
    if not _RE_FORMULA.match(compact):
        return False
    digits = re.findall(r"\d+", compact)
    if not digits:
        return False
    symbols = re.findall(r"[A-Z][a-z]?", compact)
    if not symbols or not all(s in ELEMENTS for s in symbols):
        return False
    # gene symbols (COP1, NBC2) also parse as elements; real formulas carry
    # either a two-letter element or several stoichiometric numbers.
    return any(len(s) == 2 for s in symbols) or len(digits) >= 2

_RE_SHORT_CODE = re.compile(r"^[a-z0-9][a-z0-9\-/,+.]{0,9}$", re.I)
_RE_CHEM_MORPH = re.compile(
    r"(?:ine|in|ol|one|ate|ide|ite|ic acid|ous acid|mycin|micin|azole|azine|ene|ane|yne|"
    r"amide|amine|ester|ether|acid|aldehyde|ketone|alcohol|glycoside|oside|phenol|"
    r"flavone|quinone|alkaloid|sulfonate|sulfate|phosphate|salt|hydrate|"
    r"benzene|pyridine|indole|quinoline|coumarin)$",
    re.I,
)

# Bare generic words that are not a specific compound.
GENERIC_NAMES = {
    "acid", "compounds", "derivatives", "inhibitors", "extract", "detergent",
    "bleach", "oil", "protein", "rna", "chemicals", "solvent", "buffer",
}


_RE_NUMBERED_TAIL = re.compile(
    r"^(?P<head>.+?)\s*(?:,\s*|\s+)(?P<tail>\d{1,3}[a-z]?"
    r"(?:\s*,\s*\d{1,3}[a-z]?)*(?:\s*,?\s*(?:and|&)\s*\d{1,3}[a-z]?)?)$",
    re.I,
)


def _numbered_list_tail(raw: str) -> bool:
    """True for 'Spirolactones 14, 16, 19 and 28' style analogue lists."""
    m = _RE_NUMBERED_TAIL.match(raw.strip())
    if not m:
        return False
    head = m.group("head").strip()
    if len(head.split()) < 1 or len(head) < 4:
        return False
    return len(re.findall(r"\d+", m.group("tail"))) >= 2


def classify(name: str) -> tuple[str, str]:
    """Return (class, note) for one curated name.

    Classes: code_name (a lab code / series number), non_compound (organism,
    protein, RNA, extract, material or method), rescueable (a real chemical
    whose published name just needs normalisation).
    """
    raw = (name or "").strip()
    if not raw:
        return CLASS_NON, "empty name"
    low = raw.lower()

    # 1. explicit numbered series ("Compound 5c", "derivatives 16, 19, 23")
    if _RE_COMPOUND_N.match(raw):
        return CLASS_CODE, "compound code/series"
    if _RE_DERIVATIVE_SERIES.search(raw) and _RE_HAS_DIGIT.search(raw):
        return CLASS_CODE, "numbered analogue series"

    # 2. explicit aliases / molecular formulas
    alias = _alias(raw)
    if alias:
        return CLASS_RESCUE, f"alias -> {alias}"
    for variant, _reason in _variant_candidates(raw, deep=True):
        variant_alias = _alias(variant)
        if variant_alias:
            return CLASS_RESCUE, f"alias -> {variant_alias}"

    # 3. biological / material / method descriptors
    if _RE_MICROBE.search(low):
        return CLASS_NON, "microorganism/strain"
    if _RE_PROTEIN.search(low):
        return CLASS_NON, "protein/enzyme"
    if _RE_GENE.search(low) or any(
        _RE_GENE_PREFIX.match(tok) for tok in re.split(r"[\s,/+&]+", raw) if tok
    ):
        return CLASS_NON, "gene/protein symbol"
    if _RE_RNA.search(low):
        return CLASS_NON, "RNA reagent"
    if _RE_PLANT.search(low) or _RE_SPECIES_ABBREV.search(raw):
        return CLASS_NON, "plant extract/tissue"
    if _RE_MATERIAL.search(low) or _RE_MATERIAL_SUFFIX.search(low) or "@" in raw:
        return CLASS_NON, "nanomaterial/polymer/formulation"
    if _RE_METHOD.search(low):
        return CLASS_NON, "method/treatment/biological process"
    if _RE_CLASS.search(low):
        return CLASS_NON, "chemical class/category"
    if low in GENERIC_NAMES:
        return CLASS_NON, "generic term, not a specific compound"

    if _looks_like_formula(raw):
        return CLASS_RESCUE, "molecular formula"

    # 4. lab codes ("3a", "III-4", "(R)-3b", "NK-007", "TA3-13")
    if re.match(r"^[a-z]{0,3}\d{1,3}[a-z]?\s+and\s+[a-z]{0,3}\d{1,3}[a-z]?$", raw, re.I):
        return CLASS_CODE, "compound code pair"
    if _numbered_list_tail(raw):
        return CLASS_CODE, "numbered analogue series"
    if _RE_SHORT_CODE.match(raw) and _RE_HAS_DIGIT.search(raw):
        return CLASS_CODE, "short compound code"
    stripped = raw.lstrip("- ")
    if stripped != raw and _RE_SHORT_CODE.match(stripped) and _RE_HAS_DIGIT.search(stripped):
        return CLASS_CODE, "short compound code"
    if _STEREO_PREFIX.match(raw):
        remainder = _STEREO_PREFIX.sub("", raw).strip()
        if _RE_SHORT_CODE.match(remainder) and _RE_HAS_DIGIT.search(remainder):
            return CLASS_CODE, "stereo-prefixed compound code"
    if _RE_CHEM_MORPH.search(raw) or " " in raw:
        return CLASS_RESCUE, "chemical name needing normalisation"
    return CLASS_NON, "unresolved non-chemical descriptor"


def _classify_all(cache: dict, names: list[str]) -> tuple[list[tuple[str, str, str]], dict]:
    rows = []
    counts = {CLASS_CODE: 0, CLASS_NON: 0, CLASS_RESCUE: 0}
    for n in names:
        if cache.get(n, {}).get("status") != "not_found":
            continue
        cls, note = classify(n)
        counts[cls] += 1
        rows.append((n, cls, note))
    order = {CLASS_CODE: 0, CLASS_NON: 1, CLASS_RESCUE: 2}
    rows.sort(key=lambda r: (order[r[1]], r[0].lower()))
    return rows, counts


def write_classification(cache: dict, names: list[str]) -> dict:
    rows, counts = _classify_all(cache, names)
    tmp = CLASS_TSV + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="") as fh:
        fh.write("name\tclass\tnote\n")
        for name, cls, note in rows:
            fh.write(f"{name}\t{cls}\t{note}\n")
    os.replace(tmp, CLASS_TSV)
    return counts


# --------------------------------------------------------------------------- #
# runner
# --------------------------------------------------------------------------- #
def _load_inputs(limit: int = 0) -> tuple[list[str], dict]:
    with open(IN_PATH, encoding="utf-8") as fh:
        doc = json.load(fh)
    names = [c["name"] for c in doc.get("compounds") or [] if c.get("name")]
    if limit:
        names = names[:limit]
    cache = {}
    if os.path.exists(OUT_PATH):
        try:
            with open(OUT_PATH, encoding="utf-8") as fh:
                old = json.load(fh)
            cache = old.get("compounds") or {}
        except Exception:
            cache = {}
    return names, cache


def _counts(cache: dict, names: list[str]) -> tuple[int, int, int, int]:
    ok = sum(1 for n in names if cache.get(n, {}).get("status") == "ok")
    nf = sum(1 for n in names if cache.get(n, {}).get("status") == "not_found")
    err = sum(1 for n in names if cache.get(n, {}).get("status") == "error")
    unknown = sum(1 for n in names if n not in cache)
    return ok, nf, err, unknown


def _run(names: list[str], cache: dict, targets: list[str], deep: bool, sleep: float,
         workers: int, label: str) -> int:
    done = 0
    recovered = []
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        futures = {pool.submit(enrich_one, n, sleep, deep): n for n in targets}
        for fut in as_completed(futures):
            name = futures[fut]
            try:
                rec = fut.result()
            except Exception as exc:  # never lose the whole run to one name
                rec = {
                    "name": name,
                    "status": "error",
                    "error": str(exc),
                    "source": "PubChem PUG-REST",
                }
            if rec.get("status") == "ok" and name not in cache:
                recovered.append(name)
            elif rec.get("status") == "ok" and cache.get(name, {}).get("status") != "ok":
                recovered.append(name)
            cache[name] = rec
            done += 1
            if done % 50 == 0:
                _write(cache, names)
                ok, nf, err, _unknown = _counts(cache, names)
                print(f"[{label} {done}/{len(targets)}] matched={ok} not_found={nf} "
                      f"error={err} last={name!r}", flush=True)
    _write(cache, names)
    ok, nf, err, _unknown = _counts(cache, names)
    print(f"[{label}] done: matched={ok} not_found={nf} error={err}", flush=True)
    if recovered:
        print(f"[{label}] newly matched ({len(recovered)}):", flush=True)
        for n in recovered[:25]:
            rec = cache[n]
            print(f"  + {n!r} via {rec.get('query_name')!r} ({rec.get('match_type')}, "
                  f"CID {rec.get('pubchem_cid')})", flush=True)
    return ok


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0, help="only first N (debug)")
    ap.add_argument("--sleep", type=float, default=0.0, help="extra sleep per variant")
    ap.add_argument("--workers", type=int, default=4, help="parallel worker threads")
    ap.add_argument("--retry-not-found", action="store_true",
                    help="re-query cached not_found entries with deep variants")
    ap.add_argument("--classify-not-found", action="store_true",
                    help="write data/not_found_classes.tsv for cached not_found names")
    ap.add_argument("--force", action="store_true",
                    help="retry even if pending/error entries remain in the cache")
    args = ap.parse_args()

    names, cache = _load_inputs(args.limit)
    ok0, nf0, err0, unknown0 = _counts(cache, names)
    print(f"total={len(names)} cached={len(names) - unknown0} matched={ok0} "
          f"not_found={nf0} error={err0} pending={unknown0}", flush=True)

    if args.classify_not_found:
        counts = write_classification(cache, names)
        print(f"classified {sum(counts.values())} not_found names: "
              f"code_name={counts[CLASS_CODE]} non_compound={counts[CLASS_NON]} "
              f"rescueable={counts[CLASS_RESCUE]} -> {CLASS_TSV}", flush=True)
        return 0

    if args.retry_not_found:
        if not args.force:
            pending = [n for n in names
                       if cache.get(n, {}).get("status") not in ("ok", "not_found")]
            if pending:
                print(f"abort: {len(pending)} entries still pending/error "
                      f"(e.g. {pending[:5]}); finish the main run first or pass --force",
                      flush=True)
                return 2
        targets = [n for n in names if cache.get(n, {}).get("status") == "not_found"]
        print(f"retry targets={len(targets)} (before: matched={ok0} not_found={nf0})",
              flush=True)
        ok1 = _run(names, cache, targets, deep=True, sleep=args.sleep,
                   workers=args.workers, label="retry")
        print(f"retry summary: matched {ok0} -> {ok1} (+{ok1 - ok0}), "
              f"not_found {nf0} -> {nf0 - (ok1 - ok0)}", flush=True)
        # keep data/not_found_classes.tsv as the pre-retry analysis set; only
        # report how the remaining failures break down now.
        _rows, counts = _classify_all(cache, names)
        print(f"remaining not_found: code_name={counts[CLASS_CODE]} "
              f"non_compound={counts[CLASS_NON]} rescueable={counts[CLASS_RESCUE]}",
              flush=True)
        return 0

    targets = [n for n in names
               if cache.get(n, {}).get("status") not in ("ok", "not_found")]
    print(f"pending={len(targets)}", flush=True)
    ok1 = _run(names, cache, targets, deep=False, sleep=args.sleep,
               workers=args.workers, label="main")
    print(f"done: matched={ok1} -> {OUT_PATH}", flush=True)
    return 0


def _write(cache: dict, names: list[str]) -> None:
    rows = [cache[n] for n in names if n in cache]
    doc = {
        "generated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source": "data/site/antivirals.json",
        "provider": "PubChem PUG-REST",
        "total": len(names),
        "matched": sum(1 for r in rows if r.get("status") == "ok"),
        "fields": [
            "pubchem_cid",
            "inchikey",
            "smiles",
            "formula",
            "mw",
            "xlogp",
            "tpsa",
            "hbd",
            "hba",
            "rotb",
        ],
        "compounds": {r["name"]: r for r in rows},
    }
    tmp = OUT_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, ensure_ascii=False, indent=1, sort_keys=True)
    os.replace(tmp, OUT_PATH)
    # published copy for the static site + API
    tmp2 = PUB_PATH + ".tmp"
    with open(tmp2, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    os.replace(tmp2, PUB_PATH)


if __name__ == "__main__":
    sys.exit(main())
