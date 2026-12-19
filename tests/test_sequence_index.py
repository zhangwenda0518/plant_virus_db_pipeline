# -*- coding: utf-8 -*-
"""Unit tests for the /sequences index behind the Evolution database view.

Run::

    python -m pytest tests/test_sequence_index.py -q
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src/web/tools" / "vgv_jobs"))

import sequence_index  # noqa: E402


META = {
    "NC_001497.1": {
        "date": "2019-05-01", "date_source": "collection",
        "region": "USA", "geo_location": "USA: California", "host": "Brassica oleracea",
        "species": "Caulimovirus tessellobrassicae", "family": "Caulimoviridae",
        "genus": "Caulimovirus", "segment": "DNA", "molecule": "dsDNA-RT",
        "complete": "complete", "length": "8019",
    },
    "NC_002034.1": {
        "date": "2001", "date_source": "release",
        "region": "Japan", "geo_location": "Japan: Tokyo", "host": "Cucumis sativus",
        "species": "Cucumovirus CMV", "family": "Bromoviridae", "genus": "Cucumovirus",
        "segment": "RNA1", "molecule": "ssRNA(+)", "complete": "complete", "length": "3357",
    },
    "M12345.1": {
        "date": "", "date_source": "",
        "region": "", "geo_location": "", "host": "Solanum lycopersicum",
        "species": "Tobamovirus tabaci", "family": "Virgaviridae", "genus": "Tobamovirus",
        "segment": "RNA", "molecule": "ssRNA(+)", "complete": "partial", "length": "826",
    },
}

RAW = """NC_001497.1\tCaulimovirus tessellobrassicae
NC_002034.1\tCucumovirus CMV
M12345.1\tTobamovirus tabaci
"""


def make_index(tmp_path):
    path = tmp_path / "acc_species.tsv"
    path.write_text(RAW, encoding="utf-8")
    return sequence_index.SequenceIndex(
        META, str(path), aliases={"Tobamovirus tabaci": ["Tobacco mosaic virus"]})


def test_keyword_matches_species_and_alias(tmp_path):
    index = make_index(tmp_path)
    assert len(index.filter(q="cauliflower mosaic")) == 0
    assert len(index.filter(q="tobacco mosaic")) == 1
    assert index.filter(q="tobacco mosaic")[0]["acc"] == "M12345.1"
    assert len(index.filter(q="NC_002034")) == 1


def test_complete_year_and_region_filters(tmp_path):
    index = make_index(tmp_path)
    assert len(index.filter(complete="complete")) == 2
    assert len(index.filter(complete="partial")) == 1
    assert len(index.filter(year_from=2010)) == 1
    assert len(index.filter(country="usa")) == 1
    assert len(index.filter(family="Virgaviridae")) == 1


def test_pagination_and_sort(tmp_path):
    index = make_index(tmp_path)
    rows = index.sort(index.filter(), "acc", "asc")
    first = index.page(rows, 1, 2)
    second = index.page(rows, 2, 2)
    assert first["total"] == 3
    assert first["pages"] == 2
    assert [row["acc"] for row in first["rows"]] == ["M12345.1", "NC_001497.1"]
    assert [row["acc"] for row in second["rows"]] == ["NC_002034.1"]


def test_csv_has_bom_and_header(tmp_path):
    index = make_index(tmp_path)
    text = "".join(index.iter_csv(index.sort(index.filter(), "acc", "asc")))
    assert text.startswith("\ufeffAccession,Species,Family")
    lines = text.splitlines()
    assert len(lines) == 4
    assert lines[1].startswith("M12345.1,Tobamovirus tabaci,")


def test_facets_include_expected_values(tmp_path):
    facets = make_index(tmp_path).facets()
    assert facets["total"] == 3
    assert {item["value"] for item in facets["families"]} == {
        "Caulimoviridae", "Bromoviridae", "Virgaviridae"}
    assert facets["year_min"] == 2001
    assert facets["year_max"] == 2019
