# -*- coding: utf-8 -*-
"""Build the single assertion table behind the four-axis Relations Explorer.

Why this exists
---------------
The site already had three different projections of the same relations layer:
the virus-card table in /vector/, the triplet network in /network/#tvh, and the
static vector/host entity pages.  Each projection aggregated the data in its own
way, so the same edge could carry different denominators and the
(virus, vector, transmission) pairing was lost in the card-level table.

This builder emits one row per evidence-bearing assertion:

    (virus, vector, host, persistence, mechanism, route, source, DOI)

Four entry points (virus / vector / transmission / host) are then only
GROUP BY choices over this table.  Table, network, Sankey and matrix views are
projections of the same filtered rows, which keeps every count comparable.

Sources
-------
VH        curated virus-vector-host triplets (src/tools/plant_insect/virus_vector_merged.json)
WUR       virus-level literature scrape (same file, card["wur"])
LITAUDIT  audited vector-transmission claims (data/site/litmin_supplement_vector.json)
LIT       legacy AI-mined edges (card["lit"]); marked experimental in the UI

Transmission is deliberately split into three orthogonal layers:
  persistence  non-persistent / semi-persistent / persistent
  mechanism    non-circulative / circulative / non-propagative / propagative
  route        seed / sap / vegetative / soil / water / pollen / graft / dodder
"""
from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import json
import os
import re
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3].parent.parent
sys.path.insert(0, str(ROOT / "src/tools/plant_insect"))

from query_api import (  # noqa: E402
    QueryEngine,
    TX_MECHANISM,
    TX_PERSISTENCE,
    TX_ROUTE,
    classification_labels,
    norm_text,
)

MERGED = ROOT / "src/tools/plant_insect" / "virus_vector_merged.json"
HOST_TREE = ROOT / "data" / "site" / "host_tree.json"
HOST_BRIDGE = ROOT / "data" / "site" / "host_analysis" / "host_name_bridge.tsv"
ALIASES = ROOT / "data" / "site" / "virus_aliases.json"
LITAUDIT = ROOT / "data" / "site" / "litmin_supplement_vector.json"
OUT = ROOT / "src/web/site" / "relations" / "data" / "relations_assertions.json"

PERSISTENCE = [x[0] for x in TX_PERSISTENCE]
MECHANISM = [x[0] for x in TX_MECHANISM]
ROUTE = [x[0] for x in TX_ROUTE]

VECTOR_STOP = re.compile(
    r"^(?:na|n/?a|unknown|unidentified|none|no vector|not reported|"
    r"not known|no known vector|vector unknown|"
    r"insects?|arthropods?|animals?|mammals?|birds?|bats?|homo sapiens)$",
    re.I,
)
# Obvious non-vector values that are not single-word stop labels.  "Tomato"
# and "cloves" come from extraction errors ("transmission by Tomato", "through
# cloves"); bats and Agrobacterium are not plant-virus vectors.
VECTOR_NONVECTOR = re.compile(
    r"\b(?:tomato|cloves?|bats?|mammals?|animals?|horses?|donkeys?|pigs?|"
    r"cattle|goats?|sheep|birds?|honey ?bees?|agrobacterium|escherichia|"
    r"insect vector cells?|wild animals?)\b",
    re.I,
)
# Common names that would otherwise be swallowed by a shorter genus seed
# ("Thrips" matches the word "thrips" inside "western flower thrips").
VECTOR_COMMON_NAMES = {
    "western flower thrips": "Frankliniella occidentalis",
    "eastern flower thrips": "Frankliniella tritici",
    "onion thrips": "Thrips tabaci",
    "melon thrips": "Thrips palmi",
    "green peach aphid": "Myzus persicae",
    "cotton aphid": "Aphis gossypii",
    "pea aphid": "Acyrthosiphon pisum",
    "bird cherry oat aphid": "Rhopalosiphum padi",
    "sweetpotato whitefly": "Bemisia tabaci",
    "sweet potato whitefly": "Bemisia tabaci",
    "greenhouse whitefly": "Trialeurodes vaporariorum",
    "silverleaf whitefly": "Bemisia tabaci",
}
HOST_STOP = re.compile(
    r"^(?:na|n/?a|unknown|unidentified|none|no host|not reported|not known|"
    r"multiple species|various|several|host species|plant species|"
    r"different host|host plants?|plants?)$",
    re.I,
)
# "tomato and pepper" is one extraction string covering two hosts; do not
# collapse it onto Capsicum annuum (the bridge happens to map it there).
HOST_MULTI = re.compile(r"\b(?:and|or)\b|[,;&+]", re.I)


def host_rank(name: str) -> str:
    name = (name or "").strip()
    if not name:
        return ""
    if re.search(r"\b(?:and|or)\b|[,;&+]", name, re.I):
        return "multi"
    tokens = name.split()
    if name.endswith(("aceae", "idae")):
        return "family"
    if len(tokens) == 1:
        return "genus/common"
    return "species"
DOI_RE = re.compile(r"10\.\d{4,9}/[-._;()/:A-Z0-9]+", re.I)
YEAR_RE = re.compile(r"\b(19|20)\d{2}\b")

# Curated definitions for the mode hub pages and the explorer legend.  Kept
# deliberately short: these are working definitions for the normalised labels,
# not replacements for the primary literature.
MODE_DEFS = {
    "Non-persistent": {
        "layer": "Persistence",
        "en": "Virus is retained at the stylet/food canal for seconds to minutes; infectivity is lost after moulting. Typically acquired and transmitted within minutes.",
        "zh": "病毒仅附着于口针/前肠，保留数秒至数分钟；媒介蜕皮后失去传染性。通常取食数分钟即可获毒并传毒。",
    },
    "Semi-persistent": {
        "layer": "Persistence",
        "en": "Virus is retained in the stylet/food canal for hours to days without a latent period, and is lost after moulting; no evidence of circulation or replication.",
        "zh": "病毒保留在口针/前肠数小时至数天，无潜伏期，媒介蜕皮后失去传染性；无循环或复制证据。",
    },
    "Persistent": {
        "layer": "Persistence",
        "en": "Virus enters the vector body, usually requires a latent period, and is retained for days to life. Persistence is further qualified by the mechanism layer (circulative / propagative).",
        "zh": "病毒进入媒介体内，通常需要潜伏期，可保留数天至终生。持久性需结合机制层（循环/增殖）理解。",
    },
    "Non-circulative": {
        "layer": "Mechanism",
        "en": "Virus does not cross the gut barrier; it remains associated with the mouthparts or foregut. Non-persistent and semi-persistent modes are usually non-circulative.",
        "zh": "病毒不穿过肠屏障，局限于口器或前肠。非持久性和半持久性通常属于非循环型。",
    },
    "Circulative": {
        "layer": "Mechanism",
        "en": "Virus crosses the gut barrier into the haemolymph and reaches the salivary glands; transmission requires a latent period.",
        "zh": "病毒穿过肠屏障进入血淋巴并到达唾液腺；传毒需要潜伏期。",
    },
    "Non-propagative": {
        "layer": "Mechanism",
        "en": "Virus circulates in the vector but does not replicate there; the vector is a carrier, not a host.",
        "zh": "病毒在媒介体内循环但不复制；媒介只是携带者，不是病毒宿主。",
    },
    "Propagative": {
        "layer": "Mechanism",
        "en": "Virus replicates in the vector in addition to circulating; the vector is also a biological host.",
        "zh": "病毒除循环外还在媒介体内复制；媒介同时是病毒的生物宿主。",
    },
    "Seed-borne": {
        "layer": "Route",
        "en": "Virus is transmitted through seed, either on the seed surface or within the embryo.",
        "zh": "病毒通过种子传播，可附着于种皮或存在于胚内。",
    },
    "Sap-transmissible": {
        "layer": "Route",
        "en": "Virus is transmitted by mechanical sap inoculation; this does not exclude vector transmission.",
        "zh": "病毒可通过机械汁液接种传播；这不排除该病毒同时存在媒介传播。",
    },
    "Vegetative propagation": {
        "layer": "Route",
        "en": "Virus is transmitted through vegetative propagation material (tubers, bulbs, cuttings). Grafting has its own label.",
        "zh": "病毒通过无性繁殖材料传播（块茎、鳞茎、插条等）；嫁接另有独立标签。",
    },
    "Soil-borne": {
        "layer": "Route",
        "en": "Virus is transmitted through soil, often by soil-inhabiting fungi or nematodes, or by root contact.",
        "zh": "病毒通过土壤传播，常由土壤真菌、线虫或根系接触介导。",
    },
    "Water-borne": {
        "layer": "Route",
        "en": "Virus is transmitted through water or irrigation, without a biological vector.",
        "zh": "病毒通过水体或灌溉水传播，不依赖生物媒介。",
    },
    "Pollen": {
        "layer": "Route",
        "en": "Virus is transmitted through pollen.",
        "zh": "病毒通过花粉传播。",
    },
    "Graft": {
        "layer": "Route",
        "en": "Virus is transmitted through grafting or other direct tissue union.",
        "zh": "病毒通过嫁接或其他组织愈合方式传播。",
    },
    "Dodder": {
        "layer": "Route",
        "en": "Virus is transmitted by the parasitic plant dodder (Cuscuta spp.).",
        "zh": "病毒通过寄生植物菟丝子（Cuscuta spp.）传播。",
    },
}


def _sha256_file(path: Path) -> str:
    if not path or not path.exists():
        return ""
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _git_commit() -> str:
    try:
        out = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=str(ROOT), capture_output=True, text=True, timeout=5,
        )
        return out.stdout.strip() if out.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def _valid_vector(value: str) -> bool:
    value = (value or "").strip()
    return bool(value) and not VECTOR_STOP.match(value) and not VECTOR_NONVECTOR.search(value)


def _valid_host(value: str) -> bool:
    value = (value or "").strip()
    return bool(value) and not HOST_STOP.match(value)


def _norm_doi(value: str) -> str:
    value = (value or "").strip()
    if not value:
        return ""
    match = DOI_RE.search(value)
    if not match:
        return ""
    doi = match.group(0).rstrip(".,;)]}").lower()
    return doi


def _dois(*values):
    out = []
    for value in values:
        if isinstance(value, (list, tuple, set)):
            for item in value:
                doi = _norm_doi(item)
                if doi and doi not in out:
                    out.append(doi)
        else:
            doi = _norm_doi(value)
            if doi and doi not in out:
                out.append(doi)
    return out


def _split_modes(labels):
    labels = list(labels or [])
    return (
        next((x for x in PERSISTENCE if x in labels), ""),
        [x for x in MECHANISM if x in labels],
        [x for x in ROUTE if x in labels],
    )


def _year(value: str) -> str:
    match = YEAR_RE.search(value or "")
    return match.group(0) if match else ""


def _load_host_tree():
    """name -> {group, category, family}; names are matched case-insensitively."""
    if not HOST_TREE.exists():
        return {}
    doc = json.loads(HOST_TREE.read_text(encoding="utf-8"))
    meta = {}

    def walk(node, group="", category="", family=""):
        if not isinstance(node, dict):
            return
        name = (node.get("name") or "").strip()
        children = node.get("children") or []
        if node.get("hosts"):
            # Leaf level.  Two shapes exist in host_tree.json:
            #   Cultivated → Food crops → Solanaceae → hosts
            #   Wild / Other → Lamiaceae → hosts   (family directly under group)
            if group and category:
                fam = family or name
            elif group:
                fam = name
            else:
                fam = family or name
            for host in node["hosts"]:
                hname = (host.get("name") or "").strip()
                if hname:
                    meta[hname.lower()] = {
                        "group": group,
                        "category": category,
                        "family": fam,
                    }
            return
        if not group:
            g, c, f = name, "", ""
        elif not category:
            g, c, f = group, name, ""
        else:
            g, c, f = group, category, (family or name)
        for child in children:
            walk(child, g, c, f)

    for group in doc.get("groups") or []:
        walk(group)
    return meta


def _pick_display(variants: Counter) -> str:
    """Choose one spelling for a vector name.

    Case variants are the only real duplicates in the curated layer
    (Bemisia tabaci / bemisia tabaci).  Prefer the capitalised scientific
    spelling, then the most frequent exact form.
    """
    if not variants:
        return ""
    ranked = sorted(
        variants.items(),
        key=lambda kv: (0 if kv[0][:1].isupper() else 1, -kv[1], kv[0]),
    )
    return ranked[0][0]


# Common-name buckets for type-level vector strings in the legacy LIT layer
# (e.g. "Aphids (unspecified)", "Whiteflies (unspecified)").  Family names such
# as Aphididae do not match because the word boundary after "aphid" fails.
VECTOR_TYPE_MAP = [
    ("aphid", re.compile(r"\baphids?\b", re.I)),
    ("whitefly", re.compile(r"\bwhitefl(?:y|ies)\b", re.I)),
    ("mealybug", re.compile(r"\bmealybugs?\b", re.I)),
    ("thrips", re.compile(r"\bthrips\b", re.I)),
    ("leafhopper", re.compile(r"\bleafhoppers?\b", re.I)),
    ("planthopper", re.compile(r"\bplanthoppers?\b", re.I)),
    ("treehopper", re.compile(r"\btreehoppers?\b", re.I)),
    ("spittlebug", re.compile(r"\bspittlebugs?\b", re.I)),
    ("psyllid", re.compile(r"\bpsyllids?\b", re.I)),
    ("mite", re.compile(r"\bmites?\b", re.I)),
    ("nematode", re.compile(r"\bnematodes?\b", re.I)),
    ("beetle", re.compile(r"\bbeetles?\b", re.I)),
    ("fungus", re.compile(r"\bfung(?:us|i)\b", re.I)),
]
LEVEL_RANK = {"species": 0, "genus": 1, "family": 2, "type": 3, "lit": 4}
VECTOR_TYPE_LABELS = {label for label, _ in VECTOR_TYPE_MAP} | {"multiple vector types"}


def vector_rank(name: str) -> str:
    name = (name or "").strip()
    if name in VECTOR_TYPE_LABELS:
        return "type"
    if name.endswith(("idae", "aceae")):
        return "family"
    if len(name.split()) == 1:
        return "genus"
    return "species"


def canonicalize_vectors(rows, vector_meta):
    """Fold LIT/LIT-AUDIT vector variants onto the curated species names.

    Legacy LIT targets are free text: Bemisia tabaci, "whitefly (Bemisia
    tabaci)", "Bemisia tabaci biotype B"…  Without folding, one species becomes
    45 nodes in the vector anchor.  Species seeds come from VH and from
    LIT-AUDIT species-level pairs; generic strings fall back to a small
    type-level vocabulary (aphid / whitefly / thrips / …).
    """
    seeds = {
        name for name, meta in vector_meta.items()
        if (meta or {}).get("level") == "species"
    }
    seeds |= {r["vector"] for r in rows if r["source"] == "VH" and r["vector"]}
    seeds |= {
        r["vector"] for r in rows
        if r["source"] == "LITAUDIT" and r["vector"]
        and (vector_meta.get(r["vector"], {}) or {}).get("level") == "species"
    }
    seed_norms = sorted(
        ((norm_text(name), name) for name in seeds if norm_text(name)),
        key=lambda item: -len(item[0]),
    )

    def canonical(name):
        value = (name or "").strip()
        if not value:
            return ""
        n = norm_text(value)
        for common, target in VECTOR_COMMON_NAMES.items():
            if common in n:
                return target
        for seed_norm, seed in seed_norms:
            if seed_norm and seed_norm in n:
                return seed
        hits = [label for label, pattern in VECTOR_TYPE_MAP if pattern.search(n)]
        if len(hits) == 1:
            return hits[0]
        if len(hits) > 1:
            # "aphid, whitefly, or mealybug vectors" must not become "aphid":
            # that would make a whitefly search return aphid rows.
            return "multiple vector types"
        return value

    aliases = defaultdict(set)
    for row in rows:
        if row["vector"]:
            canon = canonical(row["vector"])
            aliases[canon].add(row["vector"])
            row["vector"] = canon

    # Merge metadata from every surface form onto the canonical name.
    merged = {}
    for name, meta in vector_meta.items():
        canon = canonical(name)
        meta = dict(meta or {})
        meta.setdefault("level", "lit")
        current = merged.get(canon)
        if current is None:
            merged[canon] = meta
            continue
        for key in ("order", "family", "genus"):
            if not current.get(key) and meta.get(key):
                current[key] = meta[key]
        if LEVEL_RANK.get(meta.get("level"), 9) < LEVEL_RANK.get(current.get("level"), 9):
            current["level"] = meta.get("level")
    for name, values in aliases.items():
        meta = merged.setdefault(name, {"order": "", "family": "", "genus": "", "level": "lit"})
        meta["aliases"] = sorted(values)
    type_labels = {label for label, _ in VECTOR_TYPE_MAP} | {"multiple vector types"}
    for name, meta in merged.items():
        if name in type_labels:
            meta["level"] = "type"

    # Remap can create exact duplicates; fold them with the same key add_row used.
    deduped = []
    seen = set()
    for row in rows:
        key = (
            row["source"], row["virus"], row["vector"], row["host"],
            row["persistence"], tuple(row["mechanisms"]), tuple(row["routes"]),
            tuple(row["dois"]), row["vector_label"], row["title"], row["quote"],
        )
        if key in seen:
            continue
        seen.add(key)
        deduped.append(row)
    return deduped, merged


def build(include_lit: bool = True):
    doc = json.loads(MERGED.read_text(encoding="utf-8"))
    cards = doc.get("viruses") or []
    engine = QueryEngine(
        cards,
        host_bridge_path=HOST_BRIDGE,
        alias_path=ALIASES,
        ref_path=ROOT / "data" / "site" / "Plant_Virus_Ref.Info.tsv",
    )
    host_tree = _load_host_tree()

    # Canonical virus names for the LIT-AUDIT layer.  Its pair table carries
    # raw literature names ("Tomato spotted wilt virus", "Cucumber mosaic
    # virus", strain names), while the merged cards use NCBI/ICTV canonical
    # names.  _prepare() already expanded each card into its synonym set; use
    # that to fold LIT-AUDIT names onto the card instead of creating a second
    # virus row for the same species.
    virus_lookup = {}
    for card in engine.cards:
        canon = (card.get("canonical_name") or "").strip()
        if not canon:
            continue
        priority = 0 if "VH" in (card.get("sources") or []) else 1
        surfaces = set(card.get("_vnorm") or [])
        surfaces.update(
            norm_text(x) for x in
            [canon, card.get("ictv_name") or ""] + list(card.get("matched_names") or [])
            if x
        )
        for surface in surfaces:
            if surface and (surface not in virus_lookup or priority < virus_lookup[surface][0]):
                virus_lookup[surface] = (priority, canon)

    # Also resolve raw literature names through the alias index, but only when
    # the alias points to exactly one card (an abbreviation such as "cmv" can
    # mean cauliflower or cucumber mosaic virus and must not be guessed).
    alias_doc = {}
    alias_canon = {}
    if ALIASES.exists():
        alias_doc = json.loads(ALIASES.read_text(encoding="utf-8"))
        canon_names = alias_doc.get("canon") or []
        for key, ids in (alias_doc.get("alias") or {}).items():
            ids = ids if isinstance(ids, list) else [ids]
            targets = set()
            for idx in ids:
                if isinstance(idx, int) and 0 <= idx < len(canon_names):
                    resolved = virus_lookup.get(norm_text(canon_names[idx]))
                    if resolved:
                        targets.add(resolved[1])
            if len(targets) == 1:
                alias_canon[norm_text(key)] = next(iter(targets))

    def canon_virus(value):
        raw = (value or "").strip()
        n = norm_text(raw)
        if n in virus_lookup:
            return virus_lookup[n][1]
        if n in alias_canon:
            return alias_canon[n]
        return raw

    litaudit_aliases = defaultdict(set)

    # ── 1. collect names and metadata ─────────────────────────────────────
    vector_variants = defaultdict(Counter)
    vector_meta = {}
    host_aliases = defaultdict(set)
    virus_meta = {}
    rows = []
    seen = set()

    def canon_vector(value):
        raw = (value or "").strip()
        if not _valid_vector(raw):
            return ""
        key = norm_text(raw)
        vector_variants[key][raw] += 1
        return _pick_display(vector_variants[key])

    def canon_host(value):
        raw = (value or "").strip()
        if not _valid_host(raw):
            return ""
        if HOST_MULTI.search(raw):
            # Do not attribute a two-host extraction string to one species.
            host_aliases[raw].add(raw)
            return raw
        canonical = engine.canon_host(raw) or raw
        host_aliases[canonical].add(raw)
        return canonical

    def remember_vector_meta(name, rel=None, level=""):
        if not name:
            return
        meta = vector_meta.setdefault(
            name, {"order": "", "family": "", "genus": "", "level": level}
        )
        if level and not meta.get("level"):
            meta["level"] = level
        if rel:
            for key in ("vector_order", "vector_family", "vector_genus"):
                value = (rel.get(key) or "").strip()
                if value and not meta.get(key.split("_", 1)[1]):
                    meta[key.split("_", 1)[1]] = value

    def add_row(**row):
        row.setdefault("persistence", "")
        row.setdefault("mechanisms", [])
        row.setdefault("routes", [])
        row.setdefault("dois", [])
        row.setdefault("statuses", [])
        row.setdefault("vector_label", "")
        row.setdefault("title", "")
        row.setdefault("year", "")
        row.setdefault("quote", "")
        row.setdefault("scope", "")
        row.setdefault("claim_kind", "edge")
        row.setdefault("refs", [])
        row["mechanisms"] = sorted(set(row["mechanisms"]), key=MECHANISM.index)
        row["routes"] = sorted(set(row["routes"]), key=ROUTE.index)
        row["dois"] = sorted(set(row["dois"]))
        row["statuses"] = sorted(set(x for x in row["statuses"] if x))
        key = (
            row["source"], row["virus"], row["vector"], row["host"],
            row["persistence"], tuple(row["mechanisms"]), tuple(row["routes"]),
            tuple(row["dois"]), row["vector_label"], row["title"], row["quote"],
        )
        if key in seen:
            return
        seen.add(key)
        rows.append(row)

    # ── 2. VH curated triplets ───────────────────────────────────────────
    for card in cards:
        virus = (card.get("canonical_name") or "").strip()
        if not virus:
            continue
        virus_meta[virus] = {
            "family": (card.get("family") or "").strip(),
            "genus": (card.get("genus") or "").strip(),
            "ictv": (card.get("ictv_name") or "").strip(),
            "aliases": sorted(set(
                x for x in (card.get("matched_names") or []) if x and x != virus
            )),
        }
        for rel in card.get("relationships") or []:
            vector = canon_vector(rel.get("vector"))
            host = canon_host(rel.get("host"))
            remember_vector_meta(vector, rel, vector_rank(vector))
            labels = classification_labels(
                [rel.get("transmission_mode") or "", rel.get("transmission_category") or ""]
            )
            persistence, mechanisms, routes = _split_modes(labels)
            dois = _dois(rel.get("doi_insect_all"), rel.get("doi_transmission_all"))
            scope = (
                "triplet" if vector and host
                else "virus_vector" if vector
                else "virus_host" if host
                else "virus_only"
            )
            add_row(
                virus=virus,
                vector=vector,
                host=host,
                persistence=persistence,
                mechanisms=mechanisms,
                routes=routes,
                source="VH",
                dois=dois,
                statuses=rel.get("evidence_statuses") or [],
                scope=scope,
            )

    # ── 3. WUR virus-level literature records ────────────────────────────
    for card in cards:
        virus = (card.get("canonical_name") or "").strip()
        wur = card.get("wur") or {}
        if not virus or not wur:
            continue
        refs = wur.get("refs") or []
        labels = classification_labels(
            [wur.get("transmission_notes") or ""] + list(card.get("transmission_routes") or [])
            + [r.get("means") or "" for r in refs]
        )
        persistence, mechanisms, routes = _split_modes(labels)
        dois = _dois([r.get("doi") for r in refs])
        add_row(
            virus=virus,
            vector="",
            host="",
            persistence=persistence,
            mechanisms=mechanisms,
            routes=routes,
            source="WUR",
            dois=dois,
            statuses=["wur_literature"],
            vector_label=(wur.get("vector_label") or "").strip(),
            title=(refs[0].get("title") or "") if refs else "",
            year=_year((refs[0].get("citation") or "")) if refs else "",
            quote=(wur.get("transmission_notes") or "").strip(),
            scope="virus_only",
            claim_kind="virus_level",
            refs=[
                {
                    "title": (ref.get("title") or "").strip(),
                    "doi": _norm_doi(ref.get("doi")),
                    "means": (ref.get("means") or "").strip(),
                    "citation": (ref.get("citation") or "").strip(),
                }
                for ref in refs
            ],
        )

    # ── 4. LIT-AUDIT audited vector claims ───────────────────────────────
    if LITAUDIT.exists():
        audit = json.loads(LITAUDIT.read_text(encoding="utf-8"))
        for pair in (audit.get("pairs") or {}).values():
            raw_virus = (pair.get("virus") or "").strip()
            virus = canon_virus(raw_virus)
            if raw_virus and virus != raw_virus:
                litaudit_aliases[virus].add(raw_virus)
            raw_vector = (pair.get("vector") or "").strip()
            vector = canon_vector(raw_vector)
            if not virus or not vector:
                continue
            remember_vector_meta(vector, None, vector_rank(vector))
            for ev in pair.get("evidence") or []:
                add_row(
                    virus=virus,
                    vector=vector,
                    host="",
                    source="LITAUDIT",
                    dois=_dois(ev.get("doi")),
                    statuses=[ev.get("evidence_status") or "audited"],
                    quote=(ev.get("sentence") or "").strip(),
                    scope="virus_vector",
                )

    # ── 5. legacy LIT AI-mined edges (optional, experimental) ────────────
    if include_lit:
        for card in cards:
            virus = (card.get("canonical_name") or "").strip()
            lit = card.get("lit") or {}
            if not virus:
                continue
            for edge in lit.get("edges") or []:
                relation = (edge.get("relation") or "").strip()
                target = (edge.get("target") or "").strip()
                if relation == "transmitted_by":
                    vector = canon_vector(target)
                    if not vector or vector.lower() in host_tree:
                        continue
                    remember_vector_meta(vector, None, "lit")
                    add_row(
                        virus=virus,
                        vector=vector,
                        host="",
                        source="LIT",
                        dois=_dois(edge.get("doi")),
                        statuses=["ai_mined"],
                        year=(edge.get("year") or "").strip(),
                        quote=(edge.get("evidence") or "").strip(),
                        scope="virus_vector",
                    )
                elif relation == "infects_host":
                    host = canon_host(target)
                    # Legacy LIT hosts include birds, fungi and other non-plant
                    # targets.  Keep them rather than silently dropping plant
                    # targets that are missing from the curated host tree; the
                    # source filter (LIT is hidden by default) is the scope
                    # control, and host_meta marks in-tree resolution.
                    if not host:
                        continue
                    add_row(
                        virus=virus,
                        vector="",
                        host=host,
                        source="LIT",
                        dois=_dois(edge.get("doi")),
                        statuses=["ai_mined"],
                        year=(edge.get("year") or "").strip(),
                        quote=(edge.get("evidence") or "").strip(),
                        scope="virus_host",
                    )

    # ── 6. finalise vector display names and metadata ────────────────────
    # canon_vector returned a display name from the variants seen so far; a
    # later capitalised spelling can change the pick.  Remap at the end so all
    # rows and metadata agree.
    remap = {}
    for key, variants in vector_variants.items():
        remap[key] = _pick_display(variants)
    for row in rows:
        key = norm_text(row["vector"])
        if key in remap:
            row["vector"] = remap[key]
    fixed_meta = {}
    for name, meta in vector_meta.items():
        fixed_meta[remap.get(norm_text(name), name)] = meta
    vector_meta = fixed_meta

    # Fold free-text LIT/LIT-AUDIT variants onto curated species names
    # (Bemisia tabaci / "whitefly (Bemisia tabaci)" / "Bemisia tabaci biotype B")
    # and generic strings onto a small type vocabulary (aphid / whitefly / …).
    rows, vector_meta = canonicalize_vectors(rows, vector_meta)

    # Host metadata for hosts that actually appear in the assertion rows.  The
    # alias collector also sees raw LIT targets that were later dropped by the
    # plant-host filter; keeping those would create thousands of phantom hosts
    # in the payload and search index.
    host_meta = {}
    for canonical in {r["host"] for r in rows if r["host"]}:
        tree = host_tree.get(canonical.lower()) or {}
        host_meta[canonical] = {
            "group": tree.get("group", ""),
            "category": tree.get("category", ""),
            "family": tree.get("family", ""),
            "in_tree": canonical.lower() in host_tree,
            "rank": host_rank(canonical),
            "aliases": sorted(host_aliases.get(canonical, set())),
        }

    # LIT-AUDIT can name viruses that are not in the merged card list; keep a
    # metadata entry so every row is resolvable in the UI (family/genus blank).
    for row in rows:
        virus_meta.setdefault(
            row["virus"],
            {"family": "", "genus": "", "ictv": "", "aliases": []},
        )

    # Abbreviation / synonym index (data/site/virus_aliases.json).  The card's
    # matched_names do not contain abbreviations such as TSWV or CMV; the alias
    # index does, and the Explorer search must accept them.
    if ALIASES.exists():
        alias_doc = alias_doc or json.loads(ALIASES.read_text(encoding="utf-8"))
        canon_names = alias_doc.get("canon") or []
        reverse_aliases = defaultdict(set)
        for key, ids in (alias_doc.get("alias") or {}).items():
            ids = ids if isinstance(ids, list) else [ids]
            for idx in ids:
                if isinstance(idx, int) and 0 <= idx < len(canon_names):
                    reverse_aliases[norm_text(canon_names[idx])].add(key)
        for name, meta in virus_meta.items():
            extra = set()
            for surface in [name, meta.get("ictv") or ""] + list(meta.get("aliases") or []):
                if surface:
                    extra.update(reverse_aliases.get(norm_text(surface), set()))
            # A strain/name-variant card may itself resolve through the alias
            # index to a species card; inherit that species' synonyms so an
            # abbreviation search (TSWV) finds the variant too, without merging
            # the card-level rows.
            target = alias_canon.get(norm_text(name))
            if target and target != name:
                extra.add(target)
                extra.update(reverse_aliases.get(norm_text(target), set()))
            merged_aliases = (
                set(meta.get("aliases") or [])
                | extra
                | litaudit_aliases.get(name, set())
            )
            # Keep the payload bounded; the longest tail is usually strain-level
            # noise, while abbreviations and Chinese names are short.
            meta["aliases"] = sorted(merged_aliases, key=lambda x: (len(x), x))[:60]

    # Keep raw LIT-AUDIT names as searchable aliases even if the alias index
    # is unavailable.
    for name, aliases in litaudit_aliases.items():
        meta = virus_meta.setdefault(
            name, {"family": "", "genus": "", "ictv": "", "aliases": []}
        )
        meta["aliases"] = sorted(
            set(meta.get("aliases") or []) | aliases, key=lambda x: (len(x), x)
        )[:60]

    # Keep only metadata for entities that are actually reachable in the table.
    # This removes cards with no assertion and phantom vector/host strings.
    row_viruses = {r["virus"] for r in rows}
    row_vectors = {r["vector"] for r in rows if r["vector"]}
    virus_meta = {k: v for k, v in virus_meta.items() if k in row_viruses}
    vector_meta = {k: v for k, v in vector_meta.items() if k in row_vectors}
    for name in row_vectors:
        vector_meta.setdefault(
            name,
            {"order": "", "family": "", "genus": "", "level": vector_rank(name)},
        )
    for name in row_viruses:
        virus_meta.setdefault(name, {"family": "", "genus": "", "ictv": "", "aliases": []})

    # ── 7. counts and quality report ─────────────────────────────────────
    source_counts = Counter(r["source"] for r in rows)
    unique = {
        "viruses": len({r["virus"] for r in rows}),
        "vectors": len({r["vector"] for r in rows if r["vector"]}),
        "hosts": len({r["host"] for r in rows if r["host"]}),
        "dois": len({d for r in rows for d in r["dois"]}),
    }
    coverage = {
        "with_vector": sum(1 for r in rows if r["vector"]),
        "with_host": sum(1 for r in rows if r["host"]),
        "with_persistence": sum(1 for r in rows if r["persistence"]),
        "with_mechanism": sum(1 for r in rows if r["mechanisms"]),
        "with_route": sum(1 for r in rows if r["routes"]),
        "with_doi": sum(1 for r in rows if r["dois"]),
    }
    coverage_by_source = {}
    for source in ("VH", "WUR", "LITAUDIT", "LIT"):
        src = [r for r in rows if r["source"] == source]
        coverage_by_source[source] = {
            "rows": len(src),
            "with_vector": sum(1 for r in src if r["vector"]),
            "with_host": sum(1 for r in src if r["host"]),
            "with_persistence": sum(1 for r in src if r["persistence"]),
            "with_mechanism": sum(1 for r in src if r["mechanisms"]),
            "with_route": sum(1 for r in src if r["routes"]),
            "with_doi": sum(1 for r in src if r["dois"]),
        }
    scopes = Counter(r["scope"] for r in rows)
    claim_kinds = Counter(r["claim_kind"] for r in rows)
    inputs = {
        "merged": {"path": str(MERGED.relative_to(ROOT)).replace("\\", "/"), "sha256": _sha256_file(MERGED)},
        "litaudit": {"path": str(LITAUDIT.relative_to(ROOT)).replace("\\", "/"), "sha256": _sha256_file(LITAUDIT)},
        "host_tree": {"path": str(HOST_TREE.relative_to(ROOT)).replace("\\", "/"), "sha256": _sha256_file(HOST_TREE)},
        "virus_aliases": {"path": str(ALIASES.relative_to(ROOT)).replace("\\", "/"), "sha256": _sha256_file(ALIASES)},
        "host_bridge": {"path": str(HOST_BRIDGE.relative_to(ROOT)).replace("\\", "/"), "sha256": _sha256_file(HOST_BRIDGE)},
    }
    meta = {
        "generated": _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat(),
        "data_version": "",
        "source_file": str(MERGED.relative_to(ROOT)).replace("\\", "/"),
        "source_sha256": inputs["merged"]["sha256"],
        "builder_sha256": _sha256_file(Path(__file__).resolve()),
        "git_commit": _git_commit(),
        "inputs": inputs,
        "sources": source_counts,
        "claim_kinds": claim_kinds,
        "unique": unique,
        "rows": len(rows),
        "coverage": coverage,
        "coverage_by_source": coverage_by_source,
        "scopes": scopes,
        "host_in_tree": sum(1 for m in host_meta.values() if m.get("in_tree")),
        "host_unresolved": sum(1 for m in host_meta.values() if not m.get("in_tree")),
        "layers": {
            "persistence": PERSISTENCE,
            "mechanism": MECHANISM,
            "route": ROUTE,
        },
        "definitions": MODE_DEFS,
        "notes": [
            "One row is one evidence record: an edge-level claim (VH / LIT-AUDIT / LIT) or a virus-level WUR literature record.",
            "VH rows are curated records (triplets plus virus-vector pairs without a host); WUR rows are virus-level "
            "literature records (no vector species / host); LITAUDIT rows are audited pair-level claims; LIT rows are "
            "legacy AI-mined edges and are hidden by default in the UI.",
            "A triplet means the virus was recorded in that vector and that host; it does not by itself prove vector-host contact.",
            "Transmission layers are orthogonal: persistence, mechanism and route are stored and displayed separately.",
            "Blank persistence/mechanism/route means not reported in the source, not the negative state.",
            "WUR rows may carry several DOI references; the reference list is attached to the record, not to one claim.",
            "LIT hosts are AI-mined and may include non-plant targets; the default curated source excludes LIT.",
        ],
    }

    return {
        "meta": meta,
        "virus_meta": virus_meta,
        "vector_meta": vector_meta,
        "host_meta": host_meta,
        "rows": rows,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT)
    parser.add_argument("--no-lit", action="store_true", help="exclude legacy AI-mined LIT edges")
    args = parser.parse_args()

    payload = build(include_lit=not args.no_lit)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    # Deterministic version from the payload content (generated timestamp is
    # part of it, so a rebuild gets a new version, but the same input/build
    # reproduces the same rows and counts).
    base = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    digest = hashlib.sha256(base.encode("utf-8")).hexdigest()[:10]
    today = _dt.date.today().strftime("%Y%m%d")
    payload["meta"]["data_version"] = f"pvdb-rel-{today}-{digest}"
    text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    # Atomic replace: a reader never sees a half-written JSON file.
    tmp = args.out.with_suffix(args.out.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, args.out)

    meta = payload["meta"]
    print(f"rows: {meta['rows']:,} -> {args.out}")
    print(f"size: {len(text) / 1e6:.2f} MB")
    print("sources:", dict(meta["sources"]))
    print("unique:", meta["unique"])
    print("coverage:", meta["coverage"])
    print("scopes:", dict(meta["scopes"]))
    print(f"viruses: {len(payload['virus_meta']):,}  vectors: {len(payload['vector_meta']):,}  hosts: {len(payload['host_meta']):,}")


if __name__ == "__main__":
    main()
