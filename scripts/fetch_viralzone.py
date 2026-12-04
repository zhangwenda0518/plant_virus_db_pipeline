#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Fetch and parse ViralZone plant-virus factsheets.

Source page: https://viralzone.expasy.org/231  (Plant viruses)
Factsheets:  https://viralzone.expasy.org/<id>  (one per family / genus)

The factsheets reuse the same markup everywhere::

    <h4 id="VIRION">          morphology drawing (SVG/PNG) + prose
    <h4 id="GENOME">          genome drawing + prose
    <h4 id="GENE_EXPRESSION"> prose
    <h4 id="ENZYMES">         <ul><li>enzyme [protein]</li></ul>
    <h4 id="REPLICATION">     NUCLEAR / CYTOPLASMIC + ordered steps
    <h2 id="Host">            fieldsets (NATURAL HOSTS / TROPISM / ...)
    <h2 id="Ecology_and_disease"> fieldsets (GEOGRAPHY / TRANSMISSION / ...)
    <h2 id="Host_virus_interaction"> h4 subsections
    <div class="matches">     "Matching UniProtKB/Swiss-Prot entries"
    fieldset TAXONOMY         Baltimore group + realm..genus rows
    fieldset VIRUS            species list, type species in <strong>

License (https://viralzone.expasy.org/872): CC BY 4.0, credit ViralZone as
the source.  Images are downloaded next to the JSON so the site does not
hot-link to expasy.org.

Outputs (all under ``docs/data/viralzone/``):

    plant_factsheets.json   parsed factsheets, keyed by ViralZone page id
    name_index.json         normalised name -> page id (for cross-links)
    crossref.json           ViralZone taxa/species vs. the local snapshot
    images/<name>_*.svg     morphology / genome drawings (CC BY 4.0)

Raw HTML is cached under ``data/viralzone/cache/`` so reruns are incremental.

CLI::

    python scripts/fetch_viralzone.py --all         # first full run
    python scripts/fetch_viralzone.py --all --refresh
    python scripts/fetch_viralzone.py --ids 109,111 # spot check
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sys
import time
import unicodedata
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path

import requests
from bs4 import BeautifulSoup, Tag

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / "data" / "viralzone" / "cache"
OUT = ROOT / "docs" / "data" / "viralzone"
IMG_DIR = OUT / "images"

BASE = "https://viralzone.expasy.org"
PLANT_PAGE = BASE + "/231"
LICENSE_URL = BASE + "/872#License__amp__Disclaimer"
CREDIT = "ViralZone, SIB Swiss Institute of Bioinformatics"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36 pvdb-viralzone-import")

RANK_ORDER = ["realm", "kingdom", "phylum", "class", "order", "family", "genus"]
IMG_RE = re.compile(r"_(virion|genome|replication)\.(svg|png)$", re.I)
# Upstream page ids that no longer resolve (410/400) but whose factsheet exists
# under a newer id.  Tospoviridae: the /231 tree still points at 7103, which
# returns HTTP 400; the live factsheet is 9764.
ID_OVERRIDES = {7103: 9764}
SECTION_IDS = {
    "VIRION": "virion",
    "GENOME": "genome",
    "GENE_EXPRESSION": "gene_expression",
    "ENZYMES": "enzymes",
    "REPLICATION": "replication",
}
HOST_SECTIONS = {
    "Host": "host",
    "Ecology_and_disease": "ecology",
    "Host_virus_interaction": "host_interaction",
}


# --------------------------------------------------------------------------- #
# HTTP
# --------------------------------------------------------------------------- #
def make_session() -> requests.Session:
    sess = requests.Session()
    sess.headers.update({"User-Agent": UA, "Accept-Language": "en"})
    return sess


def fetch(sess: requests.Session, url: str, cache_file: Path | None,
          delay: float, refresh: bool) -> str:
    """GET with a local cache; retries on 429/5xx."""
    if cache_file and cache_file.exists() and not refresh:
        return cache_file.read_text(encoding="utf-8", errors="replace")
    last = None
    for attempt in range(4):
        try:
            resp = sess.get(url, timeout=60)
            if resp.status_code in (429, 500, 502, 503, 504):
                raise requests.HTTPError("HTTP %s" % resp.status_code)
            resp.raise_for_status()
            text = resp.text
            if cache_file:
                cache_file.parent.mkdir(parents=True, exist_ok=True)
                cache_file.write_text(text, encoding="utf-8")
            time.sleep(delay)
            return text
        except Exception as exc:  # noqa: BLE001 - retried below
            last = exc
            time.sleep(delay * (attempt + 2))
    raise RuntimeError("failed to fetch %s: %s" % (url, last))


# --------------------------------------------------------------------------- #
# Text helpers
# --------------------------------------------------------------------------- #
def clean_text(node: Tag) -> str:
    """Visible text of a node; <br> becomes a newline, runs of spaces collapse."""
    if node is None:
        return ""
    for br in node.find_all("br"):
        br.replace_with("\n")
    raw = node.get_text(" ", strip=True).replace("\xa0", " ")
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in raw.splitlines()]
    return "\n".join(line for line in lines if line)


def norm_name(value: str) -> str:
    value = unicodedata.normalize("NFKD", str(value or ""))
    value = "".join(ch for ch in value if not unicodedata.combining(ch))
    value = re.sub(r"[^a-z0-9]+", " ", value.lower())
    return re.sub(r"\s+", " ", value).strip()


def heading_name(tag: Tag | None) -> str:
    return (tag.get("id") or "") if tag is not None else ""


def section_nodes(heading: Tag) -> list[Tag]:
    """Siblings after ``heading`` until the next heading of the same or higher level."""
    level = int(heading.name[1])
    out: list[Tag] = []
    node = heading.next_sibling
    while node is not None:
        if isinstance(node, Tag) and node.name in ("h2", "h4"):
            if int(node.name[1]) <= level:
                break
        if isinstance(node, Tag):
            out.append(node)
        node = node.next_sibling
    return out


def section_blocks(nodes: list[Tag]) -> list[dict]:
    """Flatten section children into {kind, text} blocks (paragraphs, lists, fieldsets)."""
    blocks: list[dict] = []
    for node in nodes:
        name = node.name
        classes = node.get("class") or []
        if name == "fieldset":
            legend = node.find("legend")
            key = clean_text(legend) if legend else ""
            value = clean_text(node)
            if key and value.startswith(key):
                value = value[len(key):].strip()
            if key or value:
                blocks.append({"kind": "field", "key": key, "text": value})
        elif name in ("ul", "ol"):
            for item in node.find_all("li", recursive=False):
                text = clean_text(item)
                if text:
                    blocks.append({"kind": "item", "text": text})
        elif name == "table":
            rows = []
            for tr in node.find_all("tr"):
                cells = [clean_text(td) for td in tr.find_all(["td", "th"])]
                if any(cells):
                    rows.append(cells)
            if rows:
                blocks.append({"kind": "table", "rows": rows})
        elif name == "div":
            if "hidden" in classes:
                continue
            text = clean_text(node)
            if text:
                blocks.append({"kind": "text", "text": text})
        elif name == "p":
            text = clean_text(node)
            if text:
                blocks.append({"kind": "text", "text": text})
        elif name in ("h3", "h5", "h6"):
            text = clean_text(node)
            if text:
                blocks.append({"kind": "subhead", "text": text})
        else:
            text = clean_text(node)
            if text:
                blocks.append({"kind": "text", "text": text})
    return blocks


def join_text(blocks: list[dict]) -> str:
    parts = [b["text"] for b in blocks if b.get("kind") in ("text", "item", "field")
             and b.get("text")]
    return "\n\n".join(parts)


# --------------------------------------------------------------------------- #
# Parsing
# --------------------------------------------------------------------------- #
def parse_plant_tree(html: str) -> list[dict]:
    """Ordered factsheet links from the Plant viruses taxonomy tree."""
    soup = BeautifulSoup(html, "html.parser")
    entries: list[dict] = []
    seen: set[int] = set()
    for a in soup.find_all("a", href=True):
        href = urllib.parse.unquote(a["href"])
        match = re.search(r"/preview_by_species/(\d+)$", href)
        if not match:
            continue
        page_id = int(match.group(1))
        label = clean_text(a)
        if not label or page_id in seen:
            continue
        seen.add(page_id)
        li = a.find_parent("li")
        entries.append({
            "id": page_id,
            "label": label,
            "depth": len(a.find_parents("ul")),
            "host": (li.get("data-host") if li else None),
        })
    return entries


def parse_taxonomy(soup: BeautifulSoup, name: str) -> tuple[dict, str, str]:
    """Return (lineage {rank: [names]}, baltimore group, page rank)."""
    fieldset = None
    for fs in soup.find_all("fieldset"):
        legend = fs.find("legend")
        if clean_text(legend).upper() == "TAXONOMY":
            fieldset = fs
            break
    lineage: dict[str, list[str]] = {}
    baltimore = ""
    if fieldset is None:
        return lineage, baltimore, "other"

    raw = clean_text(fieldset)
    match = re.search(
        r"Group\s+[IVX]+:[^\n]*?(?=\s+(?:Realm|Kingdom|Phylum|Class|Order|Family|Genus)\b|$)",
        raw)
    if match:
        baltimore = match.group(0).strip()

    for tr in fieldset.find_all("tr"):
        cells = tr.find_all("td")
        if len(cells) < 2:
            continue
        rank = re.sub(r"[:\s]+$", "", clean_text(cells[0])).lower()
        if rank not in RANK_ORDER:
            continue
        links = [clean_text(a) for a in cells[1].find_all("a") if clean_text(a)]
        value = links or [clean_text(cells[1])]
        value = [v for v in value if v]
        if value:
            lineage[rank] = value

    page_rank = "other"
    if name in lineage.get("genus", []):
        page_rank = "genus"
    elif name in lineage.get("family", []):
        page_rank = "family"
    elif name in lineage.get("realm", []):
        page_rank = "realm"
    return lineage, baltimore, page_rank


def parse_species(soup: BeautifulSoup) -> tuple[list[str], str]:
    fieldset = None
    for fs in soup.find_all("fieldset"):
        legend = fs.find("legend")
        if clean_text(legend).upper() == "VIRUS":
            fieldset = fs
            break
    if fieldset is None:
        return [], ""
    names: list[str] = []
    type_species = ""
    for em in fieldset.find_all("em"):
        value = clean_text(em)
        if not value:
            continue
        if not type_species and em.find_parent("strong"):
            type_species = value
        if value not in names:
            names.append(value)
    return names, type_species


def parse_reference_strains(soup: BeautifulSoup) -> list[str]:
    fieldset = None
    for fs in soup.find_all("fieldset"):
        legend = fs.find("legend")
        if clean_text(legend).upper() == "REFERENCE STRAINS":
            fieldset = fs
            break
    if fieldset is None:
        return []
    names: list[str] = []
    for em in fieldset.find_all(["em", "strong"]):
        value = clean_text(em)
        if value and value not in names:
            names.append(value)
    return names


def parse_db_links(soup: BeautifulSoup) -> dict:
    fieldset = None
    for fs in soup.find_all("fieldset"):
        legend = fs.find("legend")
        if clean_text(legend).upper() == "DB LINKS":
            fieldset = fs
            break
    links: dict[str, str] = {}
    if fieldset is None:
        return links
    for a in fieldset.find_all("a", href=True):
        href = a["href"].replace("&amp;", "&")
        if "labs/virus" in href:
            links.setdefault("ncbi_virus", href)
        elif "ncbi.nlm.nih.gov/Taxonomy" in href:
            links.setdefault("ncbi_taxonomy", href)
        elif "uniprot.org" in href:
            links.setdefault("uniprot", href)
        elif "ictv.global/taxonomy" in href:
            links.setdefault("ictv_taxon", href)
        elif "ictv.global/report" in href:
            links.setdefault("ictv_report", href)
        elif "bfvd" in href:
            links.setdefault("bfvd", href)
    return links


def parse_uniprot(soup: BeautifulSoup) -> dict:
    heading = None
    for h2 in soup.find_all("h2"):
        if "Matching UniProtKB" in clean_text(h2):
            heading = h2
            break
    if heading is None:
        return {"entries": 0, "groups": []}
    container = heading.find_parent("div", class_="matches") or heading.parent
    entries = 0
    if container:
        for a in container.find_all("a", href=True):
            match = re.search(r"(\d[\d,]*)\s+entries", clean_text(a))
            if match and "uniprot.org" in a["href"]:
                entries = int(match.group(1).replace(",", ""))
                break
    groups = []
    if container:
        for h3 in container.find_all("h3", class_="upgroup"):
            protein = clean_text(h3)
            count = 0
            nxt = h3.find_next("p", class_="upcount")
            if nxt:
                match = re.search(r"(\d[\d,]*)\s+entries", clean_text(nxt))
                if match:
                    count = int(match.group(1).replace(",", ""))
            if protein:
                groups.append({"protein": protein, "entries": count})
    return {"entries": entries, "groups": groups}


def parse_images(soup: BeautifulSoup) -> dict:
    """Collect virion/genome/replication images by kind and extension."""
    found: dict[str, dict[str, str]] = {}
    for img in soup.find_all("img", src=True):
        src = img["src"]
        decoded = urllib.parse.unquote(src)
        match = IMG_RE.search(decoded)
        if not match:
            continue
        kind, ext = match.group(1).lower(), match.group(2).lower()
        found.setdefault(kind, {}).setdefault(ext, src)
    return found


def parse_host_section(nodes: list[Tag]) -> dict:
    out: dict[str, str] = {}
    for node in nodes:
        if node.name != "fieldset":
            continue
        legend = node.find("legend")
        key = clean_text(legend) if legend else ""
        value = clean_text(node)
        if key and value.startswith(key):
            value = value[len(key):].strip()
        key = re.sub(r"[^a-z0-9]+", "_", key.lower()).strip("_")
        if key and key not in out:
            out[key] = value
    return out


def parse_host_interaction(nodes: list[Tag]) -> list[dict]:
    sections: list[dict] = []
    current = {"title": "", "blocks": []}
    for node in nodes:
        if node.name == "h4":
            if current["blocks"]:
                sections.append(current)
            current = {"title": clean_text(node), "blocks": []}
        else:
            current["blocks"].extend(section_blocks([node]))
    if current["blocks"]:
        sections.append(current)
    out = []
    for section in sections:
        text = join_text(section["blocks"]) or "\n\n".join(
            b.get("text", "") for b in section["blocks"] if b.get("text"))
        if text:
            out.append({"title": section["title"], "text": text})
    return out


def parse_factsheet(html: str, page_id: int, fallback_rank: str = "") -> dict:
    soup = BeautifulSoup(html, "html.parser")
    h1 = soup.find("h1")
    if h1 is None:
        raise ValueError("no <h1> on page %s" % page_id)
    h1_text = clean_text(h1)
    name = re.split(r"\s*\(taxid:", h1_text)[0].strip()
    if not name:
        raise ValueError("empty <h1> on page %s" % page_id)
    taxid_match = re.search(r"taxid:(\d+)", h1_text)
    taxid = int(taxid_match.group(1)) if taxid_match else None

    wiki = soup.find("div", id="wiki") or soup

    sections: dict[str, dict] = {}
    headings = {}
    for heading in wiki.find_all(["h2", "h4"]):
        key = heading_name(heading)
        if key in SECTION_IDS or key in HOST_SECTIONS:
            headings[key] = heading

    for key, field in SECTION_IDS.items():
        heading = headings.get(key)
        if heading is None:
            continue
        nodes = section_nodes(heading)
        blocks = section_blocks(nodes)
        item = {"blocks": blocks}
        if field == "virion":
            item["text"] = join_text(blocks)
        elif field == "genome":
            item["text"] = join_text(blocks)
        elif field == "gene_expression":
            item["text"] = join_text(blocks)
        elif field == "enzymes":
            item["enzymes"] = [b["text"] for b in blocks if b.get("kind") == "item"]
        elif field == "replication":
            compartment = ""
            steps = []
            for block in blocks:
                if block.get("kind") == "text" and not compartment:
                    compartment = block["text"].strip()
                elif block.get("kind") == "item":
                    steps.append(block["text"])
            item["compartment"] = compartment
            item["steps"] = steps
        sections[field] = item

    # Genome drawings are placed *before* the GENOME heading.
    genome_heading = headings.get("GENOME")
    if genome_heading is not None:
        prev = genome_heading.find_previous_sibling()
        while prev is not None and not (isinstance(prev, Tag) and prev.name in ("h2", "h4")):
            if isinstance(prev, Tag):
                imgs = [img.get("src") for img in prev.find_all("img", src=True)]
                if any(IMG_RE.search(urllib.parse.unquote(src)) for src in imgs if src):
                    if not sections.get("genome", {}).get("images"):
                        sections.setdefault("genome", {})["images"] = [
                            src for src in imgs if src and IMG_RE.search(urllib.parse.unquote(src))
                        ]
                    break
            prev = prev.find_previous_sibling()

    lineage, baltimore, rank = parse_taxonomy(soup, name)
    if rank == "other" and fallback_rank in ("realm", "family", "genus"):
        rank = fallback_rank
    species, type_species = parse_species(soup)
    host = parse_host_section(section_nodes(headings["Host"])) if "Host" in headings else {}
    ecology = (parse_host_section(section_nodes(headings["Ecology_and_disease"]))
               if "Ecology_and_disease" in headings else {})
    host_interaction = (parse_host_interaction(section_nodes(headings["Host_virus_interaction"]))
                        if "Host_virus_interaction" in headings else [])

    images = parse_images(soup)
    record = {
        "id": page_id,
        "name": name,
        "rank": rank,
        "taxid": taxid,
        "url": "%s/%s" % (BASE, page_id),
        "baltimore": baltimore,
        "lineage": lineage,
        "type_species": type_species,
        "species": species,
        "reference_strains": parse_reference_strains(soup),
        "virion": sections.get("virion", {"text": ""}),
        "genome": sections.get("genome", {"text": ""}),
        "gene_expression": sections.get("gene_expression", {}).get("text", ""),
        "enzymes": sections.get("enzymes", {}).get("enzymes", []),
        "replication": sections.get("replication", {"compartment": "", "steps": []}),
        "host": host,
        "ecology": ecology,
        "host_interaction": host_interaction,
        "uniprot": parse_uniprot(soup),
        "links": parse_db_links(soup),
        "images": images,
    }
    return record


# --------------------------------------------------------------------------- #
# Images
# --------------------------------------------------------------------------- #
def download_images(sess: requests.Session, records: dict[int, dict],
                    delay: float, refresh: bool) -> None:
    IMG_DIR.mkdir(parents=True, exist_ok=True)
    done: dict[str, str] = {}
    for record in records.values():
        for kind, by_ext in (record.get("images") or {}).items():
            local = {}
            for ext, src in by_ext.items():
                if src.startswith("http"):
                    url = src
                else:
                    url = BASE + src
                filename = re.sub(r"[^A-Za-z0-9_.-]+", "_",
                                  Path(urllib.parse.unquote(url)).name)
                path = IMG_DIR / filename
                rel = "images/" + filename
                if not path.exists() or refresh:
                    resp = sess.get(url, timeout=60)
                    if resp.status_code != 200 or not resp.content:
                        print("  skip image %s (HTTP %s)" % (url, resp.status_code))
                        continue
                    if ext == "svg" and b"<svg" not in resp.content[:2000]:
                        print("  skip image %s (not an SVG)" % url)
                        continue
                    if ext == "png" and not resp.content.startswith(b"\x89PNG"):
                        print("  skip image %s (not a PNG)" % url)
                        continue
                    path.write_bytes(resp.content)
                    time.sleep(delay)
                done[url] = rel
                local[ext] = rel
            if local:
                record.setdefault("local_images", {})[kind] = local


# --------------------------------------------------------------------------- #
# Cross-reference against the local snapshot
# --------------------------------------------------------------------------- #
def load_local_taxonomy() -> tuple[dict[str, dict], dict[str, str]]:
    path = ROOT / "docs" / "data" / "reference_taxonomy.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    families: dict[str, dict] = {}
    species_index: dict[str, str] = {}

    def walk(node, lineage):
        rank = node.get("rank")
        name = node.get("name")
        next_lineage = dict(lineage)
        if rank in RANK_ORDER:
            next_lineage[rank] = name
        if rank == "family" and (node.get("species") or node.get("children")):
            families[name] = {"genera": {}, "species": list(node.get("species") or [])}
        if rank == "genus" and (node.get("species") or []):
            family = next_lineage.get("family")
            if family and family in families:
                families[family]["genera"][name] = list(node.get("species") or [])
        for sp in node.get("species") or []:
            species_index.setdefault(norm_name(sp), sp)
        for child in node.get("children") or []:
            walk(child, next_lineage)

    for root in data.get("roots") or []:
        walk(root, {})
    return families, species_index


def load_aliases() -> dict[str, str]:
    path = ROOT / "docs" / "data" / "virus_aliases.json"
    if not path.exists():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    canon = data.get("canon") or []
    aliases = data.get("alias") or {}
    out = {}
    for alias, idx in aliases.items():
        try:
            name = canon[int(idx)]
        except (ValueError, IndexError, TypeError):
            continue
        out.setdefault(norm_name(alias), name)
    return out


def build_crossref(records: dict[int, dict]) -> dict:
    families, local_species = load_local_taxonomy()
    alias_map = load_aliases()
    local_norm = {norm_name(name): name for name in local_species.values()}
    alias_norm = {k: v for k, v in alias_map.items() if norm_name(v) in local_norm}

    vz_families = {}
    vz_genera = {}
    for record in records.values():
        if record["rank"] == "family":
            vz_families[record["name"]] = record["id"]
        elif record["rank"] == "genus":
            vz_genera[record["name"]] = record["id"]

    matched_families = sorted(set(families) & set(vz_families))
    missing_families = sorted(set(families) - set(vz_families))
    local_genera = {g for f in families.values() for g in f["genera"]}
    matched_genera = sorted(local_genera & set(vz_genera))
    missing_genera = sorted(local_genera - set(vz_genera))

    def resolve(name: str) -> str:
        key = norm_name(name)
        if key in local_norm:
            return local_norm[key]
        if key in alias_norm:
            canon = alias_norm[key]
            if norm_name(canon) in local_norm:
                return local_norm[norm_name(canon)]
        return ""

    per_page = {}
    total_vz = total_matched = 0
    unmatched: dict[str, list[str]] = {}
    name_pairs: dict[str, str] = {}
    for record in records.values():
        resolved = []
        missing = []
        for name in record.get("species") or []:
            total_vz += 1
            hit = resolve(name)
            if hit:
                total_matched += 1
                resolved.append(hit)
                if norm_name(name) != norm_name(hit):
                    name_pairs[name] = hit
            else:
                missing.append(name)
        if missing:
            unmatched[str(record["id"])] = missing
        per_page[str(record["id"])] = {
            "viralzone_species": len(record.get("species") or []),
            "matched_locally": len(resolved),
            "missing_locally": len(missing),
            "local_species": resolved,
        }

    result = {
        "generated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "local": {
            "species": len(local_species),
            "families": len(families),
            "genera": len(local_genera),
        },
        "viralzone": {
            "factsheets": len(records),
            "families": len(vz_families),
            "genera": len(vz_genera),
            "species_names": total_vz,
            "species_names_matched": total_matched,
        },
        "families_with_factsheet": matched_families,
        "families_without_factsheet": missing_families,
        "genera_with_factsheet": matched_genera,
        "genera_without_factsheet": missing_genera,
        "per_factsheet": per_page,
    }
    return result, unmatched, name_pairs


# --------------------------------------------------------------------------- #
# Morphology comparison (curation aid, never auto-merged)
# --------------------------------------------------------------------------- #
SHAPE_WORDS = [
    "icosahedral", "helical", "flexuous", "filamentous", "rod-shaped",
    "bacilliform", "geminate", "twinned", "spherical", "ovoid",
    "pleomorphic", "bullet-shaped", "enveloped",
]


def virion_hints(text: str) -> tuple:
    low = (text or "").lower()
    envelope = None
    if re.search(r"\bnon[-\s]?enveloped\b", low):
        envelope = False
    elif re.search(r"\benveloped\b", low):
        envelope = True
    shapes = [word for word in SHAPE_WORDS if word in low and word != "enveloped"]
    sizes = re.findall(r"(\d+(?:\.\d+)?)(?:\s*-\s*(\d+(?:\.\d+)?))?\s*nm", text or "")
    nm = "; ".join((a + ("-" + b if b else "")) for a, b in sizes)
    return envelope, shapes, nm


def build_virion_compare(records: dict[int, dict]) -> list[dict]:
    specs_path = ROOT / "data" / "virion_specs.json"
    if not specs_path.exists():
        return []
    specs = json.loads(specs_path.read_text(encoding="utf-8"))
    families = specs.get("families") or {}
    rows = []
    for record in records.values():
        if record["rank"] != "family":
            continue
        spec = families.get(record["name"]) or {}
        text = (record.get("virion") or {}).get("text") or ""
        envelope, shapes, nm = virion_hints(text)
        local_nm = spec.get("nm")
        if isinstance(local_nm, (int, float)):
            local_nm = [local_nm, local_nm]
        rows.append({
            "family": record["name"],
            "factsheet_id": record["id"],
            "local_shape": spec.get("shape") or "",
            "local_envelope": "" if spec.get("envelope") is None else str(spec.get("envelope")).lower(),
            "local_nm": "-".join(str(x) for x in local_nm) if local_nm else "",
            "local_confidence": spec.get("confidence") or "",
            "viralzone_envelope": "" if envelope is None else str(envelope).lower(),
            "viralzone_shapes": ",".join(shapes),
            "viralzone_nm": nm,
            "viralzone_text": re.sub(r"\s+", " ", text)[:320],
        })
    rows.sort(key=lambda row: row["family"])
    return rows


# --------------------------------------------------------------------------- #
# Main
# --------------------------------------------------------------------------- #
def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--all", action="store_true",
                        help="fetch every plant factsheet listed on /231")
    parser.add_argument("--ids", default="", help="comma-separated page ids")
    parser.add_argument("--refresh", action="store_true", help="ignore the HTML cache")
    parser.add_argument("--delay", type=float, default=0.4, help="seconds between requests")
    parser.add_argument("--no-images", action="store_true")
    parser.add_argument("--limit", type=int, default=0, help="debug: stop after N pages")
    args = parser.parse_args()

    sess = make_session()
    CACHE.mkdir(parents=True, exist_ok=True)
    OUT.mkdir(parents=True, exist_ok=True)

    if args.ids:
        wanted = [int(x) for x in args.ids.split(",") if x.strip()]
        entries = [{"id": pid, "label": "", "depth": None, "host": None} for pid in wanted]
    else:
        tree_html = fetch(sess, PLANT_PAGE, CACHE / "plant_tree.html", args.delay, args.refresh)
        entries = parse_plant_tree(tree_html)
        if not entries:
            sys.exit("no factsheet links found on %s" % PLANT_PAGE)
        if args.limit:
            entries = entries[:args.limit]
        print("plant tree: %d factsheets" % len(entries))

    if args.limit and args.ids:
        entries = entries[:args.limit]

    records: dict[int, dict] = {}
    failures = []
    skipped = []
    for i, entry in enumerate(entries, 1):
        page_id = entry["id"]
        fetch_id = ID_OVERRIDES.get(page_id, page_id)
        url = "%s/%s" % (BASE, fetch_id)
        try:
            html = fetch(sess, url, CACHE / ("%s.html" % fetch_id), args.delay, args.refresh)
            fallback = {0: "realm", 1: "family", 2: "genus"}.get(entry.get("depth"), "")
            record = parse_factsheet(html, fetch_id, fallback)
            if re.match(r"^(Group\s+[IVX]+\b|ssDNA Unassigned|CssRNA virus)", record["name"]):
                skipped.append((fetch_id, "group/overview page: " + record["name"]))
                print("[%3d/%3d] %s SKIP: group page %s" %
                      (i, len(entries), fetch_id, record["name"]))
                continue
            records[fetch_id] = record
            print("[%3d/%3d] %-42s %-6s species=%d" %
                  (i, len(entries), record["name"][:42], record["rank"],
                   len(record.get("species") or [])))
        except Exception as exc:  # noqa: BLE001 - reported and skipped
            if "no <h1>" in str(exc) or "empty <h1>" in str(exc):
                skipped.append((page_id, str(exc)))
                print("[%3d/%3d] %s SKIP: %s" % (i, len(entries), page_id, exc))
            else:
                failures.append((page_id, str(exc)))
                print("[%3d/%3d] %s FAILED: %s" % (i, len(entries), page_id, exc))

    if args.no_images:
        pass
    else:
        print("downloading images ...")
        download_images(sess, records, args.delay, args.refresh)

    name_index = {}
    for record in records.values():
        # Only the page's own taxon name is authoritative; lineage names are
        # deliberately not mapped here so a family never points at a genus page.
        name_index[norm_name(record["name"])] = record["id"]

    payload = {
        "meta": {
            "source": "ViralZone",
            "source_page": PLANT_PAGE,
            "credit": CREDIT,
            "license": "CC BY 4.0",
            "license_url": LICENSE_URL,
            "license_deed": "https://creativecommons.org/licenses/by/4.0/",
            "retrieved_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
            "n_factsheets": len(records),
            "n_failed": len(failures),
            "n_skipped": len(skipped),
        },
        "failures": [{"id": pid, "error": err} for pid, err in failures],
        "skipped": [{"id": pid, "reason": err} for pid, err in skipped],
        "name_index": name_index,
        "factsheets": records,
    }
    out_path = OUT / "plant_factsheets.json"
    tmp = out_path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(out_path)
    print("wrote", out_path.relative_to(ROOT))

    (OUT / "name_index.json").write_text(
        json.dumps(name_index, ensure_ascii=False, indent=1), encoding="utf-8")

    crossref, unmatched, name_pairs = build_crossref(records)
    (OUT / "crossref.json").write_text(
        json.dumps(crossref, ensure_ascii=False, indent=1), encoding="utf-8")
    (OUT / "unmatched_species.json").write_text(
        json.dumps(unmatched, ensure_ascii=False, indent=1), encoding="utf-8")

    with (OUT / "species_name_map.tsv").open("w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh, delimiter="\t")
        writer.writerow(["viralzone_name", "local_name"])
        for vz_name in sorted(name_pairs):
            writer.writerow([vz_name, name_pairs[vz_name]])

    compare_rows = build_virion_compare(records)
    if compare_rows:
        with (OUT / "virion_spec_compare.tsv").open("w", encoding="utf-8", newline="") as fh:
            writer = csv.DictWriter(fh, delimiter="\t", fieldnames=list(compare_rows[0]))
            writer.writeheader()
            writer.writerows(compare_rows)

    print("crossref: VZ species names %d, matched %d (%.1f%%); families %d/%d, genera %d/%d" % (
        crossref["viralzone"]["species_names"],
        crossref["viralzone"]["species_names_matched"],
        100.0 * crossref["viralzone"]["species_names_matched"] /
        max(1, crossref["viralzone"]["species_names"]),
        len(crossref["families_with_factsheet"]), crossref["local"]["families"],
        len(crossref["genera_with_factsheet"]), crossref["local"]["genera"],
    ))
    if failures:
        print("failures:", failures, file=sys.stderr)


if __name__ == "__main__":
    main()
