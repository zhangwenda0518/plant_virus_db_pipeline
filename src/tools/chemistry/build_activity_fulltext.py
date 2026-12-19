# -*- coding: utf-8 -*-
"""Expand compound x virus activity from evidence sentences to full text.

The seed layer (``src/tools/chemistry/build_activity.py``) reads one curated evidence
sentence per compound/virus pair.  This stage follows every paper that
``data/site/antivirals.json`` cites and re-runs the same extractor over the whole
article (or its abstract when no full text is reachable).

Text acquisition, in order per paper
------------------------------------
1. ``local_fulltext``  all available local sources concatenated:
   a. ``src/knowledge/literature_tracker/pubmed_records/pmc_fulltext/PMCPMC<id>.txt``
      (PubMed Central body, mapped through the ``batch_*.xml`` PMID->PMCID ids)
   b. ``src/knowledge/literature_tracker/pubmed_records/pv_texts/<pmid>.json`` (scraped
      text; accepted only when the stored title matches the text, because a
      few files hold a different article)
   c. PDFs under ``pubmed_records/{scihub,semantic,multi,browser,vpn,scihub_v2}``
      keyed by DOI, extracted with PyMuPDF when installed
2. ``epmc_fulltext``  Europe PMC REST search (``resultType=core``) and the
   ``/<PMCID>/fullTextXML`` body whenever a PMCID exists (some free-to-read
   records are not flagged ``isOpenAccess=Y``)
3. ``epmc_abstract``  the ``abstractText`` of the same search record
4. ``corpus_abstract``  the abstract in ``src/knowledge/literature_tracker/data/papers.json``
5. ``none``

Every paper is cached as one JSONL line in
``src/tools/chemistry/data/fulltext_cache.jsonl`` so an interrupted run resumes where it
stopped.  Europe PMC is polled at most ~2.8 requests/second (0.35 s spacing),
each paper has a 30 s budget, and every failure degrades to the next source.

Sentence -> row
---------------
Only sentences that mention a compound or virus recorded for that paper are
extracted.  Values are attributed to the nearest preceding compound/virus name
in the sentence (falling back to following names), or - when the sentence names
no compound - to the paper's sole compound (``attribution=inferred_label`` when
the paper has several compounds, the only compound linked to the sentence virus
is used).  Besides ``build_activity.extract``, a loose pass reads long-range
anchors and endpoint lists, and a relaxed pass reads one value whose anchor is
a whole clause away.  Guards drop values owned by a comparison compound, by an
antifungal/antibacterial target, or by a virus panel the paper does not cover;
enumerations are paired by the paper compound's ordinal.  Rows already present
in the seed file are dropped, keyed on
``(compound_name, virus, endpoint, value, unit)``.

Outputs
-------
data/site/compound_activity_fulltext.json          published layer
src/tools/chemistry/data/compound_activity_fulltext.json  working copy
src/tools/chemistry/data/compound_activity_fulltext_review.tsv  first 300 rows
src/tools/chemistry/data/fulltext_cache.jsonl             per-paper text cache

Usage
-----
    C:/Python312/python.exe -I src/tools/chemistry/build_activity_fulltext.py
    ... --limit 40 --no-network            # local-only pilot
    ... --extract-only                     # re-run extraction on the cache
    ... --refresh-local                    # re-read local sources combined
    ... --upgrade-abstracts                # retry EPMC full text for abstracts
"""
from __future__ import annotations

import argparse
import csv
import importlib.util
import io
import json
import os
import re
import sys
import time
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from datetime import datetime, timezone

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".."))
ANTIVIRALS = os.path.join(ROOT, "data", "site", "antivirals.json")
COMPOUND_INDEX = os.path.join(ROOT, "data", "site", "compound_index.json")
SEED_ACTIVITY = os.path.join(ROOT, "data", "site", "compound_activity.json")
FULL_INFO = os.path.join(ROOT, "data", "site", "Plant_Virus_Full.Info.tsv")
VIRUS_ALIASES = os.path.join(ROOT, "data", "site", "virus_aliases.json")
PAPERS_JSON = os.path.join(ROOT, "src/knowledge/literature_tracker", "data", "papers.json")
LIT_RECORDS = os.path.join(ROOT, "src/knowledge/literature_tracker", "pubmed_records")
PV_TEXTS = os.path.join(LIT_RECORDS, "pv_texts")
PMC_FULLTEXT = os.path.join(LIT_RECORDS, "pmc_fulltext")
PDF_DIRS = ["scihub_pdfs", "semantic_pdfs", "multi_pdfs", "browser_pdfs",
            "vpn_pdfs", "scihub_v2"]
BUILD_ACTIVITY = os.path.join(ROOT, "src/tools/chemistry", "build_activity.py")

DATA_DIR = os.path.join(ROOT, "src/tools/chemistry", "data")
CACHE_PATH = os.path.join(DATA_DIR, "fulltext_cache.jsonl")
OUT_PATH = os.path.join(ROOT, "data", "site", "compound_activity_fulltext.json")
OUT_COPY = os.path.join(DATA_DIR, "compound_activity_fulltext.json")
TSV_PATH = os.path.join(DATA_DIR, "compound_activity_fulltext_review.tsv")

EPMC_SEARCH = "https://www.ebi.ac.uk/europepmc/webservices/rest/search"
EPMC_XML = "https://www.ebi.ac.uk/europepmc/webservices/rest/{pmcid}/fullTextXML"
USER_AGENT = "pvdb-activity-fulltext/1.0 (plant virus database; local build)"

MIN_FULLTEXT = 1000          # shorter local files are not full texts
MAX_TEXT = 600_000           # hard cap on characters per paper
MAX_PDF_PAGES = 60
SENT_MIN, SENT_MAX = 25, 1500
MAX_ROWS_PER_PAPER = 200
MAX_SENT_DIGITS = 40
TSV_ROWS = 300
NET_MIN_INTERVAL = 0.35      # <= ~2.8 req/s, below the EPMC 4 req/s ceiling
PAPER_BUDGET = 30.0          # seconds per paper for network acquisition
LIGATURES = {
    "\ufb00": "ff", "\ufb01": "fi", "\ufb02": "fl", "\ufb03": "ffi",
    "\ufb04": "ffl", "\u00b5": "\u03bc",
}
BOUND_L = r"(?<![0-9a-z])"
BOUND_R = r"(?![0-9a-z])"
TOKEN_RE = re.compile(r"[0-9a-z]+")
SENT_SPLIT = re.compile(
    r"(?<=[.!?])\s+(?=[A-Z0-9\"'(\[\u201c\u2018])|(?<=[\u3002\uff01\uff1f\uff1b])"
)
ACTIVITY_HINT = re.compile(
    r"(?i)(?:ec|ic|ed|id|cc|lc)\s*[-_ ]?\s*(?:50|90|\u2085\u2080|\u2089\u2080)"
    r"|inhibit|protect|curativ|inactivat|efficac|\u534a\u6570|\u6291\u5236"
    r"|\u4fdd\u62a4|\u6cbb\u7597|\u949d\u5316|%"
)
REF_HINT = re.compile(r"\b(?:19|20)\d{2}\b")
DOI_HINT = re.compile(r"\b10\.\d{4,9}/[^\s\"<>]+")
GUARDS: Counter = Counter()
# A value can sit next to a fungal/bacterial target in a sentence that also
# names the virus ("... anti-TMV activity ... fungicidal activity against
# Phytophthora capsici (EC50 = 7.76 mg/L)").  The nearest "against X" wins.
TARGET_RE = re.compile(r"(?i)\bagainst\s+([^,;.)]{2,70})")
NONVIRAL_TARGET_RE = re.compile(
    r"(?i)\b(?:phytophthora|rhizoctonia|cercospora|fusarium|botrytis|"
    r"alternaria|colletotrichum|pythium|pseudomonas|ralstonia|xanthomonas|"
    r"xoo|erwinia|escherichia|staphylococcus|bacillus|aspergillus|penicillium|"
    r"trichoderma|sclerotinia|verticillium|bacteri(?:um|a)|fung(?:us|i|al)|"
    r"gray\s+mold|grey\s+mould|botrytis|phytopathogen\w*|oomycete\w*)\b"
)
ANTI_NONVIRAL_RE = re.compile(
    r"(?i)(?:\banti-?[A-Z]\.\s?[a-z]\.|\bantifungal\b|\bantibacterial\b|"
    r"\bantifungal\b)"
)
# Compound codes ("A16", "7t", "5i") let a value list be paired with the
# compounds it enumerates instead of being credited to all of them.
CODE_TOKEN_RE = re.compile(
    r"(?<![A-Za-z0-9])(?:[A-Z]{1,2}\d{1,3}[a-z]?|\d{1,3}[a-z])(?![A-Za-z0-9])")
ENDPOINT_CODE_RE = re.compile(r"(?i)^(?:ec|ic|ed|id|cc|lc)\d+$")


def compound_code(name: str) -> str | None:
    m = re.match(r"(?i)^compounds?\s+([A-Za-z]{0,3}\d{1,3}[A-Za-z]?)$",
                 str(name or "").strip())
    if not m:
        m = re.match(r"^([A-Za-z]{0,3}\d{1,3}[A-Za-z]?)$",
                     str(name or "").strip())
    return m.group(1).upper() if m else None


def code_tokens(sent: str) -> list[str]:
    out: list[str] = []
    for m in CODE_TOKEN_RE.finditer(sent):
        tok = m.group(0)
        if ENDPOINT_CODE_RE.match(tok):
            continue
        if re.fullmatch(r"(?i)(?:s|t|r|fig|table)\d{1,3}", tok):
            continue
        key = tok.upper()
        if key not in out:
            out.append(key)
    return out


def _nonviral_target(sent: str, pos: int, vh: list[dict]) -> bool:
    """True when the nearest target of the value is clearly not the virus."""
    window = sent[max(0, pos - 180):pos]
    matches = list(TARGET_RE.finditer(window))
    if matches:
        target = matches[-1].group(1).lower()
        if "virus" in target or "viral" in target or "viroid" in target:
            return False
        if any(h["surface"].lower() in target for h in vh):
            return False
        if NONVIRAL_TARGET_RE.search(target):
            return True
    # A pathogen named before the value ("treating Xoo with compound A10")
    # also rules the value out when the virus is not mentioned later.
    nonviral_pos = [m.start() for m in NONVIRAL_TARGET_RE.finditer(window)]
    if nonviral_pos:
        virus_pos: list[int] = []
        for h in vh:
            virus_pos.extend(m.start() for m in
                             re.finditer(re.escape(h["surface"]), window, re.I))
        if max(nonviral_pos) > (max(virus_pos) if virus_pos else -1):
            return True
    tail = window[-70:]
    if ANTI_NONVIRAL_RE.search(tail):
        return True
    return False


# --------------------------------------------------------------------------- #
# Small helpers
# --------------------------------------------------------------------------- #
def _module(path: str, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


BA = _module(BUILD_ACTIVITY, "pv_build_activity")


def atomic_write(path: str, text: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="") as fh:
        fh.write(text)
    os.replace(tmp, path)


def load_json(path: str, default):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return default


def lowkey(name) -> str:
    return re.sub(r"\s+", " ", str(name or "").strip().lower())


def vnorm(name: str) -> str:
    import unicodedata

    s = unicodedata.normalize("NFKD", str(name or ""))
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = s.casefold()
    s = re.sub(r"[^0-9a-z\u4e00-\u9fff]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _index_key(low: str) -> str:
    runs = TOKEN_RE.findall(low)
    for run in runs:
        if len(run) >= 2:
            return run
    return runs[0] if runs else ""


def _strip_tags(text: str) -> str:
    return re.sub(r"<[^>]+>", " ", str(text or ""))


def normalize_text(raw: str) -> str:
    """Ligatures, NBSP, hyphenated line breaks, runs of spaces."""
    t = str(raw or "").replace("\x00", " ")
    for k, v in LIGATURES.items():
        t = t.replace(k, v)
    t = (t.replace("\u00a0", " ").replace("\u2009", " ")
         .replace("\u202f", " ").replace("\u2026", "..."))
    t = t.replace("\r\n", "\n").replace("\r", "\n")
    t = re.sub(r"(\w)-\s*\n\s*(\w)", r"\1\2", t)
    t = re.sub(r"[ \t]+", " ", t)
    t = re.sub(r"\n{2,}", "\n", t)
    return t.strip()


def split_sentences(text: str) -> list[str]:
    out, seen = [], set()
    for raw in SENT_SPLIT.split(text):
        sent = raw.strip(" \t\n")
        if not (SENT_MIN <= len(sent) <= SENT_MAX):
            continue
        if not re.search(r"\d", sent):
            continue
        if sent.count("\n") > 3:
            sent = re.sub(r"\s*\n\s*", " ", sent)
        key = sent.lower()[:160]
        if key in seen:
            continue
        seen.add(key)
        out.append(sent)
    return out


# --------------------------------------------------------------------------- #
# Species map (ICTV + NCBI names), alias index, acronym variants
# --------------------------------------------------------------------------- #
class SpeciesMap(object):
    def __init__(self):
        self.name2group: dict[str, int] = {}
        self.group_name: dict[int, str] = {}
        self.groups: dict[int, dict] = {}


def load_species(path: str) -> SpeciesMap:
    parent: dict[str, str] = {}
    ictv_count: Counter = Counter()
    ncbi_count: Counter = Counter()
    spelling: dict[str, str] = {}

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

    if not os.path.exists(path):
        return SpeciesMap()
    with open(path, encoding="utf-8", errors="ignore") as fh:
        header = fh.readline().rstrip("\n").split("\t")
        try:
            i_ictv = header.index("Species_ICTV")
            i_ncbi = header.index("Species_NCBI")
        except ValueError:
            return SpeciesMap()
        for line in fh:
            parts = line.rstrip("\n").split("\t")
            a = parts[i_ictv].strip() if i_ictv < len(parts) else ""
            b = parts[i_ncbi].strip() if i_ncbi < len(parts) else ""
            if not a and not b:
                continue
            ka, kb = lowkey(a), lowkey(b)
            if ka:
                parent.setdefault(ka, ka)
                ictv_count[ka] += 1
                spelling.setdefault(ka, a)
            if kb:
                parent.setdefault(kb, kb)
                ncbi_count[kb] += 1
                spelling.setdefault(kb, b)
            if ka and kb:
                union(ka, kb)

    groups: dict[str, list[str]] = defaultdict(list)
    for name in parent:
        groups[find(name)].append(name)

    sm = SpeciesMap()
    for names in groups.values():
        best = max(names, key=lambda n: (ncbi_count.get(n, 0), ictv_count.get(n, 0),
                                         -len(n)))
        if not ncbi_count.get(best):
            best = max(names, key=lambda n: (ictv_count.get(n, 0), -len(n)))
        display = spelling.get(best, best)
        gid = len(sm.groups)
        sm.groups[gid] = {"name": display, "names": sorted(names)}
        sm.group_name[gid] = display
        for n in names:
            sm.name2group[n] = gid
    return sm


ACRONYM_STOP = {"of", "the", "and", "in", "on", "for", "a", "an", "to",
                "with", "from", "by", "at", "as"}


def acronym_variants(name: str) -> set[str]:
    """Abbreviations a paper may use for a species name.

    Covers plain initials ("tmv"), initials without stop words, and the common
    "Tomato -> To" style where the first word is shortened ("ToBRFV").
    """
    words = [w for w in re.findall(r"[0-9A-Za-z]+", str(name or ""))]
    if len(words) < 2:
        return set()
    out = {
        "".join(w[0] for w in words).lower(),
        "".join(w[0] for w in words if w.lower() not in ACRONYM_STOP).lower(),
    }
    first, rest = words[0], words[1:]
    for k in (2, 3, 4):
        out.add((first[:k] + "".join(w[0] for w in rest)).lower())
        out.add((first[:k] + "".join(w[0] for w in rest
                                     if w.lower() not in ACRONYM_STOP)).lower())
    return {v for v in out if len(v) >= 3 and v.isalnum()}


def _acronym(phrase: str) -> str:
    words = [w for w in re.split(r"[^0-9a-z]+", str(phrase).lower()) if w]
    return "".join(w[0] for w in words if w not in ACRONYM_STOP)


def _alias_usable(key: str) -> str | None:
    if not key or any(ord(c) > 127 for c in key):
        return None
    if " " in key:
        if len(key) >= 8 and ("virus" in key or "viroid" in key
                              or "satellite" in key):
            return "name"
        return None
    if len(key) < 3 or len(key) > 8:
        return None
    if "v" in key and re.fullmatch(r"[a-z]{2,6}\d{0,2}", key):
        return "abbr"
    return None


def load_alias_multi(path: str, species: SpeciesMap) -> dict[str, set[int]]:
    """alias -> every species group it can denote.

    The shared index maps one key to several canon names ("cmv" ->
    Caulimovirus tessellobrassicae and Cucumovirus CMV).  A key is kept for a
    group when it is a name-like alias, or when it is an abbreviation derivable
    from one of that group's spellings - so the paper's own virus label can
    decide which candidate applies.
    """
    doc = load_json(path, {})
    canon = doc.get("canon") or []
    alias = doc.get("alias") or {}
    out: dict[str, set[int]] = defaultdict(set)
    for key, val in alias.items():
        key = str(key).strip().lower()
        cls = _alias_usable(key)
        if cls is None:
            continue
        ids = (val,) if isinstance(val, int) else tuple(val or ())
        gids: set[int] = set()
        for i in ids:
            if isinstance(i, int) and 0 <= i < len(canon):
                gid = species.name2group.get(lowkey(canon[i]))
                if gid is not None:
                    gids.add(gid)
        if cls == "abbr":
            gids = {gid for gid in gids
                    if any(_acronym(s) == key
                           for s in species.groups[gid]["names"])}
        if gids:
            out[key] |= gids
    return out


def build_variant_map(species: SpeciesMap) -> dict[str, set[int]]:
    out: dict[str, set[int]] = defaultdict(set)
    for gid, info in species.groups.items():
        for name in info["names"]:
            for var in acronym_variants(name):
                out[var].add(gid)
    return out


def resolve_label(raw: str, species: SpeciesMap, alias2gid: dict[str, int],
                  variant_map: dict[str, set[int]]) -> tuple[str, int | None]:
    if not raw:
        return "", None
    low = lowkey(raw)
    gid = species.name2group.get(low)
    if gid is None:
        gid = species.name2group.get(vnorm(raw))
    if gid is None:
        gid = alias2gid.get(vnorm(raw)) or alias2gid.get(low)
    if gid is None:
        key = re.sub(r"[^0-9a-z]", "", str(raw).lower())
        gids = variant_map.get(key)
        if gids and len(gids) == 1:
            gid = next(iter(gids))
    return (species.group_name.get(gid, "") if gid is not None else "", gid)


def plant_names() -> set[str]:
    """Same membership test as build_activity._plant_virus_names()."""
    names: set[str] = set()
    if not os.path.exists(FULL_INFO):
        return names
    with open(FULL_INFO, encoding="utf-8", errors="ignore") as fh:
        header = fh.readline().rstrip("\n").split("\t")
        try:
            i_ictv = header.index("Species_ICTV")
            i_ncbi = header.index("Species_NCBI")
        except ValueError:
            return names
        for line in fh:
            parts = line.rstrip("\n").split("\t")
            for i in (i_ictv, i_ncbi):
                if i < len(parts) and parts[i].strip():
                    names.add(parts[i].strip().lower())
    return names


# --------------------------------------------------------------------------- #
# Phrase matcher (word-bounded, first alnum token bucket)
# --------------------------------------------------------------------------- #
class PhraseMatcher(object):
    def __init__(self):
        self.index: dict[str, list] = defaultdict(list)
        self.seen: set[str] = set()

    def add(self, name: str, meta: dict, allow_short_code: bool = False) -> None:
        low = lowkey(name)
        if not low or low in self.seen:
            return
        if len(low) < 3:
            if not (allow_short_code and len(low) >= 2
                    and (any(c.isdigit() for c in low) or low.isupper())):
                return
        toks = [t for t in low.split() if t]
        if not toks:
            return
        body = r"\s+".join(re.escape(t) for t in toks)
        rx = re.compile(BOUND_L + body + BOUND_R, re.I)
        self.seen.add(low)
        self.index[_index_key(low)].append((rx, meta))

    def find_all(self, sent: str, cap: int = 60) -> list[dict]:
        out: dict[str, tuple] = {}
        for token in set(TOKEN_RE.findall(sent.lower())):
            for rx, meta in self.index.get(token, ()):
                for m in rx.finditer(sent):
                    key = meta.get("key") or meta.get("name") or meta.get("label")
                    cur = out.get(key)
                    if cur is None or m.start() < cur[0]:
                        out[key] = (m.start(), meta, m.group(0))
                    break  # first occurrence per pattern is enough
        hits = [{"pos": p, "meta": m, "surface": s} for p, m, s in out.values()]
        hits.sort(key=lambda h: h["pos"])
        return hits[:cap]


# --------------------------------------------------------------------------- #
# Paper list from antivirals.json
# --------------------------------------------------------------------------- #
# antivirals.json is a mined catalogue: it also carries genes, proteins, plant
# species and list phrases ("Compounds 13 and 15").  Those are not chemical
# entities and would put non-activity statements into the layer.
NON_COMPOUND_TERMS = {
    "protein", "proteins", "coat protein", "peptide", "peptides", "gene",
    "genes", "sirna", "sirnas", "dsrna", "dsrnas", "hairpin rna", "satellite rna",
    "rna interference", "small molecule inhibitors", "actin", "tubulin",
    "p19", "p25", "p20", "p23", "p28", "p38", "p61", "p65", "p0 protein",
    "c4 protein", "v2 protein", "ns3 protein", "hcpro", "hc-pro", "ago1",
    "ago2", "ago3", "ago4", "ago5", "ago10", "dcl2", "dcl3", "dcl4", "rdr6",
    "mxa", "bax", "catalase", "m(7)gtp", "catin2", "eif4e", "eif4g", "hsp90",
    "nbago5", "nbago1", "npr1", "nbr1", "atg6", "atg8f", "cop1", "hrd1",
}
ENTITY_NAME_RE = re.compile(
    r"(?i)(?:\b(?:protein|proteins|gene|genes|sirna|dsrna|hairpin|polyprotein|"
    r"protease|polymerase|kinase|phosphatase|reductase|synthase|oxidase|"
    r"chitinase|glucanase|suppressor|transgene|microbiota|mutation in|"
    r"targeting|interference)\b)"
)
GENE_NAME_RE = re.compile(
    r"(?i)(?:\b(?:loss[- ]of[- ]function|mutation|mutations|disruption|knockout|"
    r"knockdown|silencing|overexpression|over-expression|deletion|suppression)\b"
    r"|\beif\(?iso\)?|\beif4[eg]\b|\bpr-\d+\b)"
)
LIST_NAME_RE = re.compile(r"(?i)^compounds?\b.*\b(?:and|,)\b")


def compound_name_ok(name: str) -> bool:
    low = lowkey(name)
    if not low or low in NON_COMPOUND_TERMS:
        return False
    if ENTITY_NAME_RE.search(low) or GENE_NAME_RE.search(low) or LIST_NAME_RE.match(low):
        return False
    if " + " in low:                      # microbial strain mixtures
        return False
    if re.fullmatch(r"[a-z]{2,4}\d+p", low):   # Xrn1p-style protein
        return False
    if re.fullmatch(r"[A-Z]{4,}\d+", name.strip()):  # BBAP1-style gene
        return False
    return True


def compound_surfaces(name: str) -> list[str]:
    """Spellings a paper may use for a catalogue compound.

    "Compound a16" -> also "a16"; "Compound 2i" -> also "2i"; a parenthetical
    synonym ("F 500 (pyraclostrobin)") is matched on its own as well.  Bare
    numeric labels ("Compound 6" -> "6") are not added: the number alone is
    too ambiguous, while "compound 6" is already matched by the full name.
    """
    out = [name]
    m = re.match(r"(?i)^compounds?\s+(\d+[a-z]|[a-z]{1,3}\d+[a-z]?)$", name.strip())
    if m:
        out.append(m.group(1))
    for inner in re.findall(r"\(([^)]{3,60})\)", name):
        inner = inner.strip()
        if inner and not re.search(r"(?i)strain|isolate|^\d+$", inner):
            out.append(inner)
    return out


def load_papers() -> tuple[dict[str, dict], dict[str, str]]:
    anti = load_json(ANTIVIRALS, {})
    idx = load_json(COMPOUND_INDEX, {})
    ids = {str(c.get("name")): c.get("compound_id")
           for c in (idx.get("compounds") or []) if c.get("name")}
    papers: dict[str, dict] = {}
    for c in anti.get("compounds") or []:
        name = str(c.get("name") or "").strip()
        if not name:
            continue
        for v in c.get("viruses") or []:
            pmid = str(v.get("pmid") or "").strip()
            doi = str(v.get("doi") or "").strip().lower()
            virus = str(v.get("virus") or "").strip()
            if not pmid and not doi:
                continue
            key = ("p:" + pmid) if pmid else ("d:" + doi)
            rec = papers.setdefault(
                key,
                {"key": key, "pmid": pmid, "doi": doi,
                 "compounds": {}, "viruses": [], "pairs": set()},
            )
            if virus:
                rec["compounds"].setdefault(name, set()).add(virus)
                if virus not in rec["viruses"]:
                    rec["viruses"].append(virus)
                rec["pairs"].add((name, virus))
    for rec in papers.values():
        # Keep the paper in the corpus (it is part of the 1,195-paper list) but
        # drop gene/protein/list-phrase entries from its compound scope.
        rec["compounds"] = {n: v for n, v in rec["compounds"].items()
                            if compound_name_ok(n)}
        rec["pairs"] = {(c, v) for (c, v) in rec["pairs"]
                        if c in rec["compounds"]}
        rec["compound_ids"] = {n: ids.get(n) for n in rec["compounds"]}
    return papers, ids


# --------------------------------------------------------------------------- #
# Local full text
# --------------------------------------------------------------------------- #
def build_local_maps() -> tuple[dict[str, str], dict[str, str], dict[str, str]]:
    pmid2pmc: dict[str, str] = {}
    for path in sorted(__import__("glob").glob(os.path.join(LIT_RECORDS, "batch_*.xml"))):
        try:
            tree = ET.parse(path)
        except (ET.ParseError, OSError):
            continue
        for art in tree.findall(".//PubmedArticle"):
            pmid = (art.findtext(".//PMID", "") or "").strip()
            if not pmid:
                continue
            for aid in art.findall(".//ArticleId"):
                if aid.get("IdType") == "pmc" and aid.text:
                    pmid2pmc[pmid] = aid.text.replace("PMC", "")
                    break
    doi2pdf: dict[str, str] = {}
    for sub in PDF_DIRS:
        d = os.path.join(LIT_RECORDS, sub)
        if not os.path.isdir(d):
            continue
        for fname in os.listdir(d):
            if fname.lower().endswith(".pdf"):
                doi2pdf.setdefault(fname[:-4].lower(), os.path.join(d, fname))
    return pmid2pmc, doi2pdf, {}


def _title_ok(title: str, text: str, doi: str) -> bool:
    if doi and doi in text.lower():
        return True
    toks = [w for w in re.findall(r"[a-z]{5,}", str(title or "").lower())][:12]
    if not toks:
        return False
    present = sum(1 for w in toks if w in text.lower())
    return present / len(toks) >= 0.5


def pdf_text(path: str) -> str:
    try:
        import fitz  # PyMuPDF
    except Exception:
        return ""
    try:
        doc = fitz.open(path)
        parts = []
        for i in range(min(doc.page_count, MAX_PDF_PAGES)):
            parts.append(doc[i].get_text("text") or "")
        doc.close()
        return "\n".join(parts)
    except Exception:
        return ""


def local_text(rec: dict, pmid2pmc: dict[str, str],
               doi2pdf: dict[str, str]) -> tuple[str, str] | None:
    """All local sources concatenated (PMC body, scraped text, PDF)."""
    pmid, doi = rec.get("pmid") or "", rec.get("doi") or ""
    parts: list[str] = []
    details: list[str] = []
    if pmid and pmid in pmid2pmc:
        path = os.path.join(PMC_FULLTEXT, f"PMCPMC{pmid2pmc[pmid]}.txt")
        if os.path.exists(path):
            try:
                with open(path, encoding="utf-8", errors="ignore") as fh:
                    text = fh.read()
                if len(text) >= MIN_FULLTEXT:
                    parts.append(text)
                    details.append("pmc_fulltext")
            except OSError:
                pass
    if pmid:
        path = os.path.join(PV_TEXTS, f"{pmid}.json")
        if os.path.exists(path):
            doc = load_json(path, {})
            text = doc.get("text") or ""
            title = doc.get("title") or ""
            doi_in = doi or str(doc.get("doi") or "").lower()
            if len(text) >= MIN_FULLTEXT and _title_ok(title, text, doi_in):
                parts.append(text)
                details.append("pv_texts")
    if doi:
        path = doi2pdf.get(doi.replace("/", "_"))
        if path:
            text = pdf_text(path)
            if len(text) >= MIN_FULLTEXT:
                parts.append(text)
                details.append("pdf")
    if not parts:
        return None
    return "\n".join(parts)[:MAX_TEXT], "+".join(details)


# --------------------------------------------------------------------------- #
# Europe PMC
# --------------------------------------------------------------------------- #
class RateLimiter(object):
    def __init__(self, interval: float = NET_MIN_INTERVAL):
        self.interval = interval
        self.last = 0.0

    def wait(self) -> None:
        gap = self.interval - (time.time() - self.last)
        if gap > 0:
            time.sleep(gap)
        self.last = time.time()


def _get_json(session, url: str, params: dict, deadline: float, limiter: RateLimiter):
    import requests

    last_exc = None
    for attempt in range(3):
        remaining = deadline - time.time()
        if remaining <= 1:
            break
        limiter.wait()
        try:
            r = session.get(url, params=params,
                            timeout=(min(8.0, remaining), min(20.0, remaining)))
            if r.status_code == 429:
                time.sleep(min(2.0 + attempt * 2.0,
                               max(0.0, deadline - time.time() - 0.5)))
                continue
            r.raise_for_status()
            return r.json()
        except Exception as exc:  # requests.RequestException + JSON errors
            last_exc = exc
            pause = min(1.5 * (2 ** attempt),
                        max(0.0, deadline - time.time() - 0.5))
            if pause > 0:
                time.sleep(pause)
    if last_exc is not None:
        return None
    return None


def _get_xml(session, url: str, deadline: float, limiter: RateLimiter) -> str:
    last_exc = None
    for attempt in range(2):
        remaining = deadline - time.time()
        if remaining <= 1:
            break
        limiter.wait()
        try:
            r = session.get(url, timeout=(min(8.0, remaining), min(20.0, remaining)))
            if r.status_code == 429:
                time.sleep(min(2.0, max(0.0, deadline - time.time() - 0.5)))
                continue
            r.raise_for_status()
            body = r.content
            if body and body[:1] == b"<":
                return body.decode("utf-8", errors="replace")
            return ""
        except Exception as exc:
            last_exc = exc
            pause = min(1.5 * (2 ** attempt),
                        max(0.0, deadline - time.time() - 0.5))
            if pause > 0:
                time.sleep(pause)
    return ""


def _xml_body_text(xml: str) -> str:
    if not xml:
        return ""
    try:
        root = ET.fromstring(xml)
    except ET.ParseError:
        return ""
    skip = {"ref-list", "back", "fn-group", "table-wrap-foot",
            "supplementary-material", "table-wrap"}
    block = {"p", "title", "article-title", "caption", "td", "th", "label"}
    parts: list[str] = []

    def walk(el) -> None:
        tag = el.tag.rsplit("}", 1)[-1] if isinstance(el.tag, str) else ""
        if tag in skip:
            return
        if tag in block:
            txt = re.sub(r"\s+", " ", "".join(el.itertext())).strip()
            if txt:
                parts.append(txt)
            return
        for child in el:
            walk(child)

    walk(root)
    return "\n".join(parts)


def epmc_lookup(rec: dict, session, limiter: RateLimiter,
                deadline: float) -> tuple[str, str] | None:
    """(text, detail) from Europe PMC; None when nothing is returned."""
    pmid, doi = rec.get("pmid") or "", rec.get("doi") or ""
    result = None
    queries = []
    if pmid:
        queries.append("EXT_ID:" + pmid)
    if doi:
        queries.append(f'DOI:"{doi}"')
    for query in queries:
        data = _get_json(session, EPMC_SEARCH,
                         {"query": query, "resultType": "core", "format": "json"},
                         deadline, limiter)
        if not data:
            continue
        rows = ((data.get("resultList") or {}).get("result") or [])
        if pmid:
            rows = [x for x in rows if str(x.get("pmid") or "") == pmid] or []
        if rows:
            result = rows[0]
            break
    if result is None:
        return None
    abstract = _strip_tags(result.get("abstractText") or "")
    abstract = re.sub(r"\s+", " ", abstract).strip()
    pmcid = str(result.get("pmcid") or "")
    if pmcid:
        # Some free-to-read PMC records are not flagged isOpenAccess=Y; trying
        # the XML costs one request and simply degrades to the abstract.
        xml = _get_xml(session, EPMC_XML.format(pmcid=pmcid), deadline, limiter)
        body = _xml_body_text(xml)
        if len(body) >= MIN_FULLTEXT:
            return body[:MAX_TEXT], "epmc_fulltext"
    if len(abstract) >= 80:
        return abstract, "epmc_abstract"
    return None


# --------------------------------------------------------------------------- #
# Corpus abstracts (src/knowledge/literature_tracker/data/papers.json)
# --------------------------------------------------------------------------- #
def build_abstract_index() -> dict[str, str]:
    doc = load_json(PAPERS_JSON, {})
    out: dict[str, str] = {}
    for p in doc.get("papers") or []:
        abstract = str(p.get("abstract") or "").strip()
        if not abstract:
            continue
        pmid = str(p.get("pmid") or "").strip()
        doi = str(p.get("doi") or "").strip().lower()
        if pmid:
            out.setdefault("p:" + pmid, abstract)
        if doi:
            out.setdefault("d:" + doi, abstract)
    return out


# --------------------------------------------------------------------------- #
# Acquisition + cache
# --------------------------------------------------------------------------- #
def load_cache() -> dict[str, dict]:
    cache: dict[str, dict] = {}
    if not os.path.exists(CACHE_PATH):
        return cache
    with open(CACHE_PATH, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            if rec.get("key"):
                cache[rec["key"]] = rec
    return cache


def acquire(papers: dict[str, dict], cache: dict[str, dict],
            args, pmid2pmc: dict[str, str], doi2pdf: dict[str, str],
            abstracts: dict[str, str]) -> None:
    import requests

    session = requests.Session()
    session.headers.update({"User-Agent": USER_AGENT})
    limiter = RateLimiter()
    if args.rebuild:
        cache.clear()
        if os.path.exists(CACHE_PATH):
            os.remove(CACHE_PATH)
    if args.refresh_local:
        stale = [k for k, v in cache.items()
                 if v.get("source_kind") == "local_fulltext"]
        for k in stale:
            cache.pop(k, None)
        tmp = CACHE_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8", newline="\n") as out:
            for v in cache.values():
                out.write(json.dumps(v, ensure_ascii=False) + "\n")
        os.replace(tmp, CACHE_PATH)
    if args.upgrade_abstracts:
        stale = [k for k, v in cache.items()
                 if v.get("source_kind") in ("epmc_abstract", "corpus_abstract",
                                             "none")]
        for k in stale:
            cache.pop(k, None)
        tmp = CACHE_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8", newline="\n") as out:
            for v in cache.values():
                out.write(json.dumps(v, ensure_ascii=False) + "\n")
        os.replace(tmp, CACHE_PATH)
    todo = sorted(k for k in papers if k not in cache)
    if args.limit:
        todo = todo[:args.limit]
    mode = "a" if cache else "w"
    os.makedirs(DATA_DIR, exist_ok=True)
    fh = open(CACHE_PATH, mode, encoding="utf-8", newline="\n")
    done = 0
    try:
        for key in todo:
            rec = papers[key]
            detail = ""
            source = "none"
            text = ""
            deadline = time.time() + PAPER_BUDGET
            local = local_text(rec, pmid2pmc, doi2pdf)
            if local:
                text, detail = local
                source = "local_fulltext"
            elif not args.no_network:
                got = epmc_lookup(rec, session, limiter, deadline)
                if got:
                    body, detail = got
                    text = body
                    source = ("epmc_fulltext" if detail == "epmc_fulltext"
                              else "epmc_abstract")
                elif detail == "":
                    detail = "epmc_empty"
            if not text:
                abstract = abstracts.get(key) or ""
                if not abstract and rec.get("doi"):
                    abstract = abstracts.get("d:" + rec["doi"], "")
                if abstract:
                    text, source = abstract, "corpus_abstract"
                    detail = detail or "papers_json"
                else:
                    text, source = "", "none"
                    detail = detail or "no_text"
            entry = {
                "key": key,
                "pmid": rec.get("pmid") or "",
                "doi": rec.get("doi") or "",
                "source_kind": source,
                "text_len": len(text),
                "text": text,
                "detail": detail,
            }
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
            fh.flush()
            cache[key] = entry
            done += 1
            if done % 25 == 0 or done == len(todo):
                kinds = Counter(cache[k]["source_kind"] for k in papers if k in cache)
                print(f"  acquisition {done}/{len(todo)}  "
                      + " ".join(f"{k}={v}" for k, v in sorted(kinds.items())),
                      flush=True)
    finally:
        fh.close()


# --------------------------------------------------------------------------- #
# Extraction
# --------------------------------------------------------------------------- #
def _relaxed_hit(sent: str) -> dict | None:
    """One value the strict extractor misses because its anchor is far away.

    Full-text sentences often put the endpoint at the start of a long clause
    ("The EC50 values ... compound Z9 ... with inhibitory activity of 65.3
    μg/mL").  The strict gap is 80 characters; here the first value after the
    endpoint/anchor within 260 characters is used, provided no second endpoint
    intervenes and the value is not a test concentration.
    """
    ep_re = re.compile(BA.EP, re.I)
    num_unit = re.compile(rf"(?P<val>{BA.NUM})\s*(?P<unit>{BA.UNIT})", re.I)
    # --- endpoint + concentration value ---
    for m in ep_re.finditer(sent):
        tail = sent[m.end():m.end() + 260]
        vm = num_unit.search(tail)
        if not vm:
            continue
        if ep_re.search(tail[:vm.start()]):
            continue
        gap = tail[:vm.start()]
        if not re.search(r"(?i)(?:inhibit|protect|curativ|inactivat|activit|"
                         r"efficac|value)", gap):
            continue
        if re.search(r"(?i)\b(?:at|concentration(?:s)?\s+of|dosage|dose)\s*$",
                     gap[-28:]):
            continue
        unit = BA._norm_unit(vm.group("unit"))
        if not unit or unit == "%":
            continue
        return {
            "endpoint": BA._norm_endpoint(m.group("ep")),
            "value": float(vm.group("val")),
            "unit": unit,
            "unit_missing": False,
            "value_low": None,
            "value_high": None,
            "value_qualifier": "",
            "activity_type": BA._activity_type_near(sent, m.start(), vm.end()),
            "anchor": sent[m.start():m.end()],
            "match_rule": "relaxed_endpoint",
            "_pos": m.end() + vm.start("val"),
        }
    # --- activity anchor + percentage ---
    pct = re.compile(rf"(?P<val>{BA.NUM})\s*[%\uff05]")
    for m in pct.finditer(sent):
        before = sent[max(0, m.start() - 260):m.start()]
        anchors = list(BA.ANCHOR_RE.finditer(before))
        if not anchors:
            continue
        a = anchors[-1]
        if re.search(r"\d", before[a.end():]):
            continue
        if re.search(r"(?i)\b(?:at|concentration(?:s)?\s+of)\s*$",
                     before[-20:]):
            continue
        return {
            "endpoint": "inhibition_rate",
            "value": float(m.group("val")),
            "unit": "%",
            "unit_missing": False,
            "value_low": None,
            "value_high": None,
            "value_qualifier": "",
            "activity_type": BA._anchor_type(a),
            "anchor": a.group(0),
            "match_rule": "relaxed_percent",
            "_pos": m.start("val"),
        }
    return None


def _loose_hits(sent: str) -> list[dict]:
    """Values the strict extractor drops because the anchor is far or a list.

    Two common full-text shapes are covered:
      * "EC50 values of 12.3, 45.6 and 78.9 μg/mL" (one unit for a list);
      * "inhibition rates of 62.9%, 64.5% and 67.0%" (anchor more than the
        strict 70-character window before the values).
    Only values whose nearest preceding endpoint/anchor is unambiguous are
    emitted; the caller's code-owner and ordinal filters still apply.
    """
    out: list[dict] = []
    ep_re = re.compile(BA.EP, re.I)
    list_re = re.compile(
        rf"{BA.EP}[^\d%\uFF05]{{0,70}}?"
        rf"(?P<vals>{BA.NUM}(?:\s*(?:,|/|and|&|\u3001)\s*{BA.NUM})+)\s*"
        rf"(?P<unit>{BA.UNIT})",
        re.I,
    )
    for m in list_re.finditer(sent):
        unit = BA._norm_unit(m.group("unit"))
        if not unit or unit == "%":
            continue
        base = m.start("vals")
        for vm in re.finditer(BA.NUM, m.group("vals")):
            out.append({
                "endpoint": BA._norm_endpoint(m.group("ep")),
                "value": float(vm.group()),
                "unit": unit,
                "unit_missing": False,
                "value_low": None,
                "value_high": None,
                "value_qualifier": "",
                "activity_type": BA._activity_type_near(sent, m.start(), m.end()),
                "anchor": sent[m.start():m.end("vals")],
                "match_rule": "loose_endpoint_list",
                "_pos": base + vm.start(),
            })

    pct_re = re.compile(rf"(?P<val>{BA.NUM})\s*[%\uFF05]")
    for m in pct_re.finditer(sent):
        value = float(m.group("val"))
        if not (0.0 <= value <= 100.0):
            continue
        if "\u00b1" in sent[max(0, m.start() - 3):m.start()]:
            continue  # standard deviation, not a second measurement
        before = sent[max(0, m.start() - 260):m.start()]
        anchors = list(BA.ANCHOR_RE.finditer(before))
        if not anchors:
            continue
        a = anchors[-1]
        gap = before[a.end():]
        if re.search(r"(?i)\b(?:than|compared|versus|control|standard)\b", gap[-45:]):
            continue
        if re.search(r"(?i)\b(?:at|concentration(?:s)?\s+of)\s*$", before[-22:]):
            continue
        out.append({
            "endpoint": "inhibition_rate",
            "value": value,
            "unit": "%",
            "unit_missing": False,
            "value_low": None,
            "value_high": None,
            "value_qualifier": "",
            "activity_type": BA._anchor_type(a),
            "anchor": a.group(0),
            "match_rule": "loose_percent",
            "_pos": m.start("val"),
        })

    return out


def _resc_range_hits(sent):
    """Percent ranges with an inhibition/reduction anchor before or after;
    conservative lower bound kept as value, full span in value_low/high."""
    out = []
    rng = re.compile(r"(?P<lo>[0-9]+(?:\.[0-9]+)?)\s*(?:-|–|—|to|~)\s*(?P<hi>[0-9]+(?:\.[0-9]+)?)\s*[%％]")
    red_anchor = re.compile(
        r"(?i)(?:\b(?:inhibit|protect|curativ|inactivat|efficac|reduct|decreas|drop|decline|suppress|control|activity|antiviral))")
    for m in rng.finditer(sent):
        lo = float(m.group("lo")); hi = float(m.group("hi"))
        if not (0.0 <= lo < hi <= 100.0):
            continue
        window = sent[max(0, m.start() - 30):m.end() + 12]
        if re.search(r"(?i)(?:(?:fold|times|dpi|dps|hpi|kDa|kbp)|°C)", window):
            continue
        before = sent[max(0, m.start() - 250):m.start()]
        after = sent[m.end():m.end() + 60]
        if not (red_anchor.search(before) or red_anchor.search(after)):
            continue
        if red_anchor.search(after) and re.search(r"(?i)\s*(?:fold|times)", after[:12]):
            continue
        if re.search(r"(?i)(?:at|concentration(?:s)?\s+of|dosage|dose)\s*$", before[-22:]):
            continue
        if re.search(r"(?i)(?:than|compared|versus)\s*$", before[-45:]):
            continue
        out.append({
            "endpoint": "inhibition_rate",
            "value": lo,
            "value_low": lo, "value_high": hi, "unit": "%",
            "unit_missing": False, "value_qualifier": "range",
            "activity_type": "inhibition",
            "anchor": (red_anchor.search(before) or red_anchor.search(after)).group(0)[:30],
            "match_rule": "rescue_percent_range",
            "_pos": m.start("lo"),
        })
    return out


def nearest_name(items: list[dict], pos: int) -> str | None:
    """Nearest preceding name, else nearest following name."""
    if not items:
        return None
    before = [x for x in items if x["pos"] <= pos]
    if before:
        return max(before, key=lambda x: x["pos"])["meta"]["name"]
    return min(items, key=lambda x: x["pos"])["meta"]["name"]


def _activity_rows_for_sentence(sent: str, ch: list[dict], vh: list[dict],
                                rec: dict, source_kind: str,
                                global_matcher: PhraseMatcher,
                                scope_cache: dict[str, str],
                                fallback_comp: str | None = None) -> list[dict]:
    names = list(rec["compounds"].keys())
    pairs = rec["pairs"]
    inferred = False
    contexts: list[str] = []
    seen_ctx = set()
    for h in ch:
        name = h["meta"]["name"]
        if name not in seen_ctx:
            seen_ctx.add(name)
            contexts.append(name)
    if not contexts:
        paper_codes = {compound_code(n) for n in names} - {None}
        if code_tokens(sent) and not (set(code_tokens(sent)) & paper_codes):
            # The sentence names only compounds outside this paper's list;
            # inferring a label here would credit another analogue.
            GUARDS["no_context_code"] += 1
            return []
        if len(names) == 1:
            contexts = [names[0]]
            inferred = True
        elif fallback_comp and fallback_comp in names:
            contexts = [fallback_comp]
            inferred = True
        elif vh:
            virus = vh[0]["meta"]["label"]
            cands = [n for n in names if (n, virus) in pairs]
            if len(cands) == 1:
                contexts = cands
                inferred = True
        if not contexts:
            GUARDS["no_context"] += 1
            return []

    name_set = {n.lower() for n in names}
    merged: dict[tuple, dict] = {}
    for ctx in contexts[:4]:
        for h in BA.extract(sent, ctx, name_set):
            pos = h.get("_pos", 0)
            key = (h["endpoint"], h["value"], h["unit"], h["activity_type"],
                   pos // 4)
            prev = merged.get(key)
            if prev is None or (prev["unit"] == "unitless"
                                and h["unit"] != "unitless"):
                merged[key] = h
    strict_keys = {(h["endpoint"], h["value"], h["unit"], h["activity_type"])
                   for h in merged.values()}
    for h in _loose_hits(sent):
        key4 = (h["endpoint"], h["value"], h["unit"], h["activity_type"])
        if key4 in strict_keys:
            continue
        merged[(key4, h["_pos"] // 4)] = h
    for h in _resc_range_hits(sent):
        k4 = (h["endpoint"], h["value"], h["unit"], h["activity_type"])
        if k4 in strict_keys:
            continue
        merged[(k4, h["_pos"] // 4)] = h
    hits = list(merged.values())
    if not hits:
        masked_sent = sent
        for ctx in contexts[:4]:
            masked_sent = BA._mask_compound(masked_sent, ctx)
        relaxed = _relaxed_hit(masked_sent)
        if relaxed is None:
            GUARDS["relaxed_none"] += 1
            return []
        hits = [relaxed]
    # A sentence that names several viruses the paper does not cover is a
    # virus-panel comparison, not a measurement of this paper's virus.
    if not vh:
        toks = {t.upper() for t in re.findall(r"\b[A-Z]{2,6}V\w*\b", sent)}
        if len(toks) >= 2:
            GUARDS["multivirus"] += 1
            return []
    # A unit-less duplicate of a value that another pass read with a unit is
    # the same measurement, not a second one.
    with_unit = {(h["endpoint"], h["value"]) for h in hits if h["unit"] != "unitless"}
    hits = [h for h in hits
            if h["unit"] != "unitless"
            or (h["endpoint"], h["value"]) not in with_unit]
    # "EC50 ... 2c" - the number is the start of a compound code, not a value.
    def _code_suffix(h: dict) -> bool:
        pos = h.get("_pos", 0)
        m = re.match(r"\d+(?:\.\d+)?", sent[pos:])
        if not m:
            return False
        end = pos + m.end()
        if end >= len(sent) or not sent[end].isalpha():
            return False
        # "18.4mg/mL" is a value with a unit, not the code "18.4m".
        return BA.UNIT_RE.match(sent[end:]) is None

    n_before = len(hits)
    hits = [h for h in hits if not _code_suffix(h)]
    GUARDS["code_suffix"] += n_before - len(hits)
    hits.sort(key=lambda h: h.get("_pos", 0))

    # Attribute each value to the compound code written immediately before it
    # ("Z9 (77.3%), Z13 (72.8%) ...").  A value owned by a comparison compound
    # is that compound's, not the paper compound's.
    code_positions: list[tuple[int, str]] = []
    for m in CODE_TOKEN_RE.finditer(sent):
        tok = m.group(0)
        if ENDPOINT_CODE_RE.match(tok):
            continue
        if re.fullmatch(r"(?i)(?:s|t|r|fig|table)\d{1,3}", tok):
            continue
        code_positions.append((m.start(), tok.upper()))
    paper_codes = {compound_code(n) for n in contexts} - {None}

    def _owner(pos: int) -> str | None:
        cands = [c for c in code_positions if c[0] < pos and pos - c[0] <= 45]
        return cands[-1][1] if cands else None

    if paper_codes:
        n_before = len(hits)
        hits = [h for h in hits
                if _owner(h.get("_pos", 0)) is None
                or _owner(h.get("_pos", 0)) in paper_codes]
        GUARDS["owner_dropped"] += n_before - len(hits)

    # "compounds A1, A2, A3 ... showed 64.3, 66.1 and 59.4%" - an enumeration
    # whose values are not attached to one code by position is paired by
    # ordinal (the paper compound keeps its own value), or dropped when the
    # counts disagree.
    if len(contexts) == 1:
        code = compound_code(contexts[0])
        codes = code_tokens(sent)
        if code and len(codes) >= 2 and code in codes and len(hits) > 1 and all(
                _owner(h.get("_pos", 0)) is None for h in hits):
            idx = codes.index(code)
            if len(hits) == len(codes):
                hits = [hits[codes.index(code)]]
            elif len(codes) >= 3:
                # Extra comparison values can make the counts disagree; keep
                # the value at the paper compound's ordinal in each repeated
                # block and flag the row for review.
                keep = [hits[idx + k * len(codes)]
                        for k in range(3)
                        if idx + k * len(codes) < len(hits)]
                if keep:
                    for h in keep:
                        h["match_rule"] = str(h.get("match_rule")) + "+ordinal"
                    hits = keep
                else:
                    GUARDS["ordinal_mismatch"] += len(hits)
                    return []
            elif idx < len(hits):
                hits[idx]["match_rule"] = str(hits[idx].get("match_rule")) + "+ordinal"
                hits = [hits[idx]]

    global_hits = global_matcher.find_all(sent, cap=20)
    in_sentence: list[str] = []
    for h in ch + global_hits:
        nm = h["meta"].get("name")
        if nm and nm not in in_sentence:
            in_sentence.append(nm)
    in_sentence = in_sentence[:12]

    rows = []
    for h in hits:
        pos = h.get("_pos", 0)
        if ch:
            compound = nearest_name(ch, pos)
            direct = True
        else:
            compound = contexts[0]
            direct = False
        if not compound:
            continue
        virus = None
        if vh:
            virus = max(
                [x for x in vh if x["pos"] <= pos],
                key=lambda x: x["pos"],
            )["meta"]["label"] if any(x["pos"] <= pos for x in vh) else \
                min(vh, key=lambda x: x["pos"])["meta"]["label"]
        if virus is None:
            if len(rec["viruses"]) == 1:
                virus = rec["viruses"][0]
            else:
                linked = [v for (c, v) in pairs if c == compound]
                if len(set(linked)) == 1:
                    virus = linked[0]
        if not virus:
            GUARDS["no_virus"] += 1
            continue
        if _nonviral_target(sent, pos, vh):
            GUARDS["nonviral"] += 1
            continue
        scope = scope_cache.get(virus)
        if scope is None:
            resolved, _gid = resolve_label(virus, SPECIES, ALIAS2GID, VARIANT_MAP)
            key_low = virus.lower()
            scope = "plant" if (key_low in PLANT or
                                (resolved and resolved.lower() in PLANT)) else "other"
            scope_cache[virus] = scope
        rows.append({
            "compound_name": compound,
            "compound_id": rec["compound_ids"].get(compound),
            "virus": virus,
            "virus_scope": scope,
            "endpoint": h["endpoint"],
            "value": h["value"],
            "unit": h["unit"],
            "value_low": h["value_low"],
            "value_high": h["value_high"],
            "value_qualifier": h["value_qualifier"],
            "activity_type": h["activity_type"],
            "test_concentration": BA._test_concentration(sent, pos),
            "match_rule": h["match_rule"],
            "sentence": re.sub(r"\s+", " ", sent)[:300],
            "source_kind": source_kind,
            "attribution": "direct" if direct else "inferred_label",
            "compounds_in_sentence": in_sentence,
            "pmid": rec.get("pmid") or "",
            "doi": rec.get("doi") or "",
            "evidence_class": "literature_fulltext",
            "verification": "unverified",
            "paper_key": rec["key"],
        })
        if len(rows) >= MAX_ROWS_PER_PAPER:
            break
    return rows


def seed_keys() -> set[tuple]:
    doc = load_json(SEED_ACTIVITY, {})
    out = set()
    for r in doc.get("activities") or []:
        try:
            out.add((lowkey(r.get("compound_name")), lowkey(r.get("virus")),
                     str(r.get("endpoint") or ""), round(float(r.get("value")), 4),
                     str(r.get("unit") or "").lower()))
        except (TypeError, ValueError):
            continue
    return out


def extract_all(papers: dict[str, dict], cache: dict[str, dict],
                global_matcher: PhraseMatcher, scope_cache: dict[str, str],
                seed: set[tuple], abstracts: dict[str, str]) -> tuple[list[dict], dict]:
    rows: list[dict] = []
    stats = Counter()
    by_source_rows: Counter = Counter()
    seen_paper: dict[tuple, int] = {}
    stats["seed_overlap"] = 0
    stats["duplicates_collapsed"] = 0
    for key in sorted(cache):
        rec = cache[key]
        pmeta = papers.get(key)
        if not pmeta or not rec.get("text"):
            continue
        if not pmeta["compounds"]:
            continue
        text = normalize_text(rec["text"])
        source_kind = rec.get("source_kind") or "none"
        if source_kind in ("local_fulltext", "epmc_fulltext"):
            # PMC body files and some PDFs omit the abstract; prepend it when
            # it is not already part of the text.
            abstract = abstracts.get(key) or abstracts.get(
                "d:" + (rec.get("doi") or "").lower(), "")
            if abstract and abstract[:60].lower() not in text.lower():
                text = normalize_text(abstract + "\n" + text)
        sentences = split_sentences(text)
        stats["sentences_scanned"] += len(sentences)
        if not sentences:
            continue
        cmatcher = PhraseMatcher()
        for name in pmeta["compounds"]:
            for surface in compound_surfaces(name):
                cmatcher.add(surface, {"name": name, "key": name},
                             allow_short_code=True)
        vmatcher = PhraseMatcher()
        seen_virus = set()
        for label in pmeta["viruses"]:
            if label in seen_virus:
                continue
            seen_virus.add(label)
            resolved, gid = resolve_label(label, SPECIES, ALIAS2GID, VARIANT_MAP)
            surfaces = {label}
            if gid is not None:
                surfaces.update(SPECIES.groups[gid]["names"])
                surfaces.update(ALIAS_BY_GID.get(gid, ()))
                for nm in list(surfaces):
                    for var in acronym_variants(nm):
                        if gid in VARIANT_MAP.get(var, ()):
                            surfaces.add(var)

            def _prio(s: str) -> tuple[int, int]:
                low = s.lower()
                if low == label.lower():
                    return (0, len(s))
                if " " not in low:
                    return (1, len(s))
                return (2, len(s))

            for surface in sorted(surfaces, key=_prio)[:60]:
                vmatcher.add(surface, {"label": label, "key": label})
        paper_rows = 0
        fallback_comp = None
        fallback_age = 99
        for sent in sentences:
            ch = cmatcher.find_all(sent)
            vh = vmatcher.find_all(sent)
            prev_fallback = fallback_comp if fallback_age <= 3 else None
            names_here = {h["meta"]["name"] for h in ch}
            if len(names_here) == 1:
                fallback_comp = next(iter(names_here))
                fallback_age = 0
            elif names_here:
                fallback_comp = None
                fallback_age = 99
            else:
                fallback_age += 1
            if not ch and not vh:
                continue
            stats["sentences_matched"] += 1
            if not ACTIVITY_HINT.search(sent):
                continue
            if len(re.findall(r"\d", sent)) > MAX_SENT_DIGITS:
                continue
            if len(REF_HINT.findall(sent)) >= 4:
                continue
            hits = _activity_rows_for_sentence(
                sent, ch, vh, pmeta, source_kind, global_matcher, scope_cache,
                prev_fallback)
            if not hits:
                continue
            stats["sentences_hit"] += 1
            for row in hits:
                skey = (lowkey(row["compound_name"]), lowkey(row["virus"]),
                        row["endpoint"], round(float(row["value"]), 4),
                        str(row["unit"]).lower())
                if skey in seed:
                    stats["seed_overlap"] += 1
                    continue
                dkey = skey + (row["pmid"],)
                prev = seen_paper.get(dkey)
                if prev is not None:
                    stats["duplicates_collapsed"] += 1
                    if (rows[prev]["attribution"] != "direct"
                            and row["attribution"] == "direct"):
                        rows[prev] = row
                    continue
                seen_paper[dkey] = len(rows)
                rows.append(row)
                paper_rows += 1
                by_source_rows[source_kind] += 1
                if paper_rows >= MAX_ROWS_PER_PAPER:
                    break
            if paper_rows >= MAX_ROWS_PER_PAPER:
                break
    for i, row in enumerate(rows, 1):
        row["activity_id"] = f"PVDB-AF{i:05d}"
    stats["by_source_kind_rows"] = dict(by_source_rows)
    return rows, dict(stats)


# --------------------------------------------------------------------------- #
# Output
# --------------------------------------------------------------------------- #
REVIEW_FIELDS = [
    "activity_id", "compound_name", "compound_id", "virus", "virus_scope",
    "endpoint", "value", "unit", "value_low", "value_high", "value_qualifier",
    "test_concentration", "activity_type", "match_rule", "attribution",
    "source_kind", "pmid", "doi", "compounds_in_sentence", "sentence",
]


def write_outputs(rows: list[dict], papers: dict[str, dict],
                  cache: dict[str, dict], stats: dict) -> dict:
    by_kind = Counter(rec.get("source_kind") or "none" for rec in cache.values())
    with_text = sum(1 for rec in cache.values() if rec.get("text"))
    by_endpoint = Counter(r["endpoint"] for r in rows)
    doc = {
        "generated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "corpus": {
            "papers_total": len(cache),
            "papers_with_text": with_text,
            "by_source_kind": dict(sorted(by_kind.items())),
        },
        "stats": {
            "sentences_scanned": stats.get("sentences_scanned", 0),
            "sentences_matched": stats.get("sentences_matched", 0),
            "sentences_hit": stats.get("sentences_hit", 0),
            "activity_rows": len(rows),
            "unique_compounds": len({r["compound_name"] for r in rows}),
            "unique_viruses": len({r["virus"] for r in rows}),
            "by_endpoint": dict(sorted(by_endpoint.items())),
            "plant_rows": sum(1 for r in rows if r["virus_scope"] == "plant"),
            "rows_direct": sum(1 for r in rows if r["attribution"] == "direct"),
            "rows_inferred_label": sum(
                1 for r in rows if r["attribution"] == "inferred_label"),
            "seed_overlap": stats.get("seed_overlap", 0),
            "duplicates_collapsed": stats.get("duplicates_collapsed", 0),
            "rows_by_source_kind": stats.get("by_source_kind_rows", {}),
            "guard_counts": dict(sorted(GUARDS.items())),
        },
        "rows": rows,
    }
    text = json.dumps(doc, ensure_ascii=False, indent=1, sort_keys=True)
    atomic_write(OUT_PATH, text + "\n")
    atomic_write(OUT_COPY, text + "\n")

    sio = io.StringIO()
    w = csv.DictWriter(sio, delimiter="\t", fieldnames=REVIEW_FIELDS,
                       lineterminator="\n", extrasaction="ignore")
    w.writeheader()
    for row in rows[:TSV_ROWS]:
        out = dict(row)
        out["compounds_in_sentence"] = "; ".join(row.get("compounds_in_sentence") or [])
        w.writerow(out)
    atomic_write(TSV_PATH, sio.getvalue())
    return doc


# --------------------------------------------------------------------------- #
# Globals filled in main (matchers share the species maps)
# --------------------------------------------------------------------------- #
SPECIES: SpeciesMap = SpeciesMap()
ALIAS_MULTI: dict[str, set[int]] = {}
ALIAS2GID: dict[str, int] = {}
ALIAS_BY_GID: dict[int, set[str]] = {}
VARIANT_MAP: dict[str, set[int]] = {}
PLANT: set[str] = set()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--limit", type=int, default=0,
                    help="only the first N papers (pilot)")
    ap.add_argument("--no-network", action="store_true",
                    help="local full text + corpus abstracts only")
    ap.add_argument("--extract-only", action="store_true",
                    help="skip acquisition, extract from the cache")
    ap.add_argument("--rebuild", action="store_true",
                    help="discard the cache and re-acquire")
    ap.add_argument("--refresh-local", action="store_true",
                    help="re-read local full texts (all local sources combined)")
    ap.add_argument("--upgrade-abstracts", action="store_true",
                    help="retry abstract-only papers for free EPMC full text")
    ap.add_argument("--show", type=int, default=8, help="samples to print")
    args = ap.parse_args(argv)
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

    global SPECIES, ALIAS_MULTI, ALIAS2GID, ALIAS_BY_GID, VARIANT_MAP, PLANT
    papers, _ids = load_papers()
    SPECIES = load_species(FULL_INFO)
    ALIAS_MULTI = load_alias_multi(VIRUS_ALIASES, SPECIES)
    ALIAS2GID = {alias: next(iter(gids)) for alias, gids in ALIAS_MULTI.items()
                 if len(gids) == 1}
    ALIAS_BY_GID = defaultdict(set)
    for alias, gids in ALIAS_MULTI.items():
        for gid in gids:
            ALIAS_BY_GID[gid].add(alias)
    VARIANT_MAP = build_variant_map(SPECIES)
    PLANT = plant_names()
    print(f"papers={len(papers)} species_groups={len(SPECIES.groups)} "
          f"aliases={len(ALIAS_MULTI)} single={len(ALIAS2GID)} "
          f"plant_names={len(PLANT)}", flush=True)

    cache = load_cache()
    print(f"cache={len(cache)}", flush=True)
    abstracts = build_abstract_index()
    if not args.extract_only:
        pmid2pmc, doi2pdf, _ = build_local_maps()
        print(f"local maps: pmid->pmcid={len(pmid2pmc)} doi->pdf={len(doi2pdf)} "
              f"abstracts={len(abstracts)}", flush=True)
        acquire(papers, cache, args, pmid2pmc, doi2pdf, abstracts)
        cache = load_cache()

    anti = load_json(ANTIVIRALS, {})
    global_matcher = PhraseMatcher()
    for c in anti.get("compounds") or []:
        name = str(c.get("name") or "").strip()
        if name:
            global_matcher.add(name, {"name": name, "key": name})

    seed = seed_keys()
    print(f"seed_rows={len(seed)}", flush=True)
    rows, stats = extract_all(papers, cache, global_matcher, {}, seed, abstracts)
    doc = write_outputs(rows, papers, cache, stats)

    print(json.dumps(doc["corpus"], ensure_ascii=False))
    print(json.dumps(doc["stats"], ensure_ascii=False))
    if args.show:
        print(f"samples (first {args.show}):")
        for r in rows[:args.show]:
            sent = re.sub(r"\s+", " ", r["sentence"])
            print(f"  {r['activity_id']} {r['compound_name']} | {r['virus']} | "
                  f"{r['endpoint']}={r['value']} {r['unit']} "
                  f"[{r['activity_type']}, tc={r['test_concentration']}, "
                  f"{r['attribution']}, {r['source_kind']}] {sent[:120]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
