#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Build the plant-virus family / genus knowledge base.

The site is species-centric; this builder adds the taxon layer by combining
four sources:

* **ICTV Report** chapters (https://ictv.global/report) — family and genus
  descriptions, summary tables, genome organisation, biology.  CC BY 4.0.
* **ViralZone** factsheets already mirrored in ``data/site/viralzone`` —
  virion/genome drawings and concise descriptions.  CC BY 4.0.
* **RAG corpus** metadata — DPV descriptions are counted (``has_dpv``) and
  each taxon gets a deep link into ``/knowledge/?q=<name>``.  DPV text is not
  republished here.
* **Local snapshot** — ``src/tools/coverage_audit/out/coverage_matrix.tsv`` plus the
  host / country / entity indexes for per-taxon counts.

Outputs (``data/site/taxa/``)::

    index.json                 light catalogue (search, filters, counts)
    by_name.json               normalised name -> {rank, slug}
    family/<slug>.json         full family record (ICTV + ViralZone + local)
    genus/<slug>.json          full genus record

ICTV HTML is cached under ``data/taxa/cache/`` (gitignored), so reruns are
incremental.  The builder never invents content: missing ICTV / ViralZone
chapters are recorded as unavailable and the page shows the gap.

CLI::

    python scripts/build_taxa_kb.py --all
    python scripts/build_taxa_kb.py --all --refresh
    python scripts/build_taxa_kb.py --all --no-ictv      # local-only smoke test
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import re
import sys
import time
import unicodedata
import urllib.parse
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

import requests
from bs4 import BeautifulSoup, Tag

try:
    import markdown as md_lib
except ImportError:  # pragma: no cover - optional local corpus fallback
    md_lib = None

try:
    from PIL import Image
    Image.MAX_IMAGE_PIXELS = None  # ICTV has a few very large genome maps
except ImportError:  # pragma: no cover - figures stay PNG if Pillow is absent
    Image = None

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "src/knowledge/outbreak_context"))

import normalize  # noqa: E402
import plant_scope  # noqa: E402

COVERAGE = ROOT / "src/tools/coverage_audit" / "out" / "coverage_matrix.tsv"
TAXONOMY = ROOT / "data" / "site" / "reference_taxonomy.json"
PLANT_TAXA = ROOT / "src/web/site" / "phylo" / "data" / "plant_taxa.tsv"
ENTITY = ROOT / "data" / "site" / "virus_entity_lookup.json"
HOSTS = ROOT / "data" / "site" / "virus_host_full.json"
FULL_INFO = ROOT / "data" / "site" / "Plant_Virus_Full.Info.tsv"
COUNTRIES = ROOT / "data" / "site" / "virus_country_reported.json"
ALIASES = ROOT / "data" / "site" / "virus_aliases.json"
VZ = ROOT / "data" / "site" / "viralzone" / "plant_factsheets.json"
ICTV_MD = ROOT / "src/knowledge/rag" / "databases" / "ictv_md"
CACHE = ROOT / "data" / "taxa" / "cache"
OUT = ROOT / "data" / "site" / "taxa"

ICTV = "https://ictv.global"
GENOME_INDEX_URL = ICTV + "/report/genome"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36 pvdb-taxa-builder")
CREDIT_ICTV = "ICTV Report, International Committee on Taxonomy of Viruses"
CREDIT_VZ = "ViralZone, SIB Swiss Institute of Bioinformatics"
LICENSE = "CC BY 4.0"
RANK_ORDER = ["realm", "kingdom", "phylum", "class", "order", "family", "genus"]
GROUP_ORDER = [
    "dsDNA Viruses", "ssDNA Viruses", "ssDNA/dsDNA Viruses",
    "Reverse Transcribing DNA and RNA Viruses", "dsRNA Viruses",
    "Positive-sense RNA Viruses", "Negative-sense RNA Viruses",
    "Subviral Agents", "Unclassified",
]
ALLOWED_TAGS = {
    "p", "em", "strong", "i", "b", "ul", "ol", "li", "table", "thead",
    "tbody", "tr", "td", "th", "h3", "h4", "h5", "br", "sup", "sub",
    "span", "a", "blockquote", "code", "pre",
}
DROP_TAGS = {
    "img", "figure", "picture", "script", "style", "iframe", "form",
    "input", "button", "svg", "video", "audio", "link", "meta", "hr",
}


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def norm(value) -> str:
    value = unicodedata.normalize("NFKD", str(value or ""))
    value = "".join(ch for ch in value if not unicodedata.combining(ch))
    value = re.sub(r"[^a-z0-9]+", " ", value.lower())
    return re.sub(r"\s+", " ", value).strip()


def slugify(value: str) -> str:
    value = unicodedata.normalize("NFKD", str(value or ""))
    value = value.encode("ascii", "ignore").decode("ascii")
    value = re.sub(r"[^A-Za-z0-9]+", "-", value).strip("-").lower()
    return value or "unassigned"


def clean_text(node) -> str:
    if node is None:
        return ""
    for br in node.find_all("br"):
        br.replace_with("\n")
    raw = node.get_text(" ", strip=True).replace("\xa0", " ")
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in raw.splitlines()]
    return "\n".join(line for line in lines if line)


def as_int(value, default=0) -> int:
    try:
        return int(float(str(value).strip()))
    except (TypeError, ValueError):
        return default


def flag(value) -> bool:
    return str(value or "").strip() in ("1", "true", "True", "yes")


def make_session() -> requests.Session:
    sess = requests.Session()
    sess.headers.update({"User-Agent": UA, "Accept-Language": "en"})
    return sess


def fetch(sess, url: str, cache_file: Path, delay: float, refresh: bool):
    """GET with cache. Returns text or None for 404; empty string is cached."""
    if cache_file.exists() and not refresh:
        text = cache_file.read_text(encoding="utf-8", errors="replace")
        return text or None
    missing = cache_file.with_suffix(cache_file.suffix + ".404")
    if missing.exists() and not refresh:
        return None
    for attempt in range(4):
        try:
            resp = sess.get(url, timeout=60)
            if resp.status_code == 404:
                missing.parent.mkdir(parents=True, exist_ok=True)
                missing.write_text("", encoding="utf-8")
                return None
            if resp.status_code in (429, 500, 502, 503, 504):
                raise requests.HTTPError("HTTP %s" % resp.status_code)
            resp.raise_for_status()
            text = resp.text
            cache_file.parent.mkdir(parents=True, exist_ok=True)
            cache_file.write_text(text, encoding="utf-8")
            time.sleep(delay)
            return text
        except Exception as exc:  # noqa: BLE001
            if attempt == 3:
                print("  ! fetch failed %s: %s" % (url, exc), file=sys.stderr)
                return None
            time.sleep(delay * (attempt + 2))
    return None


# --------------------------------------------------------------------------- #
# ICTV parsing
# --------------------------------------------------------------------------- #
def sanitize_fragment(fragment: str, max_chars: int = 40000) -> str:
    soup = BeautifulSoup(fragment, "html.parser")
    for tag in soup.find_all(DROP_TAGS):
        tag.decompose()
    for tag in soup.find_all(True):
        if tag.name not in ALLOWED_TAGS:
            tag.unwrap()
            continue
        attrs = {}
        for key, value in list(tag.attrs.items()):
            if key in ("colspan", "rowspan", "title"):
                attrs[key] = value
            elif key == "href" and tag.name == "a":
                href = str(value or "")
                if href.startswith("/"):
                    href = ICTV + href
                if href.startswith(("http://", "https://")):
                    attrs["href"] = href
                    attrs["target"] = "_blank"
                    attrs["rel"] = "noopener"
            elif key in ("class", "id", "style"):
                continue
        tag.attrs = attrs
    # Figure / caption tables: one or two rows whose text starts with Figure.
    for table in soup.find_all("table"):
        text = table.get_text(" ", strip=True)
        rows = table.find_all("tr")
        if not text or (re.match(r"^(Figure|Table)\s+\d", text) and len(rows) <= 2):
            table.decompose()
    for tag in soup.find_all(["p", "div", "span"]):
        if not tag.get_text(strip=True) and not tag.find("table"):
            tag.decompose()
    html = str(soup)
    if len(html) > max_chars:
        html = html[:max_chars]
        cut = html.rfind("</p>")
        if cut > max_chars * 0.6:
            html = html[:cut + 4] + "<p>…</p>"
    return html


def parse_summary_table(table: Tag) -> dict:
    out = {}
    for tr in table.find_all("tr"):
        cells = tr.find_all(["td", "th"])
        if len(cells) < 2:
            continue
        key = clean_text(cells[0]).rstrip(":").strip().lower()
        key = re.sub(r"[^a-z0-9]+", "_", key).strip("_")
        value = clean_text(cells[1]) if len(cells) > 1 else ""
        if key and value and key not in out:
            out[key] = value
    return out


def extract_ictv_figures(body: Tag) -> list[dict]:
    """Extract captioned ICTV figures without mirroring third-party art.

    Captions live in the same table as the image (row 1 image, row 2 caption).
    Captions explicitly saying "reproduced with permission" are kept as links
    only; the rest are ICTV Report / CC BY figures and can be mirrored.
    """
    figures = []
    seen = set()
    section = ""
    section_top = ""
    for node in body.find_all(["h2", "h3", "h4", "img"]):
        if node.name in ("h2", "h3", "h4"):
            section = clean_text(node)
            if node.name == "h2":
                section_top = section
            continue
        if node.name != "img":
            continue
        src = (node.get("src") or "").strip()
        if not src or src.startswith("data:"):
            continue
        table = node.find_parent("table")
        caption = clean_text(table) if table is not None else ""
        if not re.match(r"^(Figure|Table)\s+\d", caption, re.I):
            caption = ""
            # Some figures put the caption in the next/previous paragraph.
            for sibling in list(node.parent.next_siblings)[:4] + list(node.parent.previous_siblings)[:4]:
                if not isinstance(sibling, Tag):
                    continue
                text = clean_text(sibling)
                if re.match(r"^(Figure|Table)\s+\d", text, re.I):
                    caption = text
                    break
        if not caption:
            caption = (node.get("alt") or "").strip()
        if not caption:
            continue
        url = urllib.parse.urljoin(ICTV + "/", src)
        if url in seen:
            continue
        seen.add(url)
        low = caption.lower()
        if "with permission" in low or "reproduced by permission" in low:
            rights, mirror = "permission", False
        elif "cc by" in low:
            rights, mirror = "cc_by", True
        else:
            rights, mirror = "ictv", True
        figures.append({
            "url": url,
            "caption": caption[:1200],
            "section": section,
            "section_top": section_top,
            "rights": rights,
            "mirror": mirror,
            "local": "",
        })
    return figures


def parse_ictv_page(html: str) -> dict:
    soup = BeautifulSoup(html, "html.parser")
    body = soup.select_one("div.field--name-field-mt-srv-body")
    if body is None:
        return {}
    page_text = soup.get_text(" ", strip=True)
    posted = ""
    match = re.search(r"Posted:\s*([^|]+?)(?:\s+(?:PDF|Edited by|Corresponding|$))", page_text)
    if match:
        posted = match.group(1).strip()[:160]
    edited = ""
    match = re.search(r"Edited by:\s*([^|]+?)(?:\s+(?:Posted|PDF|Corresponding|$))", page_text)
    if match:
        edited = match.group(1).strip()[:200]
    pdf = ""
    for a in soup.find_all("a", href=True):
        if a["href"].lower().endswith(".pdf"):
            pdf = a["href"] if a["href"].startswith("http") else ICTV + a["href"]
            break

    sections = []
    current = {"title": "", "parts": []}
    for child in body.children:
        if isinstance(child, Tag) and child.name == "h2":
            title = clean_text(child)
            if title.startswith(("Family:", "Genus:")):
                continue
            if current["title"] or current["parts"]:
                sections.append(current)
            current = {"title": title, "parts": []}
        elif isinstance(child, Tag):
            current["parts"].append(child)
    if current["title"] or current["parts"]:
        sections.append(current)

    summary_table = {}
    summary_html = ""
    parsed_sections = []
    for section in sections:
        title = section["title"] or "Overview"
        parts = section["parts"]
        if title.lower() == "overview":
            # Corresponding-author / PDF block before the real Summary.
            continue
        if title.lower() == "summary":
            table = None
            for part in parts:
                if isinstance(part, Tag) and part.name == "table":
                    table = part
                    break
                if isinstance(part, Tag) and part.find("table"):
                    table = part.find("table")
                    break
            if table is not None:
                summary_table = parse_summary_table(table)
                summary_table.pop("characteristic", None)
                summary_table.pop("description", None)
            html_parts = [sanitize_fragment(str(p)) for p in parts
                          if not (isinstance(p, Tag) and p.name == "table")]
            summary_html = sanitize_fragment("".join(html_parts))
            if summary_html:
                parsed_sections.append({"title": title, "html": summary_html,
                                        "chars": len(summary_html)})
            continue
        html_parts = [sanitize_fragment(str(p)) for p in parts]
        html = sanitize_fragment("".join(html_parts))
        text = BeautifulSoup(html, "html.parser").get_text(" ", strip=True)
        if not text:
            continue
        parsed_sections.append({"title": title, "html": html, "chars": len(html)})

    return {
        "posted": posted,
        "edited_by": edited,
        "pdf": pdf,
        "summary_table": summary_table,
        "sections": parsed_sections,
        "figures": extract_ictv_figures(body),
    }


def parse_genome_index(html: str) -> tuple[dict, dict]:
    """Return ({family: genome_group}, {family: chapter_url})."""
    soup = BeautifulSoup(html, "html.parser")
    groups = {}
    urls = {}
    current = ""
    for el in soup.find_all(["h3", "a"]):
        if el.name == "h3":
            current = clean_text(el)
            continue
        if el.name != "a":
            continue
        href = el.get("href") or ""
        if not href.startswith("/report/chapter/"):
            continue
        name = clean_text(el)
        if not name:
            continue
        name = re.sub(r"\s*\((Interim Report)\)$", "", name).strip()
        name = re.sub(r"^(Family|Order|Realm|Subviral Agent):\s*", "", name).strip()
        if not name:
            continue
        groups.setdefault(name, current)
        urls.setdefault(name, ICTV + href)
    return groups, urls


# --------------------------------------------------------------------------- #
# ICTV Markdown corpus fallback (src/knowledge/rag/databases/ictv_md)
# --------------------------------------------------------------------------- #
def md_to_html(text: str) -> str:
    if md_lib is None or not text.strip():
        return ""
    return md_lib.markdown(text, extensions=["tables", "sane_lists"],
                           output_format="html5")


def parse_ictv_md(text: str, genus: str = "") -> dict:
    """Parse one ICTV Report markdown file (family, or one genus block)."""
    if not text:
        return {}
    source = ""
    match = re.search(r"^Source URL:\s*(\S+)", text, re.M)
    if match:
        source = match.group(1)
    posted = ""
    match = re.search(r"\*\*Posted:\*\*\s*([^\n]+)", text)
    if not match:
        match = re.search(r"Posted:\s*([^\n]+)", text)
    if match:
        posted = match.group(1).strip()[:160]
    edited = ""
    match = re.search(r"\*\*Edited by:\*\*\s*([^\n]+)", text)
    if match:
        edited = match.group(1).strip()[:200]

    if genus:
        pattern = re.compile(r"^## Genus:\s*(.+)$", re.M)
        matches = list(pattern.finditer(text))
        block = ""
        for i, match in enumerate(matches):
            title = re.sub(r"[*_]", "", match.group(1)).strip()
            if norm(title) != norm(genus):
                continue
            end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
            candidate = text[match.end():end]
            if ("## Distinguishing features" in candidate or
                    "## Virion" in candidate or
                    "## Genome organization" in candidate):
                block = candidate
                break
        if not block:
            return {}
        parts = re.split(r"^## ", block, flags=re.M)
    else:
        parts = re.split(r"^## ", text, flags=re.M)

    summary_table = {}
    sections = []
    for part in parts:
        if not part.strip():
            continue
        title, _, body = part.partition("\n")
        title = title.strip().rstrip("#").strip()
        if not title or title.startswith(("Family:", "Genus:", "ICTV Report")):
            continue
        if title.lower() in ("references", "literature cited"):
            continue
        html = sanitize_fragment(md_to_html(body))
        if not html:
            continue
        if title.lower() == "summary":
            soup = BeautifulSoup(html, "html.parser")
            table = soup.find("table")
            if table is not None:
                summary_table = parse_summary_table(table)
                summary_table.pop("characteristic", None)
                summary_table.pop("description", None)
                table.decompose()
            html = sanitize_fragment(str(soup))
        text_value = BeautifulSoup(html, "html.parser").get_text(" ", strip=True)
        if not text_value:
            continue
        sections.append({"title": title, "html": html, "chars": len(html)})
    if not sections:
        return {}
    return {
        "posted": posted,
        "edited_by": edited,
        "pdf": "",
        "summary_table": summary_table,
        "sections": sections,
        "url": source,
        "source": "local_md",
    }



# --------------------------------------------------------------------------- #
# Local data
# --------------------------------------------------------------------------- #
def load_coverage() -> list[dict]:
    with COVERAGE.open(encoding="utf-8", errors="replace") as fh:
        reader = csv.DictReader(fh, delimiter="\t")
        rows = []
        for row in reader:
            rows.append({
                "name": (row.get("ictv_name") or "").strip(),
                "family": (row.get("family") or "").strip(),
                "genus": (row.get("genus") or "").strip(),
                "host_source": (row.get("host_source") or "").strip(),
                "ref_records": as_int(row.get("ref_records")),
                "n_full": as_int(row.get("n_full")),
                "n_complete": as_int(row.get("n_complete")),
                "n_refseq": as_int(row.get("n_refseq")),
                "hosts": max(as_int(row.get("n_hosts_curated")),
                             as_int(row.get("n_hosts_metadata"))),
                "countries": as_int(row.get("n_countries")),
                "vectors": as_int(row.get("n_vector_rel")),
                "primers": as_int(row.get("primers_count")),
                "structures": as_int(row.get("structure_proteins")),
                "photos": as_int(row.get("photos_count")),
                "papers": as_int(row.get("n_papers")),
                "has_symptom": flag(row.get("has_symptom")),
                "has_dpv": flag(row.get("has_dpv")),
                "dpv_file": (row.get("dpv_file") or "").strip(),
                "year_min": as_int(row.get("year_min")),
                "year_max": as_int(row.get("year_max")),
            })
    return [row for row in rows if row["name"]]


def load_taxonomy() -> tuple[dict, dict, dict]:
    data = json.loads(TAXONOMY.read_text(encoding="utf-8"))
    family_paths: dict[str, dict] = {}
    genus_paths: dict[str, dict] = {}
    genus_family: dict[str, str] = {}
    species_tax: dict[str, dict] = {}

    def walk(node, path):
        rank = node.get("rank")
        name = node.get("name")
        next_path = dict(path)
        if rank in RANK_ORDER and name:
            next_path[rank] = name
        if rank == "family" and name:
            family_paths.setdefault(name, next_path)
        if rank == "genus" and name:
            genus_paths.setdefault(name, next_path)
            genus_family.setdefault(name, next_path.get("family", ""))
        for sp in node.get("species") or []:
            species_tax.setdefault(norm(sp), next_path)
        for child in node.get("children") or []:
            walk(child, next_path)

    for root in data.get("roots") or []:
        walk(root, {})
    return family_paths, genus_paths, genus_family


def load_aliases() -> dict:
    if not ALIASES.exists():
        return {}
    data = json.loads(ALIASES.read_text(encoding="utf-8"))
    canon = data.get("canon") or []
    out = {}
    for alias, idx in (data.get("alias") or {}).items():
        try:
            name = canon[int(idx)]
        except (ValueError, IndexError, TypeError):
            continue
        out.setdefault(norm(alias), name)
    return out


def classify_family(raw: str) -> tuple[str, bool, str]:
    """Return (display_name, provisional, base_family)."""
    raw = (raw or "").strip()
    if not raw or raw == "None":
        return "Unassigned", False, ""
    if raw.lower().startswith("unclassified "):
        base = raw.split(" ", 1)[1].strip()
        return raw, True, base
    return raw, False, raw


def load_msl41() -> dict:
    """Canonical ICTV MSL41 plant-virus taxonomy (42 families, 200 genera)."""
    families = set()
    genera = {}
    species = set()
    species_names = []
    family_species = Counter()
    genus_species = Counter()
    if not PLANT_TAXA.exists():
        return {"families": families, "genera": genera, "species": species,
                "family_species": family_species, "genus_species": genus_species}
    with PLANT_TAXA.open(encoding="utf-8", errors="replace") as fh:
        for row in csv.DictReader(fh, delimiter="\t"):
            family = (row.get("family") or "").strip()
            genus = (row.get("genus") or "").strip()
            species_name = (row.get("species") or "").strip()
            rank = (row.get("rank") or "").strip().lower()
            if family:
                families.add(family)
            if rank == "genus" and genus:
                genera[genus] = family
            if rank == "species" and species_name:
                species.add(species_name)
                species_names.append(species_name)
                if family:
                    family_species[family] += 1
    # The MSL41 file leaves the genus column empty on species rows; the ICTV
    # binomial carries the genus as its first word.  Match the longest genus
    # prefix so e.g. "Allexivirus alphallii" lands under Allexivirus.
    genus_order = sorted(genera, key=len, reverse=True)
    for name in species_names:
        for genus in genus_order:
            if name.startswith(genus + " "):
                genus_species[genus] += 1
                break
    return {"families": families, "genera": genera, "species": species,
            "family_species": family_species, "genus_species": genus_species}


def build_taxa(rows: list[dict]):
    families: dict[str, dict] = {}
    genera: dict[str, dict] = {}
    species_map = {}
    for row in rows:
        display, provisional, base = classify_family(row["family"])
        if display not in families:
            families[display] = {
                "name": display, "rank": "family", "provisional": provisional,
                "base_family": base, "rows": [],
            }
        families[display]["rows"].append(row)
        row["family_display"] = display
        row["base_family"] = base
        genus = row["genus"]
        if genus:
            if genus not in genera:
                genera[genus] = {"name": genus, "rank": "genus", "family": display,
                                 "rows": []}
            genera[genus]["rows"].append(row)
        species_map[norm(row["name"])] = {
            "family": display, "genus": genus, "row": row,
        }
    return families, genera, species_map


def aggregate_rows(rows: list[dict], entity_index: dict, resolver) -> dict:
    counts = Counter()
    species_with = Counter()
    years = []
    for row in rows:
        counts["records"] += row["n_full"]
        counts["complete"] += row["n_complete"]
        counts["refseq"] += row["n_refseq"]
        counts["vectors"] += row["vectors"]
        counts["primers"] += row["primers"]
        counts["structures"] += row["structures"]
        counts["photos"] += row["photos"]
        counts["papers"] += row["papers"]
        if row["has_symptom"]:
            species_with["symptom"] += 1
        if row["has_dpv"]:
            species_with["dpv"] += 1
        if row["year_min"]:
            years.append(row["year_min"])
        entity = entity_index.get(norm(row["name"])) or {}
        counts["evidence"] += as_int(entity.get("ev"))
        counts["regulation"] += as_int(entity.get("rg"))
        counts["outbreaks"] += as_int(entity.get("no"))
    counts["species"] = len(rows)
    counts["symptom_species"] = species_with["symptom"]
    counts["dpv_species"] = species_with["dpv"]
    counts["year_min"] = min(years) if years else None
    counts["year_max"] = max(years) if years else None
    return dict(counts)


def species_table(rows: list[dict], entity_index: dict) -> list[dict]:
    out = []
    for row in rows:
        entity = entity_index.get(norm(row["name"])) or {}
        out.append({
            "name": row["name"],
            "records": row["n_full"],
            "complete": row["n_complete"],
            "hosts": row["hosts"],
            "host_source": row.get("host_source", ""),
            "countries": row["countries"],
            "primers": row["primers"],
            "structures": row["structures"],
            "dpv": 1 if row["has_dpv"] else 0,
            "symptom": 1 if row["has_symptom"] else 0,
            "evidence": as_int(entity.get("ev")),
        })
    out.sort(key=lambda item: (-item["records"], item["name"].lower()))
    return out


def aggregate_hosts(rows: list[dict], host_pairs: list, resolver) -> tuple[dict, list]:
    names = {norm(row["name"]) for row in rows}
    counter = Counter()
    for pair in host_pairs:
        if not isinstance(pair, (list, tuple)) or len(pair) < 3:
            continue
        species, host, count = pair[0], pair[1], as_int(pair[2])
        key = resolver(species)
        if not key or key not in names:
            continue
        counter[host] += count
    top = [{"name": name, "count": count} for name, count in counter.most_common(12)]
    return {"distinct": len(counter), "links": sum(counter.values())}, top


def load_full_countries() -> dict:
    """Species -> Counter(iso3) built from every Full.Info Geo_Location."""
    out = defaultdict(Counter)
    if not FULL_INFO.exists():
        return {}
    with FULL_INFO.open(encoding="utf-8", errors="replace") as fh:
        for rec in csv.DictReader(fh, delimiter="\t"):
            species = (rec.get("Species_ICTV") or rec.get("Species_NCBI") or "").strip()
            if not species:
                continue
            iso = (rec.get("Country_ISO3") or "").strip()
            if not iso:
                geo = (rec.get("Geo_Location") or "").strip()
                if not geo and (rec.get("USA") or "").strip():
                    geo = "USA"
                if geo:
                    country = geo.split(":")[0].split(",")[0].strip()
                    iso, _name = normalize.country_from_text(country)
            if iso:
                out[norm(species)][iso] += 1
    return {key: dict(value) for key, value in out.items()}


def aggregate_countries(rows: list[dict], countries_by_species: dict, resolver) -> tuple[dict, list]:
    counter = Counter()
    for row in rows:
        key = norm(row["name"])
        counts = countries_by_species.get(key)
        if not counts:
            resolved = resolver(row["name"])
            counts = countries_by_species.get(resolved or "")
        for iso, count in (counts or {}).items():
            counter[iso] += as_int(count)
    top = [{"iso3": iso, "count": count} for iso, count in counter.most_common(12)]
    return {"distinct": len(counter), "records": sum(counter.values())}, top


# --------------------------------------------------------------------------- #
# ViralZone
# --------------------------------------------------------------------------- #
def load_viralzone() -> dict:
    data = json.loads(VZ.read_text(encoding="utf-8"))
    by_name = {}
    for record in data.get("factsheets", {}).values():
        by_name[norm(record["name"])] = record
    return by_name


def vz_payload(record: dict) -> dict:
    if not record:
        return None
    return {
        "id": record["id"],
        "name": record["name"],
        "rank": record["rank"],
        "url": record["url"],
        "type_species": record.get("type_species") or "",
        "virion": {
            "text": (record.get("virion") or {}).get("text") or "",
            "images": (record.get("local_images") or {}).get("virion") or {},
        },
        "genome": {
            "text": (record.get("genome") or {}).get("text") or "",
            "images": (record.get("local_images") or {}).get("genome") or {},
        },
        "gene_expression": record.get("gene_expression") or "",
        "enzymes": record.get("enzymes") or [],
        "replication": record.get("replication") or {"compartment": "", "steps": []},
        "host": record.get("host") or {},
        "ecology": record.get("ecology") or {},
        "host_interaction": record.get("host_interaction") or [],
        "uniprot": {
            "entries": (record.get("uniprot") or {}).get("entries", 0),
            "groups": (record.get("uniprot") or {}).get("groups") or [],
        },
        "species": record.get("species") or [],
        "species_count": len(record.get("species") or []),
        "links": record.get("links") or {},
    }


# --------------------------------------------------------------------------- #
# Build
# --------------------------------------------------------------------------- #
def mirror_ictv_figures(sess, collections, delay: float) -> None:
    """Download captioned ICTV figures and store them as lossless WebP."""
    out_dir = OUT / "ictv_images"
    cache_dir = CACHE / "ictv_images"
    out_dir.mkdir(parents=True, exist_ok=True)
    cache_dir.mkdir(parents=True, exist_ok=True)
    seen = {}
    stats = Counter()
    for collection in collections:
        for record in collection.values():
            for fig in record.get("figures") or []:
                if not fig.get("mirror"):
                    stats["permission"] += 1
                    continue
                url = fig["url"]
                if url in seen:
                    fig["local"] = seen[url]
                    continue
                digest = hashlib.sha1(url.encode("utf-8")).hexdigest()
                suffix = Path(urllib.parse.urlparse(url).path).suffix.lower() or ".png"
                stem = re.sub(r"[^A-Za-z0-9]+", "_",
                              Path(urllib.parse.urlparse(url).path).stem)[:60] or "fig"
                cached_target = out_dir / (stem + "_" + digest[:8] + ".webp")
                if cached_target.exists() and cached_target.stat().st_size > 0:
                    fig["local"] = "ictv_images/" + cached_target.name
                    seen[url] = fig["local"]
                    stats["mirrored"] += 1
                    continue
                cache_file = cache_dir / (digest + suffix)
                data = None
                if cache_file.exists():
                    data = cache_file.read_bytes()
                else:
                    try:
                        resp = sess.get(url, timeout=90)
                        resp.raise_for_status()
                        data = resp.content
                        cache_file.write_bytes(data)
                        time.sleep(delay)
                    except Exception as exc:  # noqa: BLE001
                        stats["failed"] += 1
                        fig["mirror"] = False
                        fig["error"] = str(exc)[:160]
                        continue
                if not data:
                    stats["failed"] += 1
                    fig["mirror"] = False
                    continue
                stem = re.sub(r"[^A-Za-z0-9]+", "_",
                              Path(urllib.parse.urlparse(url).path).stem)[:60] or "fig"
                local = ""
                if not local and len(data) > 40_000_000:
                    stats["failed"] += 1
                    fig["mirror"] = False
                    fig["error"] = "source image too large to mirror"
                    continue
                if Image is not None and suffix in (".png", ".jpg", ".jpeg"):
                    try:
                        image = Image.open(io.BytesIO(data))
                        if image.mode not in ("RGB", "RGBA"):
                            image = image.convert("RGB")
                        # Keep zoom detail but cap the long edge; the original
                        # ICTV PNG is linked from the caption when needed.
                        image.thumbnail((2200, 2200), Image.LANCZOS)
                        target = out_dir / (stem + "_" + digest[:8] + ".webp")
                        payload = b""
                        for quality in (92, 85, 78):
                            buf = io.BytesIO()
                            image.save(buf, format="WEBP", quality=quality, method=6)
                            payload = buf.getvalue()
                            if len(payload) <= 800_000:
                                break
                        if len(payload) > 1_200_000:
                            image.thumbnail((1600, 1600), Image.LANCZOS)
                            buf = io.BytesIO()
                            image.save(buf, format="WEBP", quality=82, method=6)
                            payload = buf.getvalue()
                        target.write_bytes(payload)
                        local = "ictv_images/" + target.name
                    except Exception:  # noqa: BLE001 - fall back to the original
                        local = ""
                if not local:
                    if len(data) > 1_500_000:
                        stats["failed"] += 1
                        fig["mirror"] = False
                        fig["error"] = "conversion failed; original too large to mirror"
                        continue
                    target = out_dir / (stem + "_" + digest[:8] + suffix)
                    target.write_bytes(data)
                    local = "ictv_images/" + target.name
                fig["local"] = local
                seen[url] = local
                stats["mirrored"] += 1
                if stats["mirrored"] % 25 == 0:
                    print("  mirrored %d ICTV figures ..." % stats["mirrored"])
    print("ICTV figures: mirrored %d, permission-only %d, failed %d" % (
        stats["mirrored"], stats["permission"], stats["failed"]))


def build(args):
    sess = make_session()
    CACHE.mkdir(parents=True, exist_ok=True)
    OUT.mkdir(parents=True, exist_ok=True)

    print("loading local snapshot ...")
    rows = load_coverage()
    scope = plant_scope.load_scope()
    unassigned = 0
    for row in rows:
        canonical = plant_scope.resolve(row["name"]) or ""
        info = scope["species"].get(canonical) or {}
        if info.get("taxonomy_missing") or not info.get("family"):
            row["family"] = "Unassigned"
            row["genus"] = ""
            unassigned += 1
        else:
            row["family"] = info.get("family") or "Unassigned"
            row["genus"] = info.get("genus") or ""
    families, genera, species_map = build_taxa(rows)
    msl41 = load_msl41()
    # MSL41 baseline can include taxa absent from the local snapshot
    # (e.g. Betagymnorhavirus, or species restored by a blacklist exception
    # such as Orthodiscovirus oryzae).  Keep them in the reference view too.
    for family in sorted(msl41["families"]):
        if family not in families:
            families[family] = {"name": family, "rank": "family",
                                "provisional": False, "base_family": "",
                                "rows": []}
    for genus, family in msl41["genera"].items():
        if genus not in genera:
            genera[genus] = {"name": genus, "rank": "genus",
                             "family": family, "rows": []}
    print("plant virus info: %d families (+Unassigned), %d genera, %d species, "
          "%d without family" % (len(families) - 1, len(genera), len(rows), unassigned))
    print("MSL41 reference: %d families, %d genera, %d species (flag only)" % (
        len(msl41["families"]), len(msl41["genera"]), len(msl41["species"])))
    family_paths, genus_paths, genus_family = load_taxonomy()
    alias_map = load_aliases()
    entity_data = json.loads(ENTITY.read_text(encoding="utf-8"))
    entity_index = {norm(k): v for k, v in (entity_data.get("entities") or {}).items()}
    host_data = json.loads(HOSTS.read_text(encoding="utf-8"))
    host_pairs = host_data.get("pairs") or []
    country_data = load_full_countries()
    vz_by_name = load_viralzone()

    def resolver(name: str):
        key = norm(name)
        if key in species_map:
            return key
        canon = alias_map.get(key)
        if canon and norm(canon) in species_map:
            return norm(canon)
        return None

    print("loading ICTV genome index ...")
    genome_html = fetch(sess, GENOME_INDEX_URL, CACHE / "ictv_genome.html",
                        args.delay, args.refresh)
    genome_groups, chapter_urls = parse_genome_index(genome_html or "")

    def family_group(display: str, base: str) -> str:
        group = genome_groups.get(base or display) or genome_groups.get(display) or ""
        if group:
            return group
        vz = vz_by_name.get(norm(base or display)) or vz_by_name.get(norm(display))
        if vz and vz.get("baltimore"):
            return vz["baltimore"]
        return ""

    def family_url(display: str, base: str) -> str:
        for name in (base, display):
            if name and name in chapter_urls:
                return chapter_urls[name]
        slug = slugify(base or display)
        return "%s/report/chapter/%s/%s" % (ICTV, slug, slug)

    # ---------------- ICTV family pages ----------------
    md_index = {}
    if ICTV_MD.exists():
        for path in ICTV_MD.glob("*.md"):
            key = re.sub(r"\s*\(Interim Report\)$", "", path.stem).strip()
            md_index.setdefault(key, path)
    ictv_family: dict[str, dict] = {}
    if not args.no_ictv:
        bases = sorted({taxon["base_family"] or taxon["name"]
                        for taxon in families.values()
                        if taxon["name"] != "Unassigned"})
        print("fetching %d ICTV family chapters ..." % len(bases))
        for i, base in enumerate(bases, 1):
            display = base
            url = family_url(display, base)
            cache = CACHE / "ictv" / "family" / (slugify(base) + ".html")
            html = fetch(sess, url, cache, args.delay, args.refresh)
            parsed = parse_ictv_page(html) if html else {}
            if parsed:
                parsed["url"] = url
                parsed["source"] = "web"
            elif base in md_index:
                parsed = parse_ictv_md(md_index[base].read_text(
                    encoding="utf-8", errors="replace"))
                if parsed:
                    parsed.setdefault("url", "")
                    parsed["source"] = "local_md"
                    print("[%2d/%d] family %-36s local ICTV markdown fallback" %
                          (i, len(bases), base[:36]))
            if parsed:
                ictv_family[base] = parsed
                print("[%2d/%d] family %-36s sections=%d (%s)" %
                      (i, len(bases), base[:36], len(parsed["sections"]),
                       parsed.get("source") or "web"))
            else:
                ictv_family[base] = {}
                print("[%2d/%d] family %-36s unavailable" % (i, len(bases), base[:36]))
    else:
        print("ICTV disabled (--no-ictv)")

    # ---------------- ICTV genus pages ----------------
    ictv_genus: dict[str, dict] = {}
    if not args.no_ictv:
        genus_items = sorted(genera.items())
        print("fetching %d ICTV genus chapters ..." % len(genus_items))
        for i, (name, taxon) in enumerate(genus_items, 1):
            base = classify_family(taxon["family"])[2] or taxon["family"]
            fam_url = family_url(taxon["family"], base)
            url = fam_url.rstrip("/") + "/" + slugify(name)
            cache = CACHE / "ictv" / "genus" / (slugify(name) + ".html")
            html = fetch(sess, url, cache, args.delay, args.refresh)
            parsed = parse_ictv_page(html) if html else {}
            if parsed:
                parsed["url"] = url
                parsed["source"] = "web"
            elif base in md_index:
                parsed = parse_ictv_md(md_index[base].read_text(
                    encoding="utf-8", errors="replace"), genus=name)
                if parsed:
                    parsed["source"] = "local_md"
            if parsed:
                ictv_genus[name] = parsed
            else:
                ictv_genus[name] = {}
            if i % 20 == 0 or i == len(genus_items):
                ok = sum(1 for value in ictv_genus.values() if value)
                print("  [%3d/%d] genus pages available=%d" % (i, len(genus_items), ok))
    else:
        print("ICTV genus pages disabled (--no-ictv)")

    # ---------------- ICTV figures ----------------
    if not args.no_ictv and not args.no_figures:
        print("mirroring ICTV figures ...")
        mirror_ictv_figures(sess, [ictv_family, ictv_genus], args.delay)

    # ---------------- assemble ----------------
    ic = {}

    def local_record(taxon, rank):
        rows_here = taxon["rows"]
        counts = aggregate_rows(rows_here, entity_index, resolver)
        host_counts, top_hosts = aggregate_hosts(rows_here, host_pairs, resolver)
        country_counts, top_countries = aggregate_countries(rows_here, country_data, resolver)
        counts["hosts_distinct"] = host_counts["distinct"]
        counts["host_links"] = host_counts["links"]
        counts["countries_distinct"] = country_counts["distinct"]
        counts["country_records"] = country_counts["records"]
        return counts, top_hosts, top_countries

    index_entries = []
    total_species_family = 0
    total_species_genus = 0

    for name, taxon in sorted(families.items()):
        ranks = "family"
        base = taxon["base_family"] or name
        lineage = dict(family_paths.get(base) or family_paths.get(name) or {})
        if not lineage:
            lineage = {"family": name}
        group = family_group(name, base)
        vz = vz_by_name.get(norm(base)) if name != "Unassigned" else None
        if not vz:
            vz = vz_by_name.get(norm(name))
        ictv = ictv_family.get(base) or {}
        counts, top_hosts, top_countries = local_record(taxon, "family")
        genus_entries = []
        for genus_name, genus_taxon in genera.items():
            if genus_taxon["family"] == name:
                genus_entries.append({
                    "name": genus_name,
                    "slug": slugify(genus_name),
                    "species": len(genus_taxon["rows"]),
                })
        genus_entries.sort(key=lambda item: (-item["species"], item["name"].lower()))
        record = {
            "name": name,
            "slug": slugify(name),
            "rank": "family",
            "provisional": taxon["provisional"],
            "base_family": base if taxon["provisional"] else "",
            "genome_group": group,
            "msl41": name in msl41["families"],
            "msl41_species": msl41["family_species"].get(name, 0),
            "lineage": lineage,
            "counts": counts,
            "genera": genus_entries,
            "top_hosts": top_hosts,
            "top_countries": top_countries,
            "species": species_table(taxon["rows"], entity_index),
            "ictv": {
                "available": bool(ictv),
                "url": ictv.get("url") or (family_url(name, base) if name != "Unassigned" else ""),
                "posted": ictv.get("posted") or "",
                "edited_by": ictv.get("edited_by") or "",
                "pdf": ictv.get("pdf") or "",
                "source": ictv.get("source") or "",
                "summary_table": ictv.get("summary_table") or {},
                "sections": ictv.get("sections") or [],
                "figures": ictv.get("figures") or [],
            },
            "viralzone": vz_payload(vz),
            "knowledge": {
                "rag_query": "/knowledge/?q=" + urllib.parse.quote(name),
                "dpv_species": counts["dpv_species"],
            },
            "sources": [
                {"name": "ICTV Report", "url": ictv.get("url") or "",
                 "credit": CREDIT_ICTV, "license": LICENSE},
                {"name": "ViralZone", "url": (vz or {}).get("url", ""),
                 "credit": CREDIT_VZ, "license": LICENSE},
                {"name": "Local snapshot",
                 "url": "src/tools/coverage_audit/out/coverage_matrix.tsv",
                 "credit": "Plant Virus DB", "license": "local"},
            ],
        }
        total_species_family += len(taxon["rows"])
        (OUT / "family").mkdir(parents=True, exist_ok=True)
        path = OUT / "family" / (record["slug"] + ".json")
        path.write_text(json.dumps(record, ensure_ascii=False, indent=1), encoding="utf-8")
        index_entries.append({
            "name": name, "slug": record["slug"], "rank": "family",
            "genome_group": group, "provisional": taxon["provisional"],
            "msl41": name in msl41["families"],
            "msl41_species": msl41["family_species"].get(name, 0),
            "species": len(taxon["rows"]), "genera": len(genus_entries),
            "records": counts.get("records", 0),
            "hosts": counts.get("hosts_distinct", 0),
            "countries": counts.get("countries_distinct", 0),
            "ictv": bool(ictv), "viralzone": bool(vz),
        })
        if name == "Unassigned":
            ic["unassigned"] = counts

    for name, taxon in sorted(genera.items()):
        base = classify_family(taxon["family"])[2] or taxon["family"]
        lineage = dict(genus_paths.get(name) or {})
        if not lineage:
            lineage = dict(family_paths.get(base) or {})
            lineage["genus"] = name
        if not lineage.get("family"):
            lineage["family"] = taxon["family"]
        group = family_group(taxon["family"], base)
        vz = vz_by_name.get(norm(name))
        vz_fallback_family = ""
        if not vz:
            family_vz = vz_by_name.get(norm(taxon["family"]))
            if family_vz:
                vz = family_vz
                vz_fallback_family = taxon["family"]
        ictv = ictv_genus.get(name) or {}
        family_ictv = ictv_family.get(base) or {}
        fallback_family = ""
        if not ictv and family_ictv:
            ictv = family_ictv
            fallback_family = taxon["family"]
        counts, top_hosts, top_countries = local_record(taxon, "genus")
        fam_record = families.get(taxon["family"]) or {}
        record = {
            "name": name,
            "slug": slugify(name),
            "rank": "genus",
            "provisional": False,
            "family": taxon["family"],
            "base_family": base,
            "genome_group": group,
            "msl41": name in msl41["genera"],
            "msl41_species": msl41["genus_species"].get(name, 0),
            "lineage": lineage,
            "counts": counts,
            "top_hosts": top_hosts,
            "top_countries": top_countries,
            "species": species_table(taxon["rows"], entity_index),
            "ictv": {
                "available": bool(ictv),
                "url": ictv.get("url") or (family_url(taxon["family"], base).rstrip("/") + "/" + slugify(name)),
                "posted": ictv.get("posted") or "",
                "edited_by": ictv.get("edited_by") or "",
                "source": ictv.get("source") or "",
                "summary_table": ictv.get("summary_table") or {},
                "sections": ictv.get("sections") or [],
                "figures": ictv.get("figures") or [],
                "family_fallback": bool(fallback_family),
                "fallback_family": fallback_family,
            },
            "viralzone": vz_payload(vz),
            "viralzone_fallback": bool(vz_fallback_family),
            "viralzone_family": vz_fallback_family,
            "knowledge": {
                "rag_query": "/knowledge/?q=" + urllib.parse.quote(name),
                "dpv_species": counts["dpv_species"],
            },
            "sources": [
                {"name": "ICTV Report", "url": ictv.get("url") or "",
                 "credit": CREDIT_ICTV, "license": LICENSE},
                {"name": "ViralZone", "url": (vz or {}).get("url", ""),
                 "credit": CREDIT_VZ, "license": LICENSE},
                {"name": "Local snapshot",
                 "url": "src/tools/coverage_audit/out/coverage_matrix.tsv",
                 "credit": "Plant Virus DB", "license": "local"},
            ],
        }
        total_species_genus += len(taxon["rows"])
        (OUT / "genus").mkdir(parents=True, exist_ok=True)
        path = OUT / "genus" / (record["slug"] + ".json")
        path.write_text(json.dumps(record, ensure_ascii=False, indent=1), encoding="utf-8")
        index_entries.append({
            "name": name, "slug": record["slug"], "rank": "genus",
            "family": taxon["family"], "genome_group": group,
            "msl41": name in msl41["genera"],
            "msl41_species": msl41["genus_species"].get(name, 0),
            "species": len(taxon["rows"]), "provisional": False,
            "records": counts.get("records", 0),
            "hosts": counts.get("hosts_distinct", 0),
            "countries": counts.get("countries_distinct", 0),
            "ictv": bool(ictv), "viralzone": bool(vz),
        })

    index_entries.sort(key=lambda item: (
        0 if item["rank"] == "family" else 1, item["name"].lower()))
    by_name = {}
    for item in index_entries:
        by_name[norm(item["name"])] = {"rank": item["rank"],
                                       "slug": item["slug"],
                                       "name": item["name"]}
    # Source crosswalk: one row per local taxon, showing the exact ICTV and
    # ViralZone page used (own page / family fallback / unavailable).  This is
    # deliberately explicit because source taxon names can drift.
    crosswalk_rows = []
    for item in index_entries:
        record_path = OUT / item["rank"] / (item["slug"] + ".json")
        record = json.loads(record_path.read_text(encoding="utf-8"))
        ictv = record.get("ictv") or {}
        vz = record.get("viralzone") or {}
        if ictv.get("available") and ictv.get("family_fallback"):
            ictv_match = "family_fallback"
        elif ictv.get("available"):
            ictv_match = "own"
        else:
            ictv_match = "none"
        if vz and record.get("viralzone_fallback"):
            vz_match = "family_fallback"
        elif vz:
            vz_match = "own"
        else:
            vz_match = "none"
        crosswalk_rows.append({
            "rank": item["rank"],
            "name": item["name"],
            "family": record.get("family") or (item["name"] if item["rank"] == "family" else ""),
            "msl41": "1" if item.get("msl41") else "0",
            "ictv_match": ictv_match,
            "ictv_url": ictv.get("url") or "",
            "ictv_fallback_family": ictv.get("fallback_family") or "",
            "viralzone_match": vz_match,
            "viralzone_id": (vz or {}).get("id") or "",
            "viralzone_name": (vz or {}).get("name") or "",
            "viralzone_url": (vz or {}).get("url") or "",
        })
    with (OUT / "source_crosswalk.tsv").open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, delimiter="	", fieldnames=list(crosswalk_rows[0]))
        writer.writeheader()
        writer.writerows(crosswalk_rows)

    meta = {
        "generated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "sources": {
            "taxonomy": "data/site/reference_taxonomy.json",
            "coverage": "src/tools/coverage_audit/out/coverage_matrix.tsv",
            "viralzone": "data/site/viralzone/plant_factsheets.json",
            "ictv_index": GENOME_INDEX_URL,
        },
        "licenses": {
            "ictv": "CC BY 4.0 (https://ictv.global/report/about)",
            "viralzone": "CC BY 4.0 (https://viralzone.expasy.org/872)",
            "local": "Plant Virus DB",
        },
        "counts": {
            "families": len(families),
            "plant_families": len(families),
            "formal_families": len([name for name in families
                                    if name != "Unassigned"
                                    and not name.lower().startswith("unclassified")]),
            "unclassified_families": len([name for name in families
                                          if name.lower().startswith("unclassified")]),
            "genera": len(genera),
            "local_genera": len([g for g in genera.values() if g["rows"]]),
            "msl41_only_genera": len([g for g in genera.values() if not g["rows"]]),
            "species_family_total": total_species_family,
            "species_genus_total": total_species_genus,
            "unassigned_species": len(families.get("Unassigned", {}).get("rows", [])),
            "msl41_families": len(msl41["families"]),
            "msl41_genera": len(msl41["genera"]),
            "msl41_species": len(msl41["species"]),
            "families_with_ictv": sum(1 for item in index_entries
                                      if item["rank"] == "family" and item["ictv"]),
            "genera_with_ictv": sum(1 for item in index_entries
                                    if item["rank"] == "genus" and item["ictv"]),
            "families_with_viralzone": sum(1 for item in index_entries
                                           if item["rank"] == "family" and item["viralzone"]),
            "genera_with_viralzone": sum(1 for item in index_entries
                                         if item["rank"] == "genus" and item["viralzone"]),
        },
    }
    (OUT / "index.json").write_text(
        json.dumps({"meta": meta, "taxa": index_entries}, ensure_ascii=False, indent=1),
        encoding="utf-8")
    (OUT / "by_name.json").write_text(
        json.dumps(by_name, ensure_ascii=False, indent=1), encoding="utf-8")
    print("wrote %d taxa: %d families, %d genera" %
          (len(index_entries), len(families), len(genera)))
    print("ICTV: families %d/%d, genera %d/%d; ViralZone: families %d, genera %d" % (
        meta["counts"]["families_with_ictv"], len(families),
        meta["counts"]["genera_with_ictv"], len(genera),
        meta["counts"]["families_with_viralzone"],
        meta["counts"]["genera_with_viralzone"]))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--all", action="store_true", help="build everything")
    parser.add_argument("--refresh", action="store_true", help="ignore HTML cache")
    parser.add_argument("--delay", type=float, default=0.3, help="seconds between requests")
    parser.add_argument("--no-ictv", action="store_true", help="skip ICTV fetching")
    parser.add_argument("--no-figures", action="store_true",
                        help="skip mirroring ICTV figures")
    args = parser.parse_args()
    if not args.all:
        parser.print_help()
        return
    build(args)


if __name__ == "__main__":
    main()
