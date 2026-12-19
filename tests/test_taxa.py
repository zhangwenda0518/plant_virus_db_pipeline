# -*- coding: utf-8 -*-
"""Guards for the family / genus knowledge base.

The suite skips when the builder has not run yet::

    python scripts/build_taxa_kb.py --all
    python -m pytest tests/test_taxa.py -q

What is enforced:

* every family and genus in the local snapshot has a page;
* species counts reconcile with the 5,098-row coverage matrix;
* provisional families point at a real base family;
* ICTV excerpts are sanitised (no scripts / images / inline handlers);
* ViralZone payloads point at existing mirrored ids;
* the catalogue and ``by_name`` index agree;
* the viewer page reads the same JSON paths.
"""
from __future__ import annotations

import csv
import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
TAXA = ROOT / "data" / "site" / "taxa"
INDEX_PATH = TAXA / "index.json"
PAGE_PATH = ROOT / "src/web/site" / "taxa" / "index.html"

pytestmark = pytest.mark.skipif(
    not INDEX_PATH.exists(),
    reason="taxa KB not built (run scripts/build_taxa_kb.py --all)",
)

EXPECTED_SPECIES = 5058


@pytest.fixture(scope="module")
def index() -> dict:
    return json.loads(INDEX_PATH.read_text(encoding="utf-8"))


def test_meta_counts(index: dict) -> None:
    counts = index["meta"]["counts"]
    assert counts["plant_families"] == 100
    assert counts["formal_families"] == 80
    assert counts["unclassified_families"] == 19
    assert counts["genera"] == 265
    assert counts["local_genera"] == 264
    assert counts["msl41_only_genera"] == 1
    assert counts["unassigned_species"] == 163
    assert counts["species_family_total"] == EXPECTED_SPECIES
    assert 0 < counts["species_genus_total"] <= EXPECTED_SPECIES
    # Canonical ICTV baseline view (44/201/2645 after Discoviridae +
    # 7 curated Flaviviridae species); the local info layer remains
    # available through the scope filter.
    assert counts["msl41_families"] == 44
    assert counts["msl41_genera"] == 201
    assert counts["msl41_species"] == 2645
    assert counts["families_with_ictv"] >= 40
    assert counts["genera_with_ictv"] >= 100
    assert counts["families_with_viralzone"] >= 30
    assert counts["genera_with_viralzone"] >= 110


def test_msl41_reference_flags(index: dict) -> None:
    families = [t for t in index["taxa"] if t["rank"] == "family" and t["msl41"]]
    genera = [t for t in index["taxa"] if t["rank"] == "genus" and t["msl41"]]
    assert len(families) == 44
    assert len(genera) == 201
    # 2,638 VMR species are assigned to a genus; the 7 curated Flaviviridae
    # species are currently genus-unassigned (2,638 + 7 = 2,645 total).
    assert sum(item["msl41_species"] for item in genera) == 2638


def test_index_entries_are_unique_and_consistent(index: dict) -> None:
    taxa = index["taxa"]
    keys = [(item["rank"], item["slug"]) for item in taxa]
    assert len(keys) == len(set(keys))
    for item in taxa:
        assert item["rank"] in ("family", "genus")
        if item["species"] == 0:
            assert item["name"] in {"Betagymnorhavirus", "Orthodiscovirus", "Discoviridae"}
            assert item["msl41"]
        else:
            assert item["species"] > 0
        path = TAXA / item["rank"] / (item["slug"] + ".json")
        assert path.exists(), path
        record = json.loads(path.read_text(encoding="utf-8"))
        assert record["name"] == item["name"]
        assert record["rank"] == item["rank"]
        assert record["counts"]["species"] == item["species"]
        assert len(record["species"]) == item["species"]


def test_family_records(index: dict) -> None:
    by_name = {item["name"]: item for item in index["taxa"]}
    for item in index["taxa"]:
        if item["rank"] != "family":
            continue
        record = json.loads((TAXA / "family" / (item["slug"] + ".json"))
                            .read_text(encoding="utf-8"))
        assert record["lineage"], record["name"]
        if record["provisional"]:
            assert record["base_family"]
            # The base family may not itself have a page (e.g. only an
            # "unclassified Astroviridae" group exists in the snapshot).
            if record["base_family"] in by_name:
                assert by_name[record["base_family"]]["rank"] == "family"
        assert isinstance(record["genera"], list)
        assert sum(g["species"] for g in record["genera"]) <= record["counts"]["species"]
        for genus in record["genera"]:
            assert (TAXA / "genus" / (genus["slug"] + ".json")).exists()


def test_genus_records(index: dict) -> None:
    families = {item["name"] for item in index["taxa"] if item["rank"] == "family"}
    for item in index["taxa"]:
        if item["rank"] != "genus":
            continue
        record = json.loads((TAXA / "genus" / (item["slug"] + ".json"))
                            .read_text(encoding="utf-8"))
        assert record["family"]
        assert record["family"] in families
        assert record["lineage"].get("genus") == record["name"]


def test_ictv_html_is_sanitised(index: dict) -> None:
    bad = re.compile(r"<(script|img|iframe|style|form)\b|on\w+\s*=|javascript:", re.I)
    checked = 0
    for item in index["taxa"]:
        if not item["ictv"]:
            continue
        record = json.loads((TAXA / item["rank"] / (item["slug"] + ".json"))
                            .read_text(encoding="utf-8"))
        ictv = record.get("ictv") or {}
        for section in ictv.get("sections") or []:
            assert not bad.search(section["html"]), (record["name"], section["title"])
            checked += 1
    assert checked > 100


def test_viralzone_payloads(index: dict) -> None:
    vz = json.loads((ROOT / "data" / "site" / "viralzone" / "plant_factsheets.json")
                    .read_text(encoding="utf-8"))["factsheets"]
    checked = 0
    for item in index["taxa"]:
        record = json.loads((TAXA / item["rank"] / (item["slug"] + ".json"))
                            .read_text(encoding="utf-8"))
        payload = record.get("viralzone")
        if not payload:
            continue
        assert str(payload["id"]) in vz
        assert payload["url"].endswith("/" + str(payload["id"]))
        checked += 1
    assert checked > 120


def test_by_name_index(index: dict) -> None:
    by_name = json.loads((TAXA / "by_name.json").read_text(encoding="utf-8"))
    family_genus = {k: v for k, v in by_name.items()
                    if v.get("rank") in ("family", "genus")}
    assert len(family_genus) == len(index["taxa"])
    for name, item in family_genus.items():
        assert name == name.lower()
        assert (TAXA / item["rank"] / (item["slug"] + ".json")).exists()
    # build_taxa_species.py 追加 species 条目；存在种级索引时二者必须一致。
    species_index = TAXA / "species_index.json"
    if species_index.exists():
        meta = json.loads(species_index.read_text(encoding="utf-8"))["meta"]
        species = [v for v in by_name.values() if v.get("rank") == "species"]
        expected = index["meta"].get("species_by_name", meta["count"])
        assert len(species) == expected
        assert all((TAXA / "species" / (v["slug"] + ".json")).exists()
                   for v in species[:50])


def test_ictv_figures(index: dict) -> None:
    mirrored = 0
    permission = 0
    for item in index["taxa"]:
        if not item["ictv"]:
            continue
        record = json.loads((TAXA / item["rank"] / (item["slug"] + ".json"))
                            .read_text(encoding="utf-8"))
        for fig in (record.get("ictv") or {}).get("figures") or []:
            assert fig["caption"]
            assert fig["url"].startswith("https://ictv.global/")
            if fig.get("mirror"):
                assert fig.get("local"), fig["url"]
                path = TAXA / fig["local"]
                assert path.exists() and path.stat().st_size > 0, path
                mirrored += 1
            else:
                assert not fig.get("local")
                permission += 1
    assert mirrored >= 150
    assert permission >= 1


def test_viewer_page_uses_taxa_data() -> None:
    html = PAGE_PATH.read_text(encoding="utf-8")
    assert "../data/taxa/index.json" in html
    assert "../data/taxa/" in html
    assert "ICTV" in html and "DPV" in html
    assert "/lib/site-nav.js" in html
    assert "#family/" in html and "#genus/" in html
    assert "initZoom" in html and "zstage" in html
    assert "ictv-figs" in html
    assert "MSL41" in html and "msl41" in html


def test_extra_family_host_audit() -> None:
    tsv = TAXA / "extra_family_host_audit.tsv"
    summary_path = TAXA / "extra_family_host_audit_summary.json"
    assert tsv.exists() and summary_path.exists()
    with tsv.open(encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh, delimiter="\t"))
    assert len(rows) == 55
    assert {row["family"] for row in rows} == {
        "Ambiguiviridae", "Atkinsviridae", "Chrysoviridae",
        "Deltaflexiviridae", "Duinviridae", "Fiersviridae", "Flaviviridae",
        "Gammaflexiviridae", "Genomoviridae", "Iridoviridae",
        "Kanorauviridae", "Nodaviridae", "Peribunyaviridae", "Pestiviridae",
        "Phypoliviridae", "Polymycoviridae", "Pseudototiviridae",
        "Solspiviridae", "Togaviridae",
    }
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    assert summary["by_verdict"] == {
        "unresolved": 18,
        "non_plant_host": 12,
        "mixed_family": 1,
        "non_plant_family": 24,
    }


def test_genus_family_fallback_has_content() -> None:
    """Missing genus chapters must embed the family report, not just link."""
    found = 0
    for path in (TAXA / "genus").glob("*.json"):
        record = json.loads(path.read_text(encoding="utf-8"))
        if not (record.get("ictv") or {}).get("family_fallback"):
            continue
        found += 1
        ictv = record["ictv"]
        assert ictv.get("available")
        assert ictv.get("fallback_family")
        assert ictv.get("sections"), record["name"]
        assert ictv.get("figures"), record["name"]
        break
    assert found, "no genus page uses the family fallback"


def test_viralzone_payload_keeps_species_and_protein_groups() -> None:
    checked_species = checked_groups = 0
    for path in (TAXA / "family").glob("*.json"):
        record = json.loads(path.read_text(encoding="utf-8"))
        vz = record.get("viralzone")
        if not vz:
            continue
        if vz.get("species"):
            checked_species += 1
            assert vz.get("species_count") == len(vz["species"])
        if (vz.get("uniprot") or {}).get("groups"):
            checked_groups += 1
    assert checked_species >= 20
    assert checked_groups >= 20


def test_source_crosswalk_and_viralzone_fallback() -> None:
    path = TAXA / "source_crosswalk.tsv"
    assert path.exists()
    with path.open(encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh, delimiter="\t"))
    assert len(rows) == 365
    by_name = {row["name"]: row for row in rows}
    assert by_name["Alphaflexiviridae"]["viralzone_id"] == "738"
    assert by_name["Alphaflexiviridae"]["ictv_url"].endswith(
        "/alphaflexiviridae/alphaflexiviridae")
    assert by_name["Allexivirus"]["viralzone_id"] == "266"
    assert by_name["Allexivirus"]["ictv_url"].endswith(
        "/alphaflexiviridae/alphaflexiviridae/allexivirus")
    fallback = [row for row in rows
                if row["rank"] == "genus" and row["viralzone_match"] == "family_fallback"]
    assert len(fallback) >= 50


def test_ictv_figures_are_section_anchored() -> None:
    record = json.loads((TAXA / "family" / "alphaflexiviridae.json")
                        .read_text(encoding="utf-8"))
    figs = record["ictv"]["figures"]
    assert figs
    for fig in figs:
        assert fig.get("section_top"), fig.get("caption")
    titles = {section["title"] for section in record["ictv"]["sections"]}
    assert any(fig["section_top"] in titles for fig in figs)
