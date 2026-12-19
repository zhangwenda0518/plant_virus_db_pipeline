# -*- coding: utf-8 -*-
"""Static API / source-data parity tests.

Run: python -m pytest tests/test_static_parity.py -q

The test module is skipped until ``scripts/build_static_api.py --all`` has
produced ``src/web/site/api/v1/manifest.json``.  No server is started.  Optional live
parity runs only when ``PVDB_API_URL`` is set.
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
import urllib.request
from collections import Counter
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "src/web/site"
API_DIR = DOCS / "api" / "v1"
MANIFEST_PATH = API_DIR / "manifest.json"
SKELETON_PATH = API_DIR / "skeleton.json"

if not MANIFEST_PATH.exists() or not SKELETON_PATH.exists():
    pytest.skip(
        "static API not built; run python scripts/build_static_api.py --all",
        allow_module_level=True,
    )

if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

import plant_scope  # noqa: E402

MAX_SHARD_BYTES = 250 * 1024
MAX_TOTAL_BYTES = 20 * 1024 * 1024


def _load(path: Path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


@pytest.fixture(scope="module")
def manifest():
    return _load(MANIFEST_PATH)


@pytest.fixture(scope="module")
def skeleton():
    return _load(SKELETON_PATH)


@pytest.fixture(scope="module")
def authoritative():
    return plant_scope.plant_species()


@pytest.fixture(scope="module")
def species_scope():
    return plant_scope.load_scope()["species"]


def _shard_doc(rel_path: str):
    return _load(DOCS / rel_path)


def _doc_species(doc):
    return doc.get("species") or []


def _doc_count(doc):
    """Actual species count for a single doc or a split index."""
    if doc.get("split"):
        return sum(int(p.get("count", 0)) for p in doc.get("parts") or [])
    return int(doc.get("count", 0))


def test_a_totals(manifest, skeleton, authoritative):
    expected = len(authoritative)
    assert expected == 5058, "plant_scope scope changed: %d species" % expected
    assert manifest["species_total"] == expected
    assert skeleton["species_total"] == expected
    assert manifest["scope"] == skeleton["scope"] == "plant_virus"
    assert manifest["families"] == len(plant_scope.plant_families()) == 100
    assert manifest["genera"] == len(plant_scope.plant_genera()) == 265
    assert manifest["unassigned"] == skeleton["unassigned"]["count"] == 162


def test_b_family_union_matches_scope(manifest, authoritative, species_scope):
    names = []
    checked = 0
    for shard in manifest["shards"]:
        if shard["kind"] not in ("family", "family-part", "unassigned"):
            continue
        doc = _shard_doc(shard["path"])
        species = _doc_species(doc)
        assert len(species) == int(doc["count"]), "count drift in %s" % shard["path"]
        checked += 1
        names.extend(rec["name"] for rec in species)

    assert checked > 0, "manifest has no family/unassigned species shards"
    counts = Counter(names)
    duplicates = sorted(name for name, n in counts.items() if n > 1)
    got = set(names)
    missing = sorted(authoritative - got)
    extra = sorted(got - authoritative)

    assert not duplicates, "duplicate species across shards (%d), first 10: %s" % (
        len(duplicates), duplicates[:10],
    )
    assert not missing, "species missing from static API (%d), first 10: %s" % (
        len(missing), missing[:10],
    )
    assert not extra, "species not in plant scope (%d), first 10: %s" % (
        len(extra), extra[:10],
    )
    assert len(got) == len(authoritative)

    unassigned = _shard_doc("api/v1/unassigned.json")
    unassigned_names = {rec["name"] for rec in _doc_species(unassigned)}
    assert int(unassigned["count"]) == len(unassigned_names) == 162
    # 42 species with taxonomy_missing still get a family-path fallback and
    # are therefore emitted in family shards, not in unassigned.json.
    assert unassigned_names <= set(plant_scope.load_scope()["missing_taxonomy"])
    assert unassigned.get("taxonomy_missing_reason")
    for rec in _doc_species(unassigned):
        assert rec["family"] == "" and rec["genus"] == ""
        assert species_scope[rec["name"]]["taxonomy_missing"] is True


def test_c_skeleton_counts_match_shards(skeleton):
    scope = plant_scope.load_scope()
    for entry in skeleton["families"]:
        doc = _shard_doc(entry["shard"])
        assert _doc_count(doc) == int(entry["count"]), (
            "family %s: skeleton=%s shard=%s" % (entry["family"], entry["count"], _doc_count(doc))
        )
        if entry["family"] == "Unassigned":
            # Placeholder bucket for missing-taxonomy species; compared against
            # unassigned.json in test_b, not against a biological family count.
            continue
        assert int(entry["count"]) == scope["families"][entry["family"]], (
            "family %s: static=%s plant_scope=%s"
            % (entry["family"], entry["count"], scope["families"][entry["family"]])
        )
        if not doc.get("split"):
            distinct = {rec["genus"] for rec in _doc_species(doc) if rec.get("genus")}
            assert distinct == set(doc.get("genera") or []), (
                "family %s genera list does not match species records" % entry["family"]
            )

    for entry in skeleton["genera"]:
        doc = _shard_doc(entry["shard"])
        assert _doc_count(doc) == int(entry["count"]), (
            "genus %s / %s: skeleton=%s shard=%s"
            % (entry["family"], entry["genus"], entry["count"], _doc_count(doc))
        )
        key = "%s|%s" % (entry["family"], entry["genus"])
        assert int(entry["count"]) == scope["genera"][key], (
            "genus %s: static=%s plant_scope=%s"
            % (key, entry["count"], scope["genera"][key])
        )
        if not doc.get("split"):
            assert doc.get("family") == entry["family"]
            assert doc.get("genus") == entry["genus"]


def test_d_shard_sizes_and_parse(manifest):
    for shard in manifest["shards"]:
        path = DOCS / shard["path"]
        assert path.exists(), "missing shard %s" % shard["path"]
        doc = _load(path)
        assert isinstance(doc, dict), "shard is not a JSON object: %s" % shard["path"]
        size = path.stat().st_size
        assert size <= MAX_SHARD_BYTES, (
            "shard %s is %.1f KB > 250 KB" % (shard["path"], size / 1024.0)
        )

    total = 0
    for path in (DOCS / "api").rglob("*"):
        if path.is_file():
            total += path.stat().st_size
    assert total <= MAX_TOTAL_BYTES, (
        "src/web/site/api is %.2f MB > 20 MB" % (total / (1024.0 * 1024.0))
    )


def test_e_manifest_hashes(manifest):
    for shard in manifest["shards"]:
        path = DOCS / shard["path"]
        raw = path.read_bytes()
        assert len(raw) == int(shard["bytes"]), "byte size drift: %s" % shard["path"]
        digest = hashlib.sha256(raw).hexdigest()
        assert digest == shard["sha256"], "sha256 drift: %s" % shard["path"]


def test_search_index_covers_scope(authoritative, manifest):
    index = _load(API_DIR / "search" / "index.json")
    keys = set()
    for bucket in index["buckets"]:
        doc = _load(DOCS / bucket["path"])
        assert doc["count"] == len(doc["entries"])
        for key, shard_path in doc["entries"].items():
            assert key == key.casefold()
            assert (DOCS / shard_path).exists(), "search entry points at missing shard: %s" % shard_path
            keys.add(key)
    expected = {name.casefold() for name in authoritative}
    missing = sorted(expected - keys)
    extra = sorted(keys - expected)
    assert not missing, "search index missing %d names, first 10: %s" % (len(missing), missing[:10])
    assert not extra, "search index has %d unknown keys, first 10: %s" % (len(extra), extra[:10])


def test_f_live_parity(manifest):
    base = (os.environ.get("PVDB_API_URL") or "").strip().rstrip("/")
    if not base:
        pytest.skip("PVDB_API_URL is not set; live parity skipped")

    payloads = []
    last_error = ""
    for endpoint in ("/api/v1/health", "/api/v1/catalog"):
        url = base + endpoint
        try:
            with urllib.request.urlopen(url, timeout=10) as response:
                payloads.append(json.loads(response.read().decode("utf-8")))
        except Exception as exc:  # network or JSON failure -> report and continue
            last_error = "%s: %s" % (url, exc)

    live_total = None
    for payload in payloads:
        if isinstance(payload, dict):
            for key in ("species_total", "n_species"):
                if isinstance(payload.get(key), int):
                    live_total = payload[key]
                    break
        if live_total is not None:
            break

    if live_total is None:
        pytest.skip(
            "live response has no species_total/n_species field%s"
            % (" (last error: %s)" % last_error if last_error else "")
        )

    assert live_total == int(manifest["species_total"]), (
        "live species_total=%s, static manifest=%s" % (live_total, manifest["species_total"])
    )
