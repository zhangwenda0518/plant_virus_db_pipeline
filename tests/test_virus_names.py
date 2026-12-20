# -*- coding: utf-8 -*-
"""Regression tests for the shared virus-name search (ICTV <-> NCBI + fuzzy).

Run: python -m pytest tests/test_virus_names.py -q
"""
import json
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from virus_names import VirusNameIndex, names  # noqa: E402
from scripts.build_virus_alias_index import _plausible_name  # noqa: E402


@pytest.fixture(scope="module")
def idx():
    names.load()
    if not names.ready:
        pytest.skip("data/site/virus_aliases.json not built")
    return names


def test_index_is_populated(idx):
    assert len(idx.canon) > 5000
    assert len(idx.alias) > 10000
    assert idx.path and os.path.exists(idx.path)


def test_ictv_query_matches_ncbi_row(idx):
    assert idx.matches("Orthotospovirus tomatomaculae", "Tomato spotted wilt virus")


def test_ncbi_query_matches_ictv_row(idx):
    assert idx.matches("Tomato spotted wilt virus", "Orthotospovirus tomatomaculae")


def test_abbreviation(idx):
    assert idx.matches("TSWV", "Tomato spotted wilt virus")
    assert idx.matches("TSWV", "Orthotospovirus tomatomaculae")


def test_typo_is_tolerated(idx):
    assert idx.matches("tomato spoted wilt", "Tomato spotted wilt virus")
    assert idx.matches("orthotospovirus tomatomaculi", "Orthotospovirus tomatomaculae")


def test_neighbour_species_is_not_conflated(idx):
    assert not idx.matches("Orthotospovirus tomatomaculae", "Orthotospovirus tomatoflavi")
    assert not idx.matches("TSWV", "Ilarvirus TSV")


def test_accession_is_not_fuzzy_matched(idx):
    assert not idx.matches("NC_001234", "Tomato spotted wilt virus")
    assert idx.close_terms("NC_001234") == []


def test_expand_returns_both_naming_systems(idx):
    terms = idx.expand("TSWV")
    lowered = {t.lower() for t in terms}
    assert "orthotospovirus tomatomaculae" in lowered

    terms = idx.expand("Orthotospovirus tomatomaculae")
    lowered = {t.lower() for t in terms}
    assert "tomato spotted wilt virus" in lowered

    # Bare geographic isolate tags must not leak into LIKE expansion.
    assert "brazil" not in {t.lower() for t in idx.expand("ToCMoV")}


def test_junk_titles_are_not_canonical(idx):
    lowered = {c.lower() for c in idx.canon}
    for junk in ("aab descr plant virus", "abstract a new virus",
                 "discovering potato leafroll virus"):
        assert junk not in lowered


def test_plausible_name_filter():
    assert _plausible_name("Tomato spotted wilt virus")
    assert _plausible_name("Orthotospovirus tomatomaculae")
    assert not _plausible_name("AAB Description Plant Virus")
    assert not _plausible_name("Cucumber mosaic virus (strain Mf)")
    assert not _plausible_name("Abstract\nA new virus")


def test_alias_json_schema():
    with open(os.path.join(ROOT, "data", "site", "virus_aliases.json"), encoding="utf-8") as fh:
        doc = json.load(fh)
    assert doc["v"] == 1
    assert isinstance(doc["canon"], list) and isinstance(doc["alias"], dict)
    # alias values are either one index or a short list of indices
    for key, val in list(doc["alias"].items())[:500]:
        if isinstance(val, list):
            assert 1 <= len(val) <= 8, (key, val)
            assert all(isinstance(i, int) and 0 <= i < len(doc["canon"]) for i in val)
        else:
            assert isinstance(val, int) and 0 <= val < len(doc["canon"])


def test_chinese_query_resolves_to_both_naming_systems(idx):
    assert idx.matches("烟草花叶病毒", "Tobacco mosaic virus")
    terms = idx.expand("烟草花叶病毒")
    lowered = {t.lower() for t in terms}
    assert "tobacco mosaic virus" in lowered

    assert idx.matches("番茄斑萎病毒", "Tomato spotted wilt virus")
    assert idx.matches("番茄斑萎病毒", "Orthotospovirus tomatomaculae")
    assert idx.matches("水稻条纹病毒", "Rice stripe virus")
    assert idx.matches("马铃薯纺锤块茎类病毒", "Potato spindle tuber viroid")


def test_chinese_dictionary_is_loaded(idx):
    doc = json.load(
        open(os.path.join(ROOT, "data", "site", "virus_aliases.json"), encoding="utf-8")
    )
    zh_keys = [k for k in doc["alias"] if any("\u4e00" <= c <= "\u9fff" for c in k)]
    assert len(zh_keys) >= 100
