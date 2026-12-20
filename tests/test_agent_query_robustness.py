# -*- coding: utf-8 -*-
"""Regression tests for agent query-argument robustness and host matching."""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
API = ROOT / "src/web/api_gateway"
if str(API) not in sys.path:
    sys.path.insert(0, str(API))

from agent_runtime.pvdb_tools import _api_catalog, _fetch_document, _filter_params, _get_record, _split_group_by  # noqa: E402


def test_group_by_and_filters_accept_json_strings():
    assert _split_group_by('["species", "product"]') == ["species", "product"]
    assert _split_group_by("species,product") == ["species", "product"]
    assert _filter_params('{"Species":"Begomovirus coheni"}', None,
                          {"group_by": "Level"}) == {
        "Species": "Begomovirus coheni", "group_by": "Level"}


def test_api_catalog_returns_custom_endpoint_group():
    class FakeApi:
        def get_json(self, path, params=None):
            assert path == ""
            return {
                "modules": {"hosts": {"label": "Hosts", "datasets": []}},
                "custom_endpoints": [
                    {"endpoint": "/api/v1/compounds", "method": "GET"},
                    {"endpoint": "/api/v1/chem/compounds", "method": "GET"},
                    {"endpoint": "/api/v1/health", "method": "GET"},
                ],
            }
    cat = _api_catalog(FakeApi(), {"module": "compounds"})
    assert [x["endpoint"] for x in cat["custom_endpoints"]] == ["/api/v1/compounds"]
    cat2 = _api_catalog(FakeApi(), {"module": "chem"})
    assert [x["endpoint"] for x in cat2["custom_endpoints"]] == ["/api/v1/chem/compounds"]


def test_virus360_cmv_host_range_prefers_species_over_segment_row():
    import virus360
    spec = importlib.util.spec_from_file_location("vn", str(ROOT / "virus_names.py"))
    vn = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(vn)
    prof = virus360.build_profile("Cucumber mosaic virus", str(ROOT), vn.names, "")
    assert prof["ok"] is True
    assert prof["sections"]["hosts"]["num_hosts"] == 474
    assert prof["sections"]["hosts"]["quality"]["taxonomy_resolved_species_taxids"] >= 400


def test_fetch_document_redirects_legacy_sequence_path():
    class FakeApi:
        def get_json(self, path, params=None):
            assert path == "reference/sequence"
            assert params == {"accessions": "AJ489258.1", "format": "json", "source": "auto"}
            return {"meta": {"returned": 1}, "data": [{"accession": "AJ489258.1"}]}

    out = _fetch_document(FakeApi(), {"path": "pamir/genomes/AJ489258.1"})
    assert out["redirected_from"] == "pamir/genomes/AJ489258.1"
    assert out["use"] == "get_sequence"
    assert out["sequence"]["data"][0]["accession"] == "AJ489258.1"


def test_get_record_missing_external_literature_returns_structured_absence():
    from agent_runtime.envelope import ToolError

    class FakeApi:
        def get_json(self, path, params=None):
            raise ToolError("not_found", "no record at " + path)

    out = _get_record(FakeApi(), {"dataset": "literature.papers", "key": "40990691"})
    assert out["found"] is False
    assert out["key"] == "40990691"
    assert "external evidence" in out["note"]
