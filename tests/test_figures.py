# -*- coding: utf-8 -*-
"""Guards for the generated plant-virus figure set.

The suite skips when ``data/site/figures/index.json`` has not been built yet::

    python scripts/build_virion_svg.py --all
    python -m pytest tests/test_figures.py -q

What is enforced:

* every ``.svg`` is well-formed XML and free of external references;
* ``index.json`` covers exactly ``plant_scope.plant_species()`` (5,098);
* every species has a resolvable virion path;
* every plant family has a family-level virion figure;
* non-established morphology is marked ``data-confident="false"``;
* file count / total size / per-file size stay reasonable;
* the confidence distribution of the 81 family specs is reported.
"""
from __future__ import annotations

import json
import sys
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
FIG = ROOT / "data" / "site" / "figures"
INDEX_PATH = FIG / "index.json"
GENOME_PATH = FIG / "genome_index.json"
SPECS_PATH = ROOT / "data" / "virion_specs.json"
HTML_PATH = ROOT / "src/web/site" / "figures" / "index.html"

sys.path.insert(0, str(ROOT / "scripts"))
import plant_scope  # noqa: E402

pytestmark = pytest.mark.skipif(
    not INDEX_PATH.exists(),
    reason="figures not built (run scripts/build_virion_svg.py --all)",
)

SVG_NS = 'xmlns="http://www.w3.org/2000/svg"'
MAX_SVG_BYTES = 200 * 1024


def _load_index():
    return json.loads(INDEX_PATH.read_text(encoding="utf-8"))


def _svg_files():
    return sorted(FIG.rglob("*.svg"))


def _root(path):
    return ET.fromstring(path.read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# self-containment / XML
# ---------------------------------------------------------------------------
def test_every_svg_is_wellformed_and_self_contained():
    files = _svg_files()
    assert files, "no SVG files generated"
    for path in files:
        text = path.read_text(encoding="utf-8")
        root = ET.fromstring(text)
        assert root.tag == "svg" or root.tag.endswith("}svg"), path
        for element in root.iter():
            tag = element.tag.lower()
            assert not tag.endswith("image"), "external image in %s" % path
            assert not tag.endswith("script"), "script in %s" % path
        assert "xlink:href" not in text, "xlink:href in %s" % path
        # xmlns is the only permitted http:// string
        stripped = text.replace(SVG_NS, "")
        assert "http://" not in stripped, "external http:// in %s" % path
        assert "https://" not in stripped, "external https:// in %s" % path
        assert "data-kind=" in text, "missing data-kind in %s" % path


# ---------------------------------------------------------------------------
# manifest coverage
# ---------------------------------------------------------------------------
def test_manifest_covers_exact_plant_scope():
    index = _load_index()
    species = set(index["species"])
    expected = plant_scope.plant_species()
    assert species == expected, (
        "missing=%d extra=%d" % (len(expected - species),
                                 len(species - expected)))
    assert len(species) == len(expected)
    assert len(species) == 5098, "scope drift: %d species" % len(species)
    assert index["scope"] == "plant_virus"
    assert index["unassigned"]["count"] == len(index["unassigned"]["species"])


def test_counts_are_consistent():
    index = _load_index()
    counts = index["counts"]
    assert counts["species"] == len(index["species"])
    assert counts["families"] == len(index["families"]) == 81
    assert counts["genera"] == 214
    assert counts["virion_family"] == 81
    assert counts["virion_genus"] == 214
    assert counts["transmission"] == 81
    assert counts["distribution"] == 81
    assert counts["unassigned"] == 559
    genome_index = json.loads(GENOME_PATH.read_text(encoding="utf-8"))
    assert counts["genome"] == genome_index["_meta"]["count"]
    assert counts["genome_mode"] == genome_index["_meta"]["mode"]
    families_species = sum(f["species"] for f in index["families"].values())
    assert families_species + counts["unassigned"] == counts["species"]


# ---------------------------------------------------------------------------
# paths
# ---------------------------------------------------------------------------
def test_every_species_has_resolvable_figures():
    index = _load_index()
    missing = []
    for name, entry in index["species"].items():
        for key in ("virion", "transmission", "distribution"):
            rel = entry.get(key) or ""
            if not rel or not (FIG / rel).is_file():
                missing.append((name, key, rel))
    assert not missing, "missing figure paths: %s" % missing[:8]

    bad_genome = []
    genome_index = json.loads(GENOME_PATH.read_text(encoding="utf-8"))
    mode = genome_index["_meta"]["mode"]
    for name, entry in index["species"].items():
        ref = entry.get("genome") or ""
        if not ref:
            continue
        if mode == "index":
            if not ref.startswith("genome_index.json#"):
                bad_genome.append((name, ref))
            elif name not in genome_index["species"]:
                bad_genome.append((name, ref))
        elif not (FIG / ref).is_file():
            bad_genome.append((name, ref))
    assert not bad_genome, "bad genome refs: %s" % bad_genome[:8]


def test_every_family_has_family_figure():
    missing = []
    for family in sorted(plant_scope.plant_families()):
        slug = plant_scope.slugify(family)
        if not (FIG / "virion" / "family" / (slug + ".svg")).is_file():
            missing.append(family)
    assert not missing, "families without virion figure: %s" % missing
    assert (FIG / "virion" / "unassigned.svg").is_file()


def test_unassigned_bucket_is_preserved():
    index = _load_index()
    missing = sorted(plant_scope.load_scope()["missing_taxonomy"])
    assert index["unassigned"]["species"] == missing
    assert len(missing) == 559
    for name in missing:
        entry = index["species"][name]
        assert entry["virion"] == "virion/unassigned.svg"
        assert entry["virion_level"] == "unassigned"
        assert entry["confidence"] == "unknown"
        assert entry["reason"]


# ---------------------------------------------------------------------------
# confidence discipline
# ---------------------------------------------------------------------------
def test_non_established_morphology_is_marked():
    checked = 0
    for path in _svg_files():
        root = _root(path)
        if root.get("data-kind") != "virion":
            continue
        shape = (root.get("data-shape") or "").lower()
        confidence = (root.get("data-confidence") or "").lower()
        if shape == "generic" or confidence != "established":
            checked += 1
            assert root.get("data-confident") == "false", path
            text = path.read_text(encoding="utf-8")
            assert ("未策展" in text or "unknown" in text
                    or "未断言" in text or "not curated" in text), path
        else:
            assert root.get("data-confident") == "true", path
    assert checked > 0, "expected some non-established figures"


def test_family_specs_cover_scope_and_report_confidence():
    specs = json.loads(SPECS_PATH.read_text(encoding="utf-8"))
    families = specs["families"]
    scope_families = plant_scope.plant_families()
    assert set(families) == scope_families, (
        "missing=%s extra=%s"
        % (sorted(scope_families - set(families)),
           sorted(set(families) - scope_families)))
    confidence = Counter(v.get("confidence", "unknown")
                         for v in families.values())
    total = sum(confidence.values())
    assert total == 81, total
    print("\nfamily confidence: established=%d varies=%d unknown=%d"
          % (confidence["established"], confidence["varies"],
             confidence["unknown"]))
    unknown = sorted(f for f, v in families.items()
                     if v.get("confidence") == "unknown")
    print("unknown families (%d): %s" % (len(unknown), ", ".join(unknown)))
    for entry in families.values():
        assert entry.get("shape") in {
            "rod", "flexuous", "icosahedral", "geminate", "bacilliform",
            "bullet", "spherical_enveloped", "filament", "capsidless",
            "generic",
        }
        assert entry.get("confidence") in {"established", "varies", "unknown"}


# ---------------------------------------------------------------------------
# genome index
# ---------------------------------------------------------------------------
def test_genome_index_mode_and_svgs():
    payload = json.loads(GENOME_PATH.read_text(encoding="utf-8"))
    meta = payload["_meta"]
    assert meta["mode"] in {"index", "files"}
    assert meta["mode"] == "index", "expected index mode above 1,500 species"
    assert meta["count"] == len(payload["species"]) > 1500
    assert "generated_at" in meta
    for name, record in payload["species"].items():
        svg = record.get("svg") or ""
        assert svg.startswith("<svg"), name
        root = ET.fromstring(svg)
        assert root.get("data-kind") == "genome", name
        assert int(root.get("data-segments") or 0) >= 1, name
        assert record["total_kb"] >= 0


# ---------------------------------------------------------------------------
# size budget
# ---------------------------------------------------------------------------
def test_file_count_and_size_budget():
    files = _svg_files()
    index = _load_index()
    counts = index["counts"]
    expected = (counts["virion_family"] + counts["virion_genus"]
                + counts["transmission"] + counts["distribution"] + 3)
    assert len(files) == expected, "%d files, expected %d" % (len(files), expected)
    sizes = [p.stat().st_size for p in files]
    total = sum(sizes)
    biggest = max(sizes)
    print("\nSVG files=%d total=%.2f MB max=%.1f KB"
          % (len(files), total / 1048576.0, biggest / 1024.0))
    assert biggest < MAX_SVG_BYTES, "largest SVG %d bytes" % biggest
    assert total < 40 * 1024 * 1024, "figure set unexpectedly large"
    for path in files:
        assert path.stat().st_size > 0, path


def test_distribution_uses_world_map_when_available():
    files = sorted((FIG / "distribution" / "family").glob("*.svg"))
    mapped = 0
    for path in files:
        root = _root(path)
        if root.get("data-map") == "true":
            mapped += 1
    assert mapped > 0, "world map was available but no distribution used it"
    print("\ndistribution family figures=%d map-backed=%d"
          % (len(files), mapped))


# ---------------------------------------------------------------------------
# gallery page
# ---------------------------------------------------------------------------
def test_gallery_is_self_contained():
    assert HTML_PATH.is_file(), "src/web/site/figures/index.html missing"
    text = HTML_PATH.read_text(encoding="utf-8")
    assert "http://" not in text and "https://" not in text
    assert "cdn" not in text.lower()
    assert "<script src" not in text.lower()
    assert "非比例" in text and "示意" in text
    assert ".svg" in text or "index.json" in text
