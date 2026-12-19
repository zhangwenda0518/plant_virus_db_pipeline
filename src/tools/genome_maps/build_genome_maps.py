#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Build per-virus genome maps with gbdraw — topology-aware and segment-aware.

Input
-----
data/genome_annotations/<Species>/<accession>.gb     (GenBank flat files, one record each)
data/site/Plant_Virus_Ref.Info.tsv              (Segment_std / Topology / Category)
data/site/virus_pages/index.json + aliases.json (optional: resolve virus-page slug)

Output
------
data/site/genome_maps/index.json                manifest for other modules
data/site/genome_maps/catalog.tsv               flat table for humans / grep / Excel
data/site/genome_maps/meta.json                 run stats, gbdraw version, rules
data/site/genome_maps/svg/<species>/<seg>.svg   one SVG per segment (or "genome")
data/site/genome_maps/svg/<species>/panel.svg   combined panel for segmented species

Rules
-----
1. Drawing mode is **never guessed**: each selected record's own GenBank LOCUS
   topology (`circular` / `linear`) decides between `gbdraw circular` and
   `gbdraw linear`.  The species majority topology is only used to choose the
   best record when several isolates of one segment disagree.
2. Segmented viruses are grouped by the curated `Segment_std` field (falling
   back to `Segment` and then to the DEFINITION text).  Every segment gets its
   own SVG; segments are never merged into one circle or one line.
3. One representative record per segment: RefSeq > complete > most CDS >
   longest.  Non-RefSeq records are only used to fill segments that RefSeq
   does not cover.
4. Species that already have RefSeq records use the RefSeq genome set, which
   avoids drawing isolate variants (e.g. DNA-R1..R4) as extra segments.
5. Viroids / non-coding genomes still get a backbone map; GC/skew rings are
   suppressed below 2 kb where the default window is larger than the genome.

Usage
-----
python src/tools/genome_maps/build_genome_maps.py                    # full build
python src/tools/genome_maps/build_genome_maps.py --dry-run          # plan only
python src/tools/genome_maps/build_genome_maps.py --limit 5          # smoke test
python src/tools/genome_maps/build_genome_maps.py --only "Cucumovirus CMV,Tobamovirus"
python src/tools/genome_maps/build_genome_maps.py --force            # redraw everything
python src/tools/genome_maps/build_genome_maps.py --jobs 4 --no-panels
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1].parent.parent
DEFAULT_ANN = ROOT / "data/genome_annotations"
DEFAULT_INFO = ROOT / "data" / "site" / "Plant_Virus_Ref.Info.tsv"
DEFAULT_OUT = ROOT / "data" / "site" / "genome_maps"
DEFAULT_INDEX = ROOT / "data" / "site" / "virus_pages" / "index.json"
DEFAULT_ALIASES = ROOT / "data" / "site" / "virus_pages" / "aliases.json"
QUALIFIER_PRIORITY = Path(__file__).with_name("qualifier_priority.tsv")

SCHEMA = "pvdb-genome-maps/1"
MIN_SVG_BYTES = 500
SMALL_GENOME_BP = 2000  # below this, disable GC/skew rings
# Visual preset.  Bump this when drawing options change: the marker is written
# into every SVG and a mismatch invalidates the cache.
STYLE_VERSION = "gallery-2"
STYLE_MARK = 'data-pvdb-style="%s"' % STYLE_VERSION
COLOR_TABLE = Path(__file__).with_name("plantvirus_color_table.tsv")
DEFAULT_COLORS = Path(__file__).with_name("plantvirus_default_colors.tsv")


def gc_window_step(length: int) -> tuple[int, int] | None:
    """Smooth GC/skew rings for small viral genomes (gbdraw's 1 kb default is
    far too coarse for a 3 kb genome)."""
    if length <= 0:
        return None
    if length < 10_000:
        return 250, 25
    if length < 50_000:
        return 500, 50
    return None


def linear_label_font(length: int) -> int:
    if length < 3_000:
        return 18
    if length < 10_000:
        return 22
    return 24


def circular_label_font(length: int) -> int:
    return 12 if length >= 50_000 else 14


# ─────────────────────────────────────────────────────────────────────
# text helpers
# ─────────────────────────────────────────────────────────────────────

def norm_name(s: str) -> str:
    s = (s or "").lower().replace("_", " ")
    s = re.sub(r"[^a-z0-9\[\]().,\s-]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def base_norm(s: str) -> str:
    """Strip trailing isolate/Strain/[country] decorations used by NCBI names."""
    s = norm_name(s)
    for _ in range(4):
        before = s
        s = re.sub(r"\s*\[[^\]]*\]\s*$", "", s)
        s = re.sub(r"\s*\([^)]*\)\s*$", "", s)
        s = re.sub(r"\s+-\s*[a-z0-9].*$", "", s)
        s = re.sub(r"\s+(?:strain|isolate|variant|subgroup)\s+.*$", "", s)
        s = s.strip(" ,;:")
        if s == before:
            break
    return s


def slugify(s: str, maxlen: int = 80) -> str:
    s = (s or "").strip().lower()
    s = s.replace("&", " and ")
    s = re.sub(r"[^a-z0-9]+", "-", s)
    s = re.sub(r"-{2,}", "-", s).strip("-")
    if len(s) > maxlen:
        s = s[:maxlen].rstrip("-")
    return s or "unnamed"


def natural_key(s: str):
    """Sort RNA2 before RNA10, DNA-A before DNA-B, S1..S10 in order."""
    tokens = re.findall(r"\d+|[A-Za-z]+", (s or "").upper())
    out = []
    for t in tokens:
        if t.isdigit():
            out.append((0, int(t), ""))
        else:
            out.append((1, 0, t))
    return out


# Nanoviridae component order (R=S-rep, S=capsid, C=cell-cycle, M=movement,
# N=nuclear, U1/U2/U4=unknown).  Used only for display order.
_NANO_ORDER = {
    "DNA-R": 0, "DNA-S": 1, "DNA-C": 2, "DNA-M": 3, "DNA-N": 4,
    "DNA-U1": 5, "DNA-U2": 6, "DNA-U3": 7, "DNA-U4": 8,
}


def segment_sort_key(label: str):
    """Biological-ish order for segment labels: RNA1..RNA10, S1..S10, DNA-A/B/C,
    nanovirus components, tospovirus L/M/S, then everything else naturally."""
    u = (label or "").upper()
    if not u:
        return (0, [], u)
    if u in _NANO_ORDER:
        return (3, [_NANO_ORDER[u]], u)
    m = re.fullmatch(r"RNA-?(\d+)([A-Z]?)", u)
    if m:
        return (1, [int(m.group(1)), m.group(2)], u)
    m = re.fullmatch(r"S-?(\d+)", u)
    if m:
        return (2, [int(m.group(1))], u)
    m = re.fullmatch(r"DNA-([A-Z])", u)
    if m:
        return (4, [m.group(1)], u)
    m = re.fullmatch(r"DNA-(\d+)", u)
    if m:
        return (5, [int(m.group(1))], u)
    if u in ("L", "M", "S"):
        return (6, [{"L": 0, "M": 1, "S": 2}[u]], u)
    return (9, natural_key(u), u)


def xml_escape(s: str) -> str:
    return (s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def atomic_write(path: Path, data: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(data, encoding="utf-8")
    os.replace(tmp, path)


def species_manifest(entry: dict) -> dict:
    """Per-species slice of the manifest, as consumed by renderGbdrawMap() in
    src/web/site/viruspage/app.js. Written to species/<slug>.json so a virus profile
    fetches ~1 KB instead of the full index.json."""
    return {
        "schema": SCHEMA,
        "slug": entry["slug"],
        "segmented": bool(entry["segmented"]),
        "panel": entry.get("panel"),
        "segments": [
            {k: s.get(k) for k in ("accession", "mode", "topology", "length", "n_cds", "svg")}
            for s in entry["segments"]
        ],
    }


# ─────────────────────────────────────────────────────────────────────
# metadata / names
# ─────────────────────────────────────────────────────────────────────

@dataclass
class InfoRow:
    accession: str
    segment_std: str = ""
    segment: str = ""
    topology: str = ""
    category: str = ""
    species_ictv: str = ""
    species_ncbi: str = ""
    family: str = ""
    genus: str = ""


def load_info(path: Path) -> dict[str, InfoRow]:
    rows: dict[str, InfoRow] = {}
    if not path.exists():
        return rows
    with path.open(encoding="utf-8", errors="replace", newline="") as fh:
        for r in csv.DictReader(fh, delimiter="\t"):
            acc = (r.get("Accession") or "").split(".")[0].strip()
            if not acc:
                continue
            rows.setdefault(acc, InfoRow(
                accession=(r.get("Accession") or "").strip(),
                segment_std=(r.get("Segment_std") or "").strip(),
                segment=(r.get("Segment") or "").strip(),
                topology=(r.get("Topology") or "").strip().lower(),
                category=(r.get("Category") or "").strip(),
                species_ictv=(r.get("Species_ICTV") or "").strip(),
                species_ncbi=(r.get("Species_NCBI") or "").strip(),
                family=(r.get("VMR_Family") or "").strip(),
                genus=(r.get("VMR_Genus") or "").strip(),
            ))
            if rows[acc].topology in ("not_found", "unknown", "none"):
                rows[acc].topology = ""
    return rows


class SlugResolver:
    """Species name -> virus_pages slug, mirroring src/knowledge/virus_profiles."""

    def __init__(self, index_path: Path, aliases_path: Path):
        self.by_slug: dict[str, dict] = {}
        self.slugs: dict[str, str] = {}
        if not index_path.exists():
            return
        try:
            doc = json.loads(index_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        for ent in doc.get("entities", []):
            slug = ent.get("s") or ""
            if not slug:
                continue
            self.by_slug[slug] = ent
            for key in (ent.get("n"), ent.get("i")):
                if key:
                    self.slugs.setdefault(norm_name(key), slug)
        if aliases_path.exists():
            try:
                adoc = json.loads(aliases_path.read_text(encoding="utf-8"))
                for alias, slug in (adoc.get("aliases") or {}).items():
                    self.slugs.setdefault(norm_name(alias), slug)
            except (OSError, ValueError):
                pass

    def resolve(self, name: str) -> str | None:
        if not name:
            return None
        for key in (norm_name(name), base_norm(name)):
            if key in self.slugs:
                return self.slugs[key]
        return None


# ─────────────────────────────────────────────────────────────────────
# GenBank parsing
# ─────────────────────────────────────────────────────────────────────

@dataclass
class Record:
    path: Path
    accession: str = ""
    accession0: str = ""
    length: int = 0
    molecule: str = ""
    topology: str = ""
    definition: str = ""
    n_cds: int = 0
    products: tuple[str, ...] = ()
    refseq: bool = False
    complete: bool = False
    category: str = ""
    segment: str = ""
    topology_inferred: bool = False

    @property
    def signature(self) -> tuple:
        """Structural signature used only when a segmented record has no label."""
        prods = tuple(sorted(p for p in self.products if p))
        return (self.length // 100, prods)


LOCUS_RE = re.compile(
    r"^LOCUS\s+(\S+)\s+(\d+)\s+bp\s+(\S+)\s+(circular|linear)\b", re.M
)
LOCUS_TOPO_RE = re.compile(r"^LOCUS\s+(\S+)\s+(\d+)\s+bp\s+.*?\b(circular|linear)\b", re.M)
DEF_RE = re.compile(r"^DEFINITION\s+(.*?)(?=\n[A-Z])", re.M | re.S)
ACC_RE = re.compile(r"^ACCESSION\s+(\S+)", re.M)
CDS_RE = re.compile(r"^ {5}CDS\s+[^\n]*\n((?: {21}[^\n]*\n)*)", re.M)


def parse_genbank(path: Path, info: dict[str, InfoRow]) -> Record | None:
    try:
        txt = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None

    m = LOCUS_RE.search(txt)
    inferred = False
    if m:
        locus, length, molecule, topology = m.group(1), int(m.group(2)), m.group(3), m.group(4)
    else:
        m = LOCUS_TOPO_RE.search(txt)
        if not m:
            return None
        locus, length, topology = m.group(1), int(m.group(2)), m.group(3)
        molecule = ""
        inferred = True

    dm = DEF_RE.search(txt)
    definition = re.sub(r"\s+", " ", dm.group(1)).strip() if dm else ""
    am = ACC_RE.search(txt)
    accession = am.group(1) if am else locus
    acc0 = accession.split(".")[0]

    products = []
    n_cds = 0
    for cm in CDS_RE.finditer(txt):
        n_cds += 1
        block = cm.group(1)
        pm = re.search(r'/product="([^"]*)"', block)
        gm = re.search(r'/gene="([^"]*)"', block)
        products.append(re.sub(r"\s+", " ", (pm or gm).group(1)).strip() if (pm or gm) else "")

    row = info.get(acc0)
    category = row.category if row else ""
    complete = (
        "complete genome" in definition.lower()
        or "complete sequence" in definition.lower()
        or "complete segment" in definition.lower()
        or "Complete" in category
    )
    refseq = accession.startswith("NC_") or "RefSeq" in txt[:3000]

    return Record(
        path=path,
        accession=accession,
        accession0=acc0,
        length=length,
        molecule=molecule,
        topology=topology.lower(),
        definition=definition,
        n_cds=n_cds,
        products=tuple(products),
        refseq=refseq,
        complete=complete,
        category=category,
        topology_inferred=inferred,
    )


# ─────────────────────────────────────────────────────────────────────
# segment labels
# ─────────────────────────────────────────────────────────────────────

SEG_DEF_PATTERNS = (
    r"\bsegment\s+([A-Za-z0-9][A-Za-z0-9-]*)",
    r"\bcomponent\s+([A-Za-z0-9][A-Za-z0-9-]*)",
    r"\b(RNA\s?-?\d+[a-z]?)\b",
    r"\b(DNA[-\s]?[A-Z]\b)",
    r"\b(DNA[-\s]?\d+)\b",
)


def normalize_segment(raw: str, molecule: str = "") -> str:
    s = (raw or "").strip()
    if not s:
        return ""
    s = re.sub(r"(?i)^(segment|component)\s+", "", s)
    s = re.sub(r"(?i)\s+component$", "", s)
    # keep the original case for the RNA suffix (RNA3a / RNA3b are distinct
    # emaravirus segments, not aliases of RNA3)
    t = s.replace("_", "-")
    t = re.sub(r"\s+", "-", t)
    t = re.sub(r"-{2,}", "-", t).strip("-")
    u = t.upper()
    if u in ("UNKNOWN", "NONE", "NOT_FOUND", "?", "NULL", "NA"):
        return ""
    # satellite genomes have several spellings for the same component
    if u in ("BETASATELLITE", "BETA-SATELLITE", "BETA-SAT", "DNA-BETA", "DNA-BETASAT"):
        return "DNA-BETA"
    if u in ("ALPHASATELLITE", "ALPHA-SATELLITE", "ALPHA-SAT", "DNA-ALPHA", "DNA-ALPHASAT"):
        return "DNA-ALPHA"
    m = re.fullmatch(r"(?i)RNA-?(\d+)([a-z]?)", t)
    if m:
        return "RNA" + m.group(1) + m.group(2)
    # DNA A / DNAA / DNA-1 -> DNA-A / DNA-A / DNA-1
    m = re.fullmatch(r"DNA-?([A-Z])", u)
    if m:
        return "DNA-" + m.group(1)
    m = re.fullmatch(r"DNA-?(\d+)", u)
    if m:
        return "DNA-" + m.group(1)
    m = re.fullmatch(r"S-?(\d+)", u)
    if m:
        return "S" + m.group(1)
    # single letters are DNA components in DNA viruses (begomovirus A/B/C)
    if u in ("A", "B", "C") and "DNA" in (molecule or "").upper():
        return "DNA-" + u
    return u


def segment_from_definition(definition: str, molecule: str) -> str:
    for pat in SEG_DEF_PATTERNS:
        m = re.search(pat, definition, re.I)
        if m:
            return normalize_segment(m.group(1), molecule)
    return ""


def assign_segment(rec: Record, info: dict[str, InfoRow]) -> str:
    row = info.get(rec.accession0)
    if row:
        for raw in (row.segment_std, row.segment):
            seg = normalize_segment(raw, rec.molecule)
            if seg:
                return seg
    return segment_from_definition(rec.definition, rec.molecule)


# ─────────────────────────────────────────────────────────────────────
# grouping / representative selection
# ─────────────────────────────────────────────────────────────────────

def majority_topology(records: list[Record]) -> str:
    # complete genomes are the reliable signal; partial gene fragments often
    # carry a "linear" LOCUS even for a circular virus
    complete = [r for r in records if r.complete]
    refs = [r for r in complete if r.refseq]
    # one RefSeq complete record is not enough to judge a multipartite species;
    # include the other complete components as well
    pool = refs if len(refs) >= 2 else (complete or records)
    counts = Counter(r.topology for r in pool if r.topology)
    if not counts:
        return ""
    if len(counts) > 1:
        # complete components disagree (classic begomovirus DNA-A/B where one
        # record is linearized): plant DNA virus genomes are circular, RNA
        # genomes linear.  Never let partial gene fragments break the tie.
        is_dna = any("DNA" in (r.molecule or "").upper() for r in pool)
        return "circular" if is_dna else "linear"
    return counts.most_common(1)[0][0]


def category_rank(cat: str) -> int:
    c = (cat or "").lower()
    if "complete" in c:
        return 3
    if "partial" in c:
        return 1
    if "fragment" in c:
        return 0
    return 2


def pick_representative(records: list[Record], species_topo: str) -> Record:
    """Prefer a complete genome with gene annotations over a bare RefSeq record.

    A provisional RefSeq can have zero CDS (e.g. Begomovirus manihotis
    NC_001467); a complete non-RefSeq isolate with CDS makes a more useful map.
    Partial gene fragments still lose because category rank is checked first.
    """
    def score(r: Record):
        return (
            category_rank(r.category),
            1 if r.n_cds > 0 else 0,
            1 if species_topo and r.topology == species_topo else 0,
            1 if r.refseq else 0,
            min(r.n_cds, 40),
            r.length,
        )
    return max(records, key=score)


def collapse_isolate_variants(labels: set[str]) -> set[str]:
    """Drop DNA-R1..R4 when DNA-R exists; keep DNA-U1/U2/U4 (no bare DNA-U)."""
    bases = {lab for lab in labels if re.fullmatch(r"DNA-[A-Z]", lab)}
    out = set()
    for lab in labels:
        m = re.fullmatch(r"(DNA-[A-Z])\d+", lab)
        if m and m.group(1) in bases:
            continue
        out.add(lab)
    return out


def looks_like_segment(label: str) -> bool:
    """True for RNA1 / DNA-A / S10 / L / M / S / DNA-BETA, false for AC1/AV1/CP."""
    u = (label or "").upper()
    if not u:
        return False
    if any(k in u for k in ("SATELLITE", "BETA", "ALPHA", "RNA")):
        return True
    if u in ("L", "M", "S") or re.fullmatch(r"\d+[A-Z]?", u):
        return True
    if re.fullmatch(r"DNA-[A-Z0-9]+", u):
        return True
    if re.fullmatch(r"S-?\d+", u):
        return True
    return False


def segment_base(label: str) -> str:
    """L-RNA -> L, S-RNA -> S, DEFECTIVE-M -> M; RNA5 / 5A stay unchanged."""
    u = (label or "").upper().strip()
    u = re.sub(r"([-_ ])(RNA|DNA)$", "", u)
    u = re.sub(r"^DEFECTIVE[-_ ]", "", u)
    u = re.sub(r"[-_ ]DEFECTIVE.*$", "", u)
    return u


def collapse_alias_segments(labels: set[str]) -> set[str]:
    """Drop L-RNA when L exists, DEFECTIVE-M when M exists, etc."""
    out = set(labels)
    for lab in list(labels):
        base = segment_base(lab)
        if base and base != lab and base in labels:
            out.discard(lab)
    return out


def canonical_alias(label: str, genus: str, molecule: str,
                    families: set[str] | None = None) -> str:
    """Map common component aliases to the curated Segment_std spelling.

    `families` is the set of numbered prefixes seen in RefSeq labels (S, RNA,
    DNA-).  A bare number then inherits the only family, so a Fijivirus
    non-RefSeq record labelled "1" is treated as S1, not as a new segment.
    """
    if not label:
        return label
    if genus.lower() == "begomovirus":
        alias = {
            "A": "DNA-A", "B": "DNA-B", "C": "DNA-C",
            "DNA": "DNA-A", "DNA-1": "DNA-A", "DNA-2": "DNA-B", "DNA-3": "DNA-C",
            "DNA-A1": "DNA-A", "DNA-B1": "DNA-B", "DNA-A2": "DNA-A", "DNA-B2": "DNA-B",
        }
        label = alias.get(label.upper(), label)
    if families and re.fullmatch(r"\d+", label) and len(families) == 1:
        return next(iter(families)) + label
    return label


def plan_species(
    name: str,
    recs: list[Record],
    info: dict[str, InfoRow],
    slug: str,
    virus_page: str | None,
) -> dict:
    """Return a manifest entry + list of jobs for one species directory."""
    species_topo = majority_topology(recs)
    topo_set = {r.topology for r in recs if r.topology}

    # display name / family / genus
    ictv_counts = Counter(r_species for r in recs if (r_species := (info.get(r.accession0).species_ictv if info.get(r.accession0) else "")))
    display = ictv_counts.most_common(1)[0][0] if ictv_counts else name
    display = re.sub(r"\s*\[[^\]]*\]\s*$", "", display).strip() or name
    genus_counts = Counter(r_genus for r in recs if (r_genus := (info.get(r.accession0).genus if info.get(r.accession0) else "")))
    genus = genus_counts.most_common(1)[0][0] if genus_counts else ""
    family_counts = Counter(r_fam for r in recs if (r_fam := (info.get(r.accession0).family if info.get(r.accession0) else "")))
    family = family_counts.most_common(1)[0][0] if family_counts else ""

    # labels (Ref.Info first, DEFINITION fallback) — must run before `labeled`
    for r in recs:
        r.segment = assign_segment(r, info)
        r.category = (info.get(r.accession0).category if info.get(r.accession0) else r.category) or r.category

    labeled = {r.segment for r in recs if r.segment}
    labeled = collapse_isolate_variants(labeled)
    # A single curated segment label still means a multipartite virus with only
    # one component available (e.g. a begomovirus DNA-A-only directory).  Do not
    # apply this to viroids, where an odd record-level label is a metadata error.
    is_viroid = "viroid" in name.lower() or family.lower() in ("pospiviroidae", "avsunviroidae")
    segmented = len(labeled) >= 2 or (
        len(labeled) == 1 and not is_viroid
        and any("Segmented" in (r.category or "") for r in recs)
    )

    # choose record pool
    refs = [r for r in recs if r.refseq]
    selected: dict[str, list[Record]] = defaultdict(list)
    ignored_nonref: list[str] = []
    unlabeled: list[str] = []

    if segmented and len(labeled) == 1:
        # Only one component exists: pick the best record from the whole
        # directory (including unlabelled complete isolates) and keep the label.
        selected[next(iter(labeled))] = list(recs)
    elif segmented:
        # A satellite species is itself the genome; only filter satellites that
        # appear as extra records inside a helper-virus species directory.
        satellite_species = "satellite" in name.lower() or "satellite" in display.lower()
        sat_key = ""
        if satellite_species:
            has_alpha = any("ALPHA" in lab.upper() for lab in labeled)
            has_beta = any("BETA" in lab.upper() for lab in labeled)
            if "alpha" in name.lower() or (has_alpha and not has_beta):
                sat_key = "ALPHA"
            elif "beta" in name.lower() or (has_beta and not has_alpha):
                sat_key = "BETA"
        # RefSeq set is the canonical genome; fill genuinely missing segments from non-RefSeq.
        if refs:
            ref_labels = {canonical_alias(r.segment, genus, r.molecule) for r in refs if r.segment}
            ref_labels = collapse_isolate_variants(ref_labels)
            ref_families = {m.group(1) for lab in ref_labels if (m := re.fullmatch(r"([A-Z]+-?)\d+", lab))}
            for r in refs:
                if not r.segment:
                    continue
                lab = canonical_alias(r.segment, genus, r.molecule, ref_families)
                if sat_key and sat_key not in lab.upper():
                    ignored_nonref.append(r.accession)
                    continue
                selected[lab].append(r)
            for r in recs:
                if r.refseq or not r.segment:
                    continue
                lab = canonical_alias(r.segment, genus, r.molecule, ref_families)
                if sat_key and sat_key not in lab.upper():
                    ignored_nonref.append(r.accession)
                    continue
                if not satellite_species and any(x in lab.upper() for x in ("BETA", "ALPHA", "SATELLITE", "SAT-")):
                    ignored_nonref.append(r.accession)
                    continue
                # For a partial extra group: skip if it aliases an existing
                # segment (L-RNA when L exists) or is a gene fragment (AC1).
                if lab not in ref_labels and r.category and "Complete" not in r.category:
                    if ("CDS_Fragment" in r.category
                            or segment_base(lab) in ref_labels
                            or not looks_like_segment(lab)):
                        ignored_nonref.append(r.accession)
                        continue
                # same segment as a RefSeq record: keep it in the pool so a
                # better-annotated isolate can win in pick_representative()
                selected[lab].append(r)
            # labels present only on non-RefSeq records but aliasing a RefSeq label
            for r in recs:
                if r.segment:
                    continue
                seg2 = segment_from_definition(r.definition, r.molecule)
                if seg2:
                    lab = canonical_alias(seg2, genus, r.molecule, ref_families)
                    if lab not in ref_labels and r.category and "Complete" not in r.category:
                        if ("CDS_Fragment" in r.category
                                or segment_base(lab) in ref_labels
                                or not looks_like_segment(lab)):
                            ignored_nonref.append(r.accession)
                            continue
                    selected[lab].append(r)
                else:
                    unlabeled.append(r.accession)
        else:
            all_families = {m.group(1) for lab in labeled if (m := re.fullmatch(r"([A-Z]+-?)\d+", lab))}
            complete_lens = sorted(x.length for x in recs if x.complete)
            med_complete = complete_lens[len(complete_lens) // 2] if complete_lens else 0
            for r in recs:
                lab = r.segment or segment_from_definition(r.definition, r.molecule)
                if lab:
                    lab = canonical_alias(lab, genus, r.molecule, all_families)
                    if sat_key and sat_key not in lab.upper():
                        ignored_nonref.append(r.accession)
                        continue
                    # a tiny CDS fragment beside a complete genome is a gene
                    # fragment, not an extra segment (e.g. 421 bp DNA-B vs 2.7 kb DNA-A)
                    if (r.category and "CDS_Fragment" in r.category
                            and med_complete and r.length < 0.25 * med_complete):
                        ignored_nonref.append(r.accession)
                        continue
                    if r.category and ("Fragment" in r.category or "Partial" in r.category)                             and not looks_like_segment(lab):
                        ignored_nonref.append(r.accession)
                        continue
                    selected[lab].append(r)
                else:
                    unlabeled.append(r.accession)
            # structural signature fallback for unlabeled records of segmented species
            if unlabeled and not selected:
                sigs = sorted({r.signature for r in recs}, key=lambda x: (-x[0], x[1]))
                sig_index = {sig: i + 1 for i, sig in enumerate(sigs)}
                for r in recs:
                    selected["segment-%d" % sig_index[r.signature]].append(r)
                unlabeled = []
    else:
        selected[""] = list(recs)

    # last-resort fallback: a species must never end up with zero maps
    if not any(selected.values()):
        selected = {"": list(recs)}

    # drop empty groups; collapse isolate variants again after aliasing
    selected = {k: v for k, v in selected.items() if v}
    all_labels = set(selected)
    if len(all_labels) > 1:
        keep = collapse_isolate_variants(all_labels) & collapse_alias_segments(all_labels)
        selected = {k: v for k, v in selected.items() if k in keep}
        segmented = len(selected) >= 2
    else:
        # keep a true single-segment multipartite species (DNA-A-only dir)
        segmented = bool(segmented and len(selected) == 1)

    # per-segment provenance across *all* records, including isolates excluded
    # from the RefSeq-only selection
    all_by_label: dict[str, list[Record]] = defaultdict(list)
    prov_families = {m.group(1) for lab in labeled if (m := re.fullmatch(r"([A-Z]+-?)\d+", lab))}
    for r in recs:
        if r.segment:
            all_by_label[canonical_alias(r.segment, genus, r.molecule, prov_families)].append(r)

    group_items = sorted(selected.items(), key=lambda kv: segment_sort_key(kv[0]))
    reps = [(lab, pool, pick_representative(pool, species_topo)) for lab, pool in group_items]
    seg_topos = {rep.topology for _, _, rep in reps
                 if rep.topology in ("circular", "linear")}
    # If a multipartite species has complete components annotated with
    # conflicting topologies (classic begomovirus DNA-A/B case), draw all
    # complete components with the species majority topology.  Mark every such
    # record so the manifest and catalog stay auditable.
    override_topo = ""
    if segmented and len(reps) >= 2 and len(seg_topos) > 1             and species_topo in ("circular", "linear"):
        override_topo = species_topo

    segments = []
    jobs = []
    used_slugs: set[str] = {"panel"}
    for lab, pool, rep in reps:
        provenance = all_by_label.get(lab, pool) if lab else recs
        mode = rep.topology if rep.topology in ("circular", "linear") else "linear"
        override = False
        if override_topo and rep.complete and rep.topology != override_topo:
            mode = override_topo
            override = True
        seg_slug = slugify(lab) if lab else "genome"
        base = seg_slug
        i = 2
        while seg_slug in used_slugs:
            seg_slug = "%s-%d" % (base, i)
            i += 1
        used_slugs.add(seg_slug)
        rel_svg = "svg/%s/%s.svg" % (slug, seg_slug)
        rep.category = (info.get(rep.accession0).category if info.get(rep.accession0) else rep.category) or rep.category
        meta_row = info.get(rep.accession0)
        meta_topo = (meta_row.topology.strip().lower() if meta_row else "")
        try:
            gb_rel = str(rep.path.resolve().relative_to(ROOT)).replace("\\", "/")
        except ValueError:
            gb_rel = str(rep.path)
        entry = {
            "segment": lab or "",
            "segment_slug": seg_slug,
            "accession": rep.accession,
            "gb_file": gb_rel,
            "topology": rep.topology,
            "metadata_topology": meta_topo,
            "topology_match": (meta_topo == rep.topology) if meta_topo else None,
            "mode": mode,
            "topology_override": override,
            "length": rep.length,
            "n_cds": rep.n_cds,
            "complete": bool(rep.complete),
            "refseq": bool(rep.refseq),
            "category": rep.category,
            "n_records": len(provenance),
            "records": [r.accession for r in sorted(provenance, key=lambda x: x.accession)][:40],
            "svg": rel_svg,
            "status": "pending",
        }
        if rep.topology_inferred:
            entry["topology_inferred"] = True
        segments.append(entry)
        jobs.append({
            "kind": "single", "species": name, "display": display, "slug": slug,
            "segment": lab, "segment_slug": seg_slug, "gb": str(rep.path),
            "accession": rep.accession,
            "topology": rep.topology, "mode": mode,
            "topology_override": override, "length": rep.length,
            "n_cds": rep.n_cds, "rel_svg": rel_svg, "entry_index": len(segments) - 1,
        })

    entry = {
        "name": name,
        "display": display,
        "slug": slug,
        "virus_page": virus_page,
        "family": family,
        "genus": genus,
        "topology": species_topo,
        "topology_conflict": len(topo_set) > 1,
        "segmented": bool(segmented),
        "n_records": len(recs),
        "segments": segments,
        "panel": None,
        "unlabeled_records": unlabeled[:40],
        "ignored_nonrefseq": ignored_nonref[:40],
        "status": "pending",
    }

    # panel: only when all selected segments share one topology
    if segmented and len(segments) >= 2:
        tops = {s["mode"] for s in segments}
        if len(tops) == 1:
            panel_topo = tops.pop()
            panel_rel = "svg/%s/panel.svg" % slug
            entry["panel"] = panel_rel
            jobs.append({
                "kind": "panel", "species": name, "display": display, "slug": slug,
                "topology": panel_topo, "mode": panel_topo, "segments": segments,
                "rel_svg": panel_rel,
            })
    return {"entry": entry, "jobs": jobs}


# ─────────────────────────────────────────────────────────────────────
# gbdraw execution
# ─────────────────────────────────────────────────────────────────────

def gbdraw_version(binary: str) -> str:
    try:
        out = subprocess.run([binary, "--version"], capture_output=True, text=True, timeout=30)
        txt = (out.stdout or "") + (out.stderr or "")
        m = re.search(r"(\d+\.\d+[0-9A-Za-z.\-+]*)", txt)
        return m.group(1) if m else "unknown"
    except Exception:
        return "unknown"


def run_cmd(cmd: list[str], timeout: int = 180) -> tuple[bool, str]:
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return False, "timeout after %ss" % timeout
    except OSError as e:
        return False, "OSError: %s" % e
    if p.returncode == 0:
        return True, ""
    tail = (p.stdout or "")[-600:] + (p.stderr or "")[-1200:]
    return False, "exit %d: %s" % (p.returncode, tail.strip())


def svg_ok(path: Path, min_bytes: int = MIN_SVG_BYTES) -> bool:
    try:
        if path.stat().st_size < min_bytes:
            return False
        head = path.read_text(encoding="utf-8", errors="replace")[:4000]
        return "<svg" in head
    except OSError:
        return False


def annotate_svg(path: Path, title: str, desc: str) -> None:
    """Add style marker + <title>/<desc> so the exported SVG is self-describing."""
    try:
        txt = path.read_text(encoding="utf-8")
    except OSError:
        return
    m = re.search(r"<svg\b[^>]*>", txt)
    if not m:
        return
    root = m.group(0)
    if STYLE_MARK not in root:
        root = root[:-1] + " " + STYLE_MARK + ">"
    inject = ""
    if "<title" not in txt[:8000]:
        inject = "\n<title>%s</title>\n<desc>%s</desc>" % (
            xml_escape(title), xml_escape(desc))
    txt = txt[:m.start()] + root + inject + txt[m.end():]
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(txt, encoding="utf-8")
    os.replace(tmp, path)


def cached_single_matches(path: Path, accession: str, mode: str,
                          segment: str = "") -> bool:
    """A cached SVG is valid only for the same record, style, and segment label."""
    if not svg_ok(path):
        return False
    try:
        head = path.read_text(encoding="utf-8", errors="replace")[:12000]
    except OSError:
        return False
    title_bit = "— %s (" % (segment or "genome")
    return bool(accession and accession in head
                and mode and ("(%s)" % mode) in head
                and title_bit in head
                and STYLE_MARK in head)


def build_single(job: dict, binary: str, out_root: Path, qp: Path, force: bool,
                 timeout: int = 180) -> dict:
    out_path = out_root / job["rel_svg"]
    if not force and cached_single_matches(out_path, job.get("accession", ""),
                                           job.get("mode", ""), job.get("segment", "")):
        return {"ok": True, "cached": True, "path": out_path, "job": job}
    out_path.parent.mkdir(parents=True, exist_ok=True)
    base = out_path.with_suffix("")
    gb = job["gb"]
    mode = job["mode"]
    if mode == "circular":
        strain = job["segment"] or "reference genome"
        lf = circular_label_font(job.get("length", 0))

        def circ_cmd(labels: str) -> list[str]:
            cmd = [
                binary, "circular", "--gbk", gb, "-f", "svg", "-o", str(base),
                "--separate_strands", "--track_type", "middle",
                "--label_font_size", str(lf), "--definition_font_size", "20",
                "--label_line", "under", "--label_protection", "halo",
                "--qualifier_priority", str(qp),
                "--species", job["display"], "--strain", strain,
                "--overwrite",
            ]
            if COLOR_TABLE.exists():
                cmd += ["-t", str(COLOR_TABLE)]
            if DEFAULT_COLORS.exists():
                cmd += ["-d", str(DEFAULT_COLORS)]
            cmd += ["--labels", labels, "--resolve_overlaps"]
            w = gc_window_step(job.get("length", 0))
            if w:
                cmd += ["--window", str(w[0]), "--step", str(w[1])]
            if job.get("length", 0) < SMALL_GENOME_BP:
                cmd += ["--no-gc", "--no-skew"]
            return cmd

        attempts = [
            circ_cmd("out"),
            circ_cmd("both"),
            circ_cmd("none"),
            [binary, "circular", "--gbk", gb, "-f", "svg", "-o", str(base),
             "--labels", "out", "--resolve_overlaps",
             "--qualifier_priority", str(qp),
             "--species", job["display"], "--strain", strain, "--overwrite"],
        ]
    else:
        strain = job["segment"] or "reference genome"
        lf = linear_label_font(job.get("length", 0))

        def lin_cmd(labels: str) -> list[str]:
            cmd = [
                binary, "linear", "--gbk", gb, "-f", "svg", "-o", str(base),
                "--separate_strands", "--scale_style", "ruler",
                "--legend", "left",
                "--label_font_size", str(lf), "--definition_font_size", "20",
                "--label_line", "under", "--label_protection", "halo",
                "--qualifier_priority", str(qp),
                "--record_label", job["display"], "--record_subtitle", strain,
                "--overwrite",
            ]
            if COLOR_TABLE.exists():
                cmd += ["-t", str(COLOR_TABLE)]
            if DEFAULT_COLORS.exists():
                cmd += ["-d", str(DEFAULT_COLORS)]
            if labels:
                cmd += ["--show_labels", labels]
            return cmd

        attempts = [
            lin_cmd("all"),
            lin_cmd("none"),
            [binary, "linear", "--gbk", gb, "-f", "svg", "-o", str(base),
             "--show_labels", "all", "--qualifier_priority", str(qp),
             "--record_label", job["display"], "--record_subtitle", strain,
             "--overwrite"],
            [binary, "linear", "--gbk", gb, "-f", "svg", "-o", str(base), "--overwrite"],
        ]

    last_err = ""
    for cmd in attempts:
        ok, err = run_cmd(cmd, timeout=timeout)
        if ok and svg_ok(out_path):
            title = "%s — %s (%s)" % (job["display"], job["segment"] or "genome", mode)
            if job.get("topology_override"):
                desc = (
                    "%s genome map, drawn as %s by species majority; GenBank LOCUS says %s. "
                    "%s bp, %s CDS. Drawn with gbdraw from GenBank %s."
                    % (job["display"], mode, job["topology"], job.get("length", "?"),
                       job.get("n_cds", "?"), os.path.basename(gb))
                )
            else:
                desc = (
                    "%s genome map, %s topology, %s bp, %s CDS. Drawn with gbdraw from GenBank %s."
                    % (job["display"], mode, job.get("length", "?"),
                       job.get("n_cds", "?"), os.path.basename(gb))
                )
            annotate_svg(out_path, title, desc)
            return {"ok": True, "cached": False, "path": out_path, "job": job}
        last_err = err
    return {"ok": False, "error": last_err, "path": out_path, "job": job}


def panel_desc(segs: list[dict], circular_labels: bool = False) -> str:
    txt = "Combined genome panel: " + ", ".join(
        "%s=%s" % (s["segment"] or "genome", s["accession"]) for s in segs)
    # markers: circular panels get injected segment labels; the style marker
    # invalidates panels drawn with older drawing options
    return txt + (" [circular-labels]" if circular_labels else "") + (" [style=%s]" % STYLE_VERSION)


def add_circular_panel_labels(path: Path, segs: list[dict]) -> None:
    """gbdraw does not render record_label on a circular multi-record canvas.

    Each circle's centre already shows accession / length / GC.  Inject the
    segment name as one extra bold line above the accession so an 8-segment
    nanovirus panel is still readable after export.
    """
    try:
        txt = path.read_text(encoding="utf-8")
    except OSError:
        return
    changed = False
    for seg in segs:
        acc = seg.get("accession") or ""
        if not acc:
            continue
        m = re.search(r'(<text\b[^>]*>)(%s(?:\.[0-9]+)?)(</text>)' % re.escape(acc), txt)
        if not m:
            continue
        open_tag = m.group(1)
        if 'y="-48' in open_tag:
            continue
        tag = re.sub(r'\by="[^"]*"', 'y="-48.0"', open_tag)
        if "font-weight=" in tag:
            tag = re.sub(r'\bfont-weight="[^"]*"', 'font-weight="bold"', tag)
        else:
            tag = tag[:-1] + ' font-weight="bold">'
        label = xml_escape(seg.get("segment") or "genome")
        txt = txt[:m.start()] + tag + label + "</text>" + txt[m.start():]
        changed = True
    if changed:
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(txt, encoding="utf-8")
        os.replace(tmp, path)


def build_panel(job: dict, binary: str, out_root: Path, qp: Path, force: bool) -> dict:
    out_path = out_root / job["rel_svg"]
    segs = [s for s in job["segments"] if s.get("status") in ("ok", "cached", "pending")]
    if len(segs) < 2:
        return {"ok": False, "error": "fewer than 2 usable segments", "path": out_path, "job": job}
    if len(segs) != len(job["segments"]):
        return {"ok": False, "error": "one or more segments failed; panel skipped",
                "path": out_path, "job": job}
    circ = job["topology"] == "circular"
    if not force and svg_ok(out_path):
        try:
            head = out_path.read_text(encoding="utf-8", errors="replace")[:12000]
            expected = panel_desc(segs, circular_labels=circ)
            if expected in head and STYLE_MARK in head:
                return {"ok": True, "cached": True, "path": out_path, "job": job}
        except OSError:
            pass
    out_path.parent.mkdir(parents=True, exist_ok=True)
    base = out_path.with_suffix("")

    tmpdir = tempfile.mkdtemp(prefix="gbdraw_panel_")
    table = Path(tmpdir) / "records.tsv"
    try:
        n = len(segs)
        if circ:
            cols = 2 if n >= 4 else n
        else:
            cols = 1
        with table.open("w", encoding="utf-8", newline="") as fh:
            w = csv.writer(fh, delimiter="\t", lineterminator="\n")
            w.writerow(["gbk", "record_label", "record_subtitle", "row", "column", "topology"])
            for i, s in enumerate(segs):
                # panel jobs carry the source .gb path on each segment entry as _gb
                gbp = s.get("_gb", "")
                w.writerow([os.path.abspath(gbp), s["segment"] or "genome", s["accession"],
                            i // cols + 1, i % cols + 1,
                            s.get("mode") or s["topology"]])
        max_len = max((s.get("length") or 0) for s in segs)
        small = max_len < SMALL_GENOME_BP
        title = "%s — %d segments" % (job["display"], n)
        if circ:
            cmd = [
                binary, "circular", "--records_table", str(table),
                "-f", "svg", "-o", str(base),
                "--multi_record_canvas", "--multi_record_size_mode", "equal",
                "--separate_strands", "--track_type", "middle",
                "--labels", "out", "--resolve_overlaps",
                "--label_font_size", "14", "--definition_font_size", "20",
                "--label_line", "under", "--label_protection", "halo",
                "--plot_title", title, "--plot_title_position", "top",
                "--plot_title_font_size", "28",
                "--qualifier_priority", str(qp), "--overwrite",
            ]
            if COLOR_TABLE.exists():
                cmd += ["-t", str(COLOR_TABLE)]
            if DEFAULT_COLORS.exists():
                cmd += ["-d", str(DEFAULT_COLORS)]
            w = gc_window_step(max_len)
            if w:
                cmd += ["--window", str(w[0]), "--step", str(w[1])]
            if small:
                cmd += ["--no-gc", "--no-skew"]
            attempts = [
                cmd,
                [c for c in cmd if c not in ("--labels", "out", "--resolve_overlaps")] + ["--labels", "none"],
                [binary, "circular", "--records_table", str(table),
                 "-f", "svg", "-o", str(base),
                 "--multi_record_canvas", "--labels", "out",
                 "--qualifier_priority", str(qp), "--overwrite"],
            ]
        else:
            cmd = [
                binary, "linear", "--records_table", str(table),
                "-f", "svg", "-o", str(base),
                "--separate_strands", "--show_labels", "all",
                "--scale_style", "ruler", "--legend", "left",
                "--label_font_size", "20", "--definition_font_size", "20",
                "--label_line", "under", "--label_protection", "halo",
                "--plot_title", title, "--plot_title_position", "top",
                "--plot_title_font_size", "28",
                "--qualifier_priority", str(qp), "--overwrite",
            ]
            if COLOR_TABLE.exists():
                cmd += ["-t", str(COLOR_TABLE)]
            if DEFAULT_COLORS.exists():
                cmd += ["-d", str(DEFAULT_COLORS)]
            attempts = [
                cmd,
                [c for c in cmd if c not in ("--show_labels", "all")] + ["--show_labels", "none"],
                [binary, "linear", "--records_table", str(table),
                 "-f", "svg", "-o", str(base),
                 "--show_labels", "all", "--qualifier_priority", str(qp), "--overwrite"],
            ]
        last_err = ""
        for c in attempts:
            ok, err = run_cmd(c, timeout=300)
            if ok and svg_ok(out_path):
                if circ:
                    add_circular_panel_labels(out_path, segs)
                title = "%s — %d segments (%s)" % (job["display"], len(segs), job["topology"])
                annotate_svg(out_path, title, panel_desc(segs, circular_labels=circ))
                return {"ok": True, "cached": False, "path": out_path, "job": job}
            last_err = err
        return {"ok": False, "error": last_err, "path": out_path, "job": job}
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


# ─────────────────────────────────────────────────────────────────────
# main
# ─────────────────────────────────────────────────────────────────────

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--annotations", type=Path, default=DEFAULT_ANN,
                    help="data/data/genome_annotations/ root (default: %(default)s)")
    ap.add_argument("--info", type=Path, default=DEFAULT_INFO,
                    help="Plant_Virus_Ref.Info.tsv (default: %(default)s)")
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT,
                    help="output root (default: %(default)s)")
    ap.add_argument("--virus-index", type=Path, default=DEFAULT_INDEX,
                    help="virus_pages/index.json for slug resolution")
    ap.add_argument("--virus-aliases", type=Path, default=DEFAULT_ALIASES,
                    help="virus_pages/aliases.json for slug resolution")
    ap.add_argument("--gbdraw", default="gbdraw", help="gbdraw executable (default: PATH)")
    ap.add_argument("--jobs", type=int, default=min(8, (os.cpu_count() or 4)),
                    help="parallel gbdraw processes (default: %(default)s)")
    ap.add_argument("--limit", type=int, default=0, help="only the first N species dirs")
    ap.add_argument("--only", default="", help="comma-separated species-name substrings")
    ap.add_argument("--force", action="store_true", help="redraw existing SVGs")
    ap.add_argument("--no-panels", action="store_true", help="skip combined segment panels")
    ap.add_argument("--dry-run", action="store_true", help="plan only, do not call gbdraw")
    ap.add_argument("--timeout", type=int, default=180, help="per-map timeout seconds")
    args = ap.parse_args(argv)

    ann: Path = args.annotations.resolve()
    out_root: Path = args.out.resolve()
    if not ann.is_dir():
        print("ERROR: annotations directory not found: %s" % ann, file=sys.stderr)
        return 2
    binary = shutil.which(args.gbdraw) or args.gbdraw
    if not args.dry_run and not Path(binary).exists() and not shutil.which(binary):
        print("ERROR: gbdraw executable not found: %s" % args.gbdraw, file=sys.stderr)
        return 2
    qp = QUALIFIER_PRIORITY
    if not qp.exists():
        print("ERROR: qualifier priority file missing: %s" % qp, file=sys.stderr)
        return 2

    info = load_info(args.info)
    resolver = SlugResolver(args.virus_index, args.virus_aliases)
    print("Loaded metadata rows: %d; annotations: %s" % (len(info), ann))

    wanted = [s.strip().lower() for s in args.only.split(",") if s.strip()]
    dirs = []
    for p in sorted(ann.iterdir(), key=lambda x: natural_key(x.name)):
        if not p.is_dir():
            continue
        if wanted and not any(w in p.name.lower() for w in wanted):
            continue
        dirs.append(p)
    if args.limit:
        dirs = dirs[:args.limit]
    print("Species directories selected: %d" % len(dirs))

    # parse all records
    t0 = time.time()
    species_recs: list[tuple[str, list[Record]]] = []
    for p in dirs:
        recs = []
        for gb in sorted(p.glob("*.gb")):
            r = parse_genbank(gb, info)
            if r:
                recs.append(r)
        if recs:
            species_recs.append((p.name, recs))
        else:
            print("WARN: no parsable .gb in %s" % p)
    print("Parsed %d species, %d GenBank records in %.1fs"
          % (len(species_recs), sum(len(r) for _, r in species_recs), time.time() - t0))

    # slug species dirs (collision-safe)
    slug_map: dict[str, str] = {}
    used: set[str] = set()
    for name, _ in species_recs:
        s = slugify(name)
        base = s
        i = 2
        while s in used:
            s = "%s-%d" % (base, i)
            i += 1
        used.add(s)
        slug_map[name] = s

    # plan
    plan = []
    all_jobs: list[dict] = []
    for name, recs in species_recs:
        slug = slug_map[name]
        vp = resolver.resolve(name)
        item = plan_species(name, recs, info, slug, vp)
        # attach source gb path to segment entries for panel jobs
        seg_jobs = [j for j in item["jobs"] if j["kind"] == "single"]
        for seg, job in zip(item["entry"]["segments"], seg_jobs):
            seg["_gb"] = job["gb"]
        plan.append(item["entry"])
        all_jobs.extend(item["jobs"])

    singles = [j for j in all_jobs if j["kind"] == "single"]
    panels = [] if args.no_panels else [j for j in all_jobs if j["kind"] == "panel"]
    if args.no_panels:
        for e in plan:
            e["panel"] = None
    n_circ = sum(1 for j in singles if j["mode"] == "circular")
    n_lin = len(singles) - n_circ
    print("Plan: %d maps (%d circular / %d linear), %d panels, %d segmented species"
          % (len(singles), n_circ, n_lin, len(panels), sum(1 for e in plan if e["segmented"])))
    if args.dry_run:
        for e in plan[:20]:
            print("  - %-50s %-10s %d segments" % (e["name"][:50], e["topology"], len(e["segments"])))
        return 0

    # ensure output & write qualifier table reference
    out_root.mkdir(parents=True, exist_ok=True)
    print("gbdraw: %s (%s)" % (binary, gbdraw_version(binary)))

    # run singles
    results: dict[str, dict] = {}
    t0 = time.time()
    done = 0
    errors = 0
    with ThreadPoolExecutor(max_workers=max(1, args.jobs)) as pool:
        futs = {
            pool.submit(build_single, j, binary, out_root, qp, args.force, args.timeout): j
            for j in singles
        }
        for fut in as_completed(futs):
            j = futs[fut]
            try:
                res = fut.result()
            except Exception as e:  # noqa: BLE001 - surface per-map failures, keep going
                res = {"ok": False, "error": "exception: %r" % e, "job": j}
            results[j["rel_svg"]] = res
            done += 1
            if not res.get("ok"):
                errors += 1
                print("ERROR %s: %s" % (j["rel_svg"], res.get("error", "")[:300]))
            if done % 100 == 0 or done == len(singles):
                print("  singles %d/%d (%.1f%%) errors=%d elapsed=%.0fs"
                      % (done, len(singles), 100.0 * done / max(1, len(singles)), errors, time.time() - t0))

    # update segment status
    for e in plan:
        for s in e["segments"]:
            res = results.get(s["svg"])
            if res and res.get("ok"):
                s["status"] = "cached" if res.get("cached") else "ok"
            else:
                s["status"] = "error"
                if res and res.get("error"):
                    s["error"] = res["error"][:500]
        e["status"] = "ok" if all(s["status"] in ("ok", "cached") for s in e["segments"]) else "partial"

    # run panels
    panel_results: dict[str, dict] = {}
    if panels:
        print("Panel jobs: %d" % len(panels))
        t0 = time.time()
        done = 0
        perr = 0
        with ThreadPoolExecutor(max_workers=max(1, min(args.jobs, 4))) as pool:
            futs = {
                pool.submit(build_panel, j, binary, out_root, qp, args.force): j
                for j in panels
            }
            for fut in as_completed(futs):
                j = futs[fut]
                try:
                    res = fut.result()
                except Exception as e:  # noqa: BLE001
                    res = {"ok": False, "error": "exception: %r" % e, "job": j}
                panel_results[j["rel_svg"]] = res
                done += 1
                if not res.get("ok"):
                    perr += 1
                    print("ERROR panel %s: %s" % (j["rel_svg"], res.get("error", "")[:300]))
                if done % 50 == 0 or done == len(panels):
                    print("  panels %d/%d errors=%d elapsed=%.0fs"
                          % (done, len(panels), perr, time.time() - t0))
        for e in plan:
            if e.get("panel"):
                res = panel_results.get(e["panel"])
                if not res or not res.get("ok"):
                    e["panel_error"] = (res or {}).get("error", "not built")[:500]
                    e["panel"] = None

    # final counts; drop the private _gb path so it never reaches the public manifest
    for e in plan:
        for s in e["segments"]:
            s.pop("_gb", None)
    maps_ok = sum(1 for e in plan for s in e["segments"] if s["status"] in ("ok", "cached"))
    maps_err = sum(1 for e in plan for s in e["segments"] if s["status"] == "error")
    panel_ok = sum(1 for e in plan if e.get("panel"))
    counts = {
        "species": len(plan),
        "species_ok": sum(1 for e in plan if e["status"] == "ok"),
        "species_partial": sum(1 for e in plan if e["status"] == "partial"),
        "maps": len(singles),
        "maps_ok": maps_ok,
        "maps_error": maps_err,
        "circular": n_circ,
        "linear": n_lin,
        "segmented_species": sum(1 for e in plan if e["segmented"]),
        "panels": panel_ok,
        "panels_requested": len(panels),
        "topology_conflicts": sum(1 for e in plan if e["topology_conflict"]),
        "topology_metadata_mismatches": sum(
            1 for e in plan for s in e["segments"] if s.get("topology_match") is False),
        "topology_overrides": sum(
            1 for e in plan for s in e["segments"] if s.get("topology_override")),
    }

    catalog_path = out_root / "catalog.tsv"
    with catalog_path.open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, delimiter="\t", lineterminator="\n")
        w.writerow(["species", "display", "species_slug", "virus_page", "family", "genus",
                    "segmented", "segment", "segment_slug", "accession", "gb_file",
                    "topology", "topology_override", "metadata_topology", "topology_match", "mode",
                    "length_bp", "cds", "complete", "refseq", "category", "n_records",
                    "status", "svg", "panel"])
        for e in plan:
            for s in e["segments"]:
                w.writerow([e["name"], e["display"], e["slug"], e["virus_page"] or "",
                            e["family"], e["genus"], int(e["segmented"]),
                            s["segment"], s["segment_slug"], s["accession"], s.get("gb_file", ""),
                            s["topology"], int(s.get("topology_override", False)),
                            s.get("metadata_topology", ""),
                            ("" if s.get("topology_match") is None else int(s["topology_match"])),
                            s["mode"], s["length"], s["n_cds"], int(s["complete"]),
                            int(s["refseq"]), s["category"], s["n_records"], s["status"],
                            s["svg"], e.get("panel") or ""])

    index = {
        "schema": SCHEMA,
        "style": STYLE_VERSION,
        "generated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "gbdraw": gbdraw_version(binary),
        "rules": {
            "mode": "LOCUS topology of the selected record; complete components of one virus are "
                    "unified to the species majority topology and marked topology_override",
            "representative": "category rank > has CDS > topology match > RefSeq > CDS count > length",
            "segmented": "one SVG per Segment_std; RefSeq set preferred; panel only if all segments share topology",
            "small_genome_bp": SMALL_GENOME_BP,
            "style": STYLE_VERSION,
        },
        "counts": counts,
        "species": {e["slug"]: e for e in plan},
    }
    atomic_write(out_root / "index.json", json.dumps(index, ensure_ascii=False, indent=1))
    species_dir = out_root / "species"
    for e in plan:
        slim = json.dumps(species_manifest(e), ensure_ascii=False, separators=(",", ":"))
        atomic_write(species_dir / (e["slug"] + ".json"), slim)
        # virus-page slug is an alias of the species slug for all but a handful
        # of entries; write it too so profile pages can look up by either.
        if e.get("virus_page") and e["virus_page"] != e["slug"]:
            atomic_write(species_dir / (e["virus_page"] + ".json"), slim)
    # Every other virus-page slug gets an explicit empty manifest, so a profile
    # page never has to download the full index to learn that it has no map.
    have = {e["slug"] for e in plan} | {e["virus_page"] for e in plan if e.get("virus_page")}
    empty = json.dumps({"schema": SCHEMA, "segments": []}, ensure_ascii=False, separators=(",", ":"))
    n_empty = 0
    for slug in resolver.by_slug:
        if slug not in have:
            atomic_write(species_dir / (slug + ".json"), empty)
            n_empty += 1
    meta = {k: index[k] for k in ("schema", "style", "generated", "gbdraw", "rules", "counts")}
    meta["errors"] = [
        {"svg": s["svg"], "species": e["name"], "segment": s["segment"], "error": s.get("error", "")}
        for e in plan for s in e["segments"] if s["status"] == "error"
    ][:200]
    atomic_write(out_root / "meta.json", json.dumps(meta, ensure_ascii=False, indent=1))

    print("Wrote %s" % (out_root / "index.json"))
    print("Wrote %s (%d species manifests, %d empty)" % (species_dir, len(plan), n_empty))
    print("Wrote %s" % catalog_path)
    print("Counts: %s" % json.dumps(counts, ensure_ascii=False))
    return 0 if maps_err == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
