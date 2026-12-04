#!/usr/bin/env python3
"""Build per-virus evidence packs from local, already-harvested data.

The output is deliberately conservative: a claim is attached only when its
virus name matches the target virus's primary name, or a name that is unique
to that virus across the local virus-page corpus.  Ambiguous names are omitted
and reported as a gap instead of being guessed.

No network access and no LLM calls are performed.  Everything is read from
docs/data/**; pilot output goes to docs/data/virus_evidence/, while full-corpus
output goes to data/virus_evidence/ (gzip recommended).
"""

from __future__ import annotations

import argparse
import csv
import gzip
import html
import json
import os
import re
import sys
import unicodedata
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

SCHEMA = "pvdb-virus-evidence/1"
TEXT_LIMIT_DEFAULT = 1500
KIND_ORDER = ["host", "vector", "impact", "resistance", "compound"]
SOURCE_TYPE_ORDER = ["ictv", "viralzone", "dpv", "eppo", "wikipedia", "literature"]
EVIDENCE_TYPE_ORDER = [
    "ictv_taxonomy",
    "viralzone",
    "dpv",
    "eppo",
    "wikipedia",
    "literature_host",
    "literature_vector",
    "literature_impact",
    "literature_resistance",
    "literature_compound",
]
PILOT_SLUGS = [
    "begomovirus-coheni",
    "tobamovirus-tabaci",
    "potyvirus-yituberosi",
    "cucumovirus-cmv",
    "closterovirus-tristezae",
    "tobamovirus-fructirugosum",
    "potyvirus-plumpoxi",
    "orthotospovirus-tomatomaculae",
    "capillovirus-mali",
    "barley-yellow-dwarf-virus",
]
VMR_RANKS = [
    "Realm",
    "Subrealm",
    "Kingdom",
    "Subkingdom",
    "Phylum",
    "Subphylum",
    "Class",
    "Subclass",
    "Order",
    "Suborder",
    "Family",
    "Subfamily",
    "Genus",
    "Subgenus",
    "Species",
]
WIKI_SKIP_SECTIONS = {
    "references",
    "external links",
    "see also",
    "further reading",
    "notes",
    "sources",
    "bibliography",
    "citations",
}
DPV_SKIP_SECTIONS = {"references", "figures", "figure", "acknowledgements", "acknowledgments"}


# ---------------------------------------------------------------------------
# Generic helpers
# ---------------------------------------------------------------------------


def now_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def read_json(path: Path) -> Any:
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def write_json_atomic(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(obj, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    os.replace(tmp, path)


def write_json_gz_atomic(path: Path, obj: Any) -> None:
    """Write a gzip-compressed JSON payload atomically.

    ``mtime=0`` keeps the gzip header deterministic so a rerun only changes the
    payload's ``built`` field, not the container timestamp.
    """

    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    raw = json.dumps(obj, ensure_ascii=False, indent=2).encode("utf-8") + b"\n"
    with open(tmp, "wb") as fh:
        with gzip.GzipFile(filename="", mode="wb", fileobj=fh, mtime=0) as gz:
            gz.write(raw)
    os.replace(tmp, path)


def unique_preserve(values: Iterable[Any]) -> List[str]:
    seen: Set[str] = set()
    out: List[str] = []
    for value in values:
        if value is None:
            continue
        text = str(value).strip()
        if not text:
            continue
        key = text.casefold()
        if key in seen:
            continue
        seen.add(key)
        out.append(text)
    return out


def norm_name(value: Any) -> str:
    if value is None:
        return ""
    text = html.unescape(str(value))
    text = unicodedata.normalize("NFKC", text)
    for dash in ("\u2010", "\u2011", "\u2012", "\u2013", "\u2014", "\u2212"):
        text = text.replace(dash, "-")
    text = text.replace("\u00a0", " ")
    text = re.sub(r"\s+", " ", text).strip().lower()
    return text


def clean_text(value: Any) -> str:
    if value is None:
        return ""
    text = html.unescape(str(value))
    text = text.replace("\u00a0", " ").replace("\u2009", " ")
    text = text.replace("\u200b", "").replace("\ufeff", "")
    text = re.sub(r"\[\s*\d+\s*\]", "", text)
    text = re.sub(r"view more(?: common names)?(?: online)?(?:\.\.\.)?", "", text, flags=re.I)
    text = re.sub(r"\bview fewer\b", "", text, flags=re.I)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def trim_text(value: Any, limit: int) -> Tuple[str, bool, int]:
    text = clean_text(value)
    original = len(text)
    if original <= limit:
        return text, False, original
    budget = max(1, limit - 2)
    cut = text[:budget]
    space = cut.rfind(" ")
    if space > int(budget * 0.6):
        cut = cut[:space]
    cut = cut.rstrip(" ,;:.-")
    return cut + " \u2026", True, original


def safe_json_load(path: Path) -> Optional[Any]:
    try:
        return read_json(path)
    except (OSError, ValueError, UnicodeError):
        return None


class _TextExtractor(HTMLParser):
    """Small, dependency-free HTML-to-text converter.

    Tables, scripts, styles and reference superscripts are skipped.  Block
    elements become whitespace boundaries so paragraphs do not run together.
    """

    BLOCK_TAGS = {
        "p",
        "div",
        "br",
        "li",
        "ul",
        "ol",
        "tr",
        "td",
        "th",
        "section",
        "article",
        "blockquote",
        "figure",
        "figcaption",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
    }
    SKIP_TAGS = {"script", "style", "sup", "table", "noscript"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: List[str] = []
        self._skip_depth = 0

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        tag = tag.lower()
        if self._skip_depth:
            if tag in self.SKIP_TAGS:
                self._skip_depth += 1
            return
        if tag in self.SKIP_TAGS:
            self._skip_depth = 1
            return
        if tag in self.BLOCK_TAGS:
            self.parts.append("\n")

    def handle_startendtag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if self._skip_depth:
            if tag in self.SKIP_TAGS:
                self._skip_depth -= 1
            return
        if tag in self.BLOCK_TAGS:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self._skip_depth:
            self.parts.append(data)


def html_to_text(fragment: Any) -> str:
    if not fragment:
        return ""
    parser = _TextExtractor()
    try:
        parser.feed(str(fragment))
        parser.close()
    except Exception:
        # Malformed Wikipedia/EPPO fragments should not abort a build.
        return clean_text(fragment)
    return clean_text("".join(parser.parts))


def source_id(index: int) -> str:
    return f"E{index}"


def claim_id(index: int) -> str:
    return f"C{index}"


def is_nonempty(value: Any) -> bool:
    if value is None:
        return False
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, (list, tuple, set, dict)):
        return len(value) > 0
    return True


# ---------------------------------------------------------------------------
# Context: load all local inputs once
# ---------------------------------------------------------------------------


class Context:
    def __init__(self, data_dir: Path, text_limit: int) -> None:
        self.data_dir = data_dir
        self.text_limit = text_limit
        self.pages_dir = data_dir / "virus_pages"
        self.wiki_dir = data_dir / "taxa" / "wiki"
        self.out_dir = data_dir / "virus_evidence"

        self.dpv_meta: Dict[str, Any] = {}
        self.dpv_entries: Dict[str, Any] = {}
        self.eppo_meta: Dict[str, Any] = {}
        self.eppo_entries: Dict[str, Any] = {}
        self.vz_meta: Dict[str, Any] = {}
        self.vz_index: Dict[str, int] = {}
        self.vz_factsheets: Dict[str, Any] = {}
        self.wiki_index: Dict[str, Any] = {}
        self.host_rows: List[Dict[str, Any]] = []
        self.vector_rows: List[Dict[str, Any]] = []
        self.impact_rows: List[Dict[str, Any]] = []
        self.resistance_rows: List[Dict[str, Any]] = []
        self.compound_papers: List[Dict[str, Any]] = []
        self.vmr_by_species: Dict[str, List[Dict[str, Any]]] = {}
        self.global_names: Dict[str, Dict[str, Set[str]]] = {}

        self._load()

    def _load(self) -> None:
        dpv = read_json(self.data_dir / "dpv_descriptions.json")
        self.dpv_meta = dpv.get("meta") or {}
        self.dpv_entries = dpv.get("entries") or {}

        eppo = read_json(self.data_dir / "eppo_datasheets.json")
        self.eppo_meta = eppo.get("meta") or {}
        self.eppo_entries = eppo.get("entries") or {}

        vz = read_json(self.data_dir / "viralzone" / "plant_factsheets.json")
        self.vz_meta = vz.get("meta") or {}
        self.vz_index = vz.get("name_index") or {}
        self.vz_factsheets = vz.get("factsheets") or {}

        self.wiki_index = read_json(self.wiki_dir / "index.json")

        host = read_json(self.data_dir / "host_literature.json")
        self.host_rows = host.get("edges") or []
        vector = read_json(self.data_dir / "vector_literature.json")
        self.vector_rows = vector.get("edges") or []
        impact = read_json(self.data_dir / "impact_literature.json")
        self.impact_rows = impact.get("claims") or []
        resistance = read_json(self.data_dir / "resistance_literature.json")
        self.resistance_rows = resistance.get("claims") or []
        compound = read_json(self.data_dir / "compound_literature.json")
        self.compound_papers = compound.get("papers") or []

        self.vmr_by_species = self._load_vmr(self.data_dir / "VMR_MSL41.txt")
        self.global_names = self._load_global_names()

    @staticmethod
    def _load_vmr(path: Path) -> Dict[str, List[Dict[str, Any]]]:
        rows: Dict[str, List[Dict[str, Any]]] = {}
        if not path.exists():
            return rows
        # The checked-in VMR export is mostly UTF-8 but contains at least one
        # stray byte; replacement keeps the tabular rows usable.
        with open(path, "r", encoding="utf-8-sig", errors="replace", newline="") as fh:
            reader = csv.DictReader(fh, delimiter="\t")
            for raw in reader:
                row = {(k or "").strip().lstrip("\ufeff"): v for k, v in raw.items()}
                species = (row.get("Species") or "").strip()
                if species:
                    rows.setdefault(species, []).append(row)
        return rows

    def _load_global_names(self) -> Dict[str, Dict[str, Set[str]]]:
        index: Dict[str, Dict[str, Set[str]]] = {}

        def add(name: Any, slug: str, role: str) -> None:
            key = norm_name(name)
            if len(key) < 2:
                return
            slot = index.setdefault(key, {"primary": set(), "synonym": set()})
            slot[role].add(slug)

        for path in sorted(self.pages_dir.glob("*.json")):
            page = safe_json_load(path)
            if not isinstance(page, dict):
                continue
            slug = page.get("slug") or path.stem
            for name in (page.get("name"), page.get("ictv")):
                add(name, slug, "primary")
            for name in page.get("synonyms") or []:
                add(name, slug, "synonym")
            for name in page.get("acronyms") or []:
                add(name, slug, "synonym")
        return index

    def page(self, slug: str) -> Dict[str, Any]:
        path = self.pages_dir / f"{slug}.json"
        page = read_json(path)
        if not isinstance(page, dict):
            raise ValueError(f"unexpected page payload: {path}")
        return page

    def dpv_entry_for(self, page: Dict[str, Any]) -> Tuple[Optional[Dict[str, Any]], str]:
        dpv = page.get("dpv") or {}
        slug = dpv.get("slug") or ""
        if slug and slug in self.dpv_entries:
            return self.dpv_entries[slug], slug
        number = str(dpv.get("no") or (page.get("ids") or {}).get("dpv") or "").strip()
        if number:
            for key, entry in self.dpv_entries.items():
                if str(entry.get("dpv_no") or "").strip() == number:
                    return entry, key
        return None, slug

    def eppo_entry_for(self, page: Dict[str, Any]) -> Tuple[Optional[Dict[str, Any]], str]:
        eppo = page.get("eppo") or {}
        code = str(eppo.get("code") or (page.get("ids") or {}).get("eppo") or "").strip()
        if code and code in self.eppo_entries:
            return self.eppo_entries[code], code
        return None, code

    def vmr_rows_for(self, page: Dict[str, Any]) -> List[Dict[str, Any]]:
        species = str(page.get("ictv") or "").strip()
        if not species:
            return []
        return list(self.vmr_by_species.get(species) or [])

    def vz_entries_for(self, page: Dict[str, Any]) -> List[Tuple[str, str, int, Dict[str, Any]]]:
        tax = page.get("taxonomy") or {}
        found: List[Tuple[str, str, int, Dict[str, Any]]] = []
        for rank, key in (("genus", tax.get("genus")), ("family", tax.get("family"))):
            name = str(key or "").strip()
            if not name:
                continue
            vz_id = self.vz_index.get(name.lower())
            if vz_id is None:
                continue
            fs = self.vz_factsheets.get(str(vz_id))
            if isinstance(fs, dict):
                found.append((rank, name, int(vz_id), fs))
        return found

    def wiki_target(self, slug: str) -> Optional[Dict[str, Any]]:
        taxa = self.wiki_index.get("taxa") or {}
        target = taxa.get(f"species/{slug}")
        if isinstance(target, dict):
            return target
        return None

    def wiki_page(self, target: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        pageid = target.get("pageid")
        if pageid is None:
            return None
        path = self.wiki_dir / "pages" / f"{pageid}.json"
        page = safe_json_load(path)
        return page if isinstance(page, dict) else None

    def wiki_shared_keys(self, pageid: Any) -> List[str]:
        taxa = self.wiki_index.get("taxa") or {}
        return sorted(
            key for key, value in taxa.items() if isinstance(value, dict) and str(value.get("pageid")) == str(pageid)
        )


# ---------------------------------------------------------------------------
# Name matching
# ---------------------------------------------------------------------------


def build_target_names(
    page: Dict[str, Any],
    dpv_entry: Optional[Dict[str, Any]],
    eppo_entry: Optional[Dict[str, Any]],
    vmr_rows: Sequence[Dict[str, Any]],
) -> Dict[str, Any]:
    primary = unique_preserve([page.get("name"), page.get("ictv")])
    acronyms = unique_preserve(page.get("acronyms") or [])
    synonyms = unique_preserve(page.get("synonyms") or [])

    dpv_species = ""
    dpv_aliases: List[str] = []
    if dpv_entry:
        dpv_species = str(dpv_entry.get("species") or "").strip()
        dpv_aliases = unique_preserve(dpv_entry.get("aliases") or [])

    eppo_names: List[str] = []
    if eppo_entry:
        eppo_names = unique_preserve([eppo_entry.get("name")] + (eppo_entry.get("other_names") or []))

    vmr_names: List[str] = []
    vmr_abbreviations: List[str] = []
    for row in vmr_rows:
        vmr_names.extend((row.get("Virus name(s)") or "").split(";"))
        vmr_abbreviations.extend((row.get("Virus name abbreviation(s)") or "").split(";"))
    vmr_names = unique_preserve(vmr_names)
    vmr_abbreviations = unique_preserve(vmr_abbreviations)

    accepted = unique_preserve(
        primary
        + acronyms
        + synonyms
        + ([dpv_species] if dpv_species else [])
        + dpv_aliases
        + eppo_names
        + vmr_names
        + vmr_abbreviations
    )
    return {
        "primary": primary,
        "primary_norm": {norm_name(x) for x in primary if norm_name(x)},
        "acronyms": acronyms,
        "synonyms": synonyms,
        "dpv_species": dpv_species,
        "dpv_aliases": dpv_aliases,
        "eppo_names": eppo_names,
        "vmr_names": vmr_names,
        "vmr_abbreviations": vmr_abbreviations,
        "accepted": accepted,
        "accepted_norm": {norm_name(x) for x in accepted if norm_name(x)},
    }


def match_name(
    name: Any,
    target_slug: str,
    target: Dict[str, Any],
    global_names: Dict[str, Dict[str, Set[str]]],
) -> Optional[str]:
    """Return the match method, or None if the name is not safe to attach."""

    key = norm_name(name)
    if not key or key not in target["accepted_norm"]:
        return None
    entry = global_names.get(key)
    if entry:
        other_primary = entry["primary"] - {target_slug}
        other_synonym = entry["synonym"] - {target_slug}
        if other_primary:
            return None
        if other_synonym and key not in target["primary_norm"]:
            return None
    return "primary_name" if key in target["primary_norm"] else "unique_alias"


# ---------------------------------------------------------------------------
# Facts
# ---------------------------------------------------------------------------


def build_facts(page: Dict[str, Any], text_limit: int) -> Dict[str, Any]:
    tax = {k: v for k, v in (page.get("taxonomy") or {}).items() if is_nonempty(v)}
    genome_raw = page.get("genome") or {}
    genome = {
        key: genome_raw.get(key)
        for key in (
            "type",
            "topology",
            "length",
            "n_full",
            "n_complete",
            "n_refseq",
            "n_hosts_metadata",
            "n_hosts_curated",
            "n_countries",
            "year_min",
            "year_max",
            "primers_count",
            "structures",
            "photos_count",
            "papers",
            "epmc",
        )
        if is_nonempty(genome_raw.get(key))
    }

    hosts_raw = page.get("hosts") or {}
    host_rows = sorted(
        [row for row in (hosts_raw.get("rows") or []) if isinstance(row, dict)],
        key=lambda row: (row.get("records") or 0, row.get("host") or ""),
        reverse=True,
    )
    hosts = {
        "total": hosts_raw.get("total") or 0,
        "cultivated": hosts_raw.get("cultivated") or 0,
        "categories": hosts_raw.get("categories") or [],
        "top": [
            {
                key: row.get(key)
                for key in ("host", "family", "order", "category", "cultivated", "records", "sources")
                if is_nonempty(row.get(key))
            }
            for row in host_rows[:15]
        ],
    }

    vectors_raw = page.get("vectors") or {}
    vector_rows: List[Dict[str, Any]] = []
    for row in (vectors_raw.get("rows") or [])[:15]:
        if not isinstance(row, dict):
            continue
        item = {
            key: row.get(key)
            for key in ("vector", "order", "family", "genus", "modes", "categories", "routes", "statuses")
            if is_nonempty(row.get(key))
        }
        if row.get("hosts"):
            item["example_hosts"] = list(row.get("hosts") or [])[:8]
        if is_nonempty(row.get("relationships")):
            item["relationships"] = row.get("relationships")
        vector_rows.append(item)
    vectors = {
        "total": vectors_raw.get("total") or 0,
        "modes": vectors_raw.get("modes") or [],
        "routes": vectors_raw.get("routes") or [],
        "sources": vectors_raw.get("sources") or [],
        "rows": vector_rows,
    }

    symptoms_raw = page.get("symptoms") or {}
    symptom_rows = [row for row in (symptoms_raw.get("rows") or []) if isinstance(row, dict)]
    symptom_rows.sort(key=lambda row: (len(row.get("symptoms") or []), row.get("host") or ""), reverse=True)
    symptoms = {
        "total": symptoms_raw.get("total") or 0,
        "terms": symptoms_raw.get("terms") or [],
        "parts": symptoms_raw.get("parts") or [],
        "examples": [
            {
                key: row.get(key)
                for key in ("host", "host_cn", "family", "symptoms", "parts", "source", "grade")
                if is_nonempty(row.get(key))
            }
            for row in symptom_rows[:12]
        ],
    }

    counts = page.get("counts") or {}
    distribution = {
        "countries": counts.get("countries") or genome_raw.get("n_countries") or 0,
        "top_countries": page.get("countries_top") or [],
        "year_min": genome_raw.get("year_min"),
        "year_max": genome_raw.get("year_max"),
    }

    control_raw = page.get("control") or {}
    strategies = []
    for item in (control_raw.get("strategies") or [])[:12]:
        if not isinstance(item, dict):
            continue
        out = {
            key: item.get(key)
            for key in ("id", "key", "name_en", "name_zh", "confidence", "source", "mode")
            if is_nonempty(item.get(key))
        }
        if item.get("quote"):
            out["quote"], _, _ = trim_text(item.get("quote"), min(text_limit, 600))
        strategies.append(out)
    records = []
    for item in (control_raw.get("records") or [])[:8]:
        if not isinstance(item, dict):
            continue
        out = {
            key: item.get(key)
            for key in (
                "id",
                "category",
                "category_label_en",
                "method_label",
                "confidence",
                "evidence_class",
                "eppo_code",
                "url",
            )
            if is_nonempty(item.get(key))
        }
        if item.get("action"):
            out["action"], _, _ = trim_text(item.get("action"), 400)
        records.append(out)
    control = {"strategies": strategies, "records": records}

    detection_raw = page.get("detection") or {}
    detection_records = []
    for item in (detection_raw.get("records") or [])[:8]:
        if not isinstance(item, dict):
            continue
        out = {
            key: item.get(key)
            for key in (
                "id",
                "category",
                "category_label_en",
                "method_label",
                "confidence",
                "evidence_class",
                "eppo_code",
                "url",
            )
            if is_nonempty(item.get(key))
        }
        if item.get("action"):
            out["action"], _, _ = trim_text(item.get("action"), 400)
        detection_records.append(out)
    detection = {
        "summary": detection_raw.get("summary") or {},
        "primer_types": detection_raw.get("primer_types") or {},
        "primer_rows": len(detection_raw.get("primers") or []),
        "lamp_sets": len(detection_raw.get("lamp") or []),
        "records": detection_records,
    }

    return {
        "taxonomy": tax,
        "genome": genome,
        "hosts": hosts,
        "vectors": vectors,
        "symptoms": symptoms,
        "distribution": distribution,
        "control": control,
        "detection": detection,
        "counts": counts,
        "ids": page.get("ids") or {},
    }


def fact_fields_present(facts: Dict[str, Any]) -> Tuple[List[str], List[str]]:
    checks = {
        "taxonomy": lambda: bool(facts["taxonomy"].get("family") or facts["taxonomy"].get("genus")),
        "genome": lambda: bool(facts["genome"]),
        "hosts": lambda: (facts["hosts"].get("total") or 0) > 0,
        "vectors": lambda: (facts["vectors"].get("total") or 0) > 0,
        "symptoms": lambda: (facts["symptoms"].get("total") or 0) > 0,
        "distribution": lambda: bool(
            (facts["distribution"].get("countries") or 0) > 0 or facts["distribution"].get("top_countries")
        ),
        "control": lambda: bool(facts["control"].get("strategies") or facts["control"].get("records")),
        "detection": lambda: bool(
            facts["detection"].get("summary")
            or facts["detection"].get("primer_types")
            or facts["detection"].get("records")
        ),
        "counts": lambda: bool(facts["counts"]),
    }
    present = [key for key in checks if checks[key]()]
    missing = [key for key in checks if key not in present]
    return present, missing


# ---------------------------------------------------------------------------
# Sources
# ---------------------------------------------------------------------------


def make_source(
    source_type: str,
    title: str,
    section: str,
    text: Any,
    text_limit: int,
    *,
    subtype: str = "",
    url: str = "",
    doi: str = "",
    pmid: str = "",
    license_text: str = "",
    license_url: str = "",
    attribution: str = "",
    meta: Optional[Dict[str, Any]] = None,
) -> Optional[Dict[str, Any]]:
    clean, truncated, original_chars = trim_text(text, text_limit)
    if not clean or len(clean) < 20:
        return None
    return {
        "type": source_type,
        "subtype": subtype,
        "title": clean_text(title),
        "section": clean_text(section),
        "text": clean,
        "text_chars": original_chars,
        "truncated": truncated,
        "url": url or "",
        "doi": doi or "",
        "pmid": str(pmid or ""),
        "license": license_text or "",
        "license_url": license_url or "",
        "attribution": attribution or "",
        "meta": meta or {},
    }


def build_ictv_sources(
    vmr_rows: Sequence[Dict[str, Any]], page: Dict[str, Any], text_limit: int
) -> List[Dict[str, Any]]:
    if not vmr_rows:
        return []
    rows = sorted(
        vmr_rows,
        key=lambda row: (
            0 if (row.get("Exemplar or additional isolate") or "").strip().upper() == "E" else 1,
            str(row.get("Isolate ID") or ""),
        ),
    )
    row = rows[0]
    species = clean_text(row.get("Species"))
    ictv_id = clean_text(row.get("ICTV_ID"))
    path = "; ".join(f"{rank}: {clean_text(row.get(rank))}" for rank in VMR_RANKS if clean_text(row.get(rank)))
    text = (
        f"ICTV VMR MSL41 species record: {species}"
        + (f" (ICTV ID {ictv_id})" if ictv_id else "")
        + f". Taxonomy: {path}."
        + f" Genome: {clean_text(row.get('Genome')) or 'not stated'}"
        + f"; genome coverage: {clean_text(row.get('Genome coverage')) or 'not stated'}"
        + f"; host source: {clean_text(row.get('Host source')) or 'not stated'}."
        + f" Exemplar isolate: {clean_text(row.get('Virus isolate designation')) or 'not stated'}"
        + f"; GenBank accession: {clean_text(row.get('Virus GENBANK accession')) or 'not stated'}."
        + f" VMR virus name(s): {clean_text(row.get('Virus name(s)')) or 'not stated'}"
        + f"; abbreviation(s): {clean_text(row.get('Virus name abbreviation(s)')) or 'not stated'}."
    )
    source = make_source(
        "ictv",
        f"ICTV VMR: {species}",
        "VMR species record",
        text,
        text_limit,
        subtype="taxonomy",
        url="https://ictv.global/vmr",
        license_text="ICTV Virus Metadata Resource (VMR MSL41); taxonomy data cited to ICTV.",
        license_url="https://ictv.global/vmr",
        attribution="ICTV (International Committee on Taxonomy of Viruses)",
        meta={
            "isolate_id": clean_text(row.get("Isolate ID")),
            "ictv_id": ictv_id,
            "species": species,
            "exemplar": clean_text(row.get("Exemplar or additional isolate")),
            "genome": clean_text(row.get("Genome")),
            "genome_coverage": clean_text(row.get("Genome coverage")),
            "host_source": clean_text(row.get("Host source")),
            "accession": clean_text(row.get("Virus GENBANK accession")),
            "isolate_designation": clean_text(row.get("Virus isolate designation")),
        },
    )
    return [source] if source else []


def vz_value_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return clean_text(value)
    if isinstance(value, dict):
        if isinstance(value.get("text"), str) and clean_text(value.get("text")):
            return clean_text(value.get("text"))
        if isinstance(value.get("blocks"), list):
            parts: List[str] = []
            for block in value["blocks"]:
                if isinstance(block, dict):
                    body = clean_text(block.get("text"))
                    if not body:
                        continue
                    if (block.get("kind") or "") == "item":
                        parts.append(f"- {body}")
                    else:
                        parts.append(body)
                else:
                    parts.append(clean_text(block))
            return clean_text(" ".join(parts))
        parts = []
        for key, item in value.items():
            body = vz_value_text(item)
            if body:
                parts.append(f"{str(key).replace('_', ' ')}: {body}")
        return clean_text("; ".join(parts))
    if isinstance(value, list):
        parts = []
        for item in value:
            if isinstance(item, dict):
                title = clean_text(item.get("title"))
                body = clean_text(item.get("text"))
                if title and body:
                    parts.append(f"{title}: {body}")
                elif body:
                    parts.append(body)
                else:
                    nested = vz_value_text(item)
                    if nested:
                        parts.append(nested)
            else:
                body = clean_text(item)
                if body:
                    parts.append(body)
        return clean_text(" ".join(parts))
    return clean_text(value)


def build_viralzone_sources(
    vz_entries: Sequence[Tuple[str, str, int, Dict[str, Any]]], text_limit: int
) -> List[Dict[str, Any]]:
    field_labels = [
        ("virion", "Virion"),
        ("genome", "Genome"),
        ("gene_expression", "Gene expression"),
        ("replication", "Replication"),
        ("host", "Host range and tropism"),
        ("ecology", "Ecology and transmission"),
        ("host_interaction", "Host interaction"),
        ("enzymes", "Enzymes"),
    ]
    sources: List[Dict[str, Any]] = []
    for rank, name, vz_id, fs in vz_entries:
        title = f"ViralZone: {name} ({rank})"
        url = str(fs.get("url") or f"https://viralzone.expasy.org/{vz_id}")
        for key, label in field_labels:
            text = vz_value_text(fs.get(key))
            if not text:
                continue
            source = make_source(
                "viralzone",
                title,
                label,
                text,
                text_limit,
                subtype=key,
                url=url,
                license_text="ViralZone, SIB Swiss Institute of Bioinformatics; CC BY 4.0.",
                license_url="https://creativecommons.org/licenses/by/4.0/",
                attribution="ViralZone, SIB Swiss Institute of Bioinformatics",
                meta={
                    "viralzone_id": vz_id,
                    "rank": rank,
                    "taxon_name": name,
                    "taxid": fs.get("taxid"),
                    "baltimore": fs.get("baltimore"),
                    "fact_sheet_rank": fs.get("rank"),
                },
            )
            if source:
                sources.append(source)
    return sources


def build_dpv_sources(
    entry: Optional[Dict[str, Any]], dpv_slug: str, dpv_meta: Dict[str, Any], text_limit: int
) -> List[Dict[str, Any]]:
    if not entry:
        return []
    sources: List[Dict[str, Any]] = []
    number = clean_text(entry.get("dpv_no"))
    species = clean_text(entry.get("species"))
    authors = clean_text(entry.get("authors"))
    title = f"DPV no. {number}: {species}" if number else f"DPV: {species}"
    license_text = str(
        dpv_meta.get("license_note")
        or "Descriptions of Plant Viruses (DPVweb), Association of Applied Biologists; reproduced with attribution."
    )
    for section in entry.get("sections") or []:
        if not isinstance(section, dict):
            continue
        section_title = clean_text(section.get("title"))
        if section_title.lower() in DPV_SKIP_SECTIONS:
            continue
        text = clean_text(section.get("text"))
        if not text:
            continue
        source = make_source(
            "dpv",
            title,
            section_title or "Description",
            text,
            text_limit,
            subtype=dpv_slug,
            url=str(entry.get("url") or ""),
            license_text=license_text,
            license_url="https://www.dpvweb.net/",
            attribution=f"{authors}; DPV no. {number}" if authors else f"DPV no. {number}",
            meta={
                "dpv_no": number,
                "dpv_slug": dpv_slug,
                "date": clean_text(entry.get("date")),
                "authors": authors,
                "family": clean_text(entry.get("family")),
                "genus": clean_text(entry.get("genus")),
                "species": species,
                "acronym": clean_text(entry.get("acronym")),
            },
        )
        if source:
            sources.append(source)
    return sources


def build_eppo_sources(
    entry: Optional[Dict[str, Any]], code: str, eppo_meta: Dict[str, Any], text_limit: int
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    if not entry:
        return [], {"identity_only": False, "substantive_sections": 0, "text_chars": 0}
    sources: List[Dict[str, Any]] = []
    name = clean_text(entry.get("name"))
    title = f"EPPO datasheet: {name} ({code})" if code else f"EPPO datasheet: {name}"
    license_text = str(
        eppo_meta.get("license_note")
        or "EPPO Global Database datasheet; reproduced for research/teaching with attribution."
    )
    stats = {"identity_only": False, "substantive_sections": 0, "text_chars": 0}
    for section in entry.get("sections") or []:
        if not isinstance(section, dict):
            continue
        section_title = clean_text(section.get("title")) or "Datasheet section"
        text = html_to_text(section.get("html"))
        if not text:
            continue
        stats["text_chars"] += len(text)
        if section_title.strip().upper() != "IDENTITY" and len(text) >= 200:
            stats["substantive_sections"] += 1
        source = make_source(
            "eppo",
            title,
            section_title,
            text,
            text_limit,
            subtype=section_title.lower().replace(" ", "_"),
            url=str(entry.get("url") or ""),
            license_text=license_text,
            license_url="https://gd.eppo.int/",
            attribution="EPPO Global Database",
            meta={
                "eppo_code": code,
                "name": name,
                "section": section_title,
                "references_count": entry.get("references_count"),
                "other_names": entry.get("other_names") or [],
            },
        )
        if source:
            sources.append(source)
    stats["identity_only"] = stats["substantive_sections"] == 0
    return sources, stats


def extract_wikipedia_sections(page: Dict[str, Any]) -> List[Dict[str, Any]]:
    html_text = str(page.get("html") or "")
    matches = list(
        re.finditer(
            r"<h([1-6])\b[^>]*\bid=\"([^\"]+)\"[^>]*>(.*?)</h\1>",
            html_text,
            flags=re.S | re.I,
        )
    )
    sections: List[Dict[str, Any]] = []
    summary = clean_text(page.get("summary"))
    if len(summary) >= 60:
        sections.append({"title": "Summary", "text": summary, "level": 0, "section_id": ""})
    parent: Optional[str] = None
    for index, match in enumerate(matches):
        level = int(match.group(1))
        title = clean_text(html_to_text(match.group(3))) or "Untitled"
        if title.lower() in WIKI_SKIP_SECTIONS:
            if level <= 2:
                parent = None
            continue
        if level <= 2:
            parent = title
        label = title if level <= 2 or not parent else f"{parent} \u2014 {title}"
        end = matches[index + 1].start() if index + 1 < len(matches) else len(html_text)
        body = html_to_text(html_text[match.end() : end])
        if len(body) < 40:
            continue
        sections.append(
            {
                "title": label,
                "text": body,
                "level": level,
                "section_id": match.group(2),
            }
        )
    return sections


def build_wikipedia_sources(
    target: Optional[Dict[str, Any]],
    page: Optional[Dict[str, Any]],
    text_limit: int,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    stats = {"present": False, "sections": 0, "text_chars": 0, "title": "", "pageid": None, "revid": None}
    if not target or not page:
        return [], stats
    title = clean_text(page.get("title"))
    pageid = page.get("pageid")
    revid = page.get("revid")
    stats.update({"present": True, "title": title, "pageid": pageid, "revid": revid})
    license_text = clean_text(page.get("license")) or "CC BY-SA 4.0"
    license_url = clean_text(page.get("license_url")) or "https://creativecommons.org/licenses/by-sa/4.0/"
    attribution = f"Wikipedia contributors, \u201c{title}\u201d, revision {revid}, CC BY-SA 4.0"
    sources: List[Dict[str, Any]] = []
    for section in extract_wikipedia_sections(page):
        stats["text_chars"] += len(section["text"])
        if section["level"] == 0 or section["title"].lower() != "references":
            stats["sections"] += 1
        source = make_source(
            "wikipedia",
            f"Wikipedia: {title}",
            section["title"],
            section["text"],
            text_limit,
            subtype="summary" if section["level"] == 0 else "section",
            url=str(page.get("url") or target.get("url") or ""),
            license_text=license_text,
            license_url=license_url,
            attribution=attribution,
            meta={
                "pageid": pageid,
                "revid": revid,
                "page_title": title,
                "section_id": section["section_id"],
                "section_level": section["level"],
                "match": target.get("match"),
                "page_kind": page.get("page_kind") or target.get("page_kind"),
            },
        )
        if source:
            sources.append(source)
    return sources, stats


# ---------------------------------------------------------------------------
# Claims
# ---------------------------------------------------------------------------


def build_claim_base(
    kind: str,
    row: Dict[str, Any],
    method: str,
    text_limit: int,
    source_key: Tuple[Any, ...],
) -> Dict[str, Any]:
    sentence, truncated, original_chars = trim_text(row.get("sentence"), text_limit)
    claim = {
        "kind": kind,
        "virus": clean_text(row.get("virus")),
        "sentence": sentence,
        "sentence_chars": original_chars,
        "sentence_truncated": truncated,
        "evidence_status": clean_text(row.get("evidence_status")),
        "evidence_class": clean_text(row.get("evidence_class")),
        "attribution": clean_text(row.get("attribution")),
        "source_kind": clean_text(row.get("source_kind")),
        "doi": clean_text(row.get("doi")),
        "pmid": clean_text(row.get("pmid")),
        "match": {"virus_name": clean_text(row.get("virus")), "method": method},
        "_source_key": source_key,
    }
    return claim


def add_host_claims(
    rows: Sequence[Dict[str, Any]],
    target_slug: str,
    target: Dict[str, Any],
    global_names: Dict[str, Dict[str, Set[str]]],
    text_limit: int,
) -> List[Dict[str, Any]]:
    claims: List[Dict[str, Any]] = []
    for row in rows:
        method = match_name(row.get("virus"), target_slug, target, global_names)
        if not method:
            continue
        key = ("host", clean_text(row.get("doi")).lower(), clean_text(row.get("pmid")))
        claim = build_claim_base("host", row, method, text_limit, key)
        claim["host"] = {
            "latin": clean_text(row.get("host_latin")),
            "common": clean_text(row.get("host_common")),
        }
        claims.append(claim)
    return claims


def add_vector_claims(
    rows: Sequence[Dict[str, Any]],
    target_slug: str,
    target: Dict[str, Any],
    global_names: Dict[str, Dict[str, Set[str]]],
    text_limit: int,
) -> List[Dict[str, Any]]:
    claims: List[Dict[str, Any]] = []
    for row in rows:
        method = match_name(row.get("virus"), target_slug, target, global_names)
        if not method:
            continue
        key = ("vector", clean_text(row.get("doi")).lower(), clean_text(row.get("pmid")))
        claim = build_claim_base("vector", row, method, text_limit, key)
        claim["vector"] = {
            "term": clean_text(row.get("vector_term")),
            "genus": clean_text(row.get("vector_genus")),
            "type": clean_text(row.get("vector_type")),
            "virus_accession": clean_text(row.get("virus_acc")),
        }
        claims.append(claim)
    return claims


def add_impact_claims(
    rows: Sequence[Dict[str, Any]],
    target_slug: str,
    target: Dict[str, Any],
    global_names: Dict[str, Dict[str, Set[str]]],
    text_limit: int,
) -> List[Dict[str, Any]]:
    claims: List[Dict[str, Any]] = []
    for row in rows:
        method = match_name(row.get("virus"), target_slug, target, global_names)
        if not method:
            continue
        key = ("impact", clean_text(row.get("doi")).lower(), clean_text(row.get("pmid")))
        claim = build_claim_base("impact", row, method, text_limit, key)
        claim["impact"] = {
            "crop": clean_text(row.get("crop")),
            "value_raw": clean_text(row.get("value_raw")),
            "value_type": clean_text(row.get("value_type")),
            "context_word": clean_text(row.get("context_word")),
        }
        claims.append(claim)
    return claims


def add_resistance_claims(
    rows: Sequence[Dict[str, Any]],
    target_slug: str,
    target: Dict[str, Any],
    global_names: Dict[str, Dict[str, Set[str]]],
    text_limit: int,
) -> List[Dict[str, Any]]:
    claims: List[Dict[str, Any]] = []
    for row in rows:
        method = match_name(row.get("virus"), target_slug, target, global_names)
        if not method:
            continue
        key = ("resistance", clean_text(row.get("doi")).lower(), clean_text(row.get("pmid")))
        claim = build_claim_base("resistance", row, method, text_limit, key)
        claim["resistance"] = {
            "claim_type": clean_text(row.get("claim_type")),
            "host_latin": clean_text(row.get("host_latin")),
            "host_common": clean_text(row.get("host_common")),
            "source_note": clean_text(row.get("source_note")),
        }
        claims.append(claim)
    return claims


def add_compound_claims(
    papers: Sequence[Dict[str, Any]],
    target_slug: str,
    target: Dict[str, Any],
    global_names: Dict[str, Dict[str, Set[str]]],
    text_limit: int,
) -> Tuple[List[Dict[str, Any]], int, int]:
    claims: List[Dict[str, Any]] = []
    papers_without_hits = 0
    multi_virus_skipped = 0
    target_terms = unique_preserve(
        (target.get("primary") or [])
        + (target.get("acronyms") or [])
        + (target.get("vmr_names") or [])
        + (target.get("vmr_abbreviations") or [])
        + ([target.get("dpv_species")] if target.get("dpv_species") else [])
    )

    def mentions_target(text: Any) -> bool:
        haystack = norm_name(text)
        if not haystack:
            return False
        for term in target_terms:
            needle = norm_name(term)
            if len(needle) < 3:
                continue
            if re.search(r"(?<![a-z0-9])" + re.escape(needle) + r"(?![a-z0-9])", haystack):
                return True
        return False

    for paper in papers:
        virus_names = [
            clean_text(v.get("name"))
            for v in (paper.get("viruses") or [])
            if isinstance(v, dict) and clean_text(v.get("name"))
        ]
        matched = [name for name in virus_names if match_name(name, target_slug, target, global_names)]
        if not matched:
            continue
        activity_hits = paper.get("activity_hits") or []
        if not activity_hits:
            papers_without_hits += 1
            continue
        matched_name = matched[0]
        method = match_name(matched_name, target_slug, target, global_names) or "primary_name"
        paper_viruses = unique_preserve(virus_names)
        evidence_sentence = ""
        match_evidence = paper.get("match_evidence") or {}
        if isinstance(match_evidence, dict):
            evidence_sentence = clean_text(match_evidence.get("virus_sentence")) or clean_text(
                match_evidence.get("compound_sentence")
            )
        if not evidence_sentence and activity_hits:
            first = activity_hits[0]
            if isinstance(first, dict):
                evidence_sentence = clean_text(first.get("sentence"))
        if not evidence_sentence:
            evidence_sentence = clean_text(paper.get("title"))

        hits: List[Dict[str, Any]] = []
        for hit in activity_hits:
            if not isinstance(hit, dict):
                continue
            hit_sentence, hit_trunc, hit_chars = trim_text(hit.get("sentence"), min(text_limit, 800))
            hits.append(
                {
                    "endpoint": clean_text(hit.get("endpoint")),
                    "value": hit.get("value"),
                    "unit": clean_text(hit.get("unit")),
                    "unit_missing": hit.get("unit_missing"),
                    "value_low": hit.get("value_low"),
                    "value_high": hit.get("value_high"),
                    "value_qualifier": clean_text(hit.get("value_qualifier")),
                    "activity_type": clean_text(hit.get("activity_type")),
                    "attribution": clean_text(hit.get("attribution")),
                    "sentence": hit_sentence,
                    "sentence_chars": hit_chars,
                    "sentence_truncated": hit_trunc,
                }
            )

        hit_text = " ".join(hit.get("sentence") or "" for hit in hits)
        target_in_hits = mentions_target(hit_text)
        if len(paper_viruses) > 1 and not target_in_hits:
            multi_virus_skipped += 1
            continue

        doi = clean_text(paper.get("doi"))
        pmid = clean_text(paper.get("pmid"))
        key = ("compound", doi.lower(), pmid)
        match_evidence_payload = paper.get("match_evidence")
        source_kind = (
            "abstract"
            if isinstance(match_evidence_payload, dict) and clean_text(match_evidence_payload.get("virus_sentence"))
            else "title"
        )
        row = {
            "virus": matched_name,
            "sentence": evidence_sentence,
            "evidence_status": "reported",
            "evidence_class": "compound_activity",
            "attribution": "paper_level",
            "source_kind": source_kind,
            "doi": doi,
            "pmid": pmid,
        }
        claim = build_claim_base("compound", row, method, text_limit, key)

        compounds = [
            {
                "name": clean_text(c.get("name")),
                "compound_id": clean_text(c.get("compound_id")),
                "pubchem_cid": c.get("pubchem_cid"),
                "mentioned_in_activity_sentence": False,
            }
            for c in (paper.get("compounds") or [])
            if isinstance(c, dict)
        ]
        hit_norm = norm_name(hit_text)
        for compound in compounds:
            needle = norm_name(compound.get("name"))
            if needle and re.search(r"(?<![a-z0-9])" + re.escape(needle) + r"(?![a-z0-9])", hit_norm):
                compound["mentioned_in_activity_sentence"] = True
        activity_compounds = [c for c in compounds if c["mentioned_in_activity_sentence"]]
        claim["compounds"] = activity_compounds or compounds
        claim["compound_link"] = "activity_sentence" if activity_compounds else "paper_level"
        if activity_compounds and len(activity_compounds) != len(compounds):
            claim["other_paper_compounds"] = [
                c for c in compounds if not c["mentioned_in_activity_sentence"]
            ]

        claim["activity_hits"] = hits
        claim["paper"] = {
            "paper_id": clean_text(paper.get("paper_id")),
            "title": clean_text(paper.get("title")),
            "year": paper.get("year"),
            "pmid": pmid,
            "doi": doi,
        }
        claim["paper_viruses"] = paper_viruses
        claim["multi_virus_paper"] = len(paper_viruses) > 1
        claim["target_in_activity_sentence"] = target_in_hits
        claims.append(claim)
    return claims, papers_without_hits, multi_virus_skipped


# ---------------------------------------------------------------------------
# Quality, coverage and gaps
# ---------------------------------------------------------------------------


def build_literature_sources(
    claims: Sequence[Dict[str, Any]], text_limit: int
) -> Tuple[Dict[Tuple[Any, ...], Dict[str, Any]], List[Dict[str, Any]]]:
    groups: Dict[Tuple[Any, ...], Dict[str, Any]] = {}
    for claim in claims:
        key = claim["_source_key"]
        group = groups.setdefault(
            key,
            {
                "type": "literature",
                "kind": claim["kind"],
                "subtype": claim["kind"],
                "title": "",
                "section": claim["kind"],
                "texts": [],
                "doi": claim.get("doi") or "",
                "pmid": claim.get("pmid") or "",
                "claim_count": 0,
                "statuses": set(),
                "source_kinds": set(),
                "paper_title": "",
                "paper_year": None,
                "paper_id": "",
            },
        )
        group["claim_count"] += 1
        if claim.get("evidence_status"):
            group["statuses"].add(claim["evidence_status"])
        if claim.get("source_kind"):
            group["source_kinds"].add(claim["source_kind"])
        if claim.get("sentence") and claim["sentence"] not in group["texts"]:
            group["texts"].append(claim["sentence"])
        if claim["kind"] == "compound":
            paper = claim.get("paper") or {}
            group["paper_title"] = clean_text(paper.get("title"))
            group["paper_year"] = paper.get("year")
            group["paper_id"] = clean_text(paper.get("paper_id"))
            if paper.get("doi") and not group["doi"]:
                group["doi"] = clean_text(paper.get("doi"))
            if paper.get("pmid") and not group["pmid"]:
                group["pmid"] = clean_text(paper.get("pmid"))

    sources_by_key: Dict[Tuple[Any, ...], Dict[str, Any]] = {}
    ordered: List[Dict[str, Any]] = []
    for key, group in groups.items():
        doi = group["doi"]
        pmid = group["pmid"]
        if group["kind"] == "compound" and group["paper_title"]:
            title = group["paper_title"]
        elif doi:
            title = f"{group['kind'].capitalize()} literature evidence (DOI {doi})"
        elif pmid:
            title = f"{group['kind'].capitalize()} literature evidence (PMID {pmid})"
        else:
            title = f"{group['kind'].capitalize()} literature evidence (no identifier)"
        text = " | ".join(group["texts"])
        url = f"https://doi.org/{doi}" if doi else (f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/" if pmid else "")
        source = make_source(
            "literature",
            title,
            f"{group['kind']} literature",
            text,
            text_limit,
            subtype=group["kind"],
            url=url,
            doi=doi,
            pmid=pmid,
            license_text="Excerpt from a literature abstract or sentence; copyright remains with the original authors/publisher.",
            license_url="",
            attribution="Original authors/publisher; cite the DOI/PMID",
            meta={
                "claim_count": group["claim_count"],
                "evidence_statuses": sorted(group["statuses"]),
                "source_kinds": sorted(group["source_kinds"]),
                "paper_id": group["paper_id"],
                "paper_title": group["paper_title"],
                "paper_year": group["paper_year"],
            },
        )
        if source:
            sources_by_key[key] = source
            ordered.append(source)
    # Deterministic order by kind, then DOI/PMID/title.
    kind_rank = {kind: index for index, kind in enumerate(KIND_ORDER)}
    ordered.sort(
        key=lambda src: (
            kind_rank.get(src.get("subtype") or "", 99),
            src.get("doi") or "",
            src.get("pmid") or "",
            src.get("title") or "",
        )
    )
    return sources_by_key, ordered


def build_quality_notes(
    *,
    page: Dict[str, Any],
    target: Dict[str, Any],
    vmr_rows: Sequence[Dict[str, Any]],
    dpv_entry: Optional[Dict[str, Any]],
    dpv_slug: str,
    eppo_entry: Optional[Dict[str, Any]],
    eppo_stats: Dict[str, Any],
    vz_entries: Sequence[Tuple[str, str, int, Dict[str, Any]]],
    wiki_target: Optional[Dict[str, Any]],
    wiki_page: Optional[Dict[str, Any]],
    wiki_stats: Dict[str, Any],
    wiki_shared: Sequence[str],
    ambiguous_names: Sequence[str],
    candidate_count: int,
    skipped_no_hits: int,
    compound_multi_skipped: int,
    truncated_count: int,
    related_vmr_species: Sequence[str],
) -> List[Dict[str, Any]]:
    notes: List[Dict[str, Any]] = []

    def add(code: str, severity: str, detail: str) -> None:
        notes.append({"code": code, "severity": severity, "detail": detail})

    page_name = clean_text(page.get("name"))
    ictv_name = clean_text(page.get("ictv"))
    if page_name and ictv_name and norm_name(page_name) != norm_name(ictv_name):
        note = f"Display name \u201c{page_name}\u201d differs from ICTV species name \u201c{ictv_name}\u201d."
        external_names = {norm_name(x) for x in (target.get("eppo_names") or []) + ([target.get("dpv_species")] if target.get("dpv_species") else [])}
        if norm_name(page_name) in external_names or norm_name(page_name) in {
            norm_name(x) for x in (target.get("synonyms") or []) + (target.get("acronyms") or [])
        }:
            add("page_name_aliased_to_ictv", "info", note + " The local alias table bridges the names.")
        else:
            add("page_name_unresolved", "warning", note + " No external alias confirmed the display name.")

    if not vmr_rows:
        if related_vmr_species:
            add(
                "ictv_name_is_species_complex",
                "warning",
                f"No exact ICTV VMR MSL41 species row for \u201c{ictv_name}\u201d. VMR instead contains {len(related_vmr_species)} related species whose virus names begin with this name: "
                + ", ".join(related_vmr_species[:8])
                + ". They are distinct species; a claim about this name may refer to the complex.",
            )
        else:
            add(
                "ictv_species_row_missing",
                "warning",
                f"No exact ICTV VMR MSL41 species row for \u201c{ictv_name}\u201d. Taxonomy facts come from the local page bundle only.",
            )
    else:
        row = sorted(
            vmr_rows,
            key=lambda r: (
                0 if (r.get("Exemplar or additional isolate") or "").strip().upper() == "E" else 1,
                str(r.get("Isolate ID") or ""),
            ),
        )[0]
        page_tax = page.get("taxonomy") or {}
        conflicts = []
        for rank in ("Family", "Genus"):
            local_key = rank.lower()
            local_value = clean_text(page_tax.get(local_key))
            vmr_value = clean_text(row.get(rank))
            if local_value and vmr_value and norm_name(local_value) != norm_name(vmr_value):
                conflicts.append(f"{rank}: local={local_value}, VMR={vmr_value}")
        if conflicts:
            add("taxonomy_conflict_local_vs_ictv", "warning", "; ".join(conflicts))

    if not dpv_entry:
        add("dpv_no_record", "warning", "No DPVweb description matched this virus in dpv_descriptions.json.")
    else:
        dpv_species = clean_text(dpv_entry.get("species"))
        page_names = {norm_name(x) for x in [page_name, ictv_name] + (page.get("synonyms") or []) + (page.get("acronyms") or [])}
        dpv_aliases = {norm_name(x) for x in (dpv_entry.get("aliases") or [])}
        if dpv_species and norm_name(dpv_species) not in page_names:
            add(
                "dpv_species_name_differs",
                "info",
                f"DPV species \u201c{dpv_species}\u201d is not the local display/ICTV name; matched via dpv slug/no. Check the record before quoting.",
            )
        if not dpv_aliases:
            add("dpv_aliases_missing", "info", "DPV entry has no alias list; name matching relies on the page and EPPO/VMR names.")

    if not eppo_entry:
        add("eppo_no_record", "warning", "No EPPO datasheet matched this virus in eppo_datasheets.json.")
    else:
        if eppo_stats.get("identity_only"):
            add(
                "eppo_identity_only",
                "warning",
                "EPPO datasheet contains an IDENTITY section but no substantive host/distribution/biology section in the local snapshot; treat it as nomenclature/identity evidence only.",
            )
        elif eppo_stats.get("substantive_sections", 0) < 2:
            add(
                "eppo_limited_sections",
                "info",
                f"EPPO datasheet has only {eppo_stats.get('substantive_sections', 0)} substantive section(s); coverage is thin.",
            )

    if not vz_entries:
        add("viralzone_no_record", "warning", "No ViralZone genus/family factsheet matched the local taxonomy.")
    else:
        ranks = {rank for rank, _, _, _ in vz_entries}
        if "species" not in ranks:
            add(
                "viralzone_genus_level",
                "info",
                "ViralZone factsheets are genus/family-level, not species-level; do not attribute genus-wide statements to this species without other evidence.",
            )

    if not wiki_target:
        add("wikipedia_no_record", "warning", "No Wikipedia species page was mapped for this slug.")
    elif not wiki_page:
        add("wikipedia_page_file_missing", "warning", "Wikipedia index points to a page file that could not be read.")
    else:
        title = clean_text(wiki_page.get("title"))
        if len(wiki_shared) > 1:
            add(
                "wikipedia_shared_page",
                "warning",
                f"Wikipedia page \u201c{title}\u201d is mapped to {len(wiki_shared)} taxa keys: {', '.join(wiki_shared)}. Statements may describe more than one species.",
            )
        match = clean_text(wiki_target.get("match"))
        if match == "redirect":
            add("wikipedia_redirect_match", "info", "Wikipedia page was reached through a redirect, not an exact title.")
        elif match == "synonym":
            add("wikipedia_alias_match", "info", "Wikipedia page was matched through a synonym, not an exact title.")
        kind = clean_text(wiki_page.get("page_kind") or wiki_target.get("page_kind"))
        if kind and kind != "species":
            add("wikipedia_page_kind_not_species", "info", f"Wikipedia page kind is \u201c{kind}\u201d, not \u201cspecies\u201d.")
        title_key = norm_name(title)
        known = target["accepted_norm"] | {norm_name(page_name), norm_name(ictv_name)}
        if title_key not in known:
            add(
                "wikipedia_title_not_virus_name",
                "warning",
                f"Wikipedia title \u201c{title}\u201d is not one of the virus names; it may be a disease or genus page.",
            )
        if wiki_stats.get("section_count", 0) < 2 or wiki_stats.get("text_chars", 0) < 800:
            add(
                "wikipedia_stub",
                "warning",
                f"Wikipedia page is thin ({wiki_stats.get('text_chars', 0)} characters, {wiki_stats.get('section_count', 0)} item(s)).",
            )

    if ambiguous_names:
        add(
            "claim_name_ambiguous_skipped",
            "warning",
            f"{len(ambiguous_names)} claim row(s) were skipped because the virus name is not unique to this slug: {', '.join(list(ambiguous_names)[:8])}.",
        )
    if candidate_count:
        add(
            "candidate_claims_present",
            "info",
            f"{candidate_count} claim(s) are marked evidence_status=candidate in the source files; they are weaker than supported claims.",
        )
    if skipped_no_hits:
        add(
            "compound_papers_without_activity_hits",
            "info",
            f"{skipped_no_hits} compound paper(s) mentioned this virus but contained no quantitative activity hit, so they were not turned into claims.",
        )
    if compound_multi_skipped:
        add(
            "compound_multi_virus_activity_skipped",
            "info",
            f"{compound_multi_skipped} compound paper(s) mentioned multiple viruses and the activity sentence did not name this virus; those rows were omitted as unattributable.",
        )
    if truncated_count:
        add(
            "evidence_text_truncated",
            "info",
            f"{truncated_count} source excerpt(s) were trimmed at the configured text limit; see text_chars and truncated flags.",
        )

    return notes


# ---------------------------------------------------------------------------
# Evidence pack assembly
# ---------------------------------------------------------------------------


def find_related_vmr_species(ctx: Context, page: Dict[str, Any]) -> List[str]:
    """Find VMR species whose virus name starts with the page's ICTV name.

    This catches cases such as "Barley yellow dwarf virus", which is not a
    current single species but a name covering several VMR species
    (BYDV-MAV, BYDV-PAV, ...).  The related species are reported as a gap, not
    merged into the target.
    """

    base = norm_name(page.get("ictv"))
    if len(base) < 4:
        return []
    related: Set[str] = set()
    for species, rows in ctx.vmr_by_species.items():
        if norm_name(species) == base:
            continue
        for row in rows:
            for name in (row.get("Virus name(s)") or "").split(";"):
                candidate = norm_name(name)
                if candidate.startswith(base + "-") or candidate.startswith(base + " "):
                    related.add(species)
                    break
    return sorted(related)


def build_evidence_pack(ctx: Context, slug: str, lang: str) -> Dict[str, Any]:
    page = ctx.page(slug)
    dpv_entry, dpv_slug = ctx.dpv_entry_for(page)
    eppo_entry, eppo_code = ctx.eppo_entry_for(page)
    vmr_rows = ctx.vmr_rows_for(page)
    related_vmr_species = find_related_vmr_species(ctx, page)
    vz_entries = ctx.vz_entries_for(page)
    wiki_target = ctx.wiki_target(slug)
    wiki_page = ctx.wiki_page(wiki_target) if wiki_target else None
    target = build_target_names(page, dpv_entry, eppo_entry, vmr_rows)

    facts = build_facts(page, ctx.text_limit)
    facts_present, facts_missing = fact_fields_present(facts)

    sources: List[Dict[str, Any]] = []

    sources.extend(build_ictv_sources(vmr_rows, page, ctx.text_limit))
    sources.extend(build_viralzone_sources(vz_entries, ctx.text_limit))
    sources.extend(build_dpv_sources(dpv_entry, dpv_slug, ctx.dpv_meta, ctx.text_limit))
    eppo_sources, eppo_stats = build_eppo_sources(eppo_entry, eppo_code, ctx.eppo_meta, ctx.text_limit)
    sources.extend(eppo_sources)
    wiki_sources, wiki_stats = build_wikipedia_sources(wiki_target, wiki_page, ctx.text_limit)
    sources.extend(wiki_sources)

    host_claims = add_host_claims(ctx.host_rows, slug, target, ctx.global_names, ctx.text_limit)
    vector_claims = add_vector_claims(ctx.vector_rows, slug, target, ctx.global_names, ctx.text_limit)
    impact_claims = add_impact_claims(ctx.impact_rows, slug, target, ctx.global_names, ctx.text_limit)
    resistance_claims = add_resistance_claims(ctx.resistance_rows, slug, target, ctx.global_names, ctx.text_limit)
    compound_claims, compound_no_hits, compound_multi_skipped = add_compound_claims(
        ctx.compound_papers, slug, target, ctx.global_names, ctx.text_limit
    )
    claims = host_claims + vector_claims + impact_claims + resistance_claims + compound_claims

    # Track names that were accepted for this virus but rejected as ambiguous.
    ambiguous: List[str] = []
    for rows in (ctx.host_rows, ctx.vector_rows, ctx.impact_rows, ctx.resistance_rows):
        for row in rows:
            name = row.get("virus")
            if norm_name(name) in target["accepted_norm"] and match_name(name, slug, target, ctx.global_names) is None:
                if name not in ambiguous:
                    ambiguous.append(clean_text(name))
    for paper in ctx.compound_papers:
        for virus in paper.get("viruses") or []:
            if not isinstance(virus, dict):
                continue
            name = virus.get("name")
            if norm_name(name) in target["accepted_norm"] and match_name(name, slug, target, ctx.global_names) is None:
                if name not in ambiguous:
                    ambiguous.append(clean_text(name))

    lit_sources_by_key, lit_sources = build_literature_sources(claims, ctx.text_limit)
    sources.extend(lit_sources)

    # Assign stable source IDs and back-link claims.
    for index, source in enumerate(sources, start=1):
        source["id"] = source_id(index)
    # Keep the citation id as the first key for readability.
    for source in sources:
        sid = source.pop("id")
        ordered_source = {"id": sid}
        ordered_source.update(source)
        source.clear()
        source.update(ordered_source)
    # Rebuild the key map to source IDs by matching type, subtype, DOI, PMID.
    key_to_id: Dict[Tuple[Any, ...], str] = {}
    for source in lit_sources:
        key = (
            source.get("subtype"),
            (source.get("doi") or "").lower(),
            source.get("pmid") or "",
        )
        key_to_id[key] = source["id"]
    for claim in claims:
        key = claim.pop("_source_key", None)
        claim["source_id"] = key_to_id.get(key, "")
    for index, claim in enumerate(claims, start=1):
        claim["id"] = claim_id(index)
        # Put id first for readability.
        ordered = {"id": claim.pop("id")}
        ordered.update(claim)
        claim.clear()
        claim.update(ordered)

    counts_by_source_type = {source_type: 0 for source_type in SOURCE_TYPE_ORDER}
    for source in sources:
        counts_by_source_type[source["type"]] = counts_by_source_type.get(source["type"], 0) + 1
    counts_by_claim_kind = {kind: 0 for kind in KIND_ORDER}
    for claim in claims:
        counts_by_claim_kind[claim["kind"]] = counts_by_claim_kind.get(claim["kind"], 0) + 1

    claim_status_counts: Dict[str, int] = {}
    for claim in claims:
        status = claim.get("evidence_status") or "unspecified"
        claim_status_counts[status] = claim_status_counts.get(status, 0) + 1

    evidence_counts = {
        "ictv_taxonomy": counts_by_source_type["ictv"],
        "viralzone": counts_by_source_type["viralzone"],
        "dpv": counts_by_source_type["dpv"],
        "eppo": counts_by_source_type["eppo"],
        "wikipedia": counts_by_source_type["wikipedia"],
        "literature_host": counts_by_claim_kind["host"],
        "literature_vector": counts_by_claim_kind["vector"],
        "literature_impact": counts_by_claim_kind["impact"],
        "literature_resistance": counts_by_claim_kind["resistance"],
        "literature_compound": counts_by_claim_kind["compound"],
    }
    evidence_present = [key for key in EVIDENCE_TYPE_ORDER if evidence_counts.get(key, 0) > 0]
    evidence_missing = [key for key in EVIDENCE_TYPE_ORDER if key not in evidence_present]

    truncated_count = sum(1 for source in sources if source.get("truncated")) + sum(
        1 for claim in claims if claim.get("sentence_truncated")
    )
    wiki_shared = ctx.wiki_shared_keys(wiki_target.get("pageid")) if wiki_target else []
    wiki_stats_full = dict(wiki_stats)
    wiki_stats_full["section_count"] = len(wiki_sources)

    quality_notes = build_quality_notes(
        page=page,
        target=target,
        vmr_rows=vmr_rows,
        dpv_entry=dpv_entry,
        dpv_slug=dpv_slug,
        eppo_entry=eppo_entry,
        eppo_stats=eppo_stats,
        vz_entries=vz_entries,
        wiki_target=wiki_target,
        wiki_page=wiki_page,
        wiki_stats=wiki_stats_full,
        wiki_shared=wiki_shared,
        ambiguous_names=ambiguous,
        candidate_count=sum(1 for claim in claims if claim.get("evidence_status") == "candidate"),
        skipped_no_hits=compound_no_hits,
        compound_multi_skipped=compound_multi_skipped,
        truncated_count=truncated_count,
        related_vmr_species=related_vmr_species,
    )

    coverage = {
        "evidence_types": [
            {
                "type": key,
                "present": evidence_counts.get(key, 0) > 0,
                "count": evidence_counts.get(key, 0),
            }
            for key in EVIDENCE_TYPE_ORDER
        ],
        "present": evidence_present,
        "missing": evidence_missing,
        "counts_by_source_type": counts_by_source_type,
        "counts_by_claim_kind": counts_by_claim_kind,
        "claim_status_counts": claim_status_counts,
        "facts_fields_present": facts_present,
        "facts_fields_missing": facts_missing,
    }

    gaps: List[Dict[str, Any]] = []
    for key in evidence_missing:
        gaps.append(
            {
                "code": f"{key}_missing",
                "severity": "warning",
                "detail": f"No evidence of type {key} was attached for this virus.",
            }
        )
    for field in facts_missing:
        gaps.append(
            {
                "code": f"fact_{field}_missing",
                "severity": "warning",
                "detail": f"The local page bundle has no populated facts field '{field}'.",
            }
        )
    for note in quality_notes:
        if note["severity"] in {"warning", "high"}:
            gaps.append({"code": note["code"], "severity": note["severity"], "detail": note["detail"]})

    names_payload = {
        "primary": target["primary"],
        "acronyms": target["acronyms"],
        "synonyms": target["synonyms"],
        "dpv_species": target["dpv_species"],
        "dpv_aliases": target["dpv_aliases"],
        "eppo_names": target["eppo_names"],
        "vmr_names": target["vmr_names"],
        "vmr_abbreviations": target["vmr_abbreviations"],
        "accepted_for_matching": target["accepted"],
    }

    pack = {
        "schema": SCHEMA,
        "slug": slug,
        "name": page.get("name") or "",
        "ictv": page.get("ictv") or "",
        "lang": lang,
        "built": now_utc(),
        "generator": "scripts/build_virus_evidence.py",
        "names": names_payload,
        "facts": facts,
        "sources": sources,
        "claims": claims,
        "coverage": coverage,
        "gaps": gaps,
        "quality": {
            "notes": quality_notes,
            "counts": {
                "sources_total": len(sources),
                "claims_total": len(claims),
                "supported_claims": claim_status_counts.get("supported", 0),
                "candidate_claims": claim_status_counts.get("candidate", 0),
                "truncated_items": truncated_count,
                "ambiguous_claim_names_skipped": len(ambiguous),
            },
            "matching_policy": {
                "rule": "Attach a claim only when its virus name equals the target primary name, or an alias unique to this slug across docs/data/virus_pages.",
                "normalization": "Unicode NFKC, lowercase, dash normalization, whitespace collapse.",
                "ambiguous_names_skipped": ambiguous[:25],
            },
            "text_limit_chars": ctx.text_limit,
        },
        "provenance": {
            "page": f"docs/data/virus_pages/{slug}.json",
            "page_generated": page.get("generated") or "",
            "page_builder": (
                (page.get("provenance") or {}).get("builder")
                if isinstance(page.get("provenance"), dict)
                else ""
            ),
            "inputs": {
                "ictv": "docs/data/VMR_MSL41.txt",
                "viralzone": "docs/data/viralzone/plant_factsheets.json",
                "dpv": "docs/data/dpv_descriptions.json",
                "eppo": "docs/data/eppo_datasheets.json",
                "wikipedia": "docs/data/taxa/wiki/index.json + pages/",
                "claims": [
                    "docs/data/host_literature.json",
                    "docs/data/vector_literature.json",
                    "docs/data/impact_literature.json",
                    "docs/data/resistance_literature.json",
                    "docs/data/compound_literature.json",
                ],
            },
            "note": "Facts are copied from the local page bundle. Source excerpts are short, attributed quotations or derived taxonomy records. Claims are matched by exact/unique name only; no claim was inferred.",
        },
    }
    return pack


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def load_index_slugs(index_path: Path) -> List[str]:
    """Return slugs from docs/data/virus_pages/index.json, in index order."""

    if not index_path.exists():
        raise FileNotFoundError(f"virus page index not found: {index_path}")
    payload = read_json(index_path)
    entities = payload.get("entities") if isinstance(payload, dict) else None
    if not isinstance(entities, list) or not entities:
        raise ValueError(f"virus page index has no entities: {index_path}")
    slugs = unique_preserve((entity or {}).get("s") for entity in entities if isinstance(entity, dict))
    if not slugs:
        raise ValueError(f"virus page index has no slugs: {index_path}")
    return slugs


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Build per-virus evidence packs from local data (no network, no LLM).",
    )
    parser.add_argument("--slug", action="append", default=None, help="virus page slug; repeatable or comma-separated")
    parser.add_argument("--slugs", nargs="+", default=None, help="one or more virus page slugs")
    parser.add_argument("--pilot", action="store_true", help="build the 10 pilot slugs")
    parser.add_argument(
        "--all",
        action="store_true",
        help="build every slug in docs/data/virus_pages/index.json",
    )
    parser.add_argument("--lang", default="zh", help="language code for the output filename (default: zh)")
    parser.add_argument("--limit-text", type=int, default=TEXT_LIMIT_DEFAULT, help="max characters per evidence text")
    parser.add_argument(
        "--out-dir",
        default=None,
        help="output directory (default: data/virus_evidence with --all, else docs/data/virus_evidence)",
    )
    parser.add_argument(
        "--gzip",
        action="store_true",
        help="write <slug>.<lang>.json.gz instead of plain JSON",
    )
    parser.add_argument("--quiet", action="store_true", help="only print errors")
    return parser.parse_args(argv)


def collect_slugs(args: argparse.Namespace, index_path: Path) -> List[str]:
    slugs: List[str] = []
    if args.all:
        slugs.extend(load_index_slugs(index_path))
    if args.pilot:
        slugs.extend(PILOT_SLUGS)
    if args.slugs:
        slugs.extend(args.slugs)
    if args.slug:
        for item in args.slug:
            slugs.extend(part.strip() for part in str(item).split(",") if part.strip())
    return unique_preserve(slugs)


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = parse_args(argv)
    repo_root = Path(__file__).resolve().parents[1]
    data_dir = repo_root / "docs" / "data"
    index_path = data_dir / "virus_pages" / "index.json"
    try:
        slugs = collect_slugs(args, index_path)
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if not slugs:
        print("error: pass --all, --slug, --slugs or --pilot", file=sys.stderr)
        return 2
    if args.limit_text < 200:
        print("error: --limit-text must be at least 200", file=sys.stderr)
        return 2
    lang = str(args.lang).strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]{2,12}", lang):
        print(f"error: invalid language code: {lang!r}", file=sys.stderr)
        return 2
    for slug in slugs:
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", slug):
            print(f"error: invalid slug: {slug!r}", file=sys.stderr)
            return 2

    if args.out_dir:
        out_dir = Path(args.out_dir)
        if not out_dir.is_absolute():
            out_dir = repo_root / out_dir
        out_dir = out_dir.resolve()
    elif args.all:
        out_dir = (repo_root / "data" / "virus_evidence").resolve()
    else:
        out_dir = (data_dir / "virus_evidence").resolve()
    ctx = Context(data_dir, args.limit_text)
    ctx.out_dir = out_dir
    out_dir.mkdir(parents=True, exist_ok=True)

    suffix = ".json.gz" if args.gzip else ".json"
    failures = 0
    for slug in slugs:
        try:
            pack = build_evidence_pack(ctx, slug, lang)
        except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
            failures += 1
            print(f"FAIL {slug}: {type(exc).__name__}: {exc}", file=sys.stderr)
            continue
        path = out_dir / f"{slug}.{lang}{suffix}"
        if args.gzip:
            write_json_gz_atomic(path, pack)
        else:
            write_json_atomic(path, pack)
        if not args.quiet:
            counts = pack["coverage"]["counts_by_source_type"]
            print(
                f"OK {path.name}  sources={len(pack['sources'])} "
                f"(ictv={counts.get('ictv', 0)}, vz={counts.get('viralzone', 0)}, "
                f"dpv={counts.get('dpv', 0)}, eppo={counts.get('eppo', 0)}, "
                f"wiki={counts.get('wikipedia', 0)}, lit={counts.get('literature', 0)}) "
                f"claims={len(pack['claims'])} missing={len(pack['coverage']['missing'])}",
                flush=True,
            )
    if failures:
        print(f"finished with {failures} failure(s) out of {len(slugs)}", file=sys.stderr, flush=True)
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
