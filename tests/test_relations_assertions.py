# -*- coding: utf-8 -*-
"""Contract tests for the four-axis Relations Explorer.

These are data/static-build tests, not browser tests.  They are intentionally
fast and deterministic: they read the generated assertion table and the
generated pages, then check the invariants the UI relies on.
"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "src/web/site" / "relations" / "data" / "relations_assertions.json"
MODE_DIR = ROOT / "src/web/site" / "relations" / "mode"
ENTITY_DIR = ROOT / "src/web/site" / "relations"
EXPLORER = ROOT / "src/web/site" / "relations" / "explorer"

sys.path.insert(0, str(ROOT / "src/tools/plant_insect"))
from query_api import classification_labels  # noqa: E402

SOURCES = {"VH", "WUR", "LITAUDIT", "LIT"}
DOI_RE = re.compile(r"^10\.\d{4,9}/[-._;()/:A-Z0-9]+$", re.I)


@pytest.fixture(scope="module")
def payload():
    assert DATA.exists(), f"missing {DATA}; run src/web/site/relations/work/build_assertions.py"
    return json.loads(DATA.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def rows(payload):
    return payload["rows"]


def test_meta_and_rows(payload, rows):
    meta = payload["meta"]
    assert meta["rows"] == len(rows) > 0
    assert sum(meta["sources"].values()) == len(rows)
    assert meta["generated"]
    assert set(meta["layers"]) == {"persistence", "mechanism", "route"}
    # The three layers must stay separate in the data contract.
    assert meta["layers"]["persistence"]
    assert meta["layers"]["mechanism"]
    assert meta["layers"]["route"]


def test_every_row_has_a_virus_and_known_source(rows):
    for row in rows:
        assert row["virus"].strip(), row
        assert row["source"] in SOURCES, row
        assert isinstance(row["mechanisms"], list)
        assert isinstance(row["routes"], list)
        assert isinstance(row["dois"], list)


def test_no_placeholder_entities(rows):
    for row in rows:
        assert row["vector"].strip().lower() not in {"na", "n/a", "unknown", "unidentified", "none"}, row
        assert row["host"].strip().lower() not in {"na", "n/a", "unknown", "unidentified", "none"}, row


def test_mode_layers_are_disjoint(rows, payload):
    layers = payload["meta"]["layers"]
    p, m, r = set(layers["persistence"]), set(layers["mechanism"]), set(layers["route"])
    assert not (p & m)
    assert not (p & r)
    assert not (m & r)
    for row in rows:
        assert row["persistence"] in p | {""}, row
        assert set(row["mechanisms"]) <= m, row
        assert set(row["routes"]) <= r, row


def test_mode_classification_contract():
    assert classification_labels(["Circulative, Persistent-Propagative Transmission"]) == [
        "Persistent", "Circulative", "Propagative"
    ]
    assert classification_labels(["Semi-Persistent"]) == ["Semi-persistent"]
    assert classification_labels(["Non-Persistent"]) == ["Non-persistent"]
    # Clause-local negation: the positive sap route must survive.
    assert classification_labels(["not seed borne; sap transmissible"]) == ["Sap-transmissible"]
    assert classification_labels(["no seed transmission; graft transmissible"]) == ["Graft"]
    # Negated mechanism/persistence strings must not be read as their positive
    # counterparts ("non-circulative" is not "circulative"/"persistent").
    assert classification_labels(["non-circulative"]) == ["Non-circulative"]
    assert classification_labels(["not persistent"]) == ["Non-persistent"]
    assert classification_labels(["not propagative"]) == ["Non-propagative"]
    assert classification_labels(["non-seed-borne"]) == []
    assert classification_labels(["seed-transmitted"]) == ["Seed-borne"]
    assert classification_labels(["sap-transmitted"]) == ["Sap-transmissible"]
    # Plant-propagation language is not vector replication.
    assert classification_labels(["Propagative reproduction (bulbs)"]) == []
    assert classification_labels(["vegetatively propagated"]) == ["Vegetative propagation"]



def test_dois_are_well_formed(rows):
    bad = [d for row in rows for d in row["dois"] if not DOI_RE.match(d)]
    assert not bad, bad[:10]


def test_vector_case_variants_are_folded(rows):
    groups = {}
    for name in {row["vector"] for row in rows if row["vector"]}:
        groups.setdefault(name.lower(), set()).add(name)
    dupes = {k: v for k, v in groups.items() if len(v) > 1}
    assert not dupes, dupes


def test_host_metadata_is_not_shifted(payload):
    meta = payload["host_meta"]
    tomato = meta.get("Solanum lycopersicum")
    assert tomato, "expected tomato host metadata"
    assert tomato["group"] == "Cultivated"
    assert tomato["category"] == "Food crops"
    assert tomato["family"] == "Solanaceae"


def test_required_sources_are_present(payload):
    counts = payload["meta"]["sources"]
    for source in SOURCES:
        assert counts.get(source, 0) > 0, source
    assert payload["meta"]["coverage_by_source"]["VH"]["with_persistence"] > 0
    assert payload["meta"]["coverage_by_source"]["LIT"]["rows"] > 0


def test_mode_pages_exist_and_match_dataset(payload):
    mapping = json.loads((MODE_DIR / "mode_index.json").read_text(encoding="utf-8"))
    assert mapping
    labels = set()
    for layer_labels in payload["meta"]["layers"].values():
        labels.update(layer_labels)
    for label, info in mapping.items():
        assert label in labels
        page = MODE_DIR / info["slug"] / "index.html"
        assert page.exists(), page
        html = page.read_text(encoding="utf-8").split("\n", 1)[-1]
        assert "Explorer" in html
        assert f"layer={info['layer']}" in html
        assert "doi.org" in html or "No evidence rows" in html
    index = (MODE_DIR / "index.html").read_text(encoding="utf-8")
    for label, info in mapping.items():
        assert f"/relations/mode/{info['slug']}/" in index


def test_entity_pages_have_three_transmission_columns_and_evidence():
    for kind, slug in (("vector", "bemisia-tabaci"), ("host", "solanum-lycopersicum")):
        page = ENTITY_DIR / kind / slug / "index.html"
        assert page.exists(), page
        html = page.read_text(encoding="utf-8")
        assert "Persistence|持久性" in html
        assert "Mechanism|机制" in html
        assert "Route|途径" in html
        assert "Evidence|证据" in html
        assert "https://doi.org/" in html
        assert "/relations/explorer/" in html


def test_explorer_assets_exist():
    for name in ("index.html", "app.js", "app.css", "echarts.min.js"):
        assert (EXPLORER / name).exists(), name
    html = (EXPLORER / "index.html").read_text(encoding="utf-8")
    assert "relations_assertions.json" not in html  # loaded by app.js
    js = (EXPLORER / "app.js").read_text(encoding="utf-8")
    assert "../data/relations_assertions.json" in js
    # 2026-11-25: the four-view explorer was merged into /relations/.  The old
    # URL is a redirect; the hub page carries the four axes and view links.
    hub = (ROOT / "src/web/site" / "relations" / "index.html").read_text(encoding="utf-8")
    for tab in ("virus", "host", "vector", "mode"):
        assert f'data-tab="{tab}"' in hub
    assert "view=network" in hub
    assert "Sankey" in hub and "Matrix" in hub


def test_source_counts_reconcile(rows):
    counts = Counter(row["source"] for row in rows)
    curated = counts["VH"] + counts["WUR"] + counts["LITAUDIT"]
    assert curated > 0
    assert curated + counts["LIT"] == len(rows)


def test_entity_pages_show_unified_evidence_without_source_labels(rows):
    """Entity pages expose evidence records/DOIs, not VH/WUR/LIT source labels."""
    import re as _re

    for kind, name, slug in (
        ("vector", "Bemisia tabaci", "bemisia-tabaci"),
        ("host", "Solanum lycopersicum", "solanum-lycopersicum"),
    ):
        expected = sum(
            1 for r in rows
            if r[kind] == name and r["source"] in {"VH", "LITAUDIT"}
        )
        html = (ENTITY_DIR / kind / slug / "index.html").read_text(encoding="utf-8")
        match = _re.search(
            r'<div class="kpi"><b>([\d,]+)</b><span[^>]*>evidence records</span></div>', html
        )
        assert match, f"no evidence-record KPI in {kind}/{slug}"
        assert int(match.group(1).replace(",", "")) == expected, (kind, name, expected)
        for forbidden in ("VH triplets", "VH pairs", "LIT edges", "Sources</th>", "VH + LIT"):
            assert forbidden not in html, (kind, slug, forbidden)
        assert "Evidence|证据" in html
        assert "https://doi.org/" in html


def test_entity_metadata_covers_every_row(payload, rows):
    virus_meta = payload["virus_meta"]
    vector_meta = payload["vector_meta"]
    host_meta = payload["host_meta"]
    assert {r["virus"] for r in rows} <= set(virus_meta)
    assert {r["vector"] for r in rows if r["vector"]} <= set(vector_meta)
    assert {r["host"] for r in rows if r["host"]} <= set(host_meta)


def test_type_level_vectors_are_marked(payload, rows):
    vectors = {r["vector"] for r in rows if r["vector"]}
    if "aphid" in vectors:
        assert payload["vector_meta"]["aphid"]["level"] == "type"
    if "multiple vector types" in vectors:
        assert payload["vector_meta"]["multiple vector types"]["level"] == "type"


def test_vector_aliases_fold_to_canonical_entity(payload):
    meta = payload["vector_meta"].get("Bemisia tabaci") or {}
    aliases = {a.lower() for a in meta.get("aliases") or []}
    assert "whitefly (bemisia tabaci)" in aliases
    assert "bemisia tabaci biotype b" in aliases



def test_dois_are_casefold_unique(rows):
    # A DOI may legitimately support several records, but within one record
    # there must be no case-variant duplicate.
    for row in rows:
        assert len(row["dois"]) == len({d.casefold() for d in row["dois"]}), row


def test_snapshot_metadata(payload):
    meta = payload["meta"]
    assert meta.get("data_version", "").startswith("pvdb-rel-")
    assert meta.get("source_sha256")
    assert meta.get("builder_sha256")
    assert meta.get("inputs", {}).get("merged", {}).get("sha256")
    assert meta.get("claim_kinds")


def test_explorer_ui_has_no_source_selector():
    html = (EXPLORER / "index.html").read_text(encoding="utf-8")
    js = (EXPLORER / "app.js").read_text(encoding="utf-8")
    for token in ("fSource", "VH + WUR", "LIT-AUDIT", "All sources"):
        assert token not in html, token
    assert "sourceOk" not in js
    assert "SOURCE_" not in js
    assert "function visibleRow" in js
