#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Harvest compound x virus co-occurrence research from the platform corpus.

Scans the whole literature set and deduplicates it:
  src/knowledge/literature_tracker/web/data/<year>.json   annual, AI-annotated
  src/knowledge/literature_tracker/web/data/data.json     curated selection (same schema)
  src/knowledge/literature_tracker/data/papers.json       master store (33k, streamed)
  src/knowledge/literature_tracker/web/data/trend_milestones.json  title-only supplement
Duplicates are keyed on pmid (fallback doi, then title+year); the richest
version wins and missing title/abstract are merged in.

For every unique paper that mentions at least one antiviral compound *and* at
least one plant virus it records:

  * the compounds (PVDB-C id / PubChem CID) and viruses (species, matching
    source) that co-occur,
  * activity extractions from src/tools/chemistry/build_activity.py (reused, not
    re-implemented), restricted to sentences that mention a matched entity,
  * the sentence that contains each name (match evidence).

Name matching is phrase-indexed (first alnum token -> compiled regex), so the
whole corpus is scanned in one fast pass.  Compound names shorter than three
characters are skipped and "compound 5"-style codes use an exact pattern, as
required by the antivirals.json naming conventions.  The mined compound list
also contains non-compound entries ("Protein", "Coat protein", "Compounds 1
and 6", host genes, bacteria); those are dropped by the quality gate above so
the layer stays chemical.  Virus abbreviation aliases are gated as well: the
shared index maps human/veterinary acronyms onto plant homonyms ("HSV" ->
Hibiscus soymovirus), so blocked acronyms and abbreviation hits whose abstract
is about a non-plant virus are ignored.

Outputs
-------
data/site/compound_literature.json           published layer
src/tools/chemistry/data/compound_literature.json   working copy
src/tools/chemistry/data/compound_literature_top.tsv  top-200 compound x paper audit

Usage
-----
    C:/Python312/python.exe -I src/tools/chemistry/harvest_compound_papers.py
"""
from __future__ import annotations

import bisect
import importlib.util
import json
import os
import re
import sys
import time
import unicodedata
from collections import Counter, defaultdict

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".."))
LIT_DIR = os.path.join(ROOT, "src/knowledge/literature_tracker", "web", "data")
DATA_JSON = os.path.join(LIT_DIR, "data.json")
PAPERS_JSON = os.path.join(ROOT, "src/knowledge/literature_tracker", "data", "papers.json")
TREND_JSON = os.path.join(LIT_DIR, "trend_milestones.json")
ANTIVIRALS = os.path.join(ROOT, "data", "site", "antivirals.json")
COMPOUND_INDEX = os.path.join(ROOT, "data", "site", "compound_index.json")
VIRUS_ALIASES = os.path.join(ROOT, "data", "site", "virus_aliases.json")
FULL_INFO = os.path.join(ROOT, "data", "site", "Plant_Virus_Full.Info.tsv")
BUILD_ACTIVITY = os.path.join(ROOT, "src/tools/chemistry", "build_activity.py")

OUT_JSON = os.path.join(ROOT, "data", "site", "compound_literature.json")
OUT_COPY = os.path.join(ROOT, "src/tools/chemistry", "data", "compound_literature.json")
OUT_TSV = os.path.join(ROOT, "src/tools/chemistry", "data", "compound_literature_top.tsv")

YEAR_FILE_RE = re.compile(r"^(\d{4})\.json$")
TOKEN_RE = re.compile(r"[0-9a-z]+")
SENT_RE = re.compile(r"(?<=[.!?])\s+|\u3002|\uff01|\uff1f")
EVIDENCE_CHARS = 200
BOUND_L = r"(?<![0-9a-z])"
BOUND_R = r"(?![0-9a-z])"

# --------------------------------------------------------------------------- #
# Compound-name quality gate
# --------------------------------------------------------------------------- #
# data/site/antivirals.json is a mined list: besides real compounds it carries
# extraction artefacts ("Protein", "Acid", "Coat protein", "Compounds 1 and 6",
# host genes, bacteria, nanomaterials).  Matching those turns the layer into
# noise (the top "compound" by paper count becomes the word "Protein"), so the
# gate below drops non-compound entities while keeping every specific molecule,
# including code names such as "Compound 5".
GENERIC_TERMS = {
    "protein", "proteins", "virus", "viruses", "viral infection", "acid", "acids",
    "compound", "compounds", "peptide", "peptides", "inhibitor", "inhibitors",
    "target compounds", "synthesized compounds", "coat protein", "rna interference",
    "sirnas", "sirna", "dsrna", "dsrnas", "hairpin rna", "satellite rna",
    "reactive oxygen species", "actin", "actin network", "auxin", "ethylene",
    "glucose", "phenol", "copper", "sulfur", "edta", "detergent", "ultraviolet",
    "heat stress", "endophyte infection", "plant resistance genes",
    "small molecule inhibitors", "autophagy inhibitor", "caspase inhibitor",
    "proteasome inhibitor", "26s proteasome inhibitors", "tubulin inhibitors",
    "actin inhibitors", "peptidase inhibitor", "allosteric inhibitors of hsp70s",
    "109 potential inhibitors", "a different set of inhibitors", "phosphorylation",
    "flavonoids", "fatty acids", "exogenous sa", "nanobody", "dorsal", "bip",
    "groel", "amir", "amirnas", "satrnas", "artificial mirna",
    "amirna technology", "rnai-mediated antiviral immunity", "ribonucleases",
    "cyclophilins", "single-chain variable fragment", "phosphoprotein p",
    "pectin methylesterase", "gamma irradiation", "low-dose gamma irradiation",
    "cold atmospheric plasma", "bleach", "phytoalexins", "carbon quantum dots",
    "cqds", "carbon nanotubes", "c60 fullerenes", "deltasatellites",
    "kappa/beta-carrageenan", "phenanthroindolizidine alkaloids",
}
# Gene / host-factor / antimicrobial-protein names that are not small molecules.
NON_COMPOUND_TERMS = {
    "rep", "vpg", "map", "rca", "pap", "psp", "p19", "p25", "p20", "p23", "p28",
    "p38", "p61", "p65", "p0 protein", "p1 protein", "p1/hc-pro polyprotein",
    "c4 protein", "v2 protein", "ns3 protein", "ago1", "ago2", "ago3", "ago4",
    "ago5", "ago10", "dcl2", "dcl3", "dcl4", "drb2", "drb4", "rdr6", "npr1",
    "nbr1", "atg6", "atg8f", "hcpro", "hc-pro", "tm-22", "sw-5b", "pvr2", "pvr4",
    "rsv4", "ryhc", "rz2", "eif4e", "eif4g", "eif4e alleles", "eif4e variants",
    "hsp90", "snrk1", "nbago1", "nbago5", "ncbp", "pr-5", "cop1", "hrd1",
    "nbhrd1", "g3bp", "sumo3", "ntrdr1", "psbp", "cat1", "cat3", "act1p",
    "mir398", "mir162", "mir172", "thanatin", "concanavalin a", "dianthin",
    "alpha-momorcharin", "griffithsin", "lentinan", "pvy-ros1", "tumv-gfp",
    "wuschel", "capr1", "hakai", "src7", "rgs-cam", "hpa1", "pep1", "wolbachia",
    "coilin", "systemin", "pvx p25", "ryhc", "rh20", "bas", "dscp", "mesa",
}
HOST_TOKEN_EXCEPTIONS = {"cos"}  # chitosan oligosaccharide, also a host-string token
ENTITY_ANY_RE = re.compile(
    r"\b(?:extract|extracts|filtrate|strain|isolate|spp?\.|nanoparticle|"
    r"nanoparticles|nanocomposite|nanotubes?|nanotube|quantum dots?|fullerenes?|"
    r"nps|ncs|antibody|gene|genes|protein|proteins|proteinase|enzyme|pathway|"
    r"interference|dsrna|dsrnas|sirna|sirnas|hairpin|vector|vectors|transgenic|"
    r"knockdown|silencing|suppressor|polyprotein|microbiota|metabolites?|bacteria|"
    r"bacterium|species|crispr|agrobacterium|bacillus|pseudomonas|streptomyces|"
    r"serratia|rhizobium|trichoderma|spiroplasma|pseudozyma|parabacteroides|"
    r"dyella|fictibacillus|phoma|beauveria|verticillium|spinacia|ganoderma|"
    r"celosia)\b",
    re.I,
)
ENZYME_SUFFIX_RE = re.compile(r"(?:\([^)]*\))?\s*[a-z]{2,}(?:ase)$", re.I)
ENTITY_SUFFIX_RE = re.compile(
    r"(?:\([^)]*\))?\s*(?:protein|proteins|proteinase|gene|genes|enzyme|factor|"
    r"receptor|antibody|pathway|infection|stress|resistance|interference|"
    r"nanoparticles?|extracts?|filtrate|isolate|strain|species|vectors?|plants?|"
    r"leaves|leaf|roots?|seeds?|tissue|cells?|suppressor|polyprotein|protease|"
    r"polymerase|peptidase|oxidase|dismutase|catalase|peroxidase|chitinase|"
    r"glucanase|kinase|phosphatase|synthase|ligase|hydrolase|transferase|"
    r"reductase|dehydrogenase|isomerase|nuclease|actin|tubulin|myosin|lectins?|"
    r"defensin|ribosome|proteasome|chaperone|network)$",
    re.I,
)
SINGLE_CODE_RE = re.compile(r"compound\s+[a-z0-9]{1,3}")
EIF_RE = re.compile(r"^eif(?:\(|$|4)")
SOURCE_PRIORITY = {"species_ncbi": 0, "species_ictv": 1, "alias": 2}
# The shared alias index is plant-focused, but a plant species can own an
# acronym that means a human/veterinary virus in a general corpus
# ("HSV" -> Hibiscus soymovirus, "NDV" -> Narcissus degeneration virus).
# These are never used as virus abbreviations for the layer.
NON_PLANT_ABBREVIATIONS = {
    "hsv", "hiv", "hbv", "hcv", "hpv", "ebv", "vzv", "hcmv", "ndv", "prrsv",
    "pcv1", "pcv2", "pcv3", "fcv", "emcv", "sars", "covid", "denv", "zikv",
    "ev71", "cva16", "vsv", "lcmv", "jcv", "bkv", "siv", "fiv", "felv",
    "bvdv", "asfv", "csfv", "fmdv", "tgev", "pedv", "ibdv", "aiv", "avs",
}
# A hit that is only an abbreviation is also dropped when the abstract is
# plainly about a non-plant virus; the master corpus contains human and
# veterinary papers that the annual plant-virus files never did.
ANIMAL_CONTEXT_RE = re.compile(
    r"\b(?:herpes|simplex|cytomegalovirus|rotavirus|enterovirus|coxsackie|"
    r"adenovirus|respiratory syncytial|influenza|hepatitis|immunodeficiency|"
    r"papillomavirus|newcastle|porcine|swine|feline|canine|avian|murine|"
    r"mouse|mice|zika|dengue|ebola|coronavirus|prrs|circovirus|"
    r"calicivirus|encephalomyocarditis|rhesus|vaccinia)\b",
    re.I,
)


def compound_name_ok(name: str, species: "SpeciesMap", alias2gid: dict,
                     alias_keys: set[str]) -> tuple[bool, str]:
    """(allowed, reason-when-dropped) for one antivirals.json name."""
    low = lowkey(name)
    if not low:
        return False, "empty"
    if low in GENERIC_TERMS:
        return False, "generic"
    if low in NON_COMPOUND_TERMS or EIF_RE.search(low):
        return False, "non_compound_symbol"
    if ", " in low:
        return False, "list_phrase"
    if re.match(r"^compounds?\b", low) and not SINGLE_CODE_RE.fullmatch(low):
        return False, "list_phrase"
    if ENTITY_ANY_RE.search(low):
        return False, "entity"
    core = re.sub(r"\s*\([^)]*\)\s*$", "", low).strip()
    if ENTITY_SUFFIX_RE.search(core) or ENZYME_SUFFIX_RE.search(core):
        return False, "entity"
    if resolve_virus(name, species, alias2gid):
        return False, "virus_name"
    if vnorm(name) in alias_keys:
        return False, "virus_name"
    if (" " not in low and low.isalpha() and low in species.host_tokens
            and low not in HOST_TOKEN_EXCEPTIONS):
        return False, "host_species"
    return True, ""



# --------------------------------------------------------------------------- #
# Small helpers
# --------------------------------------------------------------------------- #
def _as_text(v) -> str:
    return v if isinstance(v, str) else ""


def _atomic_write(path: str, text: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="") as fh:
        fh.write(text)
    os.replace(tmp, path)


def _atomic_write_json(path: str, obj) -> None:
    _atomic_write(path, json.dumps(obj, ensure_ascii=False, indent=1) + "\n")


def vnorm(name: str) -> str:
    """Case/punctuation-insensitive key, same shape as virus_names.norm()."""
    s = unicodedata.normalize("NFKD", str(name or ""))
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = s.casefold()
    s = re.sub(r"[^0-9a-z\u4e00-\u9fff]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def lowkey(name: str) -> str:
    return re.sub(r"\s+", " ", str(name or "").strip().lower())


def _phrase_regex(low: str) -> str:
    """Word-bounded phrase; internal whitespace runs match any whitespace."""
    toks = [t for t in low.split() if t]
    body = r"\s+".join(re.escape(t) for t in toks)
    return BOUND_L + body + BOUND_R


def _index_key(low: str) -> str:
    """First alnum run (len >= 2 when possible) used as the lookup bucket."""
    runs = TOKEN_RE.findall(low)
    for run in runs:
        if len(run) >= 2:
            return run
    return runs[0] if runs else ""


def split_sentences(raw: str) -> tuple[list[str], list[int]]:
    """Sentence list plus the start offset of each sentence in *raw*."""
    starts = [0]
    for m in SENT_RE.finditer(raw):
        if m.end() < len(raw):
            starts.append(m.end())
    starts = sorted(set(starts))
    bounds = starts[1:] + [len(raw)]
    sentences = [raw[a:b] for a, b in zip(starts, bounds)]
    return sentences, starts


def _sentence_at(sentences: list[str], starts: list[int], pos: int) -> str:
    """Sentence holding *pos*, trimmed to EVIDENCE_CHARS around the match."""
    i = bisect.bisect_right(starts, pos) - 1
    if not (0 <= i < len(sentences)):
        return ""
    sent = sentences[i]
    if len(sent) <= EVIDENCE_CHARS:
        return sent.strip()
    offset = max(0, pos - starts[i])
    start = max(0, min(offset - 60, len(sent) - EVIDENCE_CHARS))
    return sent[start:start + EVIDENCE_CHARS].strip()


# --------------------------------------------------------------------------- #
# Activity extractor (reuse src/tools/chemistry/build_activity.py)
# --------------------------------------------------------------------------- #
def load_activity_module():
    spec = importlib.util.spec_from_file_location("pv_build_activity", BUILD_ACTIVITY)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {BUILD_ACTIVITY}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    if not hasattr(mod, "extract"):
        raise RuntimeError("build_activity.extract missing")
    return mod


# --------------------------------------------------------------------------- #
# Compounds
# --------------------------------------------------------------------------- #
def load_compounds(species: "SpeciesMap", alias2gid: dict,
                   alias_keys: set[str]) -> tuple[list[dict], dict]:
    """Name + PVDB-C id + PubChem CID after the non-compound gate."""
    with open(COMPOUND_INDEX, encoding="utf-8") as fh:
        idx = json.load(fh)
    rows = idx.get("compounds") if isinstance(idx, dict) else idx
    raw, seen = [], set()
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        name = str(row.get("name") or "").strip()
        key = lowkey(name)
        if not name or not key or key in seen:
            continue
        seen.add(key)
        raw.append(
            {
                "name": name,
                "compound_id": row.get("compound_id") or None,
                "pubchem_cid": row.get("pubchem_cid") or None,
                "chembl_id": row.get("chembl_id") or None,
            }
        )
    # Names only present in antivirals.json (defensive: sets currently match).
    with open(ANTIVIRALS, encoding="utf-8") as fh:
        av = json.load(fh)
    for row in av.get("compounds") or []:
        if not isinstance(row, dict):
            continue
        name = str(row.get("name") or "").strip()
        key = lowkey(name)
        if not name or not key or key in seen:
            continue
        seen.add(key)
        raw.append({"name": name, "compound_id": None, "pubchem_cid": None,
                    "chembl_id": None})

    kept, dropped = [], []
    for entry in raw:
        allowed, reason = compound_name_ok(entry["name"], species, alias2gid,
                                           alias_keys)
        if allowed and len(lowkey(entry["name"])) >= 3:
            kept.append(entry)
        else:
            dropped.append(reason or "too_short")
    kept.sort(key=lambda r: r["name"].lower())
    filter_stats = {
        "names_input": len(raw),
        "names_used": len(kept),
        "names_filtered": len(dropped),
        "filter_reasons": dict(sorted(Counter(dropped).items())),
    }
    return kept, filter_stats


def build_compound_index(compounds: list[dict]):
    """Phrase bucket: first alnum run -> [(compiled regex, entry)]."""
    index: dict[str, list] = defaultdict(list)
    patterns = {}
    for entry in compounds:
        low = lowkey(entry["name"])
        if len(low) < 3 or not TOKEN_RE.search(low):
            continue
        key = low
        if key in patterns:
            continue  # identical normalized name already covered
        rx = re.compile(_phrase_regex(low))
        patterns[key] = rx
        entry = dict(entry, key=key)
        index[_index_key(low)].append((rx, entry))
    n_patterns = len(patterns)
    return index, n_patterns, patterns


# --------------------------------------------------------------------------- #
# Viruses
# --------------------------------------------------------------------------- #
class SpeciesMap(object):
    """Species groups built from Plant_Virus_Full.Info.tsv (ICTV + NCBI names)."""

    def __init__(self):
        self.name2group: dict[str, int] = {}
        self.group_name: dict[int, str] = {}
        self.groups: dict[int, dict] = {}
        self.host_tokens: set[str] = set()

    def resolved(self, raw: str) -> str:
        key = lowkey(raw)
        gid = self.name2group.get(key)
        if gid is None:
            gid = self.name2group.get(vnorm(raw))
        return self.group_name.get(gid, "") if gid is not None else ""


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

    with open(path, encoding="utf-8", errors="ignore") as fh:
        header = fh.readline().rstrip("\n").split("\t")
        try:
            i_ictv = header.index("Species_ICTV")
            i_ncbi = header.index("Species_NCBI")
        except ValueError:
            return SpeciesMap()
        i_host = header.index("Host") if "Host" in header else None
        host_tokens: set[str] = set()
        for line in fh:
            parts = line.rstrip("\n").split("\t")
            a = parts[i_ictv].strip() if i_ictv < len(parts) else ""
            b = parts[i_ncbi].strip() if i_ncbi < len(parts) else ""
            if i_host is not None and i_host < len(parts):
                for tok in re.findall(r"[A-Za-z]{3,}", parts[i_host].lower()):
                    host_tokens.add(tok)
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
    sm.host_tokens = host_tokens
    for names in groups.values():
        # Display prefers the common/NCBI spelling, as data/site/antivirals.json does.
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


def _alias_usable(key: str) -> str | None:
    """Classify an alias key ('abbr' / 'name') or reject it.

    The shared alias index also carries mined word fragments ("bean",
    "cotton", "beta", "taiwan") that resolve to one species; matching those as
    viruses is wrong.  A virus/viroid abbreviation always carries the V of
    "virus"/"viroid", so single-token aliases must contain one.
    """
    if not key or any(ord(c) > 127 for c in key):
        return None
    if " " in key:
        if len(key) >= 8 and ("virus" in key or "viroid" in key or "satellite" in key):
            return "name"
        return None
    if len(key) < 3 or len(key) > 8:
        return None
    if "v" in key and re.fullmatch(r"[a-z]{2,6}\d{0,2}", key):
        return "abbr"
    return None


def load_alias_index(path: str, species: SpeciesMap):
    """alias key -> species gid, only where the alias is unambiguous.

    Returns (usable alias map, every key that resolves to exactly one species).
    The second set is used to keep virus abbreviations out of the compound
    name list even when the abbreviation itself is blocked from matching.
    """
    try:
        with open(path, encoding="utf-8") as fh:
            doc = json.load(fh)
    except (OSError, ValueError):
        return {}, set()
    canon = doc.get("canon") or []
    alias = doc.get("alias") or {}
    resolved: list[tuple[str, int]] = []
    for key, val in alias.items():
        key = str(key)
        ids = (val,) if isinstance(val, int) else tuple(val or ())
        gids = set()
        for i in ids:
            if isinstance(i, int) and 0 <= i < len(canon):
                gid = species.name2group.get(lowkey(canon[i]))
                if gid is not None:
                    gids.add(gid)
        if len(gids) == 1:
            resolved.append((key, gids.pop()))

    out: dict[str, int] = {}
    for key, gid in resolved:
        cls = _alias_usable(key)
        if cls is None:
            continue
        if cls == "abbr" and key in NON_PLANT_ABBREVIATIONS:
            continue
        out[key] = gid
    return out, {key for key, _gid in resolved}


def build_virus_index(species: SpeciesMap, alias2gid: dict[str, int]):
    """Phrase bucket over species spellings + unambiguous aliases."""
    index: dict[str, list] = defaultdict(list)
    seen_patterns: set[str] = set()
    species_hits = 0
    alias_hits = 0

    def add(low: str, display: str, source: str, matched: str) -> None:
        if not low or len(low) < 3 or low in seen_patterns:
            return
        seen_patterns.add(low)
        entry = {"name": display, "source": source, "matched": matched,
                 "key": display}
        index[_index_key(low)].append((re.compile(_phrase_regex(low)), entry))

    for gid, info in species.groups.items():
        display = info["name"]
        for name in info["names"]:
            src = "species_ncbi" if lowkey(name) == lowkey(display) else "species_ictv"
            add(name, display, src, name)
            species_hits += 1
    for alias, gid in alias2gid.items():
        display = species.group_name.get(gid, "")
        if display:
            add(alias, display, "alias", alias)
            alias_hits += 1
    return index, species_hits, alias_hits, len(seen_patterns)


def resolve_virus(raw: str, species: SpeciesMap, alias2gid: dict[str, int]) -> str:
    """Free-text virus label -> species display name ('' when unknown)."""
    if not raw:
        return ""
    hit = species.resolved(raw)
    if hit:
        return hit
    key = vnorm(raw)
    gid = alias2gid.get(key)
    if gid is not None:
        return species.group_name.get(gid, "")
    return ""


# --------------------------------------------------------------------------- #
# Matching one document
# --------------------------------------------------------------------------- #
def match_index(low: str, tokens: set[str], index: dict) -> list[tuple[dict, int, str]]:
    """All distinct entries that match; duplicates resolved deterministically.

    A species may match through its NCBI name, its ICTV name and an alias
    abbreviation; the preferred source (full NCBI name first) is kept so the
    output does not depend on set iteration order.
    """
    best: dict[str, tuple] = {}
    for token in sorted(tokens):
        bucket = index.get(token)
        if not bucket:
            continue
        for rx, entry in bucket:
            m = rx.search(low)
            if m is None:
                continue
            priority = SOURCE_PRIORITY.get(entry.get("source", ""), 0)
            cur = best.get(entry["key"])
            if cur is None or (priority, m.start()) < (cur[0], cur[1]):
                best[entry["key"]] = (priority, m.start(), m.group(0), entry)
    return sorted(((v[3], v[1], v[2]) for v in best.values()),
                  key=lambda h: h[0]["name"].lower())


def run_activity(sentences: list[str], compound: str, virus_names: set[str],
                 extract, keep_terms: set[str]) -> list[dict]:
    """Activity rows from abstract sentences about one of the matched entities.

    extract() is sentence-level: without the keep_terms gate it also reports
    antibacterial/antifungal values from unrelated sentences of the same
    abstract.  keep_terms are the compound/virus spellings actually matched.
    """
    hits, seen = [], set()
    for sent in sentences:
        sent = sent.strip()
        if not sent or not re.search(r"\d", sent):
            continue
        low = sent.lower()
        if keep_terms and not any(t in low for t in keep_terms):
            continue
        for h in extract(sent, compound, virus_names):
            clean = {k: v for k, v in h.items() if not str(k).startswith("_")}
            clean["sentence"] = sent[:EVIDENCE_CHARS]
            key = (clean.get("endpoint"), clean.get("value"), clean.get("unit"),
                   clean.get("activity_type"), clean.get("sentence")[:80])
            if key in seen:
                continue
            seen.add(key)
            hits.append(clean)
    return hits


# --------------------------------------------------------------------------- #
# Corpus: annual files + data.json + master store + trend milestones
# --------------------------------------------------------------------------- #
BLOCK = 1 << 20  # streaming chunk for the 77 MB master store


def year_files() -> list[tuple[int, str]]:
    out = []
    for name in sorted(os.listdir(LIT_DIR)):
        m = YEAR_FILE_RE.match(name)
        if not m:
            continue
        path = os.path.join(LIT_DIR, name)
        if os.path.isfile(path):
            out.append((int(m.group(1)), path))
    out.sort()
    return out


def _iter_json_array(path: str, key: str | None = None):
    """Yield elements of a JSON array without loading the whole file.

    ``key`` selects a named array inside an object (``{"papers": [...]}``);
    without it the file itself must be a top-level array.  Used for the 77 MB
    master store so peak memory stays at one record plus the read buffer.
    """
    dec = json.JSONDecoder()
    with open(path, encoding="utf-8", errors="replace") as fh:
        buf = fh.read(BLOCK)
        pos = 0
        if key:
            needle = '"%s"' % key
            while True:
                kpos = buf.find(needle, pos)
                if kpos >= 0:
                    break
                if len(buf) > len(needle) + 4:
                    buf = buf[-len(needle) - 4:]
                more = fh.read(BLOCK)
                if not more:
                    return
                buf += more
            pos = kpos + len(needle)
        while True:
            i = buf.find("[", pos)
            if i >= 0:
                break
            more = fh.read(BLOCK)
            if not more:
                return
            buf += more
        i += 1
        while True:
            n = len(buf)
            while i < n and buf[i] in " \t\r\n,":
                i += 1
            if i >= n:
                more = fh.read(BLOCK)
                if not more:
                    return
                buf = buf[i:] + more
                i = 0
                continue
            if buf[i] == "]":
                return
            try:
                obj, end = dec.raw_decode(buf, i)
            except json.JSONDecodeError:
                more = fh.read(BLOCK)
                if not more:
                    raise
                buf = buf[i:] + more
                i = 0
                continue
            yield obj
            i = end
            if i > BLOCK:
                buf = buf[i:]
                i = 0


def _doi_norm(value) -> str:
    doi = str(value or "").strip().lower()
    return re.sub(r"^https?://(?:dx\.)?doi\.org/", "", doi)


def decade_label(year: int) -> str:
    if not year or year <= 0:
        return "unknown"
    return f"{year - year % 10}s"


def _year_of(item: dict, hint: int | None = None) -> int:
    for field in ("year", "pub_date"):
        m = re.match(r"\s*(\d{4})", str(item.get(field) or ""))
        if m:
            return int(m.group(1))
    return hint or 0


def _item_key(item: dict) -> str:
    pmid = re.sub(r"^pmid:\s*", "", str(item.get("pmid") or "").strip(), flags=re.I)
    if pmid:
        return "p:" + pmid
    doi = _doi_norm(item.get("doi"))
    if doi:
        return "d:" + doi
    title = lowkey(_as_text(item.get("title")))
    if title:
        return f"t:{title}|{_year_of(item)}"
    return ""


def _richness(item: dict, abstract: str) -> tuple:
    filled = 0
    for field in ("title", "abstract", "doi", "journal", "pub_date",
                  "first_author", "authors"):
        if str(item.get(field) or "").strip():
            filled += 1
    return (1 if abstract else 0, filled, len(abstract))


def load_corpus() -> tuple[list[dict], dict, dict]:
    """Union of all literature files, deduplicated by pmid/doi/title+year."""
    records: dict[str, dict] = {}
    sources = {
        "year_files": {"files": 0, "records": 0, "with_abstract": 0,
                       "kept": 0, "with_abstract_kept": 0},
        "data_json": {"files": 0, "records": 0, "with_abstract": 0,
                      "kept": 0, "with_abstract_kept": 0},
        "papers_json": {"files": 0, "records": 0, "with_abstract": 0,
                        "kept": 0, "with_abstract_kept": 0},
        "trend_milestones": {"files": 0, "records": 0, "with_abstract": 0,
                             "kept": 0, "with_abstract_kept": 0},
    }
    max_idx: dict[int, int] = {}
    skipped_non_dict = 0
    skipped_no_key = 0

    def add(item, source: str, year_hint: int | None = None,
            paper_id: str | None = None) -> None:
        nonlocal skipped_non_dict, skipped_no_key
        if not isinstance(item, dict):
            skipped_non_dict += 1
            return
        stats = sources[source]
        stats["records"] += 1
        title = _as_text(item.get("title")).strip()
        abstract = _as_text(item.get("abstract")).strip()
        if abstract:
            stats["with_abstract"] += 1
        key = _item_key(item)
        if not key:
            skipped_no_key += 1
            return
        rec = {
            "pmid": str(item.get("pmid") or "").strip(),
            "doi": str(item.get("doi") or "").strip(),
            "title": title,
            "abstract": abstract,
            "year": _year_of(item, year_hint),
            "source": source,
            "paper_id": paper_id,
            "score": _richness(item, abstract),
        }
        cur = records.get(key)
        if cur is None:
            records[key] = rec
            return
        if rec["score"] > cur["score"]:
            rec["paper_id"] = rec["paper_id"] or cur["paper_id"]
            for field in ("pmid", "doi", "title", "abstract"):
                if not rec[field] and cur[field]:
                    rec[field] = cur[field]
            records[key] = rec
        else:
            for field in ("pmid", "doi", "title", "abstract"):
                if not cur[field] and rec[field]:
                    cur[field] = rec[field]
            if not cur["paper_id"]:
                cur["paper_id"] = rec["paper_id"]

    for year, path in year_files():
        sources["year_files"]["files"] += 1
        for idx, item in enumerate(_iter_json_array(path), 1):
            max_idx[year] = idx
            add(item, "year_files", year, f"PVDB-P{year}-{idx:04d}")

    if os.path.exists(DATA_JSON):
        sources["data_json"]["files"] = 1
        for item in _iter_json_array(DATA_JSON):
            add(item, "data_json")

    if os.path.exists(PAPERS_JSON):
        sources["papers_json"]["files"] = 1
        for item in _iter_json_array(PAPERS_JSON, key="papers"):
            add(item, "papers_json")

    if os.path.exists(TREND_JSON):
        sources["trend_milestones"]["files"] = 1
        for item in _iter_json_array(TREND_JSON):
            add(item, "trend_milestones")

    # Master-only papers are numbered after the annual file positions of their
    # year, so ids of the already-published annual corpus never move.
    missing: dict[int, list[dict]] = defaultdict(list)
    for rec in records.values():
        if not rec["paper_id"]:
            missing[rec["year"]].append(rec)
    for year, recs in missing.items():
        recs.sort(key=lambda r: (r["pmid"], r["doi"].lower(), r["title"].lower()))
        start = max_idx.get(year, 0)
        for i, rec in enumerate(recs, 1):
            rec["paper_id"] = f"PVDB-P{year}-{start + i:04d}"

    for rec in records.values():
        stats = sources[rec["source"]]
        stats["kept"] += 1
        if rec["abstract"]:
            stats["with_abstract_kept"] += 1

    corpus = sorted(records.values(), key=lambda r: (r["year"], r["paper_id"]))
    counters = {"skipped_non_dict": skipped_non_dict,
                "skipped_no_key": skipped_no_key}
    return corpus, sources, counters


def scan(corpus: list[dict], compounds: list[dict], species: SpeciesMap,
         alias2gid: dict[str, int], extract, filter_stats: dict
         ) -> tuple[dict, list[dict]]:
    c_index, n_compound_patterns, _ = build_compound_index(compounds)
    v_index, n_species_patterns, n_alias_patterns, n_virus_patterns = \
        build_virus_index(species, alias2gid)

    papers, scanned, with_abstract = [], 0, 0
    compound_only = 0
    scanned_decade: Counter = Counter()
    source_matched: Counter = Counter()

    for rec in corpus:
        scanned += 1
        year = rec["year"]
        scanned_decade[decade_label(year)] += 1
        title = rec["title"]
        abstract = rec["abstract"]
        if abstract:
            with_abstract += 1
        if not title and not abstract:
            continue
        raw = (title + ". " + abstract) if title and abstract else (title or abstract)
        low = raw.lower()
        tokens = set(TOKEN_RE.findall(low))

        comp_hits = match_index(low, tokens, c_index)
        if not comp_hits:
            continue
        virus_hits = match_index(low, tokens, v_index)
        if virus_hits and ANIMAL_CONTEXT_RE.search(low):
            virus_hits = [
                h for h in virus_hits
                if not (h[0]["source"] == "alias" and " " not in h[2])
            ]
        if not virus_hits:
            compound_only += 1
            continue
        source_matched[rec["source"]] += 1

        sentences, starts = split_sentences(raw)
        compounds_out = [
            {
                "name": entry["name"],
                "compound_id": entry.get("compound_id"),
                "pubchem_cid": entry.get("pubchem_cid"),
            }
            for entry, _pos, _surface in comp_hits
        ]
        viruses_out = [
            {
                "name": entry["name"],
                "source": entry["source"],
                "matched": surface,
                "in_plant_scope": True,
            }
            for entry, _pos, surface in virus_hits
        ]

        comp_pos = min(h[1] for h in comp_hits)
        virus_pos = min(h[1] for h in virus_hits)
        compound_sentence = _sentence_at(sentences, starts, comp_pos)
        virus_sentence = _sentence_at(sentences, starts, virus_pos)

        virus_names = {v["name"].lower() for v in viruses_out}
        keep_terms = {c["name"].lower() for c in compounds_out}
        keep_terms |= virus_names
        keep_terms |= {v["matched"].lower() for v in viruses_out}
        keep_terms = {t for t in keep_terms if len(t) >= 3}
        abstract_sentences = split_sentences(abstract)[0] if abstract else []
        activity_hits = run_activity(abstract_sentences, compounds_out[0]["name"],
                                     virus_names, extract, keep_terms)

        papers.append(
            {
                "paper_id": rec["paper_id"],
                "pmid": rec["pmid"],
                "doi": rec["doi"],
                "title": title,
                "year": year,
                "compounds": compounds_out,
                "viruses": viruses_out,
                "virus_scope": "plant" if all(v["in_plant_scope"] for v in viruses_out)
                else "mixed",
                "activity_hits": activity_hits,
                "match_evidence": {
                    "compound_sentence": compound_sentence,
                    "virus_sentence": virus_sentence,
                },
            }
        )

    matchers = {
        "n_compounds_input": filter_stats["names_input"],
        "n_compounds": len(compounds),
        "n_compounds_filtered": filter_stats["names_filtered"],
        "n_compound_patterns": n_compound_patterns,
        "n_virus_species": len(species.groups),
        "n_virus_names": n_species_patterns,
        "n_virus_aliases": n_alias_patterns,
        "n_viruses": n_virus_patterns,
    }
    counters = {
        "scanned": scanned,
        "with_abstract": with_abstract,
        "compound_only": compound_only,
        "filter_stats": filter_stats,
        "by_decade_scanned": dict(scanned_decade),
        "source_matched": dict(source_matched),
    }
    return {"papers": papers, "matchers": matchers, "counters": counters}, papers


def build_stats(papers: list[dict], counters: dict, n_files: int,
                sources: dict) -> dict:
    comp_papers: Counter = Counter()
    virus_papers: Counter = Counter()
    by_decade: dict[str, dict] = defaultdict(lambda: {"scanned": 0, "matched": 0})
    with_activity = 0
    activity_total = 0
    pair_papers: Counter = Counter()

    for rec in papers:
        for c in rec["compounds"]:
            comp_papers[c["name"]] += 1
        for v in rec["viruses"]:
            virus_papers[v["name"]] += 1
        for c in rec["compounds"]:
            for v in rec["viruses"]:
                pair_papers[(c["name"].lower(), v["name"].lower())] += 1
        if rec["activity_hits"]:
            with_activity += 1
            activity_total += len(rec["activity_hits"])

    scanned_by_decade: dict[str, int] = defaultdict(int)
    for rec in papers:
        scanned_by_decade[decade_label(rec["year"])] += 1
    # scanned per decade needs the full corpus; filled in by caller via counters.
    for dec, n in counters.get("by_decade_scanned", {}).items():
        by_decade[dec]["scanned"] = n
    for dec, n in scanned_by_decade.items():
        by_decade[dec]["matched"] = n

    stats = {
        "files": n_files,
        "papers_scanned": counters["scanned"],
        "papers_matched": len(papers),
        "unique_compounds_hit": len(comp_papers),
        "unique_viruses_hit": len(virus_papers),
        "with_activity_hits": with_activity,
        "activity_hits_total": activity_total,
        "papers_compound_only": counters["compound_only"],
        "pairs_total": len(pair_papers),
        "by_decade": {k: by_decade[k] for k in sorted(by_decade)},
        "compound_name_filter": counters.get("filter_stats") or {},
        "per_source": {
            name: {
                "files": info["files"],
                "records": info["records"],
                "kept": info["kept"],
                "with_abstract_kept": info["with_abstract_kept"],
                "matched": info.get("matched", 0),
            }
            for name, info in sources.items()
        },
        "top_compounds": [
            {"compound": k, "n_papers": v}
            for k, v in sorted(comp_papers.items(), key=lambda kv: (-kv[1], kv[0]))[:10]
        ],
    }
    return stats, comp_papers, virus_papers, pair_papers


def main(argv: list[str] | None = None) -> int:
    t0 = time.time()
    if not os.path.isdir(LIT_DIR):
        print(f"missing corpus dir: {LIT_DIR}", file=sys.stderr)
        return 2

    activity = load_activity_module()
    species = load_species(FULL_INFO)
    alias2gid, alias_keys = load_alias_index(VIRUS_ALIASES, species)
    compounds, filter_stats = load_compounds(species, alias2gid, alias_keys)

    corpus, sources, load_counters = load_corpus()
    bundle, papers = scan(corpus, compounds, species, alias2gid,
                          activity.extract, filter_stats)
    counters = bundle["counters"]
    counters.update(load_counters)
    for src, n in counters["source_matched"].items():
        sources[src]["matched"] = n
    n_files = sum(info["files"] for info in sources.values())

    papers.sort(key=lambda r: (-r["year"], r["pmid"]))

    stats, comp_papers, virus_papers, pair_papers = build_stats(
        papers, counters, n_files, sources
    )

    # Known compound-virus pairs in data/site/antivirals.json.
    with open(ANTIVIRALS, encoding="utf-8") as fh:
        av = json.load(fh)
    known_pairs: set[tuple[str, str]] = set()
    for row in av.get("compounds") or []:
        if not isinstance(row, dict):
            continue
        cname = str(row.get("name") or "").strip().lower()
        for v in row.get("viruses") or []:
            if not isinstance(v, dict):
                continue
            resolved = resolve_virus(str(v.get("virus") or ""), species, alias2gid)
            if resolved:
                known_pairs.add((cname, resolved.lower()))

    new_pairs = {p: n for p, n in pair_papers.items() if p not in known_pairs}
    pair_display = {}
    for rec in papers:
        for c in rec["compounds"]:
            for v in rec["viruses"]:
                pair_display.setdefault(
                    (c["name"].lower(), v["name"].lower()), (c["name"], v["name"])
                )
    stats["known_pairs"] = len(known_pairs)
    stats["new_pairs"] = len(new_pairs)
    stats["new_pair_papers"] = sum(new_pairs.values())

    doc = {
        "generated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "corpus": {
            "path": ("src/knowledge/literature_tracker/web/data/<year>.json ∪ "
                     "src/knowledge/literature_tracker/web/data/data.json ∪ "
                     "src/knowledge/literature_tracker/data/papers.json ∪ "
                     "src/knowledge/literature_tracker/web/data/trend_milestones.json"),
            "files": n_files,
            "papers": counters["scanned"],
            "raw_records": sum(info["records"] for info in sources.values()),
            "duplicates_removed": (sum(info["records"] for info in sources.values())
                                   - counters["scanned"]),
            "with_abstract": counters["with_abstract"],
            "skipped_non_dict": counters["skipped_non_dict"],
            "skipped_no_key": counters["skipped_no_key"],
            "sources": sources,
        },
        "matchers": bundle["matchers"],
        "stats": stats,
        "papers": papers,
    }

    _atomic_write_json(OUT_JSON, doc)
    _atomic_write_json(OUT_COPY, doc)

    # Audit table: top-200 compounds by paper count.
    comp_viruses: dict[str, Counter] = defaultdict(Counter)
    for rec in papers:
        for c in rec["compounds"]:
            for v in rec["viruses"]:
                comp_viruses[c["name"]][v["name"]] += 1
    rows = sorted(comp_papers.items(), key=lambda kv: (-kv[1], kv[0]))[:200]
    lines = ["compound\tn_papers\ttop_viruses"]
    for name, n in rows:
        top = "; ".join(
            f"{v} ({k})" for v, k in comp_viruses[name].most_common(3)
        )
        clean = name.replace("\t", " ").replace("\n", " ")
        lines.append(f"{clean}\t{n}\t{top}")
    _atomic_write(OUT_TSV, "\n".join(lines) + "\n")

    elapsed = time.time() - t0
    print(json.dumps(stats, ensure_ascii=False, indent=2))
    print(f"\nmatchers: {json.dumps(bundle['matchers'], ensure_ascii=False)}")
    print(f"corpus: {json.dumps(doc['corpus'], ensure_ascii=False)}")
    print(f"wrote {OUT_JSON}")
    print(f"wrote {OUT_COPY}")
    print(f"wrote {OUT_TSV}")

    print("\ntop10 compounds by paper count")
    for i, (name, n) in enumerate(rows[:10], 1):
        print(f"  {i:2d}. {name}  {n}")

    print("\ntop10 new compound x virus pairs (not in antivirals.json)")
    for i, (pair, n) in enumerate(
            sorted(new_pairs.items(), key=lambda kv: (-kv[1], kv[0]))[:10], 1):
        cname, vname = pair_display.get(pair, pair)
        print(f"  {i:2d}. {cname} x {vname}  {n}")
    print(f"\nelapsed {elapsed:.1f}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
