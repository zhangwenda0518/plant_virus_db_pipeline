#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Build integrated, per-virus profile bundles for the /virus/ pages.

The site historically exposed one module per page (diseases, photos, control,
quarantine, relations, primers, DPV, EPPO ...).  This builder joins those
layers on a single virus entity, so one virus page can show:

  basic information · taxonomy/genome · diseases · hosts · vectors and
  transmission · plant parts and symptoms · photos · country regulations ·
  quarantine/outbreak reports · control measures · detection assays ·
  DPV record · EPPO record · literature/evidence

Outputs
-------
  data/site/virus_pages/index.json           compact search index
  data/site/virus_pages/aliases.json         alias -> slug (unique names only)
  data/site/virus_pages/meta.json            build counters / provenance
  data/site/virus_pages/<slug>.json          one bundle per virus entity

All inputs are local files already served by the site.  Nothing is fetched
from the network.  Missing layers are omitted from a bundle instead of being
rendered as empty sections.

Usage
-----
  python src/knowledge/virus_profiles/build_profiles.py
  python src/knowledge/virus_profiles/build_profiles.py --only "Citrus tristeza virus,TYLCV" --out .tmp_virus_pages
  python src/knowledge/virus_profiles/build_profiles.py --no-outbreak-text
  python src/knowledge/virus_profiles/build_profiles.py --limit 50 --out .tmp_virus_pages

Note: --only / --limit refuse to run without an explicit --out so a partial
build can never wipe the live data/site/virus_pages directory.
"""
from __future__ import annotations

import argparse
import collections
import csv
import datetime as _dt
import hashlib
import html as _html
import json
import os
import re
import shutil
import sys
import time
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1].parent.parent
DOCS = ROOT / "src/web/site"
DATA = DOCS / "data"
REL_DATA = DOCS / "relations" / "data"
OUT_DEFAULT = DATA / "virus_pages"
SCHEMA = "pvdb-virus-profile/1"
INDEX_SCHEMA = "pvdb-virus-index/1"
NOW = _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

# ── caps: keep bundles browser-sized ────────────────────────────────────────
CAP_HOSTS = 90
CAP_VECTOR_ROWS = 60
CAP_TRIPLETS = 40
CAP_DISEASES = 60
CAP_SYMPTOM_ROWS = 120
CAP_PHOTOS = 36
CAP_REG_ROWS = 300
CAP_MENTIONS = 80
CAP_OUTBREAKS = 60
CAP_CONTROL_STRATEGIES = 24
CAP_CONTROL_RECORDS = 80
CAP_PRIMERS_PER_TYPE = {"PCR": 6, "qPCR": 6, "DEGENERATE": 4, "TILED": 2}
CAP_LAMP = 3
# DPV descriptions are subscription-copyrighted and EPPO datasheets are
# all-rights-reserved.  Body text is therefore NOT embedded in the public
# bundles: sections keep only their title, full_text_chars and an
# ``external_only`` flag, and the page links out to the rights holder.
CAP_EPPO_SECTION_CHARS = 600  # legacy, no longer used for output
CAP_DPV_SECTION_CHARS = 600   # legacy, no longer used for output
CAP_TEXT_FIELD = 1200
CAP_ALIASES_DISPLAY = 18

PHOTO_SOURCE_RANK = {"EPPO": 0, "DPV": 1, "Book": 2, "PDF": 3, "Web": 4, "Open-i": 5}
DETECTION_CATEGORIES = {"pcr_rt_pcr", "elisa", "serology", "sequencing"}
# Control strategies that presuppose an arthropod vector.  Viroids have none,
# so these are dropped from viroid entities (and counted).
VIROID_EXCLUDED_STRATEGY_KEYS = {"vector_management", "vector_monitoring"}
CONTROL_CATEGORY_RANK = {
    "quarantine": 0,
    "certification": 1,
    "inspection": 2,
    "pathway_risk_control": 3,
    "diagnostic_protocol": 4,
    "vector_control": 5,
    "sampling": 6,
    "visual_inspection": 7,
    "pcr_rt_pcr": 8,
    "elisa": 9,
    "serology": 10,
    "sequencing": 11,
}
GRADE_RANK = {
    "verified": 0,
    "verified_fulltext": 0,
    "supported": 1,
    "curated": 1,
    "high": 1,
    "medium": 2,
    "legacy": 3,
    "legacy_unverified": 4,
    "review": 5,
    "rejected": 9,
    "": 6,
}
STOP_TOKENS = {
    "a", "an", "and", "as", "at", "be", "been", "being", "by", "for",
    "from", "had", "has", "have", "in", "is", "its", "of", "on", "or",
    "that", "the", "their", "these", "this", "those", "to", "was", "were",
    "with", "virus", "viruses", "viroid", "viroids", "satellite",
    "satellites", "associated", "uncultured", "unidentified", "partial",
    "putative", "isolate", "strain", "variant", "sp", "spp", "unknown",
    "helper", "component", "dna", "rna", "ssrna", "dsrna", "ssdna", "dsdna",
}
GENUS_TOKENS = {
    "begomovirus", "potyvirus", "cucumovirus", "orthotospovirus", "tospovirus",
    "geminivirus", "closterovirus", "nepovirus", "tobamovirus", "carlavirus",
    "luteovirus", "polerovirus", "potexvirus", "tombusvirus", "tymovirus",
    "ilarvirus", "fabavirus", "comovirus", "nepovirus", "amalgavirus",
    "alphacarmovirus", "betacarmovirus", "gammacarmovirus", "tricornavirus",
    "sobemovirus", "waikavirus", "sequivirus", "cheravirus", "trichovirus",
    "capillovirus", "vitivirus", "foveavirus", "mandarivirus", "allexivirus",
    "sadwavirus", "aureusvirus", "macanavirus", "umbravirus", "polerovirus",
}
TOKEN_RE = re.compile(r"[a-z0-9]+")
CJK_RE = re.compile(r"[\u3400-\u9fff]")


def log(msg: str) -> None:
    print(msg, flush=True)


def load_json(path: Path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def norm(text) -> str:
    if text is None:
        return ""
    s = unicodedata.normalize("NFKC", str(text)).casefold()
    s = s.replace("\u2013", "-").replace("\u2014", "-").replace("\u2212", "-")
    s = s.replace("\u00a0", " ")
    s = re.sub(r"\s+", " ", s).strip()
    return s


def base_norm(text) -> str:
    """Normalize away isolate/strain decorations that are not part of a name."""
    s = norm(text)
    if not s:
        return s
    for _ in range(3):
        before = s
        s = re.sub(r"\s*\[[^\]]*\]\s*$", "", s)
        s = re.sub(r"\s*\([^)]*\)\s*$", "", s)
        s = re.sub(r"\s+-\s*(?:mild|severe|isolate|strain|variant)\b.*$", "", s)
        s = re.sub(r"\s+-\s*[a-z0-9].*$", "", s)
        s = re.sub(r"\s+(?:strain|isolate|variant)\s+.*$", "", s)
        s = re.sub(r"\s+[a-z]{1,4}\d{1,4}\s*$", "", s)
        s = s.strip(" ,;:")
        if s == before:
            break
    return s


def tokens(text) -> list[str]:
    return TOKEN_RE.findall(norm(text))


def slugify(text: str) -> str:
    s = unicodedata.normalize("NFKD", text)
    s = s.encode("ascii", "ignore").decode("ascii")
    s = s.lower()
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")
    return s or "virus"


# Some upstream name sources carry abstract-style boilerplate instead of a
# taxon name (e.g. "Abstract\nA novel virus ..." or "Abbreviations and
# accession numbers of virus").  Entity display names must stay plausible
# taxon names, so clean them once and fall back to the directory/ICTV name.
NAME_BOILERPLATE_SECTION_RE = re.compile(
    r"^(?:(?:abstract|summary|abbreviations?|keywords?|introduction)\b"
    r"[^.!?]*(?:[.!?]+|$)\s*)+",
    re.I,
)
NAME_BOILERPLATE_PREFIX_RE = re.compile(
    r"^a\s+(?:(?:novel|putative|new|previously\s+un(?:described|known)|"
    r"unidentified|divergent)\s+){1,4}"
    r"(?:virus|viroid|agent|sequence|species|isolate|strain)\b"
    r"[^.!?]*(?:[.!?]+|$)\s*",
    re.I,
)


def plausible_taxon_name(name) -> bool:
    """Heuristic: two or more words, no newline, not a boilerplate lead-in."""
    s = "" if name is None else str(name).strip()
    if not s or "\n" in s or "\r" in s:
        return False
    if len(s) < 5 or len(s) > 120:
        return False
    if not re.search(r"[A-Za-z]", s):
        return False
    if len(s.split()) < 2:
        return False
    if s.lower().startswith(
        ("abstract", "summary", "abbreviation", "keyword", "introduction")
    ):
        return False
    return True


def clean_display_name(raw, ictv="") -> str:
    """Return a plausible taxon name for ``raw``, falling back to ``ictv``.

    Whitespace (including embedded newlines) is collapsed first so names that
    were split mid-word by a line break stay intact; leading abstract /
    abbreviation boilerplate is stripped.  When the remainder is not a
    plausible name the directory name (``ictv``) is used instead, provided it
    looks like a taxon name itself.
    """
    s = "" if raw is None else str(raw)
    s = re.sub(r"\s+", " ", s.replace("\r", " ").replace("\n", " ")).strip()
    for _ in range(3):
        before = s
        stripped = NAME_BOILERPLATE_SECTION_RE.sub("", s)
        stripped = NAME_BOILERPLATE_PREFIX_RE.sub("", stripped)
        if stripped != s:
            # only tidy punctuation left behind by boilerplate removal
            s = stripped.strip(" .:;,-\t")
        else:
            s = stripped
        if s == before:
            break
    if plausible_taxon_name(s):
        return s
    fallback = re.sub(r"\s+", " ", str(ictv or "")).strip()
    if plausible_taxon_name(fallback):
        return fallback
    # last resort: the first physical line, if that alone is plausible
    first = str(raw or "").split("\n")[0].strip(" .:;,-")
    if plausible_taxon_name(first):
        return first
    return s or fallback


def is_viroid_entity(ictv, rec=None, family="") -> bool:
    """True for viroids: taxon name says viroid, or family ends in -viroidae."""
    rec = rec or {}
    names = [
        ictv,
        rec.get("name") or "",
        rec.get("_display") or "",
        family or "",
    ]
    hay = " ".join(str(x) for x in names).lower()
    if "viroid" in hay:
        return True
    for fam in (family or "", rec.get("family") or ""):
        if str(fam).strip().lower().endswith("viroidae"):
            return True
    return False


def vector_taxon_key(name) -> str:
    """Normalised genus token for a vector name (first word, punctuation off)."""
    n = norm(name)
    if not n:
        return ""
    token = re.split(r"[\s,/;:()\[\]]+", n)[0]
    return token.strip(" .'\"")


def host_taxon_set(ent) -> set:
    """Normalised host names + genus tokens for one entity."""
    names = set()
    for row in ent.get("host_rows") or []:
        host = norm(row.get("host"))
        if host:
            names.add(host)
            names.add(host.split(" ")[0])
            # strip a rank/qualifier suffix such as "Capsicum sp."
            names.add(re.sub(r"\s+(?:sp|spp)\.?$", "", host))
        genus = norm(row.get("genus"))
        if genus:
            names.add(genus)
            gen_token = vector_taxon_key(genus)
            if gen_token:
                names.add(gen_token)
    for host, row in (ent.get("hosts") or {}).items():
        h = norm(host)
        if h:
            names.add(h)
            names.add(h.split(" ")[0])
        g = norm((row or {}).get("genus"))
        if g:
            names.add(g)
    names.discard("")
    return names


def is_plant_vector_name(name, host_names) -> bool:
    """True when a vector name is actually a plant/host taxon of the entity."""
    n = norm(name)
    if not n:
        return False
    if n in host_names:
        return True
    token = vector_taxon_key(n)
    if token and token in host_names:
        return True
    # "Capsicum annuum L." / "Nicotiana tabacum cv. Xanthi" style decorations
    bare = re.sub(r"\s+(?:l|cv|var|subsp|ssp)\.?\b.*$", "", n).strip()
    if bare and bare != n and bare in host_names:
        return True
    return False


def clip(text, limit=CAP_TEXT_FIELD) -> str:
    s = "" if text is None else str(text)
    s = re.sub(r"\s+", " ", s).strip()
    if len(s) <= limit:
        return s
    return s[: limit - 1].rstrip() + "…"


def section_excerpt(text, limit=CAP_DPV_SECTION_CHARS):
    """Legacy rights-trimming helper (no longer used for DPV/EPPO output).

    DPV/EPPO bodies are not embedded at all anymore; their sections are
    emitted with ``external_only: true``.  Kept for reference / other callers.
    """
    s = "" if text is None else str(text).strip()
    full_chars = len(s)
    if full_chars <= limit:
        return s, full_chars, False
    head = s[:limit].rstrip()
    cut_at = max(head.rfind(" "), head.rfind("\n"), head.rfind("\t"))
    if cut_at >= int(limit * 0.6):
        head = head[:cut_at]
    head = head.rstrip(" ,;:-")
    return (head or s[:limit]) + "…", full_chars, True


def split_terms(value) -> list[str]:
    if not value:
        return []
    out = []
    for part in re.split(r"[;；]", str(value)):
        part = re.sub(r"\s+", " ", part).strip(" ,，")
        if part:
            out.append(part)
    return out


def uniq(items, key=None) -> list:
    seen = set()
    out = []
    for item in items:
        k = key(item) if key else item
        if k in seen:
            continue
        seen.add(k)
        out.append(item)
    return out


def web_url(url) -> str:
    if not url:
        return ""
    u = str(url).strip()
    if u.startswith(("http://", "https://", "/")):
        return u
    if u.startswith("//"):
        return "https:" + u
    return "/" + u.lstrip("./")


def label_value(value) -> str:
    """Gallery host fields are sometimes dicts ({latin, cn}) in older rows."""
    if value is None:
        return ""
    if isinstance(value, dict):
        for key in ("latin", "name", "cn", "label", "host"):
            if value.get(key):
                return str(value[key]).strip()
        return ""
    if isinstance(value, (list, tuple)):
        return "; ".join(label_value(x) for x in value if label_value(x))
    return str(value).strip()


def html_to_text(value) -> str:
    if not value:
        return ""
    s = str(value)
    s = re.sub(r"(?is)<br\s*/?>", "\n", s)
    s = re.sub(r"(?is)</p\s*>", "\n\n", s)
    s = re.sub(r"(?is)<li[^>]*>", "\n• ", s)
    s = re.sub(r"(?is)<[^>]+>", "", s)
    s = _html.unescape(s)
    s = s.replace("\r\n", "\n").replace("\r", "\n")
    s = re.sub(r"[ \t]+\n", "\n", s)
    s = re.sub(r"\n{3,}", "\n\n", s)
    return s.strip()


def year_of(value):
    m = re.search(r"(19|20)\d{2}", str(value or ""))
    return int(m.group(0)) if m else None


# ── load sources ────────────────────────────────────────────────────────────
def load_sources():
    src = {}
    src["directory"] = load_json(DATA / "virus_directory.json")["species"]
    src["coverage_list"] = load_json(DATA / "coverage_matrix.json")
    src["coverage"] = {
        r["ictv_name"]: r for r in src["coverage_list"] if r.get("ictv_name")
    }
    src["hostfull"] = load_json(DATA / "virus_host_full.json")
    src["hosttree"] = load_json(DATA / "host_tree.json")
    src["vectors"] = load_json(ROOT / "src/tools/plant_insect" / "virus_vector_merged.json")
    src["assertions"] = load_json(REL_DATA / "relations_assertions.json").get("rows", [])
    src["reg"] = load_json(DATA / "virus_regulatory_status.json")
    src["mentions"] = load_json(DATA / "country_virus_mentions.json").get("countries", [])
    src["outbreak"] = load_json(DATA / "outbreak_context.json")
    src["control"] = load_json(DATA / "control_index_v2.json")
    src["strategies"] = load_json(DATA / "control_strategies.json")
    src["gallery"] = load_json(DATA / "unified_gallery.json")
    src["symptoms"] = load_json(DATA / "symptom_records.json")
    src["symptom_table"] = load_json(DATA / "symptom_table.json")
    src["supplement"] = load_json(DATA / "symptom_supplement.json")
    src["diseases"] = load_json(DATA / "disease_index_curated_v5.json")["diseases"]
    src["eppo"] = load_json(DATA / "eppo_datasheets.json")["entries"]
    src["dpv"] = load_json(DATA / "dpv_descriptions.json")["entries"]
    src["aliases"] = load_json(DATA / "virus_aliases.json")
    src["entity_lookup"] = load_json(DATA / "virus_entity_lookup.json")["entities"]
    src["litmin"] = load_json(DATA / "litmin_entity_index.json")["entities"]
    src["name_mapping"] = list(
        csv.DictReader(open(DATA / "name_mapping.tsv", encoding="utf-8"), delimiter="\t")
    )
    src["zh"] = list(
        csv.DictReader(open(DATA / "virus_names_zh.tsv", encoding="utf-8"), delimiter="\t")
    )
    src["zh_wikidata"] = list(
        csv.DictReader(
            open(DATA / "virus_names_zh_wikidata.tsv", encoding="utf-8"), delimiter="\t"
        )
    )
    return src


# ── entity resolution ──────────────────────────────────────────────────────
class Resolver:
    def __init__(self, src):
        self.src = src
        self.base = {}
        self.name_index = collections.defaultdict(set)
        self.display_names = collections.defaultdict(set)
        self.zh_by_entity = collections.defaultdict(list)
        self.slugs = {}
        self.used_slugs = set()
        self.alias_index = {}
        self.ambiguous = {}
        self.preferred_common = collections.defaultdict(set)
        self.stats = collections.Counter()
        self._cache = {}
        self._build()

    # -- registration ------------------------------------------------------
    def add_name(self, raw, entity, strong=False):
        if not raw:
            return
        s = str(raw).strip().strip('"').strip("'")
        if not s or len(s) > 160:
            return
        n = norm(s)
        if len(n) < 2:
            return
        self.name_index[n].add(entity)
        self.display_names[entity].add(s)
        if strong:
            b = base_norm(s)
            if b and b != n:
                self.name_index[b].add(entity)

    def lookup(self, raw):
        """Resolve against names registered before the alias map is frozen."""
        if not raw:
            return None
        for cand in (norm(raw), base_norm(raw)):
            if not cand:
                continue
            ents = self.name_index.get(cand)
            if ents and len(ents) == 1:
                return next(iter(ents))
        return None

    def resolve(self, raw):
        if not raw:
            return None
        key = str(raw)
        if key in self._cache:
            return self._cache[key]
        result = self._resolve_uncached(key)
        self._cache[key] = result
        return result

    def _resolve_uncached(self, raw):
        candidates = [norm(raw), base_norm(raw)]
        # quoted / parenthesised variants
        s = str(raw).strip()
        if s.startswith('"') and s.endswith('"'):
            candidates.append(norm(s.strip('"')))
        if "(" in s and ")" in s:
            candidates.append(norm(re.sub(r"\([^)]*\)", "", s)))
        for cand in candidates:
            if not cand:
                continue
            if cand in self.alias_index:
                return self.alias_index[cand]
            ents = self.name_index.get(cand)
            if ents and len(ents) == 1:
                return next(iter(ents))
        return None

    # -- build -------------------------------------------------------------
    def _build(self):
        directory = self.src["directory"]
        for rec in directory:
            raw_name = (rec.get("name") or "").strip()
            if not raw_name:
                continue
            ictv = clean_display_name(raw_name, raw_name)
            if ictv != raw_name:
                self.stats["directory_names_cleaned"] += 1
                log(
                    "  ! cleaned directory name: %r -> %r"
                    % (raw_name[:80], ictv[:80])
                )
            slug = slugify(ictv)
            if slug in self.used_slugs:
                # deterministic across processes (PYTHONHASHSEED-independent)
                slug = slug + "-" + hashlib.sha1(ictv.encode("utf-8")).hexdigest()[:6]
            self.used_slugs.add(slug)
            self.base[ictv] = rec
            self.slugs[ictv] = slug
            self.add_name(ictv, ictv)
            for alias in rec.get("aliases") or []:
                self.add_name(alias, ictv, strong=True)

        # name_mapping.tsv: common names / abbreviations -> ICTV
        for row in self.src["name_mapping"]:
            ictv = self.lookup(row.get("ICTV_Name"))
            if not ictv:
                continue
            for key in ("Lookup_Key", "Common_Name", "Abbreviation"):
                self.add_name(row.get(key), ictv)
                n = norm(row.get(key))
                if n:
                    self.preferred_common[ictv].add(n)

        # virus_aliases.json: alias -> canonical variants
        aliases = self.src["aliases"]
        canon = aliases.get("canon") or []
        canon_ent = {}
        for idx, name in enumerate(canon):
            ent = self.lookup(name)
            if ent:
                canon_ent[idx] = ent
        for alias, idxs in (aliases.get("alias") or {}).items():
            if isinstance(idxs, int):
                idxs = [idxs]
            elif not isinstance(idxs, (list, tuple)):
                continue
            ents = {canon_ent[i] for i in idxs if i in canon_ent}
            if len(ents) == 1:
                self.add_name(alias, next(iter(ents)), strong=True)

        # vector merged names
        for rec in self.src["vectors"].get("viruses", []):
            ent = self.lookup(rec.get("ictv_name")) or self.lookup(rec.get("canonical_name"))
            if not ent:
                continue
            for key in ("canonical_name", "ictv_name"):
                self.add_name(rec.get(key), ent)
            for key in rec.get("matched_names") or []:
                self.add_name(key, ent)

        # gallery names
        for rec in self.src["gallery"]:
            ent = (
                self.lookup(rec.get("virus_ictv"))
                or self.lookup(rec.get("virus_canon"))
                or self.lookup(rec.get("virus_latin"))
            )
            if not ent:
                continue
            for key in ("virus", "virus_canon", "virus_ictv", "virus_latin"):
                self.add_name(rec.get(key), ent)

        # disease causal-virus names
        for rec in self.src["diseases"]:
            for v in (rec.get("viruses") or []) + (rec.get("viruses_curated") or []):
                if isinstance(v, str):
                    name = v
                else:
                    name = v.get("ictv_species") or v.get("virus")
                ent = self.lookup(name)
                if ent:
                    self.add_name(name, ent)

        # control strategy / detection names
        for rec in self.src["strategies"].get("strategies", []):
            for v in rec.get("viruses") or []:
                ent = self.lookup(v.get("i")) or self.lookup(v.get("n"))
                if ent:
                    self.add_name(v.get("i"), ent)
                    self.add_name(v.get("n"), ent)
        for v in self.src["strategies"].get("detection", {}).get("viruses", []):
            ent = self.lookup(v.get("i")) or self.lookup(v.get("n"))
            if ent:
                self.add_name(v.get("i"), ent)
                self.add_name(v.get("n"), ent)

        # regulatory names
        for rec in self.src["reg"]:
            ent = self.lookup(rec.get("virus_ictv_name")) or self.lookup(rec.get("virus_name_raw"))
            if ent:
                self.add_name(rec.get("virus_ictv_name"), ent)
                self.add_name(rec.get("virus_name_raw"), ent)

        # country-document mention names
        for country in self.src["mentions"]:
            for rec in country.get("viruses") or []:
                ent = self.lookup(rec.get("virus"))
                if ent:
                    self.add_name(rec.get("virus"), ent)
                    self.add_name(rec.get("matched_text"), ent)

        # outbreak explicit names
        for rec in self.src["outbreak"]:
            ent = self.lookup(rec.get("virus_ictv_name"))
            if ent:
                self.add_name(rec.get("virus_ictv_name"), ent)

        # EPPO preferred / alternative names
        for code, rec in self.src["eppo"].items():
            ent = self.lookup(rec.get("name"))
            if not ent:
                for name in rec.get("other_names") or []:
                    ent = self.lookup(name)
                    if ent:
                        break
            if ent:
                self.add_name(rec.get("name"), ent)
                for name in rec.get("other_names") or []:
                    self.add_name(name, ent)

        # DPV names
        for slug, rec in self.src["dpv"].items():
            ent = self.lookup(rec.get("species")) or self.lookup(rec.get("acronym"))
            if ent:
                self.add_name(rec.get("species"), ent)
                self.add_name(rec.get("acronym"), ent)

        # Chinese names
        for row in self.src["zh"]:
            ent = self.lookup(row.get("Target")) or self.lookup(row.get("English_Key"))
            zh = (row.get("Zh_Name") or "").strip()
            if ent and zh and CJK_RE.search(zh):
                self.zh_by_entity[ent].append(zh)
        for row in self.src["zh_wikidata"]:
            ent = self.lookup(row.get("en_name"))
            zh = (row.get("zh_name") or "").strip()
            if ent and zh and CJK_RE.search(zh):
                self.zh_by_entity[ent].append(zh)
        for row in self.src["name_mapping"]:
            key = (row.get("Lookup_Key") or "").strip()
            if not key or not CJK_RE.search(key):
                continue
            ent = self.lookup(row.get("ICTV_Name"))
            if ent:
                self.zh_by_entity[ent].append(key)

        # freeze alias index
        for n, ents in self.name_index.items():
            if len(ents) == 1:
                self.alias_index[n] = next(iter(ents))
                continue
            preferred = [e for e in ents if n in self.preferred_common.get(e, ())]
            if len(preferred) == 1:
                self.alias_index[n] = preferred[0]
            else:
                self.ambiguous[n] = sorted(ents)

        # choose display names / acronyms / synonyms
        for ictv, rec in self.base.items():
            names = self.display_names.get(ictv) or {ictv}
            common = self._choose_common_name(ictv, names)
            cleaned = clean_display_name(common, ictv)
            if cleaned != common:
                self.stats["display_names_cleaned"] += 1
                log("  ! cleaned display name: %r -> %r" % (common[:80], cleaned[:80]))
            self.base[ictv]["_display"] = cleaned
            self.base[ictv]["_zh"] = self._choose_zh(ictv)
            self.base[ictv]["_acronyms"] = self._choose_acronyms(ictv, names)
            self.base[ictv]["_synonyms"] = self._choose_synonyms(ictv, common, names)
            self.base[ictv]["_slug"] = self.slugs[ictv]

    # -- name selection ----------------------------------------------------
    @staticmethod
    def _looks_like_ictv(name: str) -> bool:
        s = norm(name)
        words = s.split()
        if len(words) < 2:
            return False
        if re.search(r"\b(virus|viroid)\b", s):
            return False
        return True

    def _choose_common_name(self, ictv, names):
        base = norm(ictv)
        preferred = self.preferred_common.get(ictv, set())
        best = None
        best_score = -1e9
        # sorted() keeps tie-breaking independent of PYTHONHASHSEED
        for name in sorted(str(x) for x in names):
            raw_name = str(name).strip()
            s = norm(name)
            if not s or len(s) < 5 or len(s) > 120:
                continue
            if not re.search(r"\b(virus|viroid)\b", s):
                continue
            # a name that belongs to another entity (e.g. a segment RNA) must
            # not become the display name of this entity
            owner = self.alias_index.get(s)
            if owner and owner != ictv:
                continue
            score = 0.0
            base_has_virus = bool(re.search(r"\b(virus|viroid)\b", base))
            if raw_name == ictv:
                score += 6 if base_has_virus else -8
            elif slugify(raw_name) == slugify(ictv):
                score -= 4
            if s in preferred:
                score += 7
            if re.search(r"(strain|isolate|variant|\[|\]|\(|\)|\bclone\b|\brna\s*\d\b)", s):
                score -= 25
            if " - " in s or re.search(r"-[a-z]", s):
                score -= 8
            if re.search(r"\b(?:virus|viroid)\s+\d+\b", s) or re.search(r"\d+$", s):
                score -= 14
            if re.search(r"\d{3,}", s):
                score -= 4
            if base_has_virus and len(s.split()) > len(base.split()) + 1:
                score -= 4
            if len(s) < 12:
                score -= 4
            score -= len(s) / 120.0
            if str(name)[:1].isupper():
                score += 0.5
            cap_words = sum(1 for w in str(name).split() if w[:1].isupper())
            if cap_words > 1:
                score -= 0.6 * (cap_words - 1)
            if score > best_score:
                best_score = score
                best = str(name).strip()
        if best:
            best = re.sub(
                r"\b(virus|viroid)\s+([a-z])$",
                lambda m: m.group(1) + " " + m.group(2).upper(),
                best,
            )
            if best[:1].islower():
                best = best[:1].upper() + best[1:]
            return best
        return ictv

    def _choose_zh(self, ictv):
        vals = uniq([z for z in self.zh_by_entity.get(ictv, []) if CJK_RE.search(z)])
        if not vals:
            return ""
        # prefer a short, pure-Chinese name without parentheses
        vals.sort(key=lambda z: (bool(re.search(r"[()（）]", z)), len(z)))
        return vals[0]

    @staticmethod
    def _choose_acronyms(ictv, names):
        out = []
        for name in names:
            s = str(name).strip()
            if not s or len(s) > 12:
                continue
            if re.fullmatch(r"[A-Z][A-Za-z0-9]{1,8}", s) and not re.search(
                r"virus|viroid", s, re.I
            ):
                if s.isupper() or re.search(r"[A-Z].*[0-9]", s):
                    out.append(s)
        out = uniq(out)
        out.sort(key=lambda s: (("-" in s) or ("/" in s), len(s)))
        return out[:4]

    def _choose_synonyms(self, ictv, display, names):
        base = norm(ictv)
        disp = norm(display)
        out = []
        seen = {base, disp}
        for seed in (base, disp):
            seen.add(re.sub(r"[^a-z0-9]+", " ", seed).strip())
        acr_norm = {norm(a) for a in self._choose_acronyms(ictv, names)}
        for name in names:
            s = str(name).strip()
            n = norm(s)
            if not n or n in seen:
                continue
            owner = self.alias_index.get(n)
            if owner and owner != ictv:
                continue
            # do not list strain/location suffixes of the display name itself
            if disp and (n.startswith(disp + " ") or n.startswith(disp + "-")):
                continue
            if re.fullmatch(r"[A-Z]{2,10}-[A-Z0-9]{1,10}", s):
                continue
            toks = n.split()
            if toks and toks[0] in acr_norm and len(toks) <= 3:
                continue
            if CJK_RE.search(s):
                continue
            if len(s) > 90:
                continue
            if re.search(r"(unidentified|uncultured|partial|strain|isolate|variant|\[|\])", n):
                continue
            if re.search(r"[()]", s):
                continue
            if re.search(r"\s-\s|-mild\b|-severe\b", n):
                continue
            if re.search(r"\b[A-Z]{2,}[A-Z0-9]*\d+\b", s) or re.search(r"\b\d+$", s):
                continue
            if re.search(r"\b[A-Z]{2,4}$", s) and not re.fullmatch(r"[A-Z0-9\-/]{2,10}", s):
                continue
            # strain acronyms such as tylcv-ir / tylcv-bou are not useful aliases
            if re.fullmatch(r"[a-z0-9]{2,10}-[a-z0-9]{1,10}", s):
                continue
            if re.fullmatch(r"[a-z]{2,8}", s):
                continue
            # drop bare species epithets such as "tristezae"
            if " " not in n and not re.fullmatch(r"[A-Z0-9\-/]{2,10}", s):
                continue
            dedupe = re.sub(r"[^a-z0-9]+", " ", n).strip()
            if dedupe in seen:
                continue
            seen.add(dedupe)
            out.append(s)
        out.sort(key=lambda s: (
            not bool(re.search(r"\b(virus|viroid)\b", s.lower())),
            not bool(re.fullmatch(r"[A-Z0-9\-/]{2,10}", s)),
            len(s),
        ))
        return out[:CAP_ALIASES_DISPLAY]


# ── helpers for aggregation ────────────────────────────────────────────────
def host_meta_map(tree):
    out = {}

    def walk(node, group=None, category=None):
        name = node.get("name")
        if name in ("Cultivated", "Wild / Other"):
            group = name
        for child in node.get("children") or []:
            walk(child, group, child.get("name") if child.get("name") else category)
        for host in node.get("hosts") or []:
            hname = host.get("name")
            if not hname:
                continue
            out[hname] = {
                "family": host.get("family") or "",
                "order": host.get("order") or "",
                "genus": host.get("genus") or "",
                "category": host.get("category") or category or "",
                "group": group or "",
                "cultivated": (group == "Cultivated")
                or (host.get("category") not in (None, "", "Wild / Other")),
            }

    for g in tree.get("groups") or []:
        walk(g)
    return out


def category_rank(key):
    return CONTROL_CATEGORY_RANK.get(key, 99)


# ── main builder ───────────────────────────────────────────────────────────
class Builder:
    def __init__(self, src, resolver, args):
        self.src = src
        self.R = resolver
        self.args = args
        self.host_meta = host_meta_map(src["hosttree"])
        self.stats = collections.Counter()
        self.unmatched = collections.Counter()
        self.entities = {}
        for ictv, rec in resolver.base.items():
            self.entities[ictv] = self._new_entity(ictv, rec)

    def _new_entity(self, ictv, rec):
        cov = self.src["coverage"].get(ictv, {})
        return {
            "ictv": ictv,
            "rec": rec,
            "cov": cov,
            "hosts": {},
            "vectors": {},
            "triplets": [],
            "diseases": [],
            "symptoms": [],
            "symptom_terms": collections.Counter(),
            "symptom_parts": collections.Counter(),
            "photos": [],
            "photo_sources": collections.Counter(),
            "regs": [],
            "mentions": [],
            "outbreaks": [],
            "control_strategies": [],
            "control_records": [],
            "detection_records": [],
            "primers": [],
            "primer_counts": collections.Counter(),
            "lamp": [],
            "eppo_codes": [],
            "dpv_entries": [],
            "litmin": [],
            "counts": {},
        }

    # -- 1. taxonomy / basic counts ---------------------------------------
    def build_basic(self):
        vector_meta = {}
        for vrec in self.src["vectors"].get("viruses", []):
            for key in (vrec.get("ictv_name"), vrec.get("canonical_name")):
                if key and key not in vector_meta:
                    vector_meta[key] = vrec
        for ictv, ent in self.entities.items():
            rec = ent["rec"]
            cov = ent["cov"]
            lineage = ""
            taxid = ""
            vrec = vector_meta.get(ictv) or vector_meta.get(rec.get("name"))
            if vrec:
                lineage = (vrec.get("lineage") or "").strip()
                taxid = str(vrec.get("taxid") or "").strip()
            lin = [x.strip() for x in lineage.split(";") if x.strip()]
            # Positional ranks need a real lineage.  A short record such as a
            # viroid's "Viruses incertae sedis; Pospiviroidae; Pospiviroid;
            # Pospiviroid fusituberis" puts family/genus/species in the first
            # slots, so mapping realm/kingdom/phylum/class positionally would
            # invent Kingdom=Pospiviroidae, Phylum=Pospiviroid, ...
            lineage_head = lin[0].strip().lower() if lin else ""
            placeholder_head = lineage_head in (
                "",
                "incertae sedis",
                "viruses incertae sedis",
                "unclassified",
            )
            # A 7-token lineage is a complete lineage minus the optional order
            # rank (Geminiviridae, Potyviridae, ...), so it still maps.  A
            # shorter lineage maps only when its first four tokens are real
            # single-word rank names; junk such as
            # "Riboviria; dsRNA viruses; unclassified dsRNA viruses" does not.
            def _rank_token_ok(tok):
                return bool(tok) and " " not in tok and tok[0].isupper() and "unclassified" not in tok.lower()

            full_ranks = (
                bool(lin)
                and not placeholder_head
                and len(lin) >= 4
                and all(_rank_token_ok(t) for t in lin[:4])
            )
            has_order_rank = full_ranks and len(lin) >= 8
            order = rec.get("order") or ""
            if not order and has_order_rank:
                order = lin[4]
            elif not order and full_ranks and len(lin) > 4 and lin[4].lower().endswith("virales"):
                order = lin[4]
            if len(lin) == 7 and full_ranks:
                family = rec.get("family") or cov.get("family") or lin[4]
                genus = rec.get("genus") or cov.get("genus") or lin[5]
            else:
                family = rec.get("family") or cov.get("family") or ""
                genus = rec.get("genus") or cov.get("genus") or ""
                if not family and has_order_rank and len(lin) > 5:
                    family = lin[5]
                if not genus and has_order_rank and len(lin) > 6:
                    # 9-token lineages carry a subfamily at index 6.
                    genus = lin[7] if len(lin) > 7 else lin[6]
            # 2026-11-29 fix: rank-suffix mapping instead of positional mapping.
            # Positional mapping shifted every rank by one when the lineage carries
            # a subphylum (e.g. Negarnaviricota > Polyploviricotina > Bunyaviricetes):
            # class was filled with the subphylum name (virology review P1).
            _RANK_SUFFIXES = (
                ("viricotina", "subphylum"),
                ("viricetidae", "subclass"),
                ("viricetes", "class"),
                ("viricota", "phylum"),
                ("virineae", "suborder"),
                ("virales", "order"),
                ("virinae", "subfamily"),
                ("viridae", "family"),
                ("viria", "realm"),
                ("virae", "kingdom"),
                ("virus", "genus"),
            )

            def _rank_of(tok):
                if " " in tok:
                    return "species"
                low = tok.lower()
                for _suf, _rk in _RANK_SUFFIXES:
                    if low.endswith(_suf):
                        return _rk
                return ""

            _ranks = {}
            for _tok in lin:
                _rk = _rank_of(_tok)
                if _rk and _rk not in _ranks:
                    _ranks[_rk] = _tok
            taxonomy = {
                "realm": _ranks.get("realm", ""),
                "kingdom": _ranks.get("kingdom", ""),
                "phylum": _ranks.get("phylum", ""),
                "subphylum": _ranks.get("subphylum", ""),
                "class": _ranks.get("class", ""),
                "order": order or _ranks.get("order", ""),
                "family": family or _ranks.get("family", ""),
                "genus": genus or _ranks.get("genus", ""),
                "species": rec.get("name") or ictv,
                "lineage": lineage,
            }
            genome = {
                "type": rec.get("genome") or "",
                "topology": rec.get("topology") or "",
                "length": rec.get("length") or cov.get("length") or 0,
                "n_full": rec.get("n_full", cov.get("n_full", 0)) or 0,
                "n_complete": rec.get("n_complete", cov.get("n_complete", 0)) or 0,
                "n_refseq": rec.get("n_refseq", 0) or 0,
                "n_hosts_metadata": cov.get("n_hosts_metadata", rec.get("host_metadata", 0)) or 0,
                "n_hosts_curated": cov.get("n_hosts_curated", rec.get("host_curated", 0)) or 0,
                "host_source": cov.get("host_source", "") or "",
                "n_countries": rec.get("n_countries", cov.get("n_countries", 0)) or 0,
                "year_min": rec.get("year_min"),
                "year_max": rec.get("year_max"),
                "primers_count": cov.get("primers_count", rec.get("n_primers", 0)) or 0,
                "primer_types": cov.get("primer_types", "") or "",
                "structures": cov.get("structure_proteins", rec.get("n_structures", 0)) or 0,
                "photos_count": cov.get("photos_count", rec.get("n_photos", 0)) or 0,
                "papers": cov.get("n_papers", rec.get("n_papers", 0)) or 0,
                "epmc": cov.get("n_epmc", 0) or 0,
                "has_epmc": cov.get("has_epmc", 0) or 0,
                "top_pmid": cov.get("epmc_top_pmid", "") or "",
                "top_doi": cov.get("epmc_top_doi", "") or "",
            }
            # Viroids (Pospiviroidae / Avsunviroidae and anything whose taxon
            # name says viroid) have a covalently closed circular genome; the
            # recorded length is the linearised/canonical unit length only.
            if is_viroid_entity(ictv, rec, family):
                genome["topology"] = "circular"
            dims = cov.get("dims_present") or []
            ent["taxonomy"] = taxonomy
            ent["genome"] = genome
            ent["taxid"] = taxid
            ent["dims"] = dims
            ent["countries_top"] = rec.get("countries_top") or []
            ent["counts"]["countries"] = genome["n_countries"]
            ent["counts"]["hosts"] = rec.get("host_count", 0) or 0
            ent["counts"]["vectors"] = rec.get("n_vectors", 0) or 0
            ent["counts"]["structures"] = genome["structures"]
            ent["counts"]["primers"] = genome["primers_count"]
            ent["counts"]["photos"] = genome["photos_count"]
            ent["counts"]["papers"] = genome["papers"]

    # -- 2. hosts ----------------------------------------------------------
    def build_hosts(self):
        for v, h, n, srcflag in self.src["hostfull"].get("pairs", []):
            ent_key = self.R.resolve(v)
            if not ent_key:
                self.unmatched["host_pairs"] += 1
                continue
            htax = self.src["hostfull"].get("htax", {}).get(h) or []
            if not htax or htax[0] != "Plant":
                continue
            hm = self.host_meta.get(h, {})
            row = self.entities[ent_key]["hosts"].setdefault(
                h,
                {
                    "host": h,
                    "family": hm.get("family") or (htax[2] if len(htax) > 2 else ""),
                    "order": hm.get("order") or (htax[1] if len(htax) > 1 else ""),
                    "genus": hm.get("genus") or "",
                    "category": hm.get("category") or "",
                    "cultivated": bool(hm.get("cultivated")),
                    "records": 0,
                    "sources": [],
                },
            )
            row["records"] += int(n or 0)
            if srcflag and srcflag not in row["sources"]:
                row["sources"].append(srcflag)
        for ent in self.entities.values():
            rows = list(ent["hosts"].values())
            rows.sort(key=lambda r: (-r["records"], r["host"]))
            ent["counts"]["hosts"] = len(rows) or ent["counts"].get("hosts", 0)
            ent["counts"]["cultivated_hosts"] = sum(1 for r in rows if r["cultivated"])
            ent["host_rows"] = rows
            ent["host_categories"] = collections.Counter(
                r["category"] for r in rows if r["category"]
            ).most_common()
            ent["hosts"] = {r["host"]: r for r in rows}  # compact for later lookups

    # -- 3. vectors / transmission ----------------------------------------
    def build_vectors(self):
        # optional evidence quotes from relations_assertions
        quote_by_virus = collections.defaultdict(list)
        for row in self.src["assertions"]:
            v = row.get("virus")
            if not v:
                continue
            quote_by_virus[norm(v)].append(row)

        for rec in self.src["vectors"].get("viruses", []):
            ent_key = self.R.resolve(rec.get("ictv_name")) or self.R.resolve(
                rec.get("canonical_name")
            )
            if not ent_key:
                continue
            ent = self.entities[ent_key]
            ent["vector_modes"] = uniq(
                list(ent.get("vector_modes", []))
                + list(rec.get("transmission_modes") or [])
                + list(rec.get("transmission_categories") or [])
            )
            ent["vector_routes"] = uniq(
                list(ent.get("vector_routes", [])) + list(rec.get("transmission_routes") or [])
            )
            ent["vector_sources"] = uniq(
                list(ent.get("vector_sources", [])) + list(rec.get("sources") or [])
            )
            quotes = quote_by_virus.get(norm(rec.get("canonical_name"))) or []
            for rel in rec.get("relationships") or []:
                vector = (rel.get("vector") or "").strip()
                if not vector:
                    continue
                row = ent["vectors"].setdefault(
                    vector,
                    {
                        "vector": vector,
                        "order": rel.get("vector_order") or "",
                        "family": rel.get("vector_family") or "",
                        "genus": rel.get("vector_genus") or "",
                        "hosts": [],
                        "modes": [],
                        "categories": [],
                        "dois": [],
                        "statuses": [],
                        "relationships": 0,
                    },
                )
                row["relationships"] += 1
                if rel.get("host") and rel["host"] not in row["hosts"]:
                    row["hosts"].append(rel["host"])
                if rel.get("transmission_mode") and rel["transmission_mode"] not in row["modes"]:
                    row["modes"].append(rel["transmission_mode"])
                if (
                    rel.get("transmission_category")
                    and rel["transmission_category"] not in row["categories"]
                ):
                    row["categories"].append(rel["transmission_category"])
                for k in ("doi_insect", "doi_transmission"):
                    if rel.get(k) and rel[k] not in row["dois"]:
                        row["dois"].append(rel[k])
                for st in rel.get("evidence_statuses") or []:
                    if st not in row["statuses"]:
                        row["statuses"].append(st)
                trip = {
                    "vector": vector,
                    "host": rel.get("host") or "",
                    "mode": rel.get("transmission_mode") or "",
                    "category": rel.get("transmission_category") or "",
                    "doi": rel.get("doi_transmission") or rel.get("doi_insect") or "",
                    "status": ", ".join(rel.get("evidence_statuses") or []),
                }
                if trip not in ent["triplets"]:
                    ent["triplets"].append(trip)
            # literature-only edges (when no structured relationship exists)
            if not rec.get("relationships"):
                for edge in (rec.get("lit") or {}).get("edges") or []:
                    target = edge.get("target")
                    if not target:
                        continue
                    # Only transmission evidence belongs in the vector table;
                    # "infects_host" edges name plants, not vectors.
                    if (edge.get("relation") or "transmitted_by") != "transmitted_by":
                        ent.setdefault("_nonvector_lit", set()).add(norm(target))
                        continue
                    row = ent["vectors"].setdefault(
                        target,
                        {
                            "vector": target,
                            "order": "",
                            "family": "",
                            "genus": "",
                            "hosts": [],
                            "modes": [],
                            "categories": [],
                            "dois": [],
                            "statuses": [],
                            "relationships": 0,
                        },
                    )
                    row["relationships"] += 1
                    if edge.get("doi") and edge["doi"] not in row["dois"]:
                        row["dois"].append(edge["doi"])
                    if edge.get("evidence") and edge["evidence"] not in row["modes"]:
                        row["modes"].append("文献: " + clip(edge["evidence"], 160))
                    trip = {
                        "vector": target,
                        "host": "",
                        "mode": clip(edge.get("evidence"), 200),
                        "category": "",
                        "doi": edge.get("doi") or "",
                        "status": "literature",
                    }
                    if trip not in ent["triplets"]:
                        ent["triplets"].append(trip)
            if quotes:
                ent["vector_quotes"] = quotes[:5]

        for ent in self.entities.values():
            rows = list(ent["vectors"].values())
            host_names = host_taxon_set(ent)
            family = (ent.get("taxonomy") or {}).get("family") or ""
            viroid = is_viroid_entity(ent["ictv"], ent["rec"], family)
            genus = (ent.get("taxonomy") or {}).get("genus") or ent["rec"].get("genus") or ""
            nepo = "nepovirus" in str(genus).lower()
            kept = []
            excluded = 0
            nepo_dropped = 0
            downgraded = []

            def has_transmission_evidence(row):
                modes = [m for m in (row.get("modes") or []) if str(m).strip()]
                cats = [
                    c
                    for c in (row.get("categories") or [])
                    if str(c).strip() and str(c).strip().lower() not in ("unknown", "n/a", "na")
                ]
                return bool(modes or cats)

            for row in rows:
                if viroid or is_plant_vector_name(row.get("vector"), host_names):
                    # host taxa and all viroid "vectors" are not vectors
                    excluded += 1
                    continue
                if (
                    nepo
                    and re.search(r"bemisia|trialeurodes|aphid|whitefly", row.get("vector") or "", re.I)
                    and not has_transmission_evidence(row)
                ):
                    # Nepoviruses are nematode-borne; a whitefly/aphid name with
                    # no transmission mode is an association artifact.
                    excluded += 1
                    nepo_dropped += 1
                    continue
                if not has_transmission_evidence(row):
                    # Keep the association, but do not present it as verified
                    # transmission evidence.
                    if "verified_fulltext" in row.get("statuses", []):
                        row["statuses"] = [s for s in row["statuses"] if s != "verified_fulltext"]
                    if "association_only" not in row["statuses"]:
                        row["statuses"].append("association_only")
                    downgraded.append(row.get("vector") or "")
                kept.append(row)
            if viroid:
                excluded = len(rows)  # every vector row is inapplicable
                kept = []
                # A viroid has no biological vector: clear the aggregate
                # transmission metadata as well, otherwise the Dossier shows
                # "Persistent, circulative" above an empty table.
                ent["vector_modes"] = []
                ent["vector_routes"] = []
                ent["vector_sources"] = []
                ent["vector_quotes"] = []
                ent["triplets"] = []
            # host-infection literature edges never became vector rows, but
            # they are part of the non-vector evidence that was rejected
            excluded += len(ent.pop("_nonvector_lit", ()) or ())
            ent["vectors_excluded_nonvector"] = excluded
            ent["vectors_excluded_genus_mismatch"] = nepo_dropped
            ent["vectors_downgraded_association_only"] = len(downgraded)
            if nepo_dropped:
                self.stats["vectors_excluded_nepovirus_arthropod"] += nepo_dropped
            if downgraded:
                self.stats["vectors_downgraded_association_only"] += len(downgraded)
                log_rows = getattr(self, "_vector_downgrade_log", [])
                log_rows.append((ent["ictv"], sorted(set(downgraded))))
                self._vector_downgrade_log = log_rows
            ent["vectors"] = {r["vector"]: r for r in kept}
            kept.sort(key=lambda r: (-r["relationships"], r["vector"]))
            ent["vector_rows"] = kept
            ent["counts"]["vectors"] = len(kept)
            ent["triplets"] = [
                t
                for t in ent["triplets"]
                if not viroid and not is_plant_vector_name(t.get("vector"), host_names)
            ][:CAP_TRIPLETS]
        if self.stats["vectors_excluded_nepovirus_arthropod"]:
            log(
                "  vectors: %d whitefly/aphid row(s) dropped from Nepovirus entities "
                "(no transmission evidence)"
                % self.stats["vectors_excluded_nepovirus_arthropod"]
            )
        if self.stats["vectors_downgraded_association_only"]:
            log(
                "  vectors: %d row(s) downgraded to association_only (no mode/category)"
                % self.stats["vectors_downgraded_association_only"]
            )
            for name, vectors in (getattr(self, "_vector_downgrade_log", []) or [])[:20]:
                log("    %s: %s" % (name, ", ".join(vectors[:6])))

    # -- 4. diseases -------------------------------------------------------
    def build_diseases(self):
        for dis in self.src["diseases"]:
            per_entity = collections.defaultdict(list)
            for v in dis.get("viruses") or []:
                if not isinstance(v, dict):
                    continue
                ent = self.R.resolve(v.get("ictv_species")) or self.R.resolve(v.get("virus"))
                if ent:
                    per_entity[ent].append(v)
            for name in dis.get("viruses_curated") or []:
                ent = self.R.resolve(name)
                if ent and not per_entity.get(ent):
                    per_entity[ent].append({"virus": name, "source": "curated"})
            for ent_key, links in per_entity.items():
                best = None
                for link in links:
                    rank = 0 if (link.get("evidence_status") in ("supported", "curated")) else 1
                    if best is None or rank < best[0]:
                        best = (rank, link)
                link = best[1] if best else {}
                pvd = dis.get("pvdcdb") or {}
                pp = dis.get("plantpad") or {}
                modules = []
                for key, mod in (pp.get("modules") or {}).items():
                    if not isinstance(mod, dict):
                        continue
                    text = clip(mod.get("text"), 700)
                    if not text:
                        continue
                    modules.append(
                        {
                            "key": key,
                            "label_en": mod.get("label_en") or "",
                            "label_zh": mod.get("label_zh") or "",
                            "text": text,
                        }
                    )
                row = {
                    "id": dis.get("disease_id") or "",
                    "name": dis.get("name") or "",
                    "confidence": dis.get("confidence") or "",
                    "n_supported": dis.get("n_supported", 0) or 0,
                    "n_candidate": dis.get("n_candidate", 0) or 0,
                    "virus_name": link.get("virus") or "",
                    "evidence": {
                        "source": link.get("source") or "",
                        "match": link.get("match") or "",
                        "name_match": link.get("name_match") or "",
                        "status": link.get("evidence_status") or "",
                        "doi": link.get("doi") or "",
                        "pmid": link.get("pmid") or "",
                        "sentence": clip(link.get("evidence_sentence") or link.get("snippet"), 600),
                    },
                    "pvdcdb": {
                        "id": pvd.get("public_id") or "",
                        "url": pvd.get("url") or "",
                        "symptoms": [
                            s.get("label_zh") and f"{s.get('label_zh')} {s.get('label_en')}".strip()
                            or s.get("label_en") or ""
                            for s in pvd.get("symptoms") or []
                        ],
                        "note": pvd.get("evidence_note") or "",
                    },
                    "plantpad": {
                        "url": pp.get("url") or "",
                        "crop": ((pp.get("host") or {}).get("crop") or ""),
                        "crop_type": ((pp.get("host") or {}).get("crop_type") or ""),
                        "modules": modules[:8],
                    },
                    "url": "/diseases/dossier.html?disease=" + str(dis.get("disease_id") or ""),
                }
                self.entities[ent_key]["diseases"].append(row)
        for ent in self.entities.values():
            rows = ent["diseases"]
            rows.sort(
                key=lambda r: (
                    0 if r["evidence"]["status"] in ("supported", "curated") else 1,
                    r["name"],
                )
            )
            ent["counts"]["diseases"] = len(rows)

    # -- 5. symptoms -------------------------------------------------------
    def _add_symptom(self, ent_key, rec, source_label, seen):
        host = rec.get("host_latin") or rec.get("host_cn") or ""
        symptoms = rec.get("symptoms_std") or rec.get("symptoms") or ""
        parts = rec.get("parts_std") or rec.get("parts") or ""
        key = (norm(host), norm(symptoms), norm(parts), norm(rec.get("source") or source_label))
        if not symptoms or key in seen:
            return
        seen.add(key)
        refs = []
        for ref in (rec.get("refs") or [])[:4]:
            if isinstance(ref, dict):
                refs.append(
                    {
                        "t": ref.get("t") or ref.get("title") or "",
                        "q": clip(ref.get("q"), 200),
                        "u": web_url(ref.get("u") or ref.get("url")),
                    }
                )
        grade = (
            rec.get("evidence_grade")
            or rec.get("grade")
            or rec.get("verify_status")
            or rec.get("confidence")
            or ""
        )
        row = {
            "host": host,
            "host_cn": rec.get("host_cn") or "",
            "family": (self.host_meta.get(host) or {}).get("family") or "",
            "symptoms": split_terms(symptoms),
            "symptoms_raw": clip(symptoms, 500),
            "parts": split_terms(parts),
            "source": rec.get("source") or source_label,
            "grade": grade,
            "refs": refs,
        }
        ent = self.entities[ent_key]
        ent["symptoms"].append(row)
        for term in row["symptoms"]:
            ent["symptom_terms"][term] += 1
        for part in row["parts"]:
            ent["symptom_parts"][part] += 1

    def build_symptoms(self):
        seen = collections.defaultdict(set)
        for rec in self.src["symptoms"]:
            ent = (
                self.R.resolve(rec.get("ictv"))
                or self.R.resolve(rec.get("canon"))
                or self.R.resolve(rec.get("virus"))
                or self.R.resolve(rec.get("virus_raw"))
            )
            if not ent:
                self.unmatched["symptom_records"] += 1
                continue
            self._add_symptom(ent, rec, "symptom_records", seen[ent])
        for rec in self.src["symptom_table"]:
            ent = (
                self.R.resolve(rec.get("ictv"))
                or self.R.resolve(rec.get("canon"))
                or self.R.resolve(rec.get("virus"))
            )
            if not ent:
                self.unmatched["symptom_table"] += 1
                continue
            self._add_symptom(ent, rec, "symptom_table", seen[ent])
        for rec in self.src["supplement"]:
            ent = (
                self.R.resolve(rec.get("ictv"))
                or self.R.resolve(rec.get("virus"))
                or self.R.resolve(rec.get("virus_raw"))
            )
            if not ent:
                self.unmatched["symptom_supplement"] += 1
                continue
            self._add_symptom(ent, rec, "symptom_supplement", seen[ent])
        for ent in self.entities.values():
            rows = ent["symptoms"]
            rows.sort(
                key=lambda r: (
                    GRADE_RANK.get(str(r["grade"]).lower(), 6),
                    r["host"],
                    r["symptoms_raw"],
                )
            )
            ent["symptom_rows"] = rows[:CAP_SYMPTOM_ROWS]
            ent["counts"]["symptoms"] = len(rows)
            ent["symptom_terms_top"] = ent["symptom_terms"].most_common(30)
            ent["symptom_parts_top"] = ent["symptom_parts"].most_common(15)

    # -- 6. photos ---------------------------------------------------------
    def build_photos(self):
        seen = collections.defaultdict(set)
        for rec in self.src["gallery"]:
            ent = (
                self.R.resolve(rec.get("virus_ictv"))
                or self.R.resolve(rec.get("virus_canon"))
                or self.R.resolve(rec.get("virus_latin"))
                or self.R.resolve(rec.get("virus"))
            )
            if not ent:
                continue
            full = web_url(rec.get("full"))
            thumb = web_url(rec.get("thumb"))
            key = full or rec.get("photo_id") or ""
            if not key or key in seen[ent]:
                continue
            seen[ent].add(key)
            hosts = uniq(
                [
                    label_value(x)
                    for x in (rec.get("hosts") or [])
                    + (rec.get("hosts_latin") or [])
                    + (rec.get("hosts_cn") or [])
                    if label_value(x)
                ]
            )
            row = {
                "id": rec.get("photo_id") or "",
                "thumb": thumb,
                "full": full,
                "caption": clip(rec.get("caption"), 500),
                "hosts": hosts[:4],
                "symptoms": (rec.get("symptoms_std") or rec.get("symptoms") or [])[:6],
                "parts": (rec.get("parts_std") or rec.get("parts") or [])[:6],
                "source": rec.get("source") or "",
                "page": web_url(rec.get("page")),
                "photographer": clip(rec.get("photographer"), 160),
                "license": clip(rec.get("license"), 160),
                "doi": rec.get("doi") or "",
                "code": rec.get("code") or "",
            }
            ent_obj = self.entities[ent]
            ent_obj["photos"].append(row)
            ent_obj["photo_sources"][row["source"]] += 1
        for ent in self.entities.values():
            rows = ent["photos"]
            rows.sort(
                key=lambda r: (
                    PHOTO_SOURCE_RANK.get(r["source"], 9),
                    r["id"],
                )
            )
            ent["photo_rows"] = rows[:CAP_PHOTOS]
            ent["counts"]["photos"] = len(rows) or ent["counts"].get("photos", 0)
            ent["photo_sources_top"] = ent["photo_sources"].most_common()

    # -- 7. regulations + country document mentions ------------------------
    def build_regulations(self):
        for rec in self.src["reg"]:
            ent = self.R.resolve(rec.get("virus_ictv_name")) or self.R.resolve(
                rec.get("virus_name_raw")
            )
            if not ent:
                self.unmatched["regulatory"] += 1
                continue
            row = {
                "status_id": rec.get("status_id") or "",
                "jurisdiction": rec.get("jurisdiction_name") or rec.get("jurisdiction_id") or "",
                "jurisdiction_id": rec.get("jurisdiction_id") or "",
                "iso3": rec.get("iso3") or "",
                "region": rec.get("region") or "",
                "authority": rec.get("authority") or "",
                "coverage": rec.get("coverage") or "",
                "status_raw": rec.get("status_raw") or "",
                "status_group": rec.get("status_group") or "",
                "year": rec.get("year_added") or "",
                "effective_date": rec.get("effective_date") or "",
                "section": clip(rec.get("section"), 300),
                "plant_material": clip(rec.get("plant_material"), 300),
                "source_url": web_url(rec.get("source_url")),
                "match_status": rec.get("match_status") or "",
                "eppo_code": rec.get("eppo_code") or "",
            }
            self.entities[ent]["regs"].append(row)
            if row["eppo_code"]:
                self.entities[ent]["eppo_codes"].append(row["eppo_code"])
        for country in self.src["mentions"]:
            for rec in country.get("viruses") or []:
                ent = self.R.resolve(rec.get("virus"))
                if not ent:
                    self.unmatched["country_mentions"] += 1
                    continue
                row = {
                    "country": country.get("country") or "",
                    "matched_text": rec.get("matched_text") or "",
                    "evidence": clip(rec.get("evidence"), 500),
                    "source_file": rec.get("source_file") or "",
                    "source_url": web_url(rec.get("source_url")),
                }
                self.entities[ent]["mentions"].append(row)
        for ent in self.entities.values():
            regs = uniq(ent["regs"], key=lambda r: r["status_id"] or json.dumps(r, sort_keys=True))
            regs.sort(
                key=lambda r: (
                    r["jurisdiction"],
                    r["status_group"],
                    str(r["year"]),
                )
            )
            ent["reg_rows"] = regs[:CAP_REG_ROWS]
            ent["counts"]["regulations"] = len(regs)
            ent["counts"]["jurisdictions"] = len(
                {r["iso3"] or r["jurisdiction_id"] for r in regs if r["iso3"] or r["jurisdiction_id"]}
            )
            ent["reg_groups"] = collections.Counter(
                r["status_group"] for r in regs if r["status_group"]
            ).most_common()
            mentions = uniq(
                ent["mentions"],
                key=lambda r: (r["country"], r["source_file"], r["evidence"]),
            )
            mentions.sort(key=lambda r: (r["country"], r["matched_text"]))
            ent["mention_rows"] = mentions[:CAP_MENTIONS]
            ent["counts"]["mentions"] = len(mentions)

    # -- 8. outbreak / quarantine reports ---------------------------------
    def build_outbreaks(self):
        def add(ent_key, ev, match_kind):
            row = {
                "id": ev.get("event_id") or "",
                "date": ev.get("date") or ev.get("date_published") or "",
                "country": ev.get("country_raw") or "",
                "iso3": ev.get("country_iso3") or "",
                "source": ev.get("source_name") or ev.get("source_id") or "",
                "source_id": ev.get("source_id") or "",
                "tier": ev.get("tier") or "",
                "type": ev.get("event_type") or ev.get("category") or "",
                "title": clip(ev.get("title"), 500),
                "summary": clip(ev.get("summary"), 900),
                "pest": clip(ev.get("pest_name_raw"), 300),
                "host": clip(ev.get("host_name_raw"), 200),
                "url": web_url(ev.get("source_url")),
                "match": match_kind,
            }
            self.entities[ent_key]["outbreaks"].append(row)

        for ev in self.src["outbreak"]:
            ent = self.R.resolve(ev.get("virus_ictv_name"))
            if ent:
                add(ent, ev, "explicit")
        if not self.args.no_outbreak_text:
            trie = self._outbreak_trie()
            for ev in self.src["outbreak"]:
                if ev.get("virus_ictv_name") and self.R.resolve(ev.get("virus_ictv_name")):
                    continue
                text = " ".join(
                    str(ev.get(k) or "")
                    for k in ("title", "summary", "pest_name_raw", "host_name_raw")
                )
                toks = tokens(text)
                if not toks:
                    continue
                found = {}
                for i in range(len(toks)):
                    node = trie
                    for j in range(i, min(len(toks), i + 15)):
                        node = node.get(toks[j])
                        if node is None:
                            break
                        for ent_key, alen in node.get("#", ()):
                            if alen > found.get(ent_key, 0):
                                found[ent_key] = alen
                for ent_key, _alen in sorted(found.items(), key=lambda kv: -kv[1])[:3]:
                    add(ent_key, ev, "text")
        for ent in self.entities.values():
            rows = uniq(
                ent["outbreaks"],
                key=lambda r: r["id"] or (r["title"], r["date"]),
            )
            rows.sort(key=lambda r: (r["date"] or "", r["title"]), reverse=True)
            ent["outbreak_rows"] = rows[:CAP_OUTBREAKS]
            ent["counts"]["outbreaks"] = len(rows)
            ent["outbreak_sources"] = collections.Counter(
                r["source"] for r in rows if r["source"]
            ).most_common()

    def _outbreak_trie(self):
        trie = {}
        for ent_key, ent in self.entities.items():
            rec = ent["rec"]
            aliases = set(self.R.display_names.get(ent_key) or ())
            aliases.add(rec.get("_display") or ent_key)
            aliases.add(ent_key)
            for a in rec.get("_acronyms") or []:
                aliases.add(a)
            for alias in aliases:
                key = self._outbreak_alias_key(alias)
                if not key:
                    continue
                node = trie
                for tok in key:
                    node = node.setdefault(tok, {})
                node.setdefault("#", []).append((ent_key, len(key)))
        return trie

    @staticmethod
    def _outbreak_alias_key(alias):
        raw = str(alias or "").strip()
        toks = tuple(tokens(raw))
        if not toks:
            return None
        if len(toks) == 1:
            tok = toks[0]
            if len(tok) < 4 or tok in STOP_TOKENS:
                return None
            if not (raw.isupper() or (len(tok) >= 5 and tok.isalnum())):
                return None
            return toks
        if len(toks) > 14:
            return None
        joined = " ".join(toks)
        if any(
            bad in joined
            for bad in (
                "unidentified",
                "uncultured",
                "partial",
                "strain",
                "isolate",
                "variant",
                "spp",
                "sp ",
            )
        ):
            return None
        specific = [
            t for t in toks if t not in STOP_TOKENS and t not in GENUS_TOKENS and len(t) > 1
        ]
        if not specific:
            return None
        return toks

    # -- 9. control --------------------------------------------------------
    def build_control(self):
        strat_meta = {
            s["id"]: s for s in self.src["strategies"].get("strategies", []) if s.get("id")
        }
        for s in self.src["strategies"].get("strategies", []):
            for v in s.get("viruses") or []:
                ent = self.R.resolve(v.get("i")) or self.R.resolve(v.get("n"))
                if not ent:
                    continue
                row = {
                    "id": s.get("id") or "",
                    "key": s.get("key") or "",
                    "name_zh": s.get("name_zh") or "",
                    "name_en": s.get("name_en") or "",
                    "desc_zh": clip(s.get("desc_zh"), 500),
                    "desc_en": clip(s.get("desc_en"), 500),
                    "confidence": v.get("c") or "",
                    "quote": clip(v.get("x"), 700),
                    "source": v.get("s") or "",
                    "mode": clip(v.get("m"), 300),
                    "counts": {
                        "photos": v.get("p", 0) or 0,
                        "triplets": v.get("t", 0) or 0,
                        "lamp": v.get("l", 0) or 0,
                        "vectors": v.get("v", 0) or 0,
                        "hosts": v.get("h", 0) or 0,
                    },
                    "eppo_code": v.get("e") or "",
                }
                self.entities[ent]["control_strategies"].append(row)
                if v.get("e"):
                    self.entities[ent]["eppo_codes"].append(v["e"])

        vocab = {v["key"]: v for v in self.src["control"].get("vocabulary", [])}
        for rec in self.src["control"].get("records", []):
            ent = self.R.resolve(rec.get("virus"))
            if not ent:
                self.unmatched["control_records"] += 1
                continue
            cat = rec.get("method_category") or ""
            v = vocab.get(cat, {})
            row = {
                "id": rec.get("record_id") or "",
                "category": cat,
                "category_label_en": v.get("label_en") or cat,
                "category_label_zh": v.get("label_zh") or "",
                "method_label": clip(rec.get("method_label"), 300),
                "action": clip(rec.get("action_text"), 700),
                "confidence": rec.get("confidence") or "",
                "evidence_class": rec.get("evidence_class") or "",
                "evidence_note": clip(rec.get("evidence_note"), 500),
                "n_evidence": rec.get("n_evidence", 0) or 0,
                "reference": clip(rec.get("reference"), 300),
                "url": web_url(rec.get("url")),
                "eppo_code": rec.get("eppo_code") or "",
            }
            if cat in DETECTION_CATEGORIES:
                self.entities[ent]["detection_records"].append(row)
            else:
                self.entities[ent]["control_records"].append(row)
            if rec.get("eppo_code"):
                self.entities[ent]["eppo_codes"].append(rec["eppo_code"])

        for ent in self.entities.values():
            strategies = uniq(ent["control_strategies"], key=lambda r: r["id"])
            strategies.sort(key=lambda r: r["id"])
            viroid = is_viroid_entity(
                ent["ictv"], ent["rec"], (ent.get("taxonomy") or {}).get("family") or ""
            )
            excluded_vector_strategies = 0
            if viroid:
                # Viroids have no arthropod vector; a "vector management" or
                # "vector monitoring" strategy would quote a vector count that
                # the Dossier itself no longer shows.
                before = len(strategies)
                strategies = [
                    r for r in strategies if r.get("key") not in VIROID_EXCLUDED_STRATEGY_KEYS
                ]
                excluded_vector_strategies = before - len(strategies)
                for r in strategies:
                    # rows inherited the entity-level vector transmission mode
                    # and vector count; neither applies to a viroid.
                    r["mode"] = ""
                    if isinstance(r.get("counts"), dict):
                        r["counts"]["vectors"] = 0
            ent["control_excluded_vector_strategies"] = excluded_vector_strategies
            if excluded_vector_strategies:
                self.stats["control_strategies_excluded_viroid_vector"] += excluded_vector_strategies
            # Keep the unfiltered list in sync so finalize()'s count and the
            # "no strategies" section gate see the filtered rows.
            ent["control_strategies"] = strategies
            ent["control_strategy_rows"] = strategies[:CAP_CONTROL_STRATEGIES]
            ent["counts"]["control_strategies"] = len(strategies)
            records = uniq(ent["control_records"], key=lambda r: r["id"])
            records.sort(key=lambda r: (category_rank(r["category"]), r["id"]))
            ent["control_rows"] = records[:CAP_CONTROL_RECORDS]
            ent["counts"]["control_records"] = len(records)
            det = uniq(ent["detection_records"], key=lambda r: r["id"])
            det.sort(key=lambda r: (category_rank(r["category"]), r["id"]))
            ent["detection_rows"] = det[:CAP_CONTROL_RECORDS]
            ent["counts"]["detection_records"] = len(det)
        if self.stats["control_strategies_excluded_viroid_vector"]:
            log(
                "  control: %d vector-management/monitoring strategy row(s) removed "
                "from viroid entities"
                % self.stats["control_strategies_excluded_viroid_vector"]
            )

    # -- 10. detection assays ---------------------------------------------
    def build_detection(self):
        # summary counts from control_strategies.detection.viruses
        for v in self.src["strategies"].get("detection", {}).get("viruses", []):
            ent = self.R.resolve(v.get("i")) or self.R.resolve(v.get("n"))
            if not ent:
                continue
            self.entities[ent]["det_summary"] = {
                "pcr_pairs": v.get("p", 0) or 0,
                "lamp_sets": v.get("l", 0) or 0,
                "serology": v.get("s", 0) or 0,
                "hybridization": v.get("h", 0) or 0,
                "sequencing": v.get("g", 0) or 0,
                "eppo_code": v.get("e") or "",
            }
            if v.get("e"):
                self.entities[ent]["eppo_codes"].append(v["e"])

        # detailed PCR/qPCR rows
        primer_path = DATA / "primers" / "primer_reference.tsv"
        if primer_path.exists():
            with open(primer_path, encoding="utf-8", errors="replace") as fh:
                for rec in csv.DictReader(fh, delimiter="\t"):
                    ent = self.R.resolve(rec.get("Species"))
                    if not ent:
                        continue
                    typ = (rec.get("Type") or "").strip() or "PCR"
                    self.entities[ent]["primer_counts"][typ] += 1
                    keep = CAP_PRIMERS_PER_TYPE.get(typ, 4)
                    ent_obj = self.entities[ent]
                    if sum(1 for r in ent_obj["primers"] if r["type"] == typ) >= keep:
                        continue
                    try:
                        penalty = float(rec.get("Penalty") or 0)
                    except ValueError:
                        penalty = 0.0
                    row = {
                        "id": rec.get("Pair_ID") or "",
                        "type": typ,
                        "segment": rec.get("Segment") or "",
                        "family": rec.get("Family") or "",
                        "genus": rec.get("Genus") or "",
                        "forward": rec.get("Fwd_Seq") or "",
                        "reverse": rec.get("Rev_Seq") or "",
                        "probe": rec.get("Probe_Seq") or "",
                        "fwd_tm": rec.get("Fwd_Tm") or "",
                        "rev_tm": rec.get("Rev_Tm") or "",
                        "probe_tm": rec.get("Probe_Tm") or "",
                        "product": rec.get("Product") or "",
                        "degeneracy": rec.get("Total_Degeneracy") or "",
                        "method": rec.get("Method") or "",
                        "penalty": penalty,
                    }
                    ent_obj["primers"].append(row)

        # LAMP sets
        lamp_path = ROOT / "src/tools/virus_primer" / "designed_lamp" / "lamp_sets_display.tsv"
        if lamp_path.exists():
            with open(lamp_path, encoding="utf-8", errors="replace") as fh:
                for rec in csv.DictReader(fh, delimiter="\t"):
                    ent = self.R.resolve(rec.get("species"))
                    if not ent:
                        continue
                    ent_obj = self.entities[ent]
                    ent_obj.setdefault("lamp_total", 0)
                    ent_obj["lamp_total"] += 1
                    if len(ent_obj["lamp"]) >= CAP_LAMP:
                        continue
                    try:
                        score = float(rec.get("score") or 0)
                    except ValueError:
                        score = 0.0
                    ent_obj["lamp"].append(
                        {
                            "rank": rec.get("rank") or "",
                            "score": score,
                            "method": rec.get("method") or "",
                            "product_bp": rec.get("product_bp") or "",
                            "f3": rec.get("f3_seq") or "",
                            "b3": rec.get("b3_seq") or "",
                            "fip": rec.get("fip_seq") or "",
                            "bip": rec.get("bip_seq") or "",
                            "lf": rec.get("lf_seq") or "",
                            "lb": rec.get("lb_seq") or "",
                            "f3_tm": rec.get("f3_tm") or "",
                            "b3_tm": rec.get("b3_tm") or "",
                            "fip_tm": rec.get("fip_tm") or "",
                            "bip_tm": rec.get("bip_tm") or "",
                            "lf_tm": rec.get("lf_tm") or "",
                            "lb_tm": rec.get("lb_tm") or "",
                            "recommendation": rec.get("recommendation") or "",
                        }
                    )

        for ent in self.entities.values():
            ent["primers"].sort(key=lambda r: (r["type"], r["penalty"], r["id"]))
            ent["lamp"].sort(key=lambda r: (-r["score"], r["rank"]))
            det = ent.get("det_summary") or {}
            total_pairs = sum(ent["primer_counts"].values()) or det.get("pcr_pairs", 0)
            ent["counts"]["primers"] = total_pairs
            ent["counts"]["primer_types"] = dict(ent["primer_counts"])
            ent["counts"]["lamp"] = ent.get("lamp_total", det.get("lamp_sets", 0))
            ent["counts"]["serology"] = det.get("serology", 0)
            ent["counts"]["hybridization"] = det.get("hybridization", 0)
            ent["counts"]["sequencing"] = det.get("sequencing", 0)

    # -- 11. EPPO ----------------------------------------------------------
    def build_eppo(self):
        # code -> entity from several local tables
        code_ent = collections.defaultdict(set)
        for rec in self.src["control"].get("taxa", []):
            ent = self.R.resolve(rec.get("virus"))
            if ent and rec.get("eppo_code"):
                code_ent[rec["eppo_code"]].add(ent)
        for rec in self.src["control"].get("records", []):
            ent = self.R.resolve(rec.get("virus"))
            if ent and rec.get("eppo_code"):
                code_ent[rec["eppo_code"]].add(ent)
        for rec in self.src["reg"]:
            ent = self.R.resolve(rec.get("virus_ictv_name")) or self.R.resolve(
                rec.get("virus_name_raw")
            )
            if ent and rec.get("eppo_code"):
                code_ent[rec["eppo_code"]].add(ent)
        for rec in self.src["gallery"]:
            ent = (
                self.R.resolve(rec.get("virus_ictv"))
                or self.R.resolve(rec.get("virus_canon"))
                or self.R.resolve(rec.get("virus"))
            )
            if ent and rec.get("code"):
                code_ent[rec["code"]].add(ent)
        for rec in self.src["diseases"]:
            if rec.get("eppo_code"):
                for v in rec.get("viruses") or []:
                    ent = self.R.resolve(v.get("ictv_species")) or self.R.resolve(v.get("virus"))
                    if ent:
                        code_ent[rec["eppo_code"]].add(ent)
        for code, rec in self.src["eppo"].items():
            ent = self.R.resolve(rec.get("name"))
            if ent:
                code_ent[code].add(ent)
        eppo_name_ent = {
            code: next(iter(ents)) for code, ents in code_ent.items() if len(ents) == 1
        }

        for code, ents in code_ent.items():
            if len(ents) != 1:
                continue
            ent = next(iter(ents))
            self.entities[ent]["eppo_codes"].append(code)

        for ent in self.entities.values():
            codes = uniq(ent["eppo_codes"])
            candidates = [c for c in codes if c in self.src["eppo"]]
            entry = None
            if candidates:
                entry = self.src["eppo"][candidates[0]]
            else:
                # fall back to a name match against EPPO preferred names
                for code, ent_key in eppo_name_ent.items():
                    if ent_key == ent["ictv"]:
                        entry = self.src["eppo"].get(code)
                        if entry:
                            codes.append(code)
                        break
            if not entry:
                continue
            sections = []
            for sec in entry.get("sections") or []:
                full = html_to_text(sec.get("html") or "")
                if not full:
                    continue
                # Rights policy: EPPO datasheets are all-rights-reserved, so
                # keep the structure (title, length) but never the body text.
                sections.append(
                    {
                        "title": sec.get("title") or "",
                        "text": "",
                        "external_only": True,
                        "full_text_chars": len(full),
                        "excerpted": False,
                    }
                )
            ent["eppo"] = {
                "code": entry.get("code") or (candidates[0] if candidates else ""),
                "name": entry.get("name") or "",
                "taxonomic_position": clip(entry.get("taxonomic_position"), 600),
                "other_names": (entry.get("other_names") or [])[:20],
                "url": web_url(entry.get("url")),
                "sections": sections,
                "references_count": entry.get("references_count", 0) or 0,
            }
            ent["counts"]["eppo"] = 1

    # -- 12. DPV -----------------------------------------------------------
    def build_dpv(self):
        by_entity = collections.defaultdict(list)
        for slug, rec in self.src["dpv"].items():
            ent = self.R.resolve(rec.get("species"))
            if not ent:
                ent = self.R.resolve(rec.get("acronym"))
            if ent:
                by_entity[ent].append((slug, rec))
        for ent_key, entries in by_entity.items():
            # prefer the entry whose species is the entity's common name
            entries.sort(key=lambda pair: (norm(pair[1].get("species")) != norm(
                self.entities[ent_key]["rec"].get("_display") or ""
            ), pair[1].get("dpv_no") or ""))
            slug, rec = entries[0]
            sections = []
            for sec in rec.get("sections") or []:
                full = (sec.get("text") or "").strip()
                if not full:
                    continue
                # Rights policy: DPV descriptions are subscription-copyrighted,
                # so keep the structure (title, length) but never the body text.
                sections.append(
                    {
                        "title": sec.get("title") or "",
                        "text": "",
                        "external_only": True,
                        "full_text_chars": len(full),
                        "excerpted": False,
                    }
                )
            self.entities[ent_key]["dpv"] = {
                "slug": slug,
                "no": rec.get("dpv_no") or "",
                "date": rec.get("date") or "",
                "authors": rec.get("authors") or "",
                "family": rec.get("family") or "",
                "genus": rec.get("genus") or "",
                "species": rec.get("species") or "",
                "acronym": rec.get("acronym") or "",
                "url": web_url(rec.get("url")),
                "sections": sections,
            }
            self.entities[ent_key]["counts"]["dpv"] = 1

    # -- 13. literature ----------------------------------------------------
    def build_literature(self):
        for ent_key, ent in self.entities.items():
            key = norm(ent["rec"].get("_display") or ent_key)
            lit = self.src["litmin"].get(key)
            if not lit:
                lit = self.src["litmin"].get(norm(ent_key))
            if lit:
                ent["litmin"] = {
                    "mentions": lit.get("n", 0) or 0,
                    "supported": lit.get("s", 0) or 0,
                    "vector": lit.get("vector", 0) or 0,
                    "host": lit.get("host", 0) or 0,
                    "impact": lit.get("impact", 0) or 0,
                    "resistance": lit.get("resistance", 0) or 0,
                    "vector_supported": lit.get("vector_s", 0) or 0,
                    "host_supported": lit.get("host_s", 0) or 0,
                }
                ent["counts"]["lit_mentions"] = lit.get("n", 0) or 0
            ent["counts"]["papers"] = ent["genome"].get("papers", 0) or 0
            ent["counts"]["epmc"] = ent["genome"].get("epmc", 0) or 0

    # -- 14. finalize bundles ---------------------------------------------
    def finalize(self):
        bundles = {}
        for ictv, ent in self.entities.items():
            rec = ent["rec"]
            taxonomy = ent["taxonomy"]
            genome = ent["genome"]
            counts = {k: v for k, v in ent["counts"].items() if v}
            # derived counts
            counts["diseases"] = len(ent["diseases"])
            counts["symptoms"] = len(ent["symptoms"])
            counts["photos"] = len(ent["photos"])
            counts["regulations"] = len(ent["regs"])
            counts["jurisdictions"] = len(
                {
                    r["iso3"] or r["jurisdiction_id"]
                    for r in ent["regs"]
                    if r["iso3"] or r["jurisdiction_id"]
                }
            )
            counts["mentions"] = len(ent["mentions"])
            counts["outbreaks"] = len(ent["outbreaks"])
            counts["control_strategies"] = len(ent["control_strategies"])
            counts["control_records"] = len(ent["control_records"])
            counts["primers"] = sum(ent["primer_counts"].values()) or counts.get("primers", 0)
            counts["lamp"] = ent.get("lamp_total", 0) or counts.get("lamp", 0)
            counts["vectors"] = len(ent["vectors"])
            counts["hosts"] = len(ent.get("host_rows") or [])
            if ent.get("eppo"):
                counts["eppo"] = 1
            if ent.get("dpv"):
                counts["dpv"] = 1
            counts = {k: int(v) for k, v in counts.items() if isinstance(v, (int, float)) and v}

            slug = rec["_slug"]
            links = {
                "explorer": "/explore/",
                "reference": "/reference/?q=" + _quote(rec.get("_display") or ictv),
                "relations": "/relations/?q=" + _quote(rec.get("_display") or ictv),
                "diseases": "/diseases/?q=" + _quote(rec.get("_display") or ictv),
                "photos": "/photos/?q=" + _quote(rec.get("_display") or ictv),
                "control": "/control/?virus=" + _quote(ictv),
                "primers": "/primers/?q=" + _quote(rec.get("_display") or ictv),
                "alerts": "/alerts/?q=" + _quote(rec.get("_display") or ictv),
                "coverage": "/coverage/?q=" + _quote(ictv),
                "literature": "/literature/?q=" + _quote(rec.get("_display") or ictv),
                "features": "/features/?q=" + _quote(rec.get("_display") or ictv),
                "litmin": "/litmin/?virus=" + _quote(rec.get("_display") or ictv),
                "docking": "/docking/",
                "genes": "/genes/",
            }
            if ent["taxid"]:
                links["ncbi_taxonomy"] = (
                    "https://www.ncbi.nlm.nih.gov/Taxonomy/Browser/wwwtax.cgi?id="
                    + ent["taxid"]
                )
            if ent.get("eppo"):
                links["eppo"] = ent["eppo"]["url"]
            if ent.get("dpv"):
                links["dpv"] = ent["dpv"]["url"]

            bundle = {
                "schema": SCHEMA,
                "generated": NOW,
                "slug": slug,
                "name": rec.get("_display") or ictv,
                "ictv": ictv,
                "zh": rec.get("_zh") or "",
                "acronyms": rec.get("_acronyms") or [],
                "synonyms": rec.get("_synonyms") or [],
                "taxonomy": taxonomy,
                "genome": genome,
                "ids": {
                    "ictv": ictv,
                    "ncbi_taxid": ent["taxid"],
                    "eppo": (ent.get("eppo") or {}).get("code") or "",
                    "dpv": (ent.get("dpv") or {}).get("no") or "",
                },
                "counts": counts,
                "dims": ent["dims"],
                "countries_top": ent["countries_top"][:12],
                "hosts": {
                    "total": len(ent.get("host_rows") or []),
                    "cultivated": sum(
                        1 for r in (ent.get("host_rows") or []) if r.get("cultivated")
                    ),
                    "categories": ent.get("host_categories") or [],
                    "rows": (ent.get("host_rows") or [])[:CAP_HOSTS],
                }
                if ent.get("host_rows")
                else None,
                "vectors": {
                    "total": len(ent.get("vector_rows") or []),
                    "excluded_nonvector": ent.get("vectors_excluded_nonvector", 0) or 0,
                    "excluded_genus_mismatch": ent.get("vectors_excluded_genus_mismatch", 0) or 0,
                    "downgraded_association_only": ent.get("vectors_downgraded_association_only", 0) or 0,
                    "modes": ent.get("vector_modes") or [],
                    "routes": ent.get("vector_routes") or [],
                    "sources": ent.get("vector_sources") or [],
                    "rows": (ent.get("vector_rows") or [])[:CAP_VECTOR_ROWS],
                    "triplets": ent.get("triplets") or [],
                    "quotes": [
                        {
                            "quote": clip(q.get("quote"), 400),
                            "source": q.get("source") or "",
                            "status": ", ".join(q.get("statuses") or []),
                        }
                        for q in (ent.get("vector_quotes") or [])[:5]
                    ],
                }
                if (
                    ent.get("vector_rows")
                    or ent.get("triplets")
                    or ent.get("vectors_excluded_nonvector")
                )
                else None,
                "diseases": {
                    "total": len(ent["diseases"]),
                    "rows": ent["diseases"][:CAP_DISEASES],
                }
                if ent["diseases"]
                else None,
                "symptoms": {
                    "total": len(ent["symptoms"]),
                    "parts": ent.get("symptom_parts_top") or [],
                    "terms": ent.get("symptom_terms_top") or [],
                    "rows": ent.get("symptom_rows") or [],
                }
                if ent["symptoms"]
                else None,
                "photos": {
                    "total": len(ent["photos"]),
                    "sources": ent.get("photo_sources_top") or [],
                    "rows": ent.get("photo_rows") or [],
                }
                if ent["photos"]
                else None,
                "regulations": {
                    "total": len(ent["regs"]),
                    "groups": ent.get("reg_groups") or [],
                    "rows": ent.get("reg_rows") or [],
                    "mentions_total": len(ent["mentions"]),
                    "mentions": ent.get("mention_rows") or [],
                }
                if ent["regs"] or ent["mentions"]
                else None,
                "outbreaks": {
                    "total": len(ent["outbreaks"]),
                    "sources": ent.get("outbreak_sources") or [],
                    "rows": ent.get("outbreak_rows") or [],
                }
                if ent["outbreaks"]
                else None,
                "control": {
                    "strategies": ent.get("control_strategy_rows") or [],
                    "records": ent.get("control_rows") or [],
                    "excluded_vector_strategies": ent.get("control_excluded_vector_strategies", 0) or 0,
                }
                if ent["control_strategies"] or ent["control_records"]
                else None,
                "detection": {
                    "summary": ent.get("det_summary") or {},
                    "primer_types": dict(ent["primer_counts"]),
                    "primers": ent.get("primers") or [],
                    "lamp": ent.get("lamp") or [],
                    "records": ent.get("detection_rows") or [],
                }
                if (
                    ent.get("det_summary")
                    or ent["primer_counts"]
                    or ent.get("lamp")
                    or ent.get("detection_rows")
                )
                else None,
                "dpv": ent.get("dpv"),
                "eppo": ent.get("eppo"),
                "literature": {
                    "papers": genome.get("papers", 0) or 0,
                    "epmc": genome.get("epmc", 0) or 0,
                    "top_doi": genome.get("top_doi") or "",
                    "top_pmid": genome.get("top_pmid") or "",
                    "litmin": ent.get("litmin") or {},
                }
                if (
                    genome.get("papers")
                    or genome.get("epmc")
                    or ent.get("litmin")
                )
                else None,
                "links": links,
                "provenance": {
                    "built": NOW,
                    "builder": "src/knowledge/virus_profiles/build_profiles.py",
                    "taxonomy": "ICTV VMR MSL-41 + local coverage matrix",
                    "hosts": "data/site/virus_host_full.json (GenBank host metadata + curated host range)",
                    "vectors": "src/tools/plant_insect/virus_vector_merged.json + src/web/site/relations/data/relations_assertions.json",
                    "diseases": "data/site/disease_index_curated_v5.json",
                    "symptoms": "data/site/symptom_records.json + symptom_table.json + symptom_supplement.json",
                    "photos": "data/site/unified_gallery.json",
                    "regulations": "data/site/virus_regulatory_status.json + country_virus_mentions.json",
                    "outbreaks": "data/site/outbreak_context.json (WTO ePing, EPPO, IPPC, NAPPO, EFSA)",
                    "control": "data/site/control_strategies.json + control_index_v2.json",
                    "detection": "data/site/control_strategies.json + primers/primer_reference.tsv + src/tools/virus_primer/designed_lamp/lamp_sets_display.tsv",
                    "eppo": "data/site/eppo_datasheets.json",
                    "dpv": "data/site/dpv_descriptions.json",
                    "literature": "data/site/litmin_entity_index.json + coverage_matrix.json",
                    "note": "Sections are omitted when no local record exists; counts are local-database counts, not official prevalence estimates.",
                },
            }
            bundles[ictv] = bundle
        return bundles

    def write(self, out_dir: Path, bundles):
        out_dir.mkdir(parents=True, exist_ok=True)
        # remove stale bundles
        for old in out_dir.glob("*.json"):
            if old.name not in ("index.json", "index_lite.json", "landing.json", "aliases.json", "meta.json"):
                try:
                    old.unlink()
                except OSError:
                    pass

        index = []
        aliases = {}
        for ictv, bundle in bundles.items():
            rec = self.entities[ictv]["rec"]
            slug = bundle["slug"]
            index.append(
                {
                    "s": slug,
                    "n": bundle["name"],
                    "i": ictv,
                    "z": bundle.get("zh") or "",
                    "f": bundle["taxonomy"].get("family") or "",
                    "g": bundle["taxonomy"].get("genus") or "",
                    "hs": bundle.get("genome", {}).get("host_source") or "",
                    "a": bundle.get("acronyms") or [],
                    "c": {
                        k: bundle["counts"].get(k, 0)
                        for k in (
                            "hosts",
                            "vectors",
                            "diseases",
                            "symptoms",
                            "photos",
                            "regulations",
                            "jurisdictions",
                            "outbreaks",
                            "control_strategies",
                            "primers",
                            "lamp",
                            "dpv",
                            "eppo",
                        )
                        if bundle["counts"].get(k)
                    },
                }
            )
            for name in [bundle["name"], ictv, bundle.get("zh") or ""] + list(
                bundle.get("acronyms") or []
            ):
                n = norm(name)
                if not n:
                    continue
                if n in aliases and aliases[n] != slug:
                    # ambiguous: drop from the quick alias map
                    aliases.pop(n, None)
                elif n not in aliases:
                    aliases[n] = slug
            for syn in bundle.get("synonyms") or []:
                n = norm(syn)
                if n and n not in aliases:
                    aliases[n] = slug
            with open(out_dir / (slug + ".json"), "w", encoding="utf-8") as fh:
                json.dump(bundle, fh, ensure_ascii=False, separators=(",", ":"))

        index.sort(key=lambda r: norm(r["n"]))
        with open(out_dir / "index.json", "w", encoding="utf-8") as fh:
            json.dump(
                {
                    "schema": INDEX_SCHEMA,
                    "generated": NOW,
                    "count": len(index),
                    "entities": index,
                },
                fh,
                ensure_ascii=False,
                separators=(",", ":"),
            )
        # Lite index: array rows instead of objects, no counts. Used for the
        # first paint / slug resolution; the full index loads afterwards.
        lite_fields = ["s", "n", "i", "z", "f", "a"]
        lite_rows = [[r.get(k) if k != "a" else (r.get("a") or []) for k in lite_fields] for r in index]
        with open(out_dir / "index_lite.json", "w", encoding="utf-8") as fh:
            json.dump(
                {
                    "schema": "pvdb-virus-index-lite/1",
                    "generated": NOW,
                    "count": len(lite_rows),
                    "fields": lite_fields,
                    "entities": lite_rows,
                },
                fh,
                ensure_ascii=False,
                separators=(",", ":"),
            )
        # Landing summary: the 12 most complete profiles + the total count, so
        # /viruspage/ can paint without the full 1.1 MB index.
        breadth_keys = (
            "diseases", "hosts", "vectors", "symptoms", "photos",
            "regulations", "outbreaks", "control_strategies", "primers", "dpv", "eppo",
        )
        def _breadth(rec):
            c = rec.get("c") or {}
            return sum(1 for k in breadth_keys if c.get(k))

        def _weight(rec):
            c = rec.get("c") or {}
            return sum(v for v in c.values() if isinstance(v, (int, float)))

        top = sorted(index, key=lambda r: (-_breadth(r), -_weight(r)))[:12]
        landing = {
            "schema": "pvdb-virus-landing/1",
            "generated": NOW,
            "count": len(index),
            "entities": [
                {k: r.get(k) for k in ("s", "n", "i", "z", "f", "c")} for r in top
            ],
        }
        with open(out_dir / "landing.json", "w", encoding="utf-8") as fh:
            json.dump(landing, fh, ensure_ascii=False, separators=(",", ":"))
        with open(out_dir / "aliases.json", "w", encoding="utf-8") as fh:
            json.dump(
                {"schema": "pvdb-virus-alias/1", "generated": NOW, "aliases": aliases},
                fh,
                ensure_ascii=False,
                separators=(",", ":"),
            )
        n_related = write_related_files(out_dir, index)

        meta = {
            "schema": "pvdb-virus-meta/1",
            "generated": NOW,
            "related_files": n_related,
            "entities": len(bundles),
            "index": len(index),
            "aliases": len(aliases),
            "unmatched": dict(self.unmatched),
            "name_cleaning": {
                "directory_names_cleaned": self.R.stats.get("directory_names_cleaned", 0),
                "display_names_cleaned": self.R.stats.get("display_names_cleaned", 0),
            },
            "vectors_excluded_nonvector": sum(
                int(b.get("vectors", {}).get("excluded_nonvector") or 0)
                for b in bundles.values()
                if b.get("vectors")
            ),
            "sections": {
                "diseases": sum(1 for b in bundles.values() if b.get("diseases")),
                "hosts": sum(1 for b in bundles.values() if b.get("hosts")),
                "vectors": sum(1 for b in bundles.values() if b.get("vectors")),
                "symptoms": sum(1 for b in bundles.values() if b.get("symptoms")),
                "photos": sum(1 for b in bundles.values() if b.get("photos")),
                "regulations": sum(1 for b in bundles.values() if b.get("regulations")),
                "outbreaks": sum(1 for b in bundles.values() if b.get("outbreaks")),
                "control": sum(1 for b in bundles.values() if b.get("control")),
                "detection": sum(1 for b in bundles.values() if b.get("detection")),
                "dpv": sum(1 for b in bundles.values() if b.get("dpv")),
                "eppo": sum(1 for b in bundles.values() if b.get("eppo")),
                "literature": sum(1 for b in bundles.values() if b.get("literature")),
            },
            "caps": {
                "hosts": CAP_HOSTS,
                "vectors": CAP_VECTOR_ROWS,
                "diseases": CAP_DISEASES,
                "symptoms": CAP_SYMPTOM_ROWS,
                "photos": CAP_PHOTOS,
                "regulations": CAP_REG_ROWS,
                "mentions": CAP_MENTIONS,
                "outbreaks": CAP_OUTBREAKS,
                "primers_per_type": CAP_PRIMERS_PER_TYPE,
                "lamp": CAP_LAMP,
                # DPV / EPPO bodies are external-only (rights); only headings
                # and full_text_chars are kept in the public bundle.
                "dpv_body": "external_only",
                "eppo_body": "external_only",
            },
        }
        with open(out_dir / "meta.json", "w", encoding="utf-8") as fh:
            json.dump(meta, fh, ensure_ascii=False, indent=2)
        return meta


def _quote(value: str) -> str:
    from urllib.parse import quote

    return quote(str(value or ""), safe="")


def _related_peer(entity, shown_counts, richness):
    """Card payload for related/<slug>.json: identity, precomputed richness and
    only the counts the card displays."""
    peer = {k: entity.get(k) for k in ("s", "n", "i", "z") if entity.get(k)}
    peer["r"] = richness(entity)
    counts = {k: entity["c"][k] for k in shown_counts if (entity.get("c") or {}).get(k)}
    if counts:
        peer["c"] = counts
    return peer


def write_related_files(out_dir, index):
    """Per-virus same-genus / same-family lists for the Overview module.

    Mirrors relatedBody() in src/web/site/viruspage/app.js: peers ranked by record
    richness (sum of counts), top 10 per group, family peers excluding the
    genus ones. The page fetches one ~2 KB file instead of the 1.2 MB index.
    """
    def richness(e):
        c = e.get("c") or {}
        return sum(v for v in c.values() if isinstance(v, (int, float)))

    by_genus = collections.defaultdict(list)
    by_family = collections.defaultdict(list)
    for e in index:
        g = (e.get("g") or "").strip().lower()
        f = (e.get("f") or "").strip().lower()
        if g:
            by_genus[g].append(e)
        if f:
            by_family[f].append(e)
    for bucket in (by_genus, by_family):
        for peers in bucket.values():
            peers.sort(key=lambda e: (-richness(e), e.get("s") or ""))

    rel_dir = out_dir / "related"
    rel_dir.mkdir(parents=True, exist_ok=True)
    shown_counts = ("hosts", "diseases", "photos", "regulations")
    keep = set()
    for e in index:
        slug = e.get("s") or ""
        if not slug:
            continue
        g = (e.get("g") or "").strip().lower()
        f = (e.get("f") or "").strip().lower()
        genus_peers = [p for p in by_genus.get(g, []) if p.get("s") != slug][:10] if g else []
        seen = {p.get("s") for p in genus_peers}
        family_peers = (
            [p for p in by_family.get(f, []) if p.get("s") != slug and p.get("s") not in seen][:10]
            if f else []
        )
        doc = {
            "schema": "pvdb-related/1",
            "slug": slug,
            "genus": e.get("g") or "",
            "family": e.get("f") or "",
            "genus_peers": [_related_peer(p, shown_counts, richness) for p in genus_peers],
            "family_peers": [_related_peer(p, shown_counts, richness) for p in family_peers],
        }
        tmp = rel_dir / (slug + ".json.tmp")
        tmp.write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        os.replace(tmp, rel_dir / (slug + ".json"))
        keep.add(slug)
    for old in rel_dir.glob("*.json"):
        if old.stem not in keep:
            try:
                old.unlink()
            except OSError:
                pass
    return len(keep)

def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--out",
        default=None,
        help="output dir (default: data/site/virus_pages); required with --only/--limit",
    )
    ap.add_argument("--only", default="", help="comma-separated names/slugs to build")
    ap.add_argument("--only-file", default="",
                    help="newline-separated names/slugs to build")
    ap.add_argument("--limit", type=int, default=0, help="build only the first N entities")
    ap.add_argument("--no-outbreak-text", action="store_true")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args(argv)

    if args.only_file:
        with open(args.only_file, encoding="utf-8") as fh:
            extra = [line.strip() for line in fh
                     if line.strip() and not line.lstrip().startswith("#")]
        args.only = ",".join([x for x in (args.only, ",".join(extra)) if x])
    if (args.only or args.limit) and not (args.out or "").strip():
        ap.error(
            "--only/--limit need an explicit --out DIR; refusing to overwrite "
            "the live data/site/virus_pages bundles"
        )
    out_dir = Path(args.out) if (args.out or "").strip() else OUT_DEFAULT

    t0 = time.time()
    log("loading sources …")
    src = load_sources()
    log(f"  directory={len(src['directory'])} coverage={len(src['coverage'])} "
        f"gallery={len(src['gallery'])} diseases={len(src['diseases'])} "
        f"outbreaks={len(src['outbreak'])}")

    log("building entity resolver …")
    resolver = Resolver(src)
    log(f"  entities={len(resolver.base)} aliases={len(resolver.alias_index)} "
        f"ambiguous={len(resolver.ambiguous)}")

    builder = Builder(src, resolver, args)
    log("aggregating basic information …")
    builder.build_basic()
    log("aggregating hosts …")
    builder.build_hosts()
    log("aggregating vectors / transmission …")
    builder.build_vectors()
    log("aggregating diseases …")
    builder.build_diseases()
    log("aggregating symptoms …")
    builder.build_symptoms()
    log("aggregating photos …")
    builder.build_photos()
    log("aggregating regulations and country documents …")
    builder.build_regulations()
    log("aggregating quarantine / outbreak reports …")
    builder.build_outbreaks()
    log("aggregating control measures …")
    builder.build_control()
    log("aggregating detection assays …")
    builder.build_detection()
    log("matching EPPO datasheets …")
    builder.build_eppo()
    log("matching DPV descriptions …")
    builder.build_dpv()
    log("aggregating literature …")
    builder.build_literature()

    log("finalizing bundles …")
    bundles = builder.finalize()

    # Optional literature backfill produced by
    # scripts/build_literature_backfill.py.  It only fills bundles that have no
    # literature block at all, so locally mined counts always win.
    backfill_path = DATA / "literature_backfill" / "bundle_literature_patch.json"
    if backfill_path.exists():
        try:
            backfill = load_json(backfill_path)
        except Exception as exc:  # noqa: BLE001
            log(f"literature backfill skipped: {exc}")
            backfill = {}
        filled = 0
        for bundle in bundles.values():
            slug = bundle.get("slug")
            if not bundle.get("literature") and slug in backfill:
                bundle["literature"] = backfill[slug]
                filled += 1
        if filled:
            log(f"applied literature backfill to {filled} bundles")

    if args.only:
        wanted = [x.strip() for x in args.only.split(",") if x.strip()]
        keep = {}
        for w in wanted:
            # Exact display name / ICTV first, then slug, then alias.  Matching
            # the slug first would let a name that normalises to an existing
            # duplicate slug hijack a different entity.
            hits = [
                ictv
                for ictv, b in bundles.items()
                if norm(b["name"]) == norm(w) or norm(ictv) == norm(w)
            ]
            stage = "display/ICTV"
            if not hits:
                slug = slugify(w)
                hits = [ictv for ictv, b in bundles.items() if b["slug"] == slug]
                stage = "slug"
            if not hits:
                hit = resolver.resolve(w)
                if hit and hit in bundles:
                    hits = [hit]
                stage = "alias"
            if not hits:
                log(f"  ! no entity for {w!r}")
                continue
            if len(hits) > 1:
                names = ", ".join(sorted(f"{i} ({bundles[i]['slug']})" for i in hits))
                log(f"  ! ambiguous --only {w!r} ({stage}) matches: {names}")
                raise SystemExit(2)
            keep[hits[0]] = bundles[hits[0]]
        bundles = keep
    elif args.limit:
        bundles = dict(list(bundles.items())[: args.limit])

    log(f"writing {len(bundles)} bundles to {out_dir} …")
    meta = builder.write(out_dir, bundles)
    log(
        f"done in {time.time() - t0:.1f}s · entities={meta['entities']} "
        f"aliases={meta['aliases']} unmatched={meta['unmatched']} "
        f"names_cleaned={meta['name_cleaning']['directory_names_cleaned']}+"
        f"{meta['name_cleaning']['display_names_cleaned']} "
        f"vectors_excluded_nonvector={meta['vectors_excluded_nonvector']}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
