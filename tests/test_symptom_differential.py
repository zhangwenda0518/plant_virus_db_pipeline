# -*- coding: utf-8 -*-
"""宿主 + 症状 鉴别索引回归测试。

Run: python -m pytest tests/test_symptom_differential.py -q
"""
import importlib.util
import json
import os
import re
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

BUILD = os.path.join(ROOT, "src/tools/symptom_differential", "build_index.py")
DATA = os.path.join(ROOT, "data", "site", "symptom_differential.json")


@pytest.fixture(scope="module")
def bd():
    if not os.path.exists(BUILD) or not os.path.exists(DATA):
        pytest.skip("symptom differential index not built")
    spec = importlib.util.spec_from_file_location("symptom_differential_build", BUILD)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    with open(DATA, encoding="utf-8") as fh:
        payload = json.load(fh)
    mod._PAYLOAD = payload
    return mod, payload


@pytest.fixture(scope="module")
def scope():
    import plant_scope
    return plant_scope.load_scope()["species"]


def test_scope_and_record_taxonomy(bd, scope):
    _mod, payload = bd
    assert payload["meta"]["scope"] == "plant_virus"
    assert payload["meta"]["records"] == len(payload["records"])
    for rec in payload["records"]:
        assert rec["virus"] in scope, rec["virus"]
        scoped = scope[rec["virus"]]
        # Missing taxonomy is displayed as "Unassigned" in some layers and as
        # an empty string in the scope; both mean the same thing.
        assert (rec["family"] or "Unassigned") == (scoped["family"] or "Unassigned"), rec["virus"]
        assert (rec["genus"] or "Unassigned") == (scoped["genus"] or "Unassigned"), rec["virus"]
        rec_missing = bool(rec["taxonomy_missing"]) or rec["family"] in ("", "Unassigned")
        scope_missing = bool(scoped["taxonomy_missing"]) or scoped["family"] in ("", "Unassigned")
        assert rec_missing == scope_missing, rec["virus"]


def test_no_animal_hosts(bd):
    _mod, payload = bd
    for rec in payload["records"]:
        for host in rec["hosts"]:
            assert not re.match(r"^(Homo|Mus|Rattus)(\s|$)", host), (rec["id"], host)
    for host in payload["hosts"]:
        assert not re.match(r"^(Homo|Mus|Rattus)(\s|$)", host["name"]), host


def test_indexes_cover_all_records(bd):
    _mod, payload = bd
    ids = {rec["id"] for rec in payload["records"]}
    assert len(ids) == len(payload["records"])
    covered = set()
    for tag, refs in payload["symptom_index"].items():
        assert tag in {x["key"] for x in payload["lexicon"]}
        for rid in refs:
            assert rid in ids, (tag, rid)
        covered.update(refs)
    for host_key, refs in payload["host_index"].items():
        assert host_key == host_key.casefold()
        for rid in refs:
            assert rid in ids, (host_key, rid)
        covered.update(refs)
    assert covered == ids


def test_query_tomato_mosaic(bd):
    mod, _payload = bd
    results = mod.query("Solanum lycopersicum", ["mosaic"], include_review=False, limit=20)
    assert results
    first = results[0]
    assert first["matched_host"]
    assert "mosaic" in first["matched_symptoms"]
    assert first["score"] > 0
    assert all(not r["needs_review"] for r in results)


def test_query_chinese_alias(bd):
    mod, _payload = bd
    results = mod.query("番茄", ["花叶"], include_review=False, limit=5)
    assert results
    assert results[0]["matched_host"]


def test_unmatched_counts(bd):
    _mod, payload = bd
    meta = payload["meta"]
    assert meta["unmatched"] == sum(meta["unmatched_by_source"].values())
    assert meta["unmatched_names"] >= len(payload["unmatched"])
    assert len(payload["unmatched"]) <= 50
    counts = [item["count"] for item in payload["unmatched"]]
    assert counts == sorted(counts, reverse=True)
    assert sum(counts) <= meta["unmatched"]
    for item in payload["unmatched"]:
        assert item["reason"] == "not_in_plant_scope"
        assert item["count"] >= 1
