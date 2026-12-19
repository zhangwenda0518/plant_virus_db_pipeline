#!/usr/bin/env python3
"""Targeted disease gap-fill for the 30 highest-priority uncovered species.

Inputs (all read-only)
----------------------
* ``src/knowledge/disease_entities/DISEASE_GAP.md`` §4 : the 30 species to fill
* ``data/site/disease_coverage.json``       : family / genus / genome / records
* ``data/site/VMR_MSL41.txt``               : species -> Virus name(s) + abbreviation
* ``src/knowledge/rag/databases/dpv_md/*.md`` : 363 md files (~346 unique DPV descriptions)
* ``src/knowledge/literature_tracker/data/papers.json`` : 33,325 title+abstract records
* ``src/knowledge/symptom_harvest/out/verified/verified.jsonl`` : optional pv_texts
* ``data/site/disease_index_curated.json``  : published layer, for de-duplication

Method
------
Every species gets literal search variants: the ICTV binomial, every VMR
``Virus name(s)`` entry, strain-stripped names, and abbreviations >= 3 chars.
Variants are matched case-insensitively on word boundaries.  A variant that is
also a name/abbreviation of another ICTV species is *ambiguous* and is never
used: e.g. "barley yellow dwarf virus" is shared by six Luteovirus species and
the DPV BYDV page itself says its isolates are now six separate viruses.

Disease names are harvested from the same sentence as the virus mention with
the naming pattern ``<name> + <disease|yellows|mosaic|ringspot|leaf curl|...>``
after masking every virus mention (so a disease name can never sit inside a
virus name).  The name then has to survive the same conservative blacklist used
by ``build_diseases.name_ok`` (bare symptom words, host-only phrases, verbs,
function words, virus taxa, abbreviations, ...).

Confidence is deliberately strict:

* ``confident``     - an explicit causal marker (caused by / causes / causal
  agent / induces / results in / responsible for / incited by) sits *between*
  the disease mention and the virus mention, in the same clause, with no other
  virus name, negation or contrast word in between;
* ``needs_review``  - "associated with" or plain same-sentence co-occurrence,
  or the evidence comes from a paper title.

Outputs
-------
``data/site/disease_gapfill.json``
``src/knowledge/disease_entities/data/disease_gapfill.json`` (copy)
``src/knowledge/disease_entities/data/gapfill_review.tsv``
``src/knowledge/disease_entities/GAPFILL.md``

Usage
-----
    python src/knowledge/disease_entities/gapfill_diseases.py            # write everything
    python src/knowledge/disease_entities/gapfill_diseases.py --report   # print only
"""
from __future__ import annotations

import argparse
import collections
import csv
import datetime as _dt
import importlib.util
import io
import json
import os
import re
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parent.parent.parent

GAP_DOC = "src/knowledge/disease_entities/DISEASE_GAP.md"
COVERAGE = "data/site/disease_coverage.json"
VMR = "data/site/VMR_MSL41.txt"
DPV_DIR = "src/knowledge/rag/databases/dpv_md"
PAPERS = "src/knowledge/literature_tracker/data/papers.json"
PVTEXTS = "src/knowledge/symptom_harvest/out/verified/verified.jsonl"
CURATED = "data/site/disease_index_curated.json"

OUT_DOCS = "data/site/disease_gapfill.json"
OUT_COPY = "src/knowledge/disease_entities/data/disease_gapfill.json"
OUT_TSV = "src/knowledge/disease_entities/data/gapfill_review.tsv"
OUT_MD = "src/knowledge/disease_entities/GAPFILL.md"

TARGET_N = 30


# --------------------------------------------------------------------------
# reuse the audited disease-name blacklist from build_diseases.py
# --------------------------------------------------------------------------

def _load_build_diseases():
    path = HERE / "build_diseases.py"
    spec = importlib.util.spec_from_file_location("pvdb_build_diseases", path)
    if spec is None or spec.loader is None:  # pragma: no cover - defensive
        raise ImportError(f"cannot load {path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


bd = _load_build_diseases()

# Extra phrases from AUDIT.md §4.5 / README that must stay out of the index.
EXTRA_GENERIC = {
    "clump", "leaf roll", "leaf pucker", "frog skin", "frogskin",
    "papaya leaf curl a", "the disease", "this disease", "that disease",
    "viral disease", "virus disease", "disease symptom", "disease symptoms",
    "disease resistance", "disease management", "disease control",
    "disease severity", "disease incidence", "disease spread",
    "leaf curl", "yellow mosaic", "yellow vein", "mosaic", "mottling",
    "ringspot", "wilt", "blight", "necrosis", "chlorosis", "stunting",
    "dwarfing", "rosette", "canker", "rot", "scorch", "greening", "decline",
    "dieback", "enation", "shoestring", "woodiness", "leafroll",
    "golden mosaic", "spotted wilt", "red ringspot", "bushy stunt",
}

# Proper disease names that the generic blacklist would drop because their
# head is a symptom word without a "disease" token.  Each one is a named
# entity in its own literature (areca palm yellow leaf disease; avocado
# sunblotch disease) and still needs a host token in the same phrase.
NAMED_DISEASE_WHITELIST = {
    "yellow leaf",
    "avocado sunblotch",
}

# Colour adjectives that carry the identity of a disease name ("yellow leaf").
COLORS = {"yellow", "white", "red", "purple", "golden", "silver", "orange",
          "pink", "brown", "black"}
PLANT_PARTS = {"leaf", "leaves", "vein", "veins", "stem", "stems", "shoot",
               "shoots", "root", "roots", "fruit", "tuber", "tubers", "pod",
               "seed", "bark", "flower", "flowers"}

# A disease name is a noun phrase ending in one of these heads.
HEAD_WORDS = (
    "disease", "diseases", "yellows", "mosaic", "ringspot", "ring-spot",
    "mottle", "mottling", "chlorosis", "necrosis", "stunt", "stunting",
    "dwarf", "dwarfing", "streak", "stripe", "striate", "curl", "leafroll",
    "leaf-roll", "wilt", "dieback", "decline", "blight", "rot", "pucker",
    "crinkle", "banding", "fleck", "blister", "puckering", "rosette",
    "woodiness", "enation", "sunblotch", "spraing", "mop-top", "psorosis",
    "tristeza", "tungro", "cachexia", "xyloporosis", "impietratura",
    "cristacortis", "scar", "russet", "grooving", "pitting", "canker",
    "scorch", "greening", "corky", "dapple", "silvering", "blotch",
    "lesion", "gall", "tumor", "etch", "malformation", "distortion",
    "shoestring", "twist",
)
HEAD_RX = re.compile(
    r"\b(?:" + "|".join(re.escape(h) for h in HEAD_WORDS) + r")\b", re.I)

# Words that end the noun phrase while walking left from the head.
BREAK_WORDS = set(bd.FUNC) | set(bd.VERB) | {
    "caused", "causing", "causes", "induced", "inducing", "associated",
    "infected", "infecting", "affected", "affecting", "shown", "showing",
    "known", "called", "named", "termed", "described", "reported",
}

STRONG_CAUSAL = re.compile(
    r"\b(caused by|causes?|causing|caused|is the causal agent|"
    r"are the causal agents|causal agent|etiological agent|induced by|"
    r"induces?|inducing|results? in|led to|leads? to|responsible for|"
    r"incited by|incites?|gives? rise to)\b",
    re.I,
)
WEAK_CAUSAL = re.compile(
    r"\b(associated with|association with|in association with|linked to|"
    r"co-?occur\w*|together with|in the presence of|accompanied by)\b",
    re.I,
)
NEGATION = re.compile(
    r"\b(not|never|no|none|failed|failure|negative|unable|absent|cannot|"
    r"without|lack(?:ed|s|ing)?)\b",
    re.I,
)
CONTRAST = re.compile(
    r"\b(but|however|whereas|while|although|though|yet|unlike|instead|"
    r"another|other|second|third)\b",
    re.I,
)
CLAUSE_BREAK = re.compile(r";|\b(?:but|however|whereas|although|though)\b", re.I)

# Capitalised "... virus" mention: used only to block cross-virus pairing.
GENERIC_VIRUS_RX = re.compile(
    r"\b[A-Z][A-Za-z\-]+(?:\s+[A-Za-z\-]+){0,4}\s+(?:virus|viroid|satellite)\b"
)


# --------------------------------------------------------------------------
# generic helpers
# --------------------------------------------------------------------------

def norm(text: str) -> str:
    text = (text or "").replace("\u2019", "'").replace("\u2018", "'")
    return re.sub(r"\s+", " ", text).strip().strip("?").strip().lower()


def clip(text: str, limit: int = 400) -> str:
    text = re.sub(r"\s+", " ", (text or "").strip())
    return text[:limit]


def write_text_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp",
                               dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def write_json_atomic(path: Path, payload) -> None:
    write_text_atomic(path, json.dumps(payload, ensure_ascii=False, indent=1) + "\n")


def read_json(path: Path):
    with path.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def now_utc() -> str:
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def strip_strain(name: str) -> str:
    """'squash leaf curl China virus-India' -> 'squash leaf curl China virus'."""
    name = (name or "").strip().rstrip("?").strip()
    m = re.match(
        r"^(.*?(?:virus|viroid|satellite))-[A-Za-z0-9][A-Za-z0-9/._ ]{0,24}$",
        name, re.I,
    )
    return m.group(1).strip() if m else ""


def split_virus_names(value: str) -> list[str]:
    return [s.strip().rstrip("?").strip()
            for s in (value or "").split(";") if s.strip()]


def split_abbrevs(value: str) -> list[str]:
    out = []
    for part in re.split(r"[;,]", value or ""):
        part = part.strip().rstrip("?").strip()
        if part:
            out.append(part)
    return out


def abbrev_ok(text: str) -> bool:
    return len(text) >= 3 and bool(re.search(r"[A-Z]", text)) and " " not in text


# --------------------------------------------------------------------------
# 1. targets
# --------------------------------------------------------------------------

def load_targets(root: Path) -> list[dict]:
    """Parse DISEASE_GAP.md §4 (the 30-row table) and join the coverage data."""
    doc = (root / GAP_DOC).read_text(encoding="utf-8")
    start = doc.find("## 4.")
    end = doc.find("## 5.", start + 1)
    block = doc[start:end if end > start else len(doc)]
    row_rx = re.compile(
        r"^\|\s*(\d+)\s*\|\s*\*([^*]+)\*\s*\|\s*([^|]+?)\s*\|\s*(\d+)\s*\|",
        re.M,
    )
    rows = []
    for m in row_rx.finditer(block):
        rows.append({
            "rank": int(m.group(1)),
            "species": m.group(2).strip(),
            "family": m.group(3).strip(),
            "full_records": int(m.group(4)),
        })
    if len(rows) != TARGET_N:
        raise SystemExit(
            f"expected {TARGET_N} rows in DISEASE_GAP §4, got {len(rows)}")

    cov = read_json(root / COVERAGE)
    by_species = {m["species"]: m for m in cov.get("missing_species", [])}
    out = []
    for row in rows:
        meta = by_species.get(row["species"], {})
        out.append({
            **row,
            "genus": meta.get("genus", ""),
            "genome": meta.get("genome", ""),
            "coverage_family": meta.get("family", ""),
            "coverage_records": meta.get("full_records"),
            "has_primer": meta.get("has_primer"),
            "has_photo": meta.get("has_photo"),
        })
    return out


# --------------------------------------------------------------------------
# 2. VMR variants + ambiguity
# --------------------------------------------------------------------------

def load_vmr(root: Path) -> list[dict]:
    raw = (root / VMR).read_text(encoding="latin-1")
    rows = list(csv.DictReader(io.StringIO(raw), delimiter="\t"))
    return [r for r in rows if (r.get("Species") or "").strip()]


def build_vmr_indexes(rows: list[dict]):
    by_species = collections.defaultdict(list)
    name_index = collections.defaultdict(set)
    abbr_index = collections.defaultdict(set)
    context: dict[str, tuple[str, str]] = {}
    for row in rows:
        sp = row["Species"].strip()
        fam = (row.get("Family") or "").strip()
        gen = (row.get("Genus") or "").strip()
        by_species[sp].append(row)
        context[sp] = (fam, gen)
        name_index[norm(sp)].add(sp)
        for name in split_virus_names(row.get("Virus name(s)")):
            name_index[norm(name)].add(sp)
            de = strip_strain(name)
            if de:
                name_index[norm(de)].add(sp)
        for ab in split_abbrevs(row.get("Virus name abbreviation(s)")):
            if abbrev_ok(ab):
                abbr_index[norm(ab)].add(sp)
                base = ab.split("-")[0].strip()
                if base != ab and abbrev_ok(base):
                    abbr_index[norm(base)].add(sp)
    return by_species, name_index, abbr_index, context


def build_variants(species: str, rows: list[dict], name_index, abbr_index,
                   context) -> list[dict]:
    """All literal search variants for one species, with an ambiguity verdict."""
    fam, gen = context.get(species, ("", ""))
    variants: dict[str, dict] = {}

    def add(text: str, kind: str, priority: int) -> None:
        text = re.sub(r"\s+", " ", (text or "").strip().rstrip("?").strip())
        if len(text) < 3:
            return
        key = norm(text)
        if not key:
            return
        if key in variants and variants[key]["priority"] <= priority:
            return
        idx = abbr_index if kind.startswith("abbrev") else name_index
        others = idx.get(key, set()) - {species}
        if not others:
            scope, collides = "unique", ()
        elif any(context.get(o) == (fam, gen) for o in others):
            scope, collides = "congener_collision", tuple(sorted(others))
        else:
            scope, collides = "other_genus_collision", tuple(sorted(others))
        variants[key] = {
            "text": text,
            "kind": kind,
            "priority": priority,
            "scope": scope,
            "collides_with": list(collides),
        }

    add(species, "ictv_species", 0)
    for row in rows:
        for name in split_virus_names(row.get("Virus name(s)")):
            add(name, "vmr_name", 1)
            de = strip_strain(name)
            if de:
                add(de, "vmr_name_destrained", 3)
        for ab in split_abbrevs(row.get("Virus name abbreviation(s)")):
            if abbrev_ok(ab):
                add(ab, "abbrev", 2)
                base = ab.split("-")[0].strip()
                if base != ab and abbrev_ok(base):
                    add(base, "abbrev_destrained", 4)
    return sorted(variants.values(), key=lambda v: (v["priority"], v["text"]))


def compile_variant(v: dict) -> re.Pattern:
    return re.compile(
        r"(?<![A-Za-z0-9])" + re.escape(v["text"]) + r"(?![A-Za-z0-9])", re.I)


def compile_for_species(variants: list[dict]) -> re.Pattern | None:
    texts = [v["text"] for v in variants if v["scope"] == "unique"]
    if not texts:
        return None
    return re.compile(
        r"(?<![A-Za-z0-9])(?:" + "|".join(re.escape(t) for t in texts) +
        r")(?![A-Za-z0-9])", re.I)


# --------------------------------------------------------------------------
# 3. sentence-level matching / disease-name extraction
# --------------------------------------------------------------------------

def find_mentions(sentence: str, variants: list[dict],
                  regexes: dict[str, re.Pattern]) -> list[dict]:
    """Longest-first, non-overlapping variant mentions (ambiguous variants skipped)."""
    raw = []
    for v in variants:
        if v["scope"] != "unique":
            continue
        rx = regexes.get(v["text"].lower())
        if rx is None:
            continue
        for m in rx.finditer(sentence):
            raw.append({
                "start": m.start(),
                "end": m.end(),
                "variant": v,
                "matched": m.group(0),
            })
    raw.sort(key=lambda x: (x["start"], -(x["end"] - x["start"])))
    out = []
    last_end = -1
    for item in raw:
        if item["start"] >= last_end:
            out.append(item)
            last_end = item["end"]
    return out


def mask_spans(sentence: str, spans: list[dict]) -> str:
    chars = list(sentence)
    for item in spans:
        for i in range(item["start"], min(item["end"], len(chars))):
            chars[i] = "#"
    return "".join(chars)


def left_tokens(sentence: str, end: int, max_tokens: int = 5) -> list[str]:
    """Contiguous word tokens immediately left of ``end`` (whitespace only)."""
    tokens: list[str] = []
    pos = end
    while len(tokens) < max_tokens and pos > 0:
        ws_start = pos
        while pos > 0 and sentence[pos - 1] in " \t":
            pos -= 1
        if pos == 0 or ws_start == pos:
            # reached the start, or no whitespace before the head (punct/#)
            break
        tok_end = pos
        while pos > 0 and re.match(r"[A-Za-z0-9'\-]", sentence[pos - 1]):
            pos -= 1
        tok = sentence[pos:tok_end]
        if not tok:
            break
        if bd._clean_token(tok) in BREAK_WORDS:
            break
        tokens.insert(0, tok)
    return tokens


def _trim_leading(tokens: list[str]) -> list[str]:
    while tokens:
        tok = bd._clean_token(tokens[0])
        if not tok or tok in bd.FUNC or tok in bd.VERB or tok in bd.STRUCT or tok.isdigit():
            tokens.pop(0)
            continue
        if tok in bd.ADJ:
            # keep "yellow" in "yellow leaf disease": the colour is part of
            # the disease name, not a decorative adjective
            if (tok in COLORS and len(tokens) > 1
                    and bd._clean_token(tokens[1]) in PLANT_PARTS):
                break
            tokens.pop(0)
            continue
        if (re.match(r"^[a-z\-]+(ing|ed)$", tok)
                and not bd._in(tok, bd.SYMPTOM)):
            tokens.pop(0)
            continue
        break
    return tokens


def _looks_like_virus_name(tail: str) -> bool:
    """True when the words right after a candidate name end a virus name.

    Catches "okra enation leaf curl virus", "tomato yellow leaf curl
    Kanchanaburi virus", "grapevine leafroll-associated viruses",
    "groundnut bud necrosis orthotospovirus", "apple scar skin viroid",
    "grapevine leafroll-associated virus-1" (hyphenated strain suffix).
    Stops at clause punctuation so a following clause cannot trigger it.
    """
    tokens = tail.split()
    for tok in tokens[:4]:
        if not tok:
            continue
        if tok[0] in ",;:()[]{}.\"'":
            return False
        clean = tok.strip("()[]{}.,;:\"'").lower()
        if not clean:
            return False
        parts = [clean] + clean.split("-")
        if any(p.endswith(("virus", "viruses", "viroid", "viroids",
                           "satellite", "satellites")) for p in parts if p):
            return True
    return False


def extract_names(sentence: str, masked: str,
                  rejects: collections.Counter) -> list[dict]:
    """Disease phrases ending in a naming head, outside every masked virus name."""
    out = []
    for m in HEAD_RX.finditer(masked):
        rejects["_heads_seen"] += 1
        head = m.group(0)
        tokens = _trim_leading(left_tokens(sentence, m.start()))
        if head.lower() in ("disease", "diseases"):
            name = " ".join(tokens)
        else:
            name = " ".join(tokens + [head])
        name = re.sub(r"\s+", " ", name).strip(" ,;:.")
        if not name or len(name) < 4:
            continue
        # never accept a name that is followed by the rest of a virus name
        if _looks_like_virus_name(sentence[m.end():m.end() + 60]):
            rejects["name_inside_virus"] += 1
            continue
        if name.lower() in EXTRA_GENERIC:
            rejects["generic_phrase"] += 1
            continue
        key = bd.merge_key(name)
        if not key:
            continue
        if not bd.name_ok(name, bare=False):
            if key not in NAMED_DISEASE_WHITELIST:
                rejects["blacklist"] += 1
                continue
            rejects["whitelist_accepted"] += 1
        toks = bd._tokens(name)
        if len(toks) == 1 and (bd._in(toks[0], bd.HOST)
                               or bd._in(toks[0], bd.GENERIC)):
            rejects["host_only"] += 1
            continue
        if any(bd._in(t, bd.VIRUS_TAXA) for t in toks):
            rejects["virus_taxon"] += 1
            continue
        out.append({"name": bd.normalise_name(name), "key": key,
                    "start": m.start(), "end": m.end()})
    seen = set()
    uniq = []
    for item in out:
        if item["key"] in seen:
            continue
        seen.add(item["key"])
        uniq.append(item)
    return uniq


def pair_evidence(sentence: str, names: list[dict], mentions: list[dict],
                  all_rx: re.Pattern | None) -> list[dict]:
    """Attach each disease name to each virus mention with a conservative verdict."""
    pairs = []
    for d in names:
        for vm in mentions:
            if d["end"] <= vm["start"]:
                between = sentence[d["end"]:vm["start"]]
            elif vm["end"] <= d["start"]:
                between = sentence[vm["end"]:d["start"]]
            else:
                continue
            if CLAUSE_BREAK.search(between):
                continue
            if NEGATION.search(between):
                continue
            if len(between) > 300:
                continue
            blocker = False
            if all_rx is not None and all_rx.search(between):
                blocker = True
            if GENERIC_VIRUS_RX.search(between):
                blocker = True
            strong_all = list(STRONG_CAUSAL.finditer(between))
            weak_all = list(WEAK_CAUSAL.finditer(between))
            strong = strong_all[0] if strong_all else None
            weak = weak_all[0] if weak_all else None
            confident = bool(strong_all) and not blocker and len(between) <= 160
            if confident:
                # the marker closest to the virus decides the attribution:
                # "caused by a begomovirus in association with the satellite"
                # makes the satellite "associated", not causal.
                virus_on_right = d["end"] <= vm["start"]
                if weak_all:
                    if virus_on_right:
                        if weak_all[-1].start() > strong_all[-1].start():
                            confident = False
                    elif weak_all[0].start() < strong_all[0].start():
                        confident = False
            if confident and CONTRAST.search(between):
                confident = False
            if confident:
                confidence = "confident"
            elif blocker:
                continue
            else:
                confidence = "needs_review"
            pairs.append({
                "name": d,
                "mention": vm,
                "confidence": confidence,
                "marker": (strong.group(0).lower() if strong else
                           weak.group(0).lower() if weak else ""),
            })
    return pairs


# --------------------------------------------------------------------------
# 4. link assembly
# --------------------------------------------------------------------------

def add_link(bucket: dict, species: str, family: str, pair: dict,
             sentence: str, source: str, doi: str, pmid: str,
             source_detail: str, source_ref: str, is_title: bool) -> None:
    conf = pair["confidence"]
    if is_title:
        conf = "needs_review"
    key = (species, pair["name"]["key"])
    match_rule = f"{pair['mention']['variant']['kind']}_wb"
    if is_title:
        match_rule += "+title"
    elif conf == "confident":
        match_rule += "+causal"
    elif pair.get("marker"):
        match_rule += "+association"
    else:
        match_rule += "+cooccurrence"
    link = {
        "species": species,
        "family": family,
        "disease_name": pair["name"]["name"],
        "virus_matched": pair["mention"]["variant"]["text"],
        "matched_text": pair["mention"]["matched"],
        "source": source,
        "doi": doi or "",
        "pmid": pmid or "",
        "evidence_sentence": clip(sentence),
        "confidence": conf,
        "match_rule": match_rule,
        "disease_known_in_curated": False,
        "source_detail": source_detail,
        "source_ref": source_ref,
    }
    prev = bucket.get(key)
    if prev is None:
        bucket[key] = link
        return
    rank_new = (link["confidence"] == "confident", link["source"] == "DPV",
                bool(link["doi"] or link["pmid"]))
    rank_old = (prev["confidence"] == "confident", prev["source"] == "DPV",
                bool(prev["doi"] or prev["pmid"]))
    if rank_new > rank_old:
        bucket[key] = link


def scan_text(text: str, species: str, family: str, variants: list[dict],
              regexes: dict[str, re.Pattern], all_rx: re.Pattern | None,
              bucket: dict, source: str, doi: str, pmid: str,
              source_detail: str, source_ref: str, is_title: bool,
              gstats: collections.Counter, spstats: collections.Counter,
              rejects: collections.Counter) -> int:
    """Scan one text blob (title, abstract, or a pv_texts sentence)."""
    hits = 0
    for sentence in bd.split_sentences(text):
        if len(sentence) < 20 or len(sentence) > 900:
            continue
        mentions = find_mentions(sentence, variants, regexes)
        if not mentions:
            continue
        gstats["sentences_with_virus"] += 1
        spstats["sentences_with_virus"] += 1
        masked = mask_spans(sentence, mentions)
        names = extract_names(sentence, masked, rejects)
        if not names:
            continue
        gstats["sentences_with_name_phrase"] += 1
        spstats["sentences_with_name_phrase"] += 1
        for pair in pair_evidence(sentence, names, mentions, all_rx):
            add_link(bucket, species, family, pair, sentence, source, doi, pmid,
                     source_detail, source_ref, is_title)
            hits += 1
    return hits


# --------------------------------------------------------------------------
# 5. build
# --------------------------------------------------------------------------

def load_curated(root: Path):
    path = root / CURATED
    if not path.exists():
        return set(), set()
    payload = read_json(path)
    pairs = set()
    names = set()
    for disease in payload.get("diseases", []):
        key = bd.merge_key(disease.get("name") or "")
        if not key:
            continue
        names.add(key)
        for virus in disease.get("viruses", []):
            sp = virus.get("ictv_species")
            if sp:
                pairs.add((sp, key))
    return pairs, names


def _classify_reason(t: dict, variants: list[dict], bucket: dict,
                     rejects: collections.Counter,
                     mentions_sentences: int,
                     name_sentences: int) -> str:
    if bucket:
        return "hit"
    if not any(v["scope"] == "unique" for v in variants):
        return "variant_ambiguous"
    if t["family"] in ("Tolecusatellitidae", "Alphasatellitidae",
                       "Endornaviridae"):
        return "satellite_or_endornavirus_expected_zero"
    if mentions_sentences == 0:
        if any(v["scope"] != "unique" for v in variants):
            return "no_unambiguous_corpus_mention"
        return "no_corpus_mention"
    if name_sentences == 0:
        if rejects.get("_heads_seen", 0) == 0:
            return "no_disease_name_pattern"
        rejects_only = {k: v for k, v in rejects.items()
                        if not k.startswith("_")}
        top = "no_independent_name"
        if rejects_only:
            top = max(rejects_only.items(), key=lambda kv: kv[1])[0]
        return f"no_named_disease_phrase({top})"
    return "cooccurrence_rejected"


def scan_papers(root: Path, targets: list[dict], all_rx: re.Pattern | None,
                species_rx: dict[str, re.Pattern | None],
                gstats: collections.Counter, scan) -> None:
    payload = read_json(root / PAPERS)
    papers = payload.get("papers", []) if isinstance(payload, dict) else payload
    gstats["papers_total"] = len(papers)
    for paper in papers:
        title = (paper.get("title") or "").strip()
        abstract = (paper.get("abstract") or "").strip()
        blob = title + " " + abstract
        if not blob.strip() or all_rx is None or not all_rx.search(blob):
            continue
        gstats["papers_with_variant"] += 1
        doi = str(paper.get("doi") or "")
        pmid = str(paper.get("pmid") or "")
        for t in targets:
            sp = t["species"]
            rx = species_rx[sp]
            if rx is None or not rx.search(blob):
                continue
            ref = pmid or doi
            if title:
                scan(title, t, "papers_pvtext", doi, pmid,
                     "papers_json:title", ref, True)
            if abstract:
                scan(abstract, t, "papers_pvtext", doi, pmid,
                     "papers_json:abstract", ref, False)


def scan_pvtexts(root: Path, targets: list[dict], all_rx: re.Pattern | None,
                 variant_keys: dict[str, set[str]],
                 gstats: collections.Counter, scan) -> None:
    path = root / PVTEXTS
    if not path.exists():
        gstats["pvtexts_rows"] = 0
        return
    rows = 0
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        rows += 1
        ictv = norm(row.get("ictv") or "")
        common = row.get("common") or ""
        sentences = list(row.get("symptom_sentences") or [])
        for ev in row.get("evidence") or []:
            if ev.get("sentence"):
                sentences.append(ev["sentence"])
        blob = " ".join(sentences)
        if not blob.strip() or all_rx is None or not all_rx.search(blob):
            continue
        url = ""
        for ev in row.get("evidence") or []:
            if ev.get("url"):
                url = ev["url"]
                break
        for t in targets:
            sp = t["species"]
            if ictv != norm(sp) and not (
                    common and norm(common) in variant_keys[sp]):
                continue
            for sentence in sentences:
                scan(sentence, t, "papers_pvtext", "", "",
                     "symptom_harvest_verified", url, False)
    gstats["pvtexts_rows"] = rows


def scan_dpv(root: Path, targets: list[dict], variants_by_species: dict,
             all_rx: re.Pattern | None, gstats: collections.Counter,
             scan) -> None:
    page_rx = re.compile(r"#####\s*Species:\s*(.+?)\s*\|\s*Acronym:\s*(.*)")
    section_rx = re.compile(r"(?m)^###\s+(.+?)\s*$")
    scanned = 0
    for path in sorted((root / DPV_DIR).glob("*.md")):
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            gstats["dpv_unreadable"] += 1
            continue
        m = page_rx.search(text)
        if not m:
            gstats["dpv_no_header"] += 1
            continue
        scanned += 1
        page_keys = {norm(m.group(1)), norm(m.group(2))}
        matched = []
        for t in targets:
            sp = t["species"]
            if any(v["scope"] == "unique" and norm(v["text"]) in page_keys
                   for v in variants_by_species[sp]):
                matched.append(t)
        if not matched:
            continue
        gstats["dpv_pages_matched"] += 1
        body = re.sub(r"#{2,3}\s*References?.*\Z", " ", text,
                      flags=re.I | re.S)
        body = re.sub(r"\n?References? list for DPV.*\Z", " ", body,
                      flags=re.I | re.S)
        parts = section_rx.split(body)
        sections = [("(front)", parts[0])]
        for i in range(1, len(parts), 2):
            if i + 1 < len(parts):
                sections.append((parts[i].strip(), parts[i + 1]))
        for section_name, section_text in sections:
            if section_name == "(front)":
                continue
            clean = bd.clean_source_text(section_text)
            for sentence in bd.split_sentences(clean):
                for t in matched:
                    scan(sentence, t, "DPV", "", "", "dpv_md",
                         path.name, False)
    gstats["dpv_files_scanned"] = scanned


def build(root: Path) -> dict:
    targets = load_targets(root)
    vmr_rows = load_vmr(root)
    by_species, name_index, abbr_index, context = build_vmr_indexes(vmr_rows)

    variants_by_species = {}
    regexes_by_species = {}
    for t in targets:
        sp = t["species"]
        variants = build_variants(
            sp, by_species.get(sp, []), name_index, abbr_index, context)
        variants_by_species[sp] = variants
        regexes_by_species[sp] = {
            v["text"].lower(): compile_variant(v)
            for v in variants if v["scope"] == "unique"
        }

    all_texts = sorted({
        v["text"] for vs in variants_by_species.values()
        for v in vs if v["scope"] == "unique"
    })
    all_rx = re.compile(
        r"(?<![A-Za-z0-9])(?:" + "|".join(re.escape(x) for x in all_texts) +
        r")(?![A-Za-z0-9])", re.I) if all_texts else None
    species_rx = {
        sp: compile_for_species(vs) for sp, vs in variants_by_species.items()
    }

    buckets = {t["species"]: {} for t in targets}
    gstats: collections.Counter = collections.Counter()
    spstats = {t["species"]: collections.Counter() for t in targets}
    rejects = {t["species"]: collections.Counter() for t in targets}

    def scan(sentence_text: str, t: dict, source: str, doi: str, pmid: str,
             detail: str, ref: str, is_title: bool) -> None:
        sp = t["species"]
        scan_text(
            sentence_text, sp, t["family"], variants_by_species[sp],
            regexes_by_species[sp], all_rx, buckets[sp], source, doi, pmid,
            detail, ref, is_title, gstats, spstats[sp], rejects[sp])

    # ---- corpus scans ----------------------------------------------------
    scan_papers(root, targets, all_rx, species_rx, gstats, scan)
    variant_keys = {
        sp: {norm(v["text"]) for v in vs}
        for sp, vs in variants_by_species.items()
    }
    scan_pvtexts(root, targets, all_rx, variant_keys, gstats, scan)
    scan_dpv(root, targets, variants_by_species, all_rx, gstats, scan)

    # ---- de-duplicate against the published layer ------------------------
    curated_pairs, curated_names = load_curated(root)
    skipped_existing = 0
    for sp, bucket in buckets.items():
        for key in list(bucket.keys()):
            if (sp, key[1]) in curated_pairs:
                bucket.pop(key, None)
                skipped_existing += 1

    links = []
    order = {t["species"]: i for i, t in enumerate(targets)}
    for sp, bucket in buckets.items():
        for link in bucket.values():
            link["disease_known_in_curated"] = (
                bd.merge_key(link["disease_name"]) in curated_names)
            links.append(link)
    links.sort(key=lambda x: (
        order.get(x["species"], 999),
        x["confidence"] != "confident",
        x["disease_name"].lower(),
    ))

    species_rows = []
    for t in targets:
        sp = t["species"]
        variants = variants_by_species[sp]
        bucket = buckets[sp]
        unique = [v for v in variants if v["scope"] == "unique"]
        ambiguous = [v for v in variants if v["scope"] != "unique"]
        reason = _classify_reason(
            t, variants, bucket, rejects[sp],
            spstats[sp]["sentences_with_virus"],
            spstats[sp]["sentences_with_name_phrase"])
        names = sorted({link["disease_name"] for link in bucket.values()})
        species_rows.append({
            "rank": t["rank"],
            "species": sp,
            "family": t["family"],
            "genus": t["genus"],
            "genome": t["genome"],
            "full_records": t["coverage_records"]
            if t["coverage_records"] is not None else t["full_records"],
            "variants_unique": len(unique),
            "variants_ambiguous": len(ambiguous),
            "ambiguous_variants": [v["text"] for v in ambiguous],
            "mentions_sentences": spstats[sp]["sentences_with_virus"],
            "name_phrases": spstats[sp]["sentences_with_name_phrase"],
            "links": len(bucket),
            "confident": sum(1 for link in bucket.values()
                             if link["confidence"] == "confident"),
            "diseases": names,
            "status": "hit" if bucket else "missing",
            "reason": reason,
        })

    with_hit = sum(1 for r in species_rows if r["status"] == "hit")
    by_source = collections.Counter(link["source"] for link in links)
    return {
        "generated": now_utc(),
        "target_species": len(targets),
        "links": links,
        "stats": {
            "species_with_hit": with_hit,
            "species_without_hit": len(targets) - with_hit,
            "links": len(links),
            "confident": sum(1 for link in links if link["confidence"] == "confident"),
            "needs_review": sum(1 for link in links
                                if link["confidence"] == "needs_review"),
            "by_source": {
                "DPV": by_source.get("DPV", 0),
                "papers_pvtext": by_source.get("papers_pvtext", 0),
            },
            "species_with_confident": sum(
                1 for r in species_rows if r["confident"] > 0),
            "unique_diseases": len({bd.merge_key(link["disease_name"])
                                    for link in links}),
            "new_diseases": len({
                bd.merge_key(link["disease_name"]) for link in links
                if not link["disease_known_in_curated"]}),
            "duplicate_existing_links_skipped": skipped_existing,
            "corpus": {
                "papers_total": gstats["papers_total"],
                "papers_with_variant": gstats["papers_with_variant"],
                "dpv_files_scanned": gstats["dpv_files_scanned"],
                "dpv_pages_matched": gstats["dpv_pages_matched"],
                "pvtexts_rows": gstats["pvtexts_rows"],
                "sentences_with_virus": gstats["sentences_with_virus"],
                "sentences_with_name_phrase":
                    gstats["sentences_with_name_phrase"],
            },
            "variants": {
                "total": sum(len(v) for v in variants_by_species.values()),
                "unique": sum(1 for vs in variants_by_species.values()
                              for v in vs if v["scope"] == "unique"),
                "ambiguous": sum(1 for vs in variants_by_species.values()
                                 for v in vs if v["scope"] != "unique"),
            },
        },
        "species": species_rows,
    }


# --------------------------------------------------------------------------
# 6. reports
# --------------------------------------------------------------------------

def write_tsv(path: Path, payload: dict) -> None:
    rows = []
    links_by_species = collections.defaultdict(list)
    for link in payload["links"]:
        links_by_species[link["species"]].append(link)
    for sp_row in payload["species"]:
        sp = sp_row["species"]
        links = links_by_species.get(sp, [])
        if not links:
            rows.append({
                "species": sp, "family": sp_row["family"], "status": "no_hit",
                "disease_name": "", "virus_matched": "", "confidence": "",
                "source": "", "match_rule": sp_row["reason"], "doi": "",
                "pmid": "", "evidence_sentence": "",
            })
            continue
        for link in links:
            rows.append({
                "species": sp,
                "family": link["family"],
                "status": "hit",
                "disease_name": link["disease_name"],
                "virus_matched": link["virus_matched"],
                "confidence": link["confidence"],
                "source": link["source"],
                "match_rule": link["match_rule"],
                "doi": link["doi"],
                "pmid": link["pmid"],
                "evidence_sentence": link["evidence_sentence"],
            })
    cols = ["species", "family", "status", "disease_name", "virus_matched",
            "confidence", "source", "match_rule", "doi", "pmid",
            "evidence_sentence"]
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=cols, delimiter="\t",
                            lineterminator="\n", extrasaction="ignore")
    writer.writeheader()
    writer.writerows(rows)
    write_text_atomic(path, buf.getvalue())


def write_markdown(path: Path, payload: dict) -> None:
    st = payload["stats"]
    lines = []
    add = lines.append
    add("# 病害覆盖率缺口定向补种（Top30 物种）")
    add("")
    add(f"生成时间：{payload['generated']}　｜　脚本："
        f"`src/knowledge/disease_entities/gapfill_diseases.py`　｜　数据："
        f"`data/site/disease_gapfill.json`")
    add("")
    add("## 1. 结论摘要")
    add("")
    add("| 指标 | 数值 |")
    add("|---|---:|")
    add(f"| 目标物种 | {payload['target_species']} |")
    add(f"| 命中物种（≥1 条候选链接） | **{st['species_with_hit']}** |")
    add(f"| 未命中物种 | {st['species_without_hit']} |")
    add(f"| 候选链接 | **{st['links']}** |")
    add(f"| confident（显式因果） | **{st['confident']}** |")
    add(f"| needs_review（关联/共现/标题） | {st['needs_review']} |")
    add(f"| 涉及病名（去重） | {st['unique_diseases']} |")
    add(f"| 新增病名（不在已发布层） | **{st['new_diseases']}** |")
    add(f"| 与已发布层重复而跳过的链接 | "
        f"{st['duplicate_existing_links_skipped']} |")
    add("")
    src = ", ".join(f"{k} {v}" for k, v in st["by_source"].items()) or "无"
    add(f"来源分布：{src}。语料：papers {st['corpus']['papers_total']:,} 篇中 "
        f"{st['corpus']['papers_with_variant']} 篇含任一目标变体；DPV md "
        f"{st['corpus']['dpv_files_scanned']} 个文件中 "
        f"{st['corpus']['dpv_pages_matched']} 个页面对应目标病毒；pv_texts "
        f"{st['corpus']['pvtexts_rows']} 条。")
    add("")
    add("## 2. 方法（可复核）")
    add("")
    add("1. **检索变体**：ICTV 物种名、VMR `Virus name(s)` 全部、去 strain 后缀名、"
        "缩写（≥3 字符，含去 strain 形式）。词边界、大小写不敏感。")
    add("2. **歧义变体剔除**：同一变体若同时是另一 ICTV 物种的名称/缩写，则不用于建链。"
        "例如 `barley yellow dwarf virus` 属于 6 个 Luteovirus 物种，DPV 的 BYDV 页"
        "也写明其分离物已拆分为 6 个病毒；`tomato leaf curl virus` 与 2 个同属物种重名。"
        "这些变体只在报告里列出（`ambiguous_variants`），不产生链接。")
    add("3. **病名抽取**：先把句中所有病毒 mention 遮成 `#`，再用"
        " `<name> + disease|yellows|mosaic|ringspot|leaf curl|stunt|necrosis|mottle|"
        "chlorosis|streak|dwarf|...` 命名式抽取；病名不可能落在病毒名内部。"
        "随后复用 `build_diseases.name_ok` 的黑名单（裸症状词、host-only、动词/功能词、"
        "病毒分类名、缩写、宿主 3 个以上等），另加 AUDIT.md §4.5 的泛化词表。"
        "仅 `yellow leaf`（槟榔黄叶病）与 `avocado sunblotch`（鳄梨日灼病）两个公认病名"
        "通过显式白名单绕过“无特异性”判定，其余仍按黑名单拒绝。")
    add("4. **置信判定**：`confident` 要求因果词（caused by / causes / causal agent / "
        "induced by / results in / responsible for / incited by）位于病名与病毒 mention "
        "**之间**，同一分句、间隔 ≤160 字符、中间无其他病毒名/否定/转折词；"
        "`associated with`、同句共现、论文标题一律 `needs_review`。含否定词的配对直接丢弃。")
    add("5. **去重**：同一 (物种, 病名) 只保留证据最强的一条（confident > DPV > 有 DOI）；"
        "与 `disease_index_curated.json` 完全重复的链接跳过。")
    add("")
    add("## 3. 逐物种结果")
    add("")
    add("| # | 物种 | 科 | 唯一/歧义变体 | 含病毒句 | 链接 | confident | 病名 | 状态 |")
    add("|---:|---|---|---:|---:|---:|---:|---|---|")
    for r in payload["species"]:
        diseases = "；".join(r["diseases"]) if r["diseases"] else "—"
        status = "命中" if r["status"] == "hit" else f"未命中（{r['reason']}）"
        add(f"| {r['rank']} | *{r['species']}* | {r['family']} | "
            f"{r['variants_unique']}/{r['variants_ambiguous']} | "
            f"{r['mentions_sentences']} | {r['links']} | {r['confident']} | "
            f"{diseases} | {status} |")
    add("")
    add("## 4. 新增病名清单")
    add("")
    known = [link for link in payload["links"] if link["disease_known_in_curated"]]
    new = [link for link in payload["links"] if not link["disease_known_in_curated"]]
    if new:
        add("**不在已发布层（`disease_index_curated.json`）中的病名：**")
        add("")
        add("| 病名 | 物种 | 置信 | 来源 |")
        add("|---|---|---|---|")
        seen = set()
        for link in new:
            key = (link["disease_name"].lower(), link["species"])
            if key in seen:
                continue
            seen.add(key)
            add(f"| {link['disease_name']} | *{link['species']}* | "
                f"{link['confidence']} | {link['source']} |")
        add("")
    if known:
        add("**已发布层已存在、本次只是补挂到新物种：**")
        add("")
        seen = set()
        for link in known:
            key = (link["disease_name"].lower(), link["species"])
            if key in seen:
                continue
            seen.add(key)
            add(f"- {link['disease_name']} → *{link['species']}*（{link['confidence']}）")
        add("")
    if not new and not known:
        add("本次没有产出任何病名候选。")
        add("")
    add("## 5. 未命中原因分类")
    add("")
    reasons = collections.Counter(r["reason"] for r in payload["species"]
                                 if r["status"] == "missing")
    add("| 原因 | 物种数 |")
    add("|---|---:|")
    for reason, n in reasons.most_common():
        add(f"| `{reason}` | {n} |")
    add("")
    add("原因含义：`satellite_or_endornavirus_expected_zero` = 卫星/内源病毒，"
        "文献通常只给辅助病毒命名，预期无独立病名；`variant_ambiguous` = 所有变体"
        "都与同属/其他物种重名；`no_unambiguous_corpus_mention` = 该物种存在歧义变体，"
        "但唯一变体在语料中未出现（歧义变体按“不猜”原则不做物种级归属）；"
        "`no_corpus_mention` = 该物种的变体都没有出现（且没有歧义变体）；"
        "`no_disease_name_pattern` = 有病毒句但句中没有病名结尾词（只写症状或检测）；"
        "`no_named_disease_phrase(...)` = 有命名式但被拒（括号内为最主要拒绝原因，"
        "如 `name_inside_virus` = 病名只出现在别的病毒名内部）；`cooccurrence_rejected` = "
        "抽到病名但与病毒 mention 之间被其他病毒名/否定/距离隔断。")
    add("")
    add("## 6. 局限")
    add("")
    add(f"1. **DPV 只覆盖 {st['corpus']['dpv_files_scanned']} 个 md 文件"
        "（约 346 个唯一病毒描述）**，且 DPV 的 “Main Diseases” 多写症状而非病名；"
        f"Top30 里只有 {st['corpus']['dpv_pages_matched']} 个页面对应目标病毒"
        "（PMTV / TBRV / ASBVd；BYDV 页因 `barley yellow dwarf virus` 与 5 个同属"
        "物种重名而按歧义剔除），严格按“同句含病毒名”规则后 DPV 贡献为 0。")
    add("2. **文献只有标题+摘要**（33,325 篇），真实“病毒—病害因果句”密度低；"
        "摘要里常只写症状或缩写，因此召回是下界，不是覆盖率估计。")
    add("3. **缩写歧义**：3–4 字母缩写在摘要里可能指基因/别的病毒；已用全库缩写索引"
        "剔除同属重名，剩余仍需人工回看原文。")
    add("4. **卫星/内源病毒**（Betasatellite / Ageyesisatellite / Colecusatellite / "
        "Alphaendornavirus）多数没有独立病害名，命中 0 属于预期，不应据此认为漏抽。")
    add("5. **卫星命名更替**：VMR MSL41 已把 alphasatellite 改为 colecusatellite / "
        "ageyesisatellite 等，文献仍大量使用旧名（如 cotton leaf curl Multan "
        "alphasatellite）；旧名不在 VMR 名称列，只有缩写（CLCuMuA）能命中，"
        "因此卫星物种的召回被进一步压低。")
    add("6. **needs_review 不等于错**：同句共现是候选而非结论；对外引用前需回看原文，"
        "页面/API 仍应保留“共现不等于因果”声明。")
    add("")
    add("## 7. 复现")
    add("")
    add("```bash")
    add("C:/Python312/python.exe src/knowledge/disease_entities/gapfill_diseases.py")
    add("C:/Python312/python.exe src/knowledge/disease_entities/gapfill_diseases.py --report")
    add("C:/Python312/python.exe -m py_compile "
        "src/knowledge/disease_entities/gapfill_diseases.py")
    add("```")
    add("")
    write_text_atomic(path, "\n".join(lines))


def print_report(payload: dict) -> None:
    st = payload["stats"]
    print("=" * 72)
    print("disease gap-fill (Top30)")
    print(f"  target species       : {payload['target_species']}")
    print(f"  species with hit     : {st['species_with_hit']}")
    print(f"  species without hit  : {st['species_without_hit']}")
    print(f"  links                : {st['links']} "
          f"(confident {st['confident']} / needs_review {st['needs_review']})")
    print(f"  by source            : {st['by_source']}")
    print(f"  species w/ confident : {st['species_with_confident']}")
    print(f"  unique diseases      : {st['unique_diseases']} "
          f"(new {st['new_diseases']})")
    print("=" * 72)
    for r in payload["species"]:
        mark = "HIT " if r["status"] == "hit" else "----"
        names = "; ".join(r["diseases"])[:80]
        print(f"  {mark} {r['rank']:2d} {r['species'][:46]:46s} "
              f"links={r['links']} conf={r['confident']} "
              f"{names if names else r['reason']}")
    print("=" * 72)
    for link in payload["links"]:
        print(f"[{link['confidence']}] {link['species']} -> "
              f"{link['disease_name']} ({link['source']}, "
              f"{link['virus_matched']})")
        print(f"    {link['evidence_sentence'][:220]}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", default=str(REPO_ROOT))
    ap.add_argument("--report", action="store_true",
                    help="print the report without writing files")
    args = ap.parse_args(argv)
    root = Path(args.root).resolve()
    payload = build(root)
    print_report(payload)
    if args.report:
        return 0
    write_json_atomic(root / OUT_DOCS, payload)
    write_json_atomic(root / OUT_COPY, payload)
    write_tsv(root / OUT_TSV, payload)
    write_markdown(root / OUT_MD, payload)
    print(f"wrote {root / OUT_DOCS}")
    print(f"wrote {root / OUT_COPY}")
    print(f"wrote {root / OUT_TSV}")
    print(f"wrote {root / OUT_MD}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
