# -*- coding: utf-8 -*-
"""Build plant-virus schematics from local data.

Outputs (all under ``data/site/figures/``):

    virion/family/<slug>.svg          81 families
    virion/genus/<slug>.svg           214 genera (genus override or family spec)
    virion/unassigned.svg             taxonomy-unresolved bucket
    transmission/family/<slug>.svg    routes aggregated from vector data
    transmission/unassigned.svg
    distribution/family/<slug>.svg    countries aggregated per family
    distribution/unassigned.svg
    genome_index.json                 species -> inline genome SVG (index mode)
    index.json                        per-species manifest for the gallery

``index.json`` has an entry for every species returned by
``plant_scope.plant_species()``; nothing is dropped.  Species whose taxonomy is
unresolved (559 at the time of writing) point at the explicit ``unassigned``
figures and carry a ``reason``.

CLI::

    python scripts/build_virion_svg.py --all
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import re
import statistics
import sys
import tempfile
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "src/knowledge/outbreak_context"))

import normalize  # noqa: E402
import plant_scope  # noqa: E402
import virion_svg  # noqa: E402

DATA = ROOT / "data" / "site"
FIG = DATA / "figures"
DIRECTORY = DATA / "virus_directory.json"
FULL_INFO = DATA / "Plant_Virus_Full.Info.tsv"
REF_INFO = DATA / "Plant_Virus_Ref.Info.tsv"
VECTOR = ROOT / "src/tools/plant_insect" / "virus_vector_merged.json"
SPECS = ROOT / "data" / "virion_specs.json"

GENERIC_SPEC = {
    "shape": "generic",
    "envelope": None,
    "capsid": "unknown",
    "nm": None,
    "segments": None,
    "genome_kb": None,
    "confidence": "unknown",
    "source": "not curated",
    "note": "morphology not curated",
}

CATEGORY_ROUTE = {
    "aphid": "aphid",
    "whitefly": "whitefly",
    "leafhopper": "leafhopper",
    "planthopper": "planthopper",
    "thrips": "thrips",
    "mite": "mite",
    "beetle": "beetle",
    "weevil": "weevil",
    "mealybug": "mealybug",
    "nematode": "nematode",
    "plasmodiophorida": "plasmodiophorid",
    "olpidiaceae": "fungus",
    "synchytriaceae": "fungus",
    "fungus": "fungus",
    "cuscuta": "dodder",
    "bumblebee": "pollen",
    "grasshopper": "grasshopper",
    "mirid": "mirid",
    "leaf bug": "mirid",
}

MODE_ROUTE = {
    "vegetative propagation": "vegetative",
    "sap transmissible": "sap",
    "seed borne": "seed",
    "soil borne": "soil",
    "water borne": "water",
}

# Fallback when a record has vector names but no vector_categories.  Only broad,
# unambiguous taxon keywords are mapped; anything else is left as unreported.
VECTOR_NAME_ROUTE = (
    ("aphid", "aphid"), ("aphis", "aphid"), ("myzus", "aphid"),
    ("rhopalosiphum", "aphid"), ("sitobion", "aphid"),
    ("brevicoryne", "aphid"), ("macrosiphum", "aphid"),
    ("toxoptera", "aphid"), ("schizaphis", "aphid"),
    ("whitefl", "whitefly"), ("bemisia", "whitefly"),
    ("trialeurodes", "whitefly"), ("aleyrodes", "whitefly"),
    ("leafhopper", "leafhopper"), ("cicadell", "leafhopper"),
    ("nephotettix", "leafhopper"), ("empoasca", "leafhopper"),
    ("circulifer", "leafhopper"), ("psammotettix", "leafhopper"),
    ("planthopper", "planthopper"), ("delphacid", "planthopper"),
    ("nilaparvata", "planthopper"), ("laodelphax", "planthopper"),
    ("sogatella", "planthopper"),
    ("thrips", "thrips"), ("frankliniella", "thrips"),
    ("scirtothrips", "thrips"),
    ("mite", "mite"), ("tetranych", "mite"), ("brevipalpus", "mite"),
    ("aculus", "mite"), ("eriophy", "mite"),
    ("mealybug", "mealybug"), ("pseudococc", "mealybug"),
    ("planococcus", "mealybug"), ("ferrisia", "mealybug"),
    ("nematode", "nematode"), ("xiphinema", "nematode"),
    ("longidorus", "nematode"), ("paratrichodorus", "nematode"),
    ("trichodorus", "nematode"),
    ("beetle", "beetle"), ("weevil", "weevil"),
    ("sitophilus", "weevil"), ("coleopter", "beetle"),
    ("olpidium", "fungus"), ("polymyxa", "plasmodiophorid"),
    ("plasmodiophor", "plasmodiophorid"), ("synchytrium", "fungus"),
    ("fungus", "fungus"),
    ("cuscuta", "dodder"), ("dodder", "dodder"),
    ("bumble", "pollen"), ("bee", "pollen"), ("pollen", "pollen"),
    ("graft", "vegetative"), ("seed", "seed"), ("soil", "soil"),
    ("water", "water"), ("sap", "sap"),
)

ORDER_ROUTE = {
    "thysanoptera": "thrips",
    "trombidiformes": "mite",
    "coleoptera": "beetle",
    "plasmodiophorida": "plasmodiophorid",
    "olpidiales": "fungus",
    "dorylaimida": "nematode",
    "hymenoptera": "pollen",
}


def route_from_vector_name(name: str) -> str:
    low = _clean(name)
    if not low:
        return ""
    for needle, route in VECTOR_NAME_ROUTE:
        if needle in low:
            return route
    return ""

DNA_FAMILIES = {
    "Geminiviridae",
    "Alphasatellitidae",
    "Tolecusatellitidae",
    "Nanoviridae",
    "Metaxyviridae",
}
LMS_FAMILIES = {"Tospoviridae", "Peribunyaviridae"}
S_FAMILIES = {"Sedoreoviridae", "Spinareoviridae"}
DSRNA_FAMILIES = {"Partitiviridae", "Chrysoviridae", "Polymycoviridae"}

# Upper bound on the number of genomic components for a family.  Labels beyond
# the cap are usually satellites, duplicate naming conventions or mislabelled
# accessions and are dropped rather than drawn as extra segments.
FAMILY_SEGMENT_CAP = {
    "Nanoviridae": 8,
    "Alphasatellitidae": 2,
    "Tolecusatellitidae": 1,
    "Geminiviridae": 2,
    "Sedoreoviridae": 12,
    "Spinareoviridae": 12,
    "Partitiviridae": 4,
    "Chrysoviridae": 4,
    "Polymycoviridae": 8,
    "Fimoviridae": 8,
    "Phenuiviridae": 8,
    "Aspiviridae": 4,
    "Benyviridae": 5,
    "Virgaviridae": 4,
    "Bromoviridae": 3,
    "Secoviridae": 3,
    "Mayoviridae": 2,
    "Tospoviridae": 3,
    "Peribunyaviridae": 3,
    "Rhabdoviridae": 3,
    "Kitaviridae": 4,
    "Closteroviridae": 2,
    "Potyviridae": 2,
    "Endornaviridae": 1,
    "Amalgaviridae": 1,
    "Ourmiaviridae": 3,
}


# ---------------------------------------------------------------------------
# I/O helpers
# ---------------------------------------------------------------------------
def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp",
                               dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as fh:
            fh.write(text)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def write_json(path: Path, payload) -> None:
    write_text(path, json.dumps(payload, ensure_ascii=False,
                                separators=(",", ":")) + "\n")


def _generated_at() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ---------------------------------------------------------------------------
# specs
# ---------------------------------------------------------------------------
def load_specs() -> dict:
    payload = json.loads(SPECS.read_text(encoding="utf-8"))
    families = payload.get("families") or {}
    genera = payload.get("genera") or {}
    return {"families": families, "genera": genera}


def spec_for(family: str, genus: str, specs: dict) -> dict:
    base = specs["families"].get(family)
    if not base:
        base = dict(GENERIC_SPEC)
    merged = dict(base)
    override = specs["genera"].get(genus) if genus else None
    if override:
        merged.update(override)
        merged["_genus_override"] = True
    else:
        merged["_genus_override"] = False
    # a genus override that changes shape to concrete but says "varies" must
    # stay non-asserted; confidence is authoritative for rendering.
    if merged.get("shape") not in virion_svg.SHAPES:
        merged["shape"] = "generic"
        merged["confidence"] = "unknown"
    if merged.get("confidence") not in ("established", "varies", "unknown"):
        merged["confidence"] = "unknown"
    return merged


# ---------------------------------------------------------------------------
# Ref.Info genome aggregation
# ---------------------------------------------------------------------------
def _clean(raw: str) -> str:
    return re.sub(r"\s+", " ", (raw or "").strip().lower())


def canon_segment(raw: str, family: str) -> str:
    """Canonical segment label, or "" when the token is not a segment."""
    s = _clean(raw)
    if not s:
        return ""
    s = s.replace("_", " ").replace("–", "-")
    s = re.sub(r"\s*-\s*", "-", s)
    s = re.sub(r"\s+", " ", s)
    if s in {"none", "n/a", "na", "-", "rna", "dna", "defective m",
             "defective s", "tgb", "ac1", "i", "pathogroup i",
             "pathogroup iv", "pathogroup vi", "ra11", "ra22"}:
        return ""
    if "satellite" in s:
        return ""
    if "truncated" in s:
        s = s.replace("truncated", "").strip()

    # satellite components
    if "alphasatellite" in s or "alpha-satellite" in s or s.startswith("dna-alpha"):
        return "DNA-α"
    if ("betasatellite" in s or "dna-beta" in s or "dna beta" in s
            or s.startswith("dna-beta")):
        return "DNA-β"
    if "dna-gamma" in s or s == "dna-gamma":
        return "DNA-γ"
    if s == "bbtv-r":
        return "DNA-R"

    # DNA-A / DNA-B style
    if s in {"a", "a component", "component a", "dna-a", "dna a",
             "dna-a2", "dna a2"}:
        return "" if family in ("Alphasatellitidae", "Tolecusatellitidae") else "DNA-A"
    if s in {"b", "b component", "component b", "dna-b", "dna b",
             "dna-b1", "dna-b2", "dna b2", "dna-b mb2"}:
        return "" if family in ("Alphasatellitidae", "Tolecusatellitidae") else "DNA-B"
    if family == "Geminiviridae" and s in {"dna-1", "dna 1"}:
        return "DNA-A"
    if family == "Geminiviridae" and s in {"dna-2", "dna 2"}:
        return "DNA-B"

    m = re.match(r"^dna[\s-]?([cmnrs])$", s)
    if m:
        return "DNA-" + m.group(1).upper()
    m = re.match(r"^dna[\s-]?u[\s-]?(\d)(?:\.\d+)?\*?$", s)
    if m:
        return "DNA-U" + m.group(1)
    m = re.match(r"^dna[\s-]?c([12])$", s)
    if m:
        return "DNA-C"
    m = re.match(r"^dna[\s-]?r([1-4])$", s)
    if m:
        return "DNA-R"
    m = re.match(r"^dna[\s-]?([1-9])$", s)
    if m:
        if family == "Geminiviridae":
            return {"1": "DNA-A", "2": "DNA-B"}.get(m.group(1), "DNA-" + m.group(1))
        return "DNA-" + m.group(1)

    m = re.match(r"^rna[\s-]?(\d+)([a-z])?$", s)
    if m:
        return "RNA" + str(int(m.group(1)))
    m = re.match(r"^rna[\s-]?([abcd])$", s)
    if m:
        return "RNA-" + m.group(1).upper()
    m = re.match(r"^rna[\s-]?(alpha|beta|gamma|[αβγ])$", s)
    if m:
        g = {"alpha": "α", "beta": "β", "gamma": "γ",
             "α": "α", "β": "β", "γ": "γ"}[m.group(1)]
        return "RNA-" + g
    if s in {"alpha", "beta", "gamma", "α", "β", "γ"}:
        return "RNA-" + {"alpha": "α", "beta": "β", "gamma": "γ"}.get(s, s)
    m = re.match(r"^dsrna[\s-]?(\d+)([a-z])?$", s)
    if m:
        return "dsRNA" + str(int(m.group(1)))
    m = re.match(r"^s[\s-]?(\d{1,2})$", s)
    if m:
        return "S" + str(int(m.group(1)))
    if s in {"l", "m", "s"}:
        if family == "Nanoviridae":
            return "DNA-" + s.upper()
        return s.upper()
    m = re.match(r"^([lms])[\s-]?rna$", s)
    if m:
        return m.group(1).upper()
    m = re.match(r"^rna[\s-]?([lms])$", s)
    if m:
        return m.group(1).upper()
    if s in {"rna-cp", "rna-tgb", "rna-rep"}:
        return ""
    m = re.match(r"^([1-9]|1[0-2])$", s)
    if m:
        n = int(m.group(1))
        if family in DNA_FAMILIES:
            return "DNA-A" if (family == "Geminiviridae" and n == 1) else (
                "DNA-B" if (family == "Geminiviridae" and n == 2)
                else "DNA-" + str(n))
        if family in DSRNA_FAMILIES:
            return "dsRNA" + str(n)
        return "RNA" + str(n)
    return ""


def scheme_of(label: str) -> str:
    if label.startswith("DNA"):
        return "DNA"
    if re.match(r"^RNA\d+$", label):
        return "RNA"
    if label.startswith("RNA-"):
        return "GREEK"
    if re.match(r"^dsRNA\d+$", label):
        return "dsRNA"
    if re.match(r"^S\d+$", label):
        return "S"
    if label in {"L", "M", "S"}:
        return "LMS"
    return "OTHER"


def _preferred_scheme(family: str, present: Counter) -> str:
    if family in DNA_FAMILIES:
        preferred = ["DNA"]
    elif family in LMS_FAMILIES:
        preferred = ["LMS", "RNA"]
    elif family in S_FAMILIES:
        preferred = ["S", "RNA"]
    elif family in DSRNA_FAMILIES:
        preferred = ["dsRNA", "RNA"]
    else:
        preferred = ["RNA", "GREEK", "LMS", "S", "dsRNA", "DNA"]
    for cand in preferred:
        if present.get(cand):
            return cand
    return present.most_common(1)[0][0] if present else "RNA"


def _median_length(rows):
    """Median length from complete records only; None when unavailable."""
    complete = [r for r in rows if r["complete"]]
    if not complete:
        return None
    refseq = [r for r in complete if r["refseq"]]
    pool = refseq or complete
    values = [r["length"] for r in pool if r["length"] and r["length"] > 0]
    if not values:
        return None
    return statistics.median(values)


def build_genomes(scope: dict) -> dict:
    """Return {species: {"segments": [...], "genome_type": str}}."""
    by_species = defaultdict(list)
    match_cache = {}

    def resolve_row(row):
        for col in ("Species_NCBI", "Species_ICTV", "VMR_Species",
                    "Species_Canonical"):
            raw = (row.get(col) or "").strip()
            if not raw:
                continue
            if raw in match_cache:
                hit = match_cache[raw]
            else:
                hit = plant_scope.resolve(raw)
                match_cache[raw] = hit
            if hit:
                return hit
        return ""

    with open(REF_INFO, encoding="utf-8-sig", errors="replace",
              newline="") as fh:
        for row in csv.DictReader(fh, delimiter="\t"):
            name = resolve_row(row)
            if not name:
                continue
            try:
                length = int(float(row.get("Length") or 0))
            except ValueError:
                length = 0
            if length <= 0:
                continue
            fam = scope["species"][name]["family"]
            raw_seg = (row.get("Segment_std") or row.get("Segment") or "").strip()
            cat = (row.get("Category") or "").lower()
            by_species[name].append({
                "family": fam,
                "raw": raw_seg,
                "label": canon_segment(raw_seg, fam),
                "length": length,
                "refseq": (row.get("Sequence_Type") or "").lower() == "refseq",
                "complete": ("complete" in cat and "partial" not in cat),
            })

    out = {}
    for name, rows in by_species.items():
        if not any(row["complete"] for row in rows):
            # Partial fragments cannot define a segment set or a genome size.
            continue
        fam = scope["species"][name]["family"]
        grouped = defaultdict(list)
        for row in rows:
            if row["label"]:
                grouped[row["label"]].append(row)
        present = Counter(scheme_of(label) for label in grouped)
        scheme = _preferred_scheme(fam, present) if grouped else ""
        labels = [label for label in grouped if scheme_of(label) == scheme]
        labels.sort(key=lambda label: _label_sort_key(label))

        # Two naming conventions for the same components (e.g. DNA-R vs DNA1).
        # Keep the named set when it is substantial enough.
        numeric = [l for l in labels if re.match(r"^DNA-?\d+$", l)]
        named = [l for l in labels if not re.match(r"^DNA-?\d+$", l)]
        if numeric and named:
            if fam == "Nanoviridae" and len(named) >= 3:
                labels = named
            elif fam in ("Geminiviridae", "Alphasatellitidae",
                         "Tolecusatellitidae", "Metaxyviridae"):
                labels = named

        labels = labels[:FAMILY_SEGMENT_CAP.get(fam, 14)]

        segments = []
        for label in labels:
            kb = _median_length(grouped[label])
            segments.append({
                "label": label,
                "kb": round(kb / 1000.0, 3) if kb else None,
            })
        if not segments or not any(s["kb"] for s in segments):
            kb = _median_length(rows)
            segments = [{"label": "基因组",
                         "kb": round(kb / 1000.0, 3) if kb else None}]

        total = sum(s["kb"] for s in segments if s["kb"])
        out[name] = {
            "segments": segments,
            "genome_type": scope["species"][name].get("genome") or "unknown",
            "total_kb": round(total, 2),
        }
    return out


def _label_sort_key(label: str):
    m = re.match(r"^(.*?)(\d+)$", label)
    if m:
        return (m.group(1), int(m.group(2)))
    order = {"L": 0, "M": 1, "S": 2}
    if label in order:
        return ("LMS", order[label])
    return (label, 0)


# ---------------------------------------------------------------------------
# transmission aggregation
# ---------------------------------------------------------------------------
def build_transmission(scope: dict) -> dict:
    """Return {species: set(route keys)}."""
    try:
        payload = json.loads(VECTOR.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    routes = defaultdict(set)
    cache = {}
    for rec in payload.get("viruses") or []:
        candidates = [rec.get("ictv_name"), rec.get("canonical_name")]
        candidates.extend(rec.get("matched_names") or [])
        hit = ""
        for cand in candidates:
            cand = (cand or "").strip()
            if not cand:
                continue
            if cand in cache:
                found = cache[cand]
            else:
                found = plant_scope.resolve(cand)
                cache[cand] = found
            if found:
                hit = found
                break
        if not hit:
            continue
        found = set()
        vector_found = False
        for cat in rec.get("vector_categories") or []:
            key = CATEGORY_ROUTE.get(_clean(cat))
            if key:
                found.add(key)
                vector_found = True
        for mode in rec.get("transmission_routes") or []:
            key = MODE_ROUTE.get(_clean(mode))
            if key:
                found.add(key)
        if not vector_found:
            for vector in rec.get("vectors") or []:
                key = route_from_vector_name(vector)
                if key:
                    found.add(key)
        if not vector_found:
            for order in rec.get("vector_orders") or []:
                key = ORDER_ROUTE.get(_clean(order))
                if key:
                    found.add(key)
        routes[hit].update(found)
    return dict(routes)


# ---------------------------------------------------------------------------
# distribution aggregation
# ---------------------------------------------------------------------------
def build_countries(scope: dict) -> dict:
    """Return {family: Counter(iso3 -> records)} from every Full.Info record.

    The old implementation used ``virus_directory.countries_top`` (top five
    countries *per species*), which truncated each family's tail.  The full
    ``Plant_Virus_Full.Info.tsv`` Geo_Location column has every record, so the
    family distribution no longer drops countries ranked 6+ for a species.
    """
    out = defaultdict(Counter)
    if not FULL_INFO.exists():
        return {}
    try:
        rows = csv.DictReader(FULL_INFO.open(encoding="utf-8", errors="replace"),
                              delimiter="\t")
        for rec in rows:
            species = (rec.get("Species_ICTV") or rec.get("Species_NCBI") or "").strip()
            if not species:
                continue
            canonical = plant_scope.resolve(species)
            if not canonical:
                continue
            family = scope["species"].get(canonical, {}).get("family", "")
            iso = (rec.get("Country_ISO3") or "").strip()
            if not iso:
                geo = (rec.get("Geo_Location") or "").strip()
                if not geo and (rec.get("USA") or "").strip():
                    geo = "USA"
                if geo:
                    country = geo.split(":")[0].split(",")[0].strip()
                    iso, _name = normalize.country_from_text(country)
            if iso:
                out[family][iso] += 1
    except OSError:
        return {}
    return dict(out)


# ---------------------------------------------------------------------------
# main build
# ---------------------------------------------------------------------------
def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--all", action="store_true", help="build every figure")
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args(argv)

    scope = plant_scope.load_scope()
    specs = load_specs()
    families = sorted(scope["families"])
    genera = sorted(scope["genera"])
    species_names = sorted(scope["species"])

    missing_spec = sorted(set(families) - set(specs["families"]))
    if missing_spec:
        print("WARNING: families without spec, using generic: %s"
              % ", ".join(missing_spec), file=sys.stderr)

    # ---- family virion figures
    family_svg = {}
    for family in families:
        n = scope["families"][family]
        slug = plant_scope.slugify(family)
        spec = spec_for(family, "", specs)
        subtitle = "%d species in plant scope" % n
        if family == "None":
            subtitle += " · placeholder family value"
        svg = virion_svg.render_virion(
            spec, family if family != "None" else "None (placeholder)",
            subtitle)
        write_text(FIG / "virion" / "family" / (slug + ".svg"), svg)
        family_svg[family] = {
            "slug": slug,
            "path": "virion/family/%s.svg" % slug,
            "confidence": spec.get("confidence", "unknown"),
            "source": spec.get("source", "not curated"),
            "shape": spec.get("shape", "generic"),
        }

    # ---- genus virion figures
    genus_svg = {}
    for key in genera:
        family, genus = key.split("|", 1)
        n = scope["genera"][key]
        slug = plant_scope.slugify(genus)
        spec = spec_for(family, genus, specs)
        subtitle = "%d species · %s" % (n, family)
        if not spec.get("_genus_override"):
            subtitle += " · 科级形态"
        svg = virion_svg.render_virion(spec, genus, subtitle)
        write_text(FIG / "virion" / "genus" / (slug + ".svg"), svg)
        genus_svg[genus] = {
            "family": family,
            "slug": slug,
            "path": "virion/genus/%s.svg" % slug,
            "confidence": spec.get("confidence", "unknown"),
            "genus_override": bool(spec.get("_genus_override")),
        }

    # ---- unassigned figures
    unassigned_names = sorted(scope["missing_taxonomy"])
    unassigned_spec = dict(GENERIC_SPEC)
    unassigned_spec["note"] = "taxonomy unresolved; generic bucket, morphology not curated"
    write_text(FIG / "virion" / "unassigned.svg",
               virion_svg.render_virion(
                   unassigned_spec, "Unassigned (taxonomy missing)",
                   "%d species without family assignment" % len(unassigned_names)))

    # ---- transmission
    routes_by_species = build_transmission(scope)
    family_routes = {}
    for family in families:
        counter = Counter()
        members = [n for n, rec in scope["species"].items()
                   if rec["family"] == family]
        for name in members:
            for route in routes_by_species.get(name, ()):
                counter[route] += 1
        payload = [{"route": key,
                    "label": virion_svg.ROUTE_LABEL.get(key, key),
                    "count": count}
                   for key, count in counter.most_common(10)]
        slug = plant_scope.slugify(family)
        svg = virion_svg.render_transmission(
            payload, "%s · 传播途径" % family)
        write_text(FIG / "transmission" / "family" / (slug + ".svg"), svg)
        family_routes[family] = {
            "path": "transmission/family/%s.svg" % slug,
            "routes": len(payload),
        }

    unassigned_routes = Counter()
    for name in unassigned_names:
        for route in routes_by_species.get(name, ()):
            unassigned_routes[route] += 1
    unassigned_route_payload = [
        {"route": key, "label": virion_svg.ROUTE_LABEL.get(key, key),
         "count": count} for key, count in unassigned_routes.most_common(10)
    ]
    write_text(FIG / "transmission" / "unassigned.svg",
               virion_svg.render_transmission(
                   unassigned_route_payload,
                   "Unassigned · 传播途径"))

    # ---- distribution
    countries_by_family = build_countries(scope)
    family_dist = {}
    for family in families:
        counter = countries_by_family.get(family, Counter())
        payload = [{"name": iso, "count": count}
                   for iso, count in counter.most_common(10)]
        slug = plant_scope.slugify(family)
        svg = virion_svg.render_distribution(
            payload, "%s · 报告国家" % family,
            total_countries=len(counter))
        write_text(FIG / "distribution" / "family" / (slug + ".svg"), svg)
        family_dist[family] = {
            "path": "distribution/family/%s.svg" % slug,
            "countries": len(counter),
        }

    unassigned_countries = countries_by_family.get("", Counter())
    write_text(FIG / "distribution" / "unassigned.svg",
               virion_svg.render_distribution(
                   [{"name": iso, "count": count}
                    for iso, count in unassigned_countries.most_common(10)],
                   "Unassigned · 报告国家",
                   total_countries=len(unassigned_countries)))

    # ---- genomes
    genomes = build_genomes(scope)
    genome_mode = "index" if len(genomes) > 1500 else "files"
    genome_index = {
        "_meta": {
            "mode": genome_mode,
            "count": len(genomes),
            "generated_at": _generated_at(),
            "source": "data/site/Plant_Virus_Ref.Info.tsv",
            "note": ("inline SVG per species; segment lengths are medians of "
                     "complete Ref.Info records"),
        },
        "species": {},
    }
    if genome_mode == "index":
        for name in sorted(genomes):
            record = genomes[name]
            svg = virion_svg.render_genome(
                record["segments"], record["genome_type"], name)
            genome_index["species"][name] = {
                "svg": svg,
                "segments": len(record["segments"]),
                "segment_labels": [s["label"] for s in record["segments"]],
                "genome_type": record["genome_type"],
                "total_kb": record["total_kb"],
            }
        write_json(FIG / "genome_index.json", genome_index)
        genome_path = "genome_index.json"
    else:
        genome_path = ""
        for name in sorted(genomes):
            record = genomes[name]
            slug = plant_scope.slugify(name)
            svg = virion_svg.render_genome(
                record["segments"], record["genome_type"], name)
            write_text(FIG / "genome" / (slug + ".svg"), svg)
            genome_index["species"][name] = {
                "path": "genome/%s.svg" % slug,
                "segments": len(record["segments"]),
                "segment_labels": [s["label"] for s in record["segments"]],
                "genome_type": record["genome_type"],
                "total_kb": record["total_kb"],
            }
        write_json(FIG / "genome_index.json", genome_index)

    # ---- per-species manifest
    species_entries = {}
    unassigned_set = set(unassigned_names)
    for name in species_names:
        rec = scope["species"][name]
        family = rec["family"]
        genus = rec["genus"]
        reasons = []
        if name in unassigned_set:
            virion_path = "virion/unassigned.svg"
            trans_path = "transmission/unassigned.svg"
            dist_path = "distribution/unassigned.svg"
            level = "unassigned"
            confidence = "unknown"
            source = "not curated"
            reasons.append("taxonomy unresolved (no family); generic bucket")
        else:
            if genus and genus in genus_svg:
                virion_path = genus_svg[genus]["path"]
                level = "genus"
                confidence = genus_svg[genus]["confidence"]
            elif family in family_svg:
                virion_path = family_svg[family]["path"]
                level = "family"
                confidence = family_svg[family]["confidence"]
                if genus:
                    reasons.append("genus figure missing; family morphology used")
                else:
                    reasons.append("genus not resolved; family morphology used")
            else:
                virion_path = "virion/unassigned.svg"
                level = "unassigned"
                confidence = "unknown"
                reasons.append("family figure missing; unassigned shown")
            trans_path = family_routes.get(family, {}).get(
                "path", "transmission/unassigned.svg")
            dist_path = family_dist.get(family, {}).get(
                "path", "distribution/unassigned.svg")
            source = family_svg.get(family, {}).get("source", "not curated")
            if family == "None":
                reasons.append("family recorded as 'None' in source taxonomy")
        if name in genomes:
            if genome_mode == "index":
                genome_ref = "%s#%s" % (genome_path,
                                        plant_scope.slugify(name))
            else:
                genome_ref = genome_index["species"][name]["path"]
            genome_key = name
        else:
            genome_ref = ""
            genome_key = ""
            reasons.append("no complete Ref.Info record; genome figure omitted")
        if family not in countries_by_family:
            reasons.append("no family country records; distribution panel is empty")
        species_entries[name] = {
            "virion": virion_path,
            "virion_level": level,
            "genome": genome_ref,
            "genome_key": genome_key,
            "transmission": trans_path,
            "transmission_scope": "family" if family else "unassigned",
            "distribution": dist_path,
            "distribution_scope": "family" if family else "unassigned",
            "family": family,
            "genus": genus,
            "confidence": confidence,
            "source": source,
            "reason": "; ".join(reasons),
        }

    index = {
        "generated_at": _generated_at(),
        "scope": "plant_virus",
        "counts": {
            "species": len(species_names),
            "families": len(families),
            "genera": len(genera),
            "virion_family": len(family_svg),
            "virion_genus": len(genus_svg),
            "genome": len(genomes),
            "transmission": len(family_routes),
            "distribution": len(family_dist),
            "unassigned": len(unassigned_names),
            "genome_mode": genome_mode,
        },
        "specs": {
            "path": "data/virion_specs.json",
            "version": 1,
            "confidence_counts": dict(Counter(
                v.get("confidence", "unknown")
                for v in specs["families"].values())),
            "genus_overrides": len(specs["genera"]),
        },
        "families": {
            family: {
                "species": scope["families"][family],
                "slug": family_svg[family]["slug"],
                "virion": family_svg[family]["path"],
                "transmission": family_routes[family]["path"],
                "distribution": family_dist[family]["path"],
                "confidence": family_svg[family]["confidence"],
                "source": family_svg[family]["source"],
                "shape": family_svg[family]["shape"],
            }
            for family in families
        },
        "species": species_entries,
        "unassigned": {
            "count": len(unassigned_names),
            "virion": "virion/unassigned.svg",
            "transmission": "transmission/unassigned.svg",
            "distribution": "distribution/unassigned.svg",
            "confidence": "unknown",
            "source": "not curated",
            "species": unassigned_names,
        },
        "notes": [
            "All schematics are not to scale.",
            "Only curated morphology fields are drawn; confidence is per figure.",
            "Distribution counts are local database records, not prevalence.",
            "Genome figures are derived from Plant_Virus_Ref.Info.tsv Segment_std/Length medians.",
        ],
    }
    write_json(FIG / "index.json", index)

    if not args.quiet:
        counts = index["counts"]
        print("families          %d" % counts["families"])
        print("genera            %d" % counts["genera"])
        print("species           %d" % counts["species"])
        print("virion family     %d" % counts["virion_family"])
        print("virion genus      %d" % counts["virion_genus"])
        print("genome (%s)  %d" % (genome_mode, counts["genome"]))
        print("transmission      %d" % counts["transmission"])
        print("distribution      %d" % counts["distribution"])
        print("unassigned        %d" % counts["unassigned"])
        print("confidence        %s"
              % json.dumps(index["specs"]["confidence_counts"],
                           ensure_ascii=False, sort_keys=True))
        print("genus overrides   %d" % index["specs"]["genus_overrides"])
        print("output            %s" % FIG)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
