# -*- coding: utf-8 -*-
"""Guards for the species-level pages under ``/taxa/``.

The suite skips until the builder has run::

    python scripts/build_taxa_species.py
    python -m pytest tests/test_taxa_species.py -q

What is enforced:

* every species in the family pages has a canonical slug and a JSON page;
* the union of local species and ICTV MSL41 species is covered;
* DPV full text is embedded for the mirrored entries (and figures point to
  files that exist);
* MSL41-only species still get a page (taxonomy, zero local records);
* ``species_index.json`` and ``by_name.json`` agree with the page files;
* the viewer page exposes the species hash route and DPV section.
"""
from __future__ import annotations

import importlib.util
import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
TAXA = ROOT / "data" / "site" / "taxa"
SPECIES = TAXA / "species"
INDEX = TAXA / "species_index.json"
PAGE = TAXA / "by_name.json"
VIEWER = ROOT / "src/web/site" / "taxa" / "index.html"
DPV_IMG = ROOT / "data" / "site" / "dpv_images"

pytestmark = pytest.mark.skipif(
    not INDEX.exists() or not SPECIES.exists(),
    reason="species pages not built (run scripts/build_taxa_species.py)",
)

SPECIES_SCRIPT = ROOT / "scripts" / "build_taxa_species.py"
_spec = importlib.util.spec_from_file_location("build_taxa_species", SPECIES_SCRIPT)
builder = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(builder)  # type: ignore[union-attr]


@pytest.fixture(scope="module")
def index() -> dict:
    return json.loads(INDEX.read_text(encoding="utf-8"))


def test_meta_counts(index: dict) -> None:
    meta = index["meta"]
    rows = index["species"]
    assert meta["count"] == len(rows) >= 5400
    assert meta["msl41"] == 2645
    assert meta["with_dpv"] >= 300
    assert meta["with_records"] >= 5000
    assert meta["with_ictv"] >= 4000
    assert meta["with_ncbi"] >= 4200
    assert meta["with_both_names"] >= 2800
    assert meta["with_eppo"] == 1709
    assert meta["eppo_codes"] == 2151
    assert meta["eppo_codes_used"] == 1605
    assert meta["eppo_unmatched"] == 546
    # MSL41-only species must be present, not silently dropped.
    assert any(row["msl41"] and not row["records"] for row in rows)
    assert all(row.get("host_source") in {"ictv", "ncbi", "other"} for row in rows)


def test_dual_names_in_index(index: dict) -> None:
    by_name = {row["name"]: row for row in index["species"]}
    pepino = by_name["Potexvirus pepini"]
    assert pepino["ictv"] == "Potexvirus pepini"
    assert pepino["ncbi"] == "Pepino mosaic virus"
    assert pepino["abbr"] == "PepMV"
    pvy = by_name["Potyvirus yituberosi"]
    assert pvy["ncbi"] == "Potato virus Y"
    assert not pvy["ncbi"].startswith("Spiraea")


def test_slug_and_files_are_consistent(index: dict) -> None:
    seen = set()
    for row in index["species"]:
        assert row["slug"] == builder.slugify(row["name"])
        assert row["slug"] not in seen
        seen.add(row["slug"])
        assert (SPECIES / (row["slug"] + ".json")).exists(), row["name"]


def test_dpv_page_embeds_local_mirror() -> None:
    page = json.loads((SPECIES / "potexvirus-pepini.json").read_text(encoding="utf-8"))
    assert page["rank"] == "species"
    assert page["family"] == "Alphaflexiviridae"
    assert page["genus"] == "Potexvirus"
    assert page["msl41"] is True
    assert page["dpv"]["dpv_no"] == "411"
    assert len(page["dpv"]["sections"]) >= 5
    assert page["dpv"]["figures"]
    assert page["names"]["ictv"] == "Potexvirus pepini"
    assert page["names"]["ncbi"] == "Pepino mosaic virus"
    assert page["names"]["abbr"] == "PepMV"
    assert any("PepMV" in name for name in page["synonyms"])


def test_eppo_page_embeds_local_mirror() -> None:
    page = json.loads((SPECIES / "begomovirus-coheni.json").read_text(encoding="utf-8"))
    assert page["eppo"]["code"] == "TYLCV0"
    assert page["eppo"]["name"] == "Begomovirus coheni"
    titles = {section["title"] for section in page["eppo"]["sections"]}
    assert {"IDENTITY", "HOSTS", "BIOLOGY", "DETECTION AND IDENTIFICATION"} <= titles
    assert page["eppo"]["url"] == "https://gd.eppo.int/taxon/TYLCV0/datasheet"
    # EPPO-only page: no DPV, but EPPO datasheet must still render content.
    viroid = json.loads((SPECIES / "apple-fruit-crinkle-viroid.json").read_text(encoding="utf-8"))
    assert viroid["dpv"] is None
    assert viroid["eppo"]["code"] == "AFCVD0"
    assert viroid["eppo"]["sections"]
    assert page["counts"]["records"] > 0
    assert page["top_hosts"] and page["top_countries"]


@pytest.mark.skipif(not DPV_IMG.is_dir(), reason="DPV image mirror is a gitignored release artifact")
def test_eppo_page_embeds_local_mirror_figures() -> None:
    page = json.loads((SPECIES / "begomovirus-coheni.json").read_text(encoding="utf-8"))
    for figure in page["dpv"]["figures"]:
        assert (DPV_IMG / figure["file"]).exists(), figure["file"]


def test_dpv_coverage_is_audited(index: dict) -> None:
    meta = index["meta"]
    assert meta["dpv_entries"] == 421
    assert meta["dpv_species_entries"] == 404
    assert meta["dpv_species_names"] == 337
    assert meta["dpv_alternate_entries"] == 65
    assert meta["dpv_species_matched"] == meta["dpv_entries_used"] == 312
    assert meta["dpv_pages"] >= meta["dpv_species_matched"]  # 一篇可覆盖多个株系页
    coverage = TAXA / "dpv_coverage.tsv"
    assert coverage.exists()
    rows = list(__import__("csv").DictReader(coverage.open(encoding="utf-8"), delimiter="\t"))
    from collections import Counter
    status = Counter(row["status"] for row in rows)
    assert len(rows) == 421
    assert status["matched"] + status["alternate"] + status["unmatched"] + status["non_species"] == 421
    assert status["non_species"] == 17
    assert status["alternate"] == 65
    assert status["unmatched"] == 27

    # EPPO 全量覆盖审计
    eppo_cov = TAXA / "eppo_coverage.tsv"
    assert eppo_cov.exists()
    eppo_rows = list(__import__("csv").DictReader(eppo_cov.open(encoding="utf-8"), delimiter="\t"))
    eppo_status = Counter(row["status"] for row in eppo_rows)
    assert len(eppo_rows) == 2151
    assert eppo_status["matched"] == meta["eppo_codes_used"]
    assert eppo_status["unmatched"] == meta["eppo_unmatched"]
    assert eppo_status["matched"] + eppo_status["unmatched"] == 2151

    gap = TAXA / "dpv_official_gap.tsv"
    assert gap.exists()
    gap_rows = list(__import__("csv").DictReader(gap.open(encoding="utf-8"), delimiter="\t"))
    gap_status = Counter(row["status"] for row in gap_rows)
    assert len(gap_rows) == 1
    assert gap_status["unavailable"] == 1
    assert gap_rows[0]["dpv_no"] == "66"


def test_dpv_does_not_bleed_across_taxa() -> None:
    for slug in ("caulimovirus-puerariae", "coleus-blumei-viroid-7",
                 "beet-mild-curly-top-virus", "tymovirus-chiltepini"):
        page = json.loads((SPECIES / (slug + ".json")).read_text(encoding="utf-8"))
        assert page["dpv"] is None, slug


def test_eppo_extras_are_audited() -> None:
    extras = ROOT / "data" / "site" / "eppo_extras"
    assert extras.exists()
    files = list(extras.glob("*.json"))
    assert len(files) == 1606
    gva = json.loads((extras / "GVA000.json").read_text(encoding="utf-8"))
    assert gva["overview_html"]
    for key in ("hosts", "vectors", "categorization", "reporting", "documents"):
        assert key in gva, key
    tylcv = json.loads((extras / "TYLCV0.json").read_text(encoding="utf-8"))
    for key in ("distribution", "photos", "eppolinks"):
        assert key in tylcv, key
    audit = TAXA / "eppo_sections.tsv"
    rows = list(__import__("csv").DictReader(audit.open(encoding="utf-8"), delimiter="\t"))
    assert len(rows) == 1606
    assert all(row["overview"] == "1" for row in rows)
    for key, minimum in (("distribution", 180), ("hosts", 200), ("vectors", 250),
                         ("categorization", 350), ("reporting", 250),
                         ("photos", 80), ("documents", 250), ("eppolinks", 300)):
        assert sum(int(row[key]) for row in rows) >= minimum, key


def test_msl41_only_species_has_page() -> None:
    page = json.loads((SPECIES / "alphacytorhabdovirus-allii.json").read_text(encoding="utf-8"))
    assert page["msl41"] is True
    assert page["family"] == "Rhabdoviridae"
    assert page["genus"] == "Alphacytorhabdovirus"
    assert page["counts"]["records"] == 0
    assert page["dpv"] is None
    assert page["links"]["virus360"]


def test_by_name_covers_species(index: dict) -> None:
    by_name = json.loads(PAGE.read_text(encoding="utf-8"))
    sample = index["species"][:50]
    for row in sample:
        item = by_name.get(builder.norm(row["name"]))
        assert item and item["rank"] == "species"
        assert item["slug"] == row["slug"]


def test_viewer_supports_species_route() -> None:
    html = VIEWER.read_text(encoding="utf-8")
    assert re.search(r"\^\(family\|genus\|species\)", html)
    assert "species_index.json" in html
    assert "dpv-sec-" in html
    assert "DPV_IMG_BASE" in html
    assert "tree-species" in html and "属未指定" in html
    assert 'id="namemode"' in html and "primarySpeciesName" in html
    assert 'id="detail-tabs"' in html and "detailTabsHtml" in html
    assert "eppoPanel" in html
    assert 'id: "vz"' in html and 'id: "eppo"' in html
    assert "eppoExtrasHtml" in html and "eppo_extras/" in html
