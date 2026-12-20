# -*- coding: utf-8 -*-
"""Contract tests for the /reference/ taxonomy sidebar.

The tree is built from ICTV MSL41 + the plant-virus scope. These tests guard:
  * every scope species is either in the tree or explicitly excluded as non-plant
  * no duplicates, no species outside the plant scope
  * every node count equals the species beneath it
  * the merged sequences page is wired to the sidebar, and the legacy
    segmented/nonsegmented pages redirect to it
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
TREE = ROOT / "data" / "site" / "reference_taxonomy.json"
TABLE_JS = ROOT / "src/web/site" / "table.js"
SIDEBAR_JS = ROOT / "src/web/site" / "reference-taxonomy.js"
SIDEBAR_CSS = ROOT / "src/web/site" / "lib" / "reference-taxonomy.css"
PAGES = [ROOT / "src/web/site" / "sequences.html"]
LEGACY_REDIRECTS = [ROOT / "src/web/site" / "segmented.html", ROOT / "src/web/site" / "nonsegmented.html"]


@pytest.fixture(scope="module")
def tree():
    if not TREE.exists():
        pytest.skip("reference_taxonomy.json not built")
    return json.loads(TREE.read_text(encoding="utf-8"))


def _leaves(node):
    out = list(node.get("species") or [])
    for child in node.get("children") or []:
        out.extend(_leaves(child))
    return out


def _check_count(node):
    expected = len(node.get("species") or [])
    if node.get("children"):
        expected += sum(_check_count(child) for child in node["children"])
    assert node["count"] == expected, (node["name"], node["count"], expected)
    return expected


def test_tree_scope_is_complete_and_disjoint(tree):
    import sys
    sys.path.insert(0, str(ROOT / "scripts"))
    import plant_scope

    scope = plant_scope.plant_species()
    species = []
    for root in tree["roots"]:
        species.extend(_leaves(root))
    assert len(species) == len(set(species)), "duplicate species in taxonomy tree"
    assert set(species) <= scope, "taxonomy tree contains species outside plant scope"

    non_plant = tree.get("non_plant") or []
    assert len(set(species)) + len(non_plant) == len(scope)
    assert tree["counts"]["non_plant_excluded"] == len(non_plant)


def test_node_counts_reconcile(tree):
    total = sum(_check_count(root) for root in tree["roots"])
    assert total == tree["counts"]["species"]


def test_non_plant_realms_are_excluded(tree):
    forbidden = {"Adnaviria", "Duplodnaviria", "Ribozyviria", "Varidnaviria"}
    roots = {root["name"] for root in tree["roots"]}
    assert not (roots & forbidden)
    # 2026-12-20 rebuild: current plant_scope contains 5 non-plant contaminant
    # species (previously 3 in the stale 2026-11-22 tree).
    assert len(tree["non_plant"]) == 5
    assert {item["realm"] for item in tree["non_plant"]} <= forbidden


def test_roots_and_ranks(tree):
    assert tree["scope"] == "plant_virus"
    assert tree["ranks"] == ["realm", "kingdom", "phylum", "class", "order", "family", "genus"]
    roots = {root["name"]: root["count"] for root in tree["roots"]}
    assert roots.get("Riboviria", 0) > 0
    assert roots.get("Floreoviria", 0) > 0
    assert "Unassigned / 未定分类" in roots
    assert all(root["rank"] in ("realm", "unassigned") for root in tree["roots"])


def test_unassigned_buckets_explain_themselves(tree):
    roots = {root["name"]: root for root in tree["roots"]}
    no_family = roots["Unassigned / 未定分类"]
    higher = roots["Unassigned higher ranks"]
    assert no_family["reason"] == "no_family"
    assert no_family["label_en"] == "No family"
    assert "does not assert" in no_family["note"]
    assert higher["reason"] == "ictv_no_higher_rank"
    assert higher["label_en"] == "Viroids & satellites"
    assert "ICTV" in higher["note"]


def test_vmr_source_hash_matches(tree):
    source = tree["source"]["vmr"]
    path = ROOT / source["path"]
    if not path.exists():
        pytest.skip("VMR source not present in this checkout")
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    assert digest == source["sha256"]


def test_reference_pages_are_wired():
    assert TABLE_JS.exists() and SIDEBAR_JS.exists() and SIDEBAR_CSS.exists()
    table = TABLE_JS.read_text(encoding="utf-8")
    assert "taxonSpecies" in table
    assert "setRefTaxonFilter" in table
    assert "window.setRefTaxonFilter" in table

    for page in PAGES:
        html = page.read_text(encoding="utf-8")
        assert 'id="refTaxonomy"' in html
        assert 'id="refTaxTree"' in html
        assert "reference-taxonomy.js" in html
        assert "reference-taxonomy.css" in html
        assert "setRefTaxonFilter" not in html  # wiring lives in table.js

    # Segmented/nonsegmented were merged into /reference/sequences.html.
    for page in LEGACY_REDIRECTS:
        html = page.read_text(encoding="utf-8")
        assert "reference/sequences.html" in html
        assert 'name="robots" content="noindex, follow"' in html
        assert 'id="refTaxonomy"' not in html
        assert "reference-taxonomy.js" not in html


def test_sidebar_js_has_no_external_assets():
    js = SIDEBAR_JS.read_text(encoding="utf-8")
    css = SIDEBAR_CSS.read_text(encoding="utf-8")
    assert not re.search(r"https?://", js)
    assert not re.search(r"https?://", css)
    assert "/data/reference_taxonomy.json" in js
