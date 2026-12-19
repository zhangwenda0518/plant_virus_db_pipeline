# -*- coding: utf-8 -*-
"""Guards for the mirrored ViralZone plant-virus factsheets.

The suite skips when the importer has not been run yet::

    python scripts/fetch_viralzone.py --all
    python -m pytest tests/test_viralzone.py -q

What is enforced:

* the payload names ViralZone / SIB and the CC BY 4.0 licence;
* every factsheet has an id, name, rank, canonical URL and lineage;
* family and genus coverage is complete enough to be useful;
* every referenced local image exists and is non-empty;
* ``name_index.json`` points only at real factsheets;
* ``crossref.json`` reconciles against the local snapshot;
* the viewer page loads the same JSON paths.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
VZ = ROOT / "data" / "site" / "viralzone"
PAYLOAD_PATH = VZ / "plant_factsheets.json"
NAME_INDEX_PATH = VZ / "name_index.json"
CROSSREF_PATH = VZ / "crossref.json"
PAGE_PATH = ROOT / "src/web/site" / "viralzone" / "index.html"

pytestmark = pytest.mark.skipif(
    not PAYLOAD_PATH.exists(),
    reason="ViralZone factsheets not built (run scripts/fetch_viralzone.py --all)",
)

VALID_RANKS = {"realm", "family", "genus", "other"}


@pytest.fixture(scope="module")
def payload() -> dict:
    return json.loads(PAYLOAD_PATH.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def factsheets(payload: dict) -> dict:
    return payload["factsheets"]


def test_meta_declares_source_and_license(payload: dict) -> None:
    meta = payload["meta"]
    assert "ViralZone" in meta["source"]
    assert "ViralZone" in meta["credit"]
    assert "SIB" in meta["credit"]
    assert meta["license"] == "CC BY 4.0"
    assert meta["source_page"].endswith("/231")
    assert meta["license_url"].startswith("https://viralzone.expasy.org/872")
    assert meta["license_deed"].startswith("https://creativecommons.org/licenses/by/4.0/")


def test_factsheet_coverage(payload: dict, factsheets: dict) -> None:
    assert payload["meta"]["n_factsheets"] >= 150
    ranks = {record["rank"] for record in factsheets.values()}
    assert {"family", "genus"} <= ranks
    assert sum(1 for r in factsheets.values() if r["rank"] == "family") >= 25
    assert sum(1 for r in factsheets.values() if r["rank"] == "genus") >= 100


def test_every_record_is_well_formed(factsheets: dict) -> None:
    for page_id, record in factsheets.items():
        assert str(record["id"]) == str(page_id)
        assert record["name"]
        assert record["rank"] in VALID_RANKS
        assert record["url"] == "https://viralzone.expasy.org/" + str(page_id)
        assert isinstance(record["lineage"], dict)
        assert isinstance(record["species"], list)
        assert set(record["virion"]) >= {"text"}
        assert set(record["genome"]) >= {"text"}
        assert "compartment" in record["replication"]
        assert "entries" in record["uniprot"]
        # Text is extracted, not raw HTML.
        for key in ("virion", "genome"):
            text = record[key].get("text") or ""
            assert "<script" not in text.lower()
            assert re.search(r"<[a-z/][^>]*>", text, re.I) is None


def test_local_images_exist(factsheets: dict) -> None:
    missing = []
    for record in factsheets.values():
        for by_ext in (record.get("local_images") or {}).values():
            for rel in by_ext.values():
                path = VZ / rel
                if not path.exists() or path.stat().st_size == 0:
                    missing.append(str(path))
    assert not missing, missing[:10]


def test_name_index_points_at_factsheets(factsheets: dict) -> None:
    index = json.loads(NAME_INDEX_PATH.read_text(encoding="utf-8"))
    assert index
    for name, page_id in index.items():
        assert str(page_id) in factsheets, (name, page_id)
        assert name == name.lower()


def test_crossref_reconciles() -> None:
    cross = json.loads(CROSSREF_PATH.read_text(encoding="utf-8"))
    local = cross["local"]
    vz = cross["viralzone"]
    assert local["species"] >= 5000
    assert local["families"] >= 80
    assert vz["factsheets"] >= 150
    assert vz["species_names"] > 0
    assert 0 < vz["species_names_matched"] <= vz["species_names"]
    assert cross["families_with_factsheet"]
    assert cross["genera_with_factsheet"]


def test_viewer_page_uses_mirrored_data() -> None:
    html = PAGE_PATH.read_text(encoding="utf-8")
    assert "../data/viralzone/plant_factsheets.json" in html
    assert "../data/viralzone/crossref.json" in html
    assert "CC BY 4.0" in html
    assert "ViralZone" in html
    assert "/lib/site-nav.js" in html
