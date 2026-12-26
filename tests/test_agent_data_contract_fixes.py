# -*- coding: utf-8 -*-
"""Data/contract fixes: structure index counts, OneKP, virus360 aliases,
submit_analysis guard, step budget and fast-lookup/scenario UI wiring."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
for extra in (ROOT / "src/agent", ROOT / "src/web/api_gateway",
              ROOT / "src/tools/virus_primer",
              ROOT / "src/web/tools"):
    if str(extra) not in sys.path:
        sys.path.insert(0, str(extra))

from agent_runtime.envelope import ToolError  # noqa: E402
from agent_runtime.registry import CallContext, Tool, ToolRegistry  # noqa: E402


def _api_client():
    import app as gateway_app
    return gateway_app.app.test_client()


def test_structure_index_summary_matches_gold_counts():
    c = _api_client()
    gold = {
        "Barley stripe mosaic virus": (2, 7, 16, 25),
        "Bean-pod mottle virus": (3, 0, 1, 4),
        "Brome mosaic virus": (8, 3, 4, 15),
        "Cauliflower mosaic virus": (2, 2, 12, 16),
    }
    for name, (pdb, afdb, rvpsd, total) in gold.items():
        r = c.get("/api/v1/structures/uniprot/summary/" + name.replace(" ", "%20"))
        assert r.status_code == 200, r.get_data(as_text=True)
        counts = r.get_json()["data"]["counts"]
        assert (counts["pdb"], counts["afdb"], counts["rvpsd"], counts["total"]) == (
            pdb, afdb, rvpsd, total), (name, counts)
    # alias queries (acronym / ICTV binomial / common name) converge
    got = []
    for q in ("ToBRFV", "Tobamovirus fructirugosum", "Tomato brown rugose fruit virus"):
        r = c.get("/api/v1/structures/uniprot/summary/" + q.replace(" ", "%20"))
        assert r.status_code == 200, (q, r.get_data(as_text=True))
        got.append(r.get_json()["data"]["counts"])
    assert got[0] == got[1] == got[2]
    assert c.get("/api/v1/structures/uniprot/summary/Xyzzy%20nonexistent").status_code == 404


def test_onekp_and_structure_index_datasets_registered():
    c = _api_client()
    r = c.get("/api/v1/onekp/associations?q=Agave%20yellow%20streak%20virus%20Jalisco%201")
    assert r.status_code == 200
    rows = r.get_json()["data"]
    assert len(rows) == 1 and rows[0]["category"] == "Known (host match)"
    assert rows[0]["host_species"] == "Agave tequilana"
    r2 = c.get("/api/v1/structures/uniprot.index?q=Barley%20stripe%20mosaic%20virus&page_size=3")
    assert r2.status_code == 200
    meta = r2.get_json()["meta"]
    assert meta["total"] == 41
    row = r2.get_json()["data"][0]
    assert {"accession", "organism", "pdb_ids", "afdb_model", "rvpsd_model"} <= set(row)


def test_virus360_alias_resolution_converges():
    import store
    import virus360
    names = store._VIRUS_NAMES.names
    virus360._Idx.loaded = False
    virus360._Idx.ensure(ROOT)
    resolved = [virus360._resolve(q, names) for q in
                ("ToBRFV", "Tobamovirus fructirugosum", "Tomato brown rugose fruit virus")]
    for ident in resolved:
        assert ident["canonical"] == "tomato brown rugose fruit virus"
        assert ident["ictv_species"] == "tobamovirus fructirugosum"
        assert "tobrfv" in ident["acronyms"]
        species, _related = virus360._split_needles(ident)
        assert "tomato brown rugose fruit virus" in species
        assert "tobamovirus fructirugosum" in species
        assert "tobrfv" in ident["acronyms"]
    assert len({tuple(virus360._split_needles(i)[0]) for i in resolved}) == 1
    # TYLCV still prefers the curated common name and excludes siblings from needles
    tylcv = virus360._resolve("TYLCV", names)
    assert tylcv["canonical"] == "tomato yellow leaf curl virus"
    sp, rel = virus360._split_needles(tylcv)
    assert not any("oman virus" in n or "sardinia virus" in n for n in sp)


def test_onekp_association_tool_reads_dataset():
    import agent_runtime.pvdb_tools as pvdb_tools

    class _FakeApi:
        def get_json(self, path, params=None):
            assert path == "onekp/associations"
            return {"data": [
                {"virus": "Agave yellow streak virus Jalisco 1", "host_species": "Agave tequilana",
                 "host_genus": "Agave", "host_family": "Agavaceae", "category": "Known (host match)",
                 "detail": "Host documented", "coverage": "64.8", "depth": "10", "reads": "5", "tpm": "2"},
                {"virus": "Agave yellow streak virus Jalisco 1", "host_species": "Yucca aloifolia",
                 "host_genus": "Yucca", "host_family": "Asparagaceae", "category": "Novel association",
                 "detail": "Not in known range", "coverage": "12", "depth": "2", "reads": "1", "tpm": "0.5"},
            ]}

    out = pvdb_tools._onekp_association(_FakeApi(), {"virus": "Agave yellow streak virus Jalisco 1",
                                                     "host": "Agave tequilana"})
    assert out["matched"] is True and out["category"] == "Known (host match)"
    assert out["n_records"] == 1 and out["host_taxonomy"]["host_genus"] == "Agave"
    miss = pvdb_tools._onekp_association(_FakeApi(), {"virus": "Agave yellow streak virus Jalisco 1",
                                                      "host": "Rosa chinensis"})
    assert miss["matched"] is False and "Agave tequilana" in miss["suggested_hosts"]
    unknown = pvdb_tools._onekp_association(_FakeApi(), {"virus": "No such virus 999"})
    assert unknown["matched"] is False and unknown["n_records"] == 0


def test_submit_analysis_rejects_non_end_to_end_tools(tmp_path):
    import agent_runtime.pvdb_tools as pvdb_tools
    from agent_runtime.tasks import TaskStore

    reg = pvdb_tools.build_registry(api=pvdb_tools.ApiClient("http://127.0.0.1:1/api/v1"),
                                    task_store=TaskStore(str(tmp_path / "tasks.db")))
    tool = reg.get("submit_analysis")
    assert tool is not None
    assert tool.input_schema["properties"]["tool"]["enum"] == ["end_to_end"]
    for bad in ("taxablast", "identify", "orfann"):
        text, is_error = reg.call("submit_analysis",
                                  {"tool": bad, "fasta": ">a\nACGTACGT"},
                                  CallContext(token_id="t"))
        assert is_error, (bad, text)
        env = json.loads(text)
        assert env["error"]["code"] == "invalid_arguments"
        assert "end_to_end" in env["error"]["message"]
    brief = reg.call("list_analysis_tools", {}, CallContext(token_id="t"))[0]
    tools = {t["id"]: t for t in json.loads(brief)["data"]["tools"]}
    assert tools["end_to_end"]["server_submittable"] is True
    assert tools["taxablast"]["server_submittable"] is False


def test_main_agent_has_no_default_max_steps_cap():
    import agent_chat
    assert not hasattr(agent_chat, "MAX_STEPS_DEFAULT")
    assert not hasattr(agent_chat, "MAX_STEPS_CAP")
    assert not hasattr(agent_chat, "default_max_steps")
    js = (ROOT / "src/web/site/agent/agent.js").read_text(encoding="utf-8")
    assert "maxSteps" not in js and "max_steps: Number(state.maxSteps)" not in js
    ws = (ROOT / "src/tools/virus_primer/agent_workspace.py").read_text(encoding="utf-8")
    assert '"max_steps": 16' not in ws


def test_fast_lookup_and_scenarios_are_wired_in_frontend():
    js = (ROOT / "src/web/site/agent/agent.js").read_text(encoding="utf-8")
    html = (ROOT / "src/web/site/agent/index.html").read_text(encoding="utf-8")
    css = (ROOT / "src/web/site/agent/agent.css").read_text(encoding="utf-8")
    for token in ("detectFastLookup", "renderFastLookup", "/api/agent/fast",
                  "renderScenarioStrip", "openScenarioDialog", "runScenario",
                  "workflowStepCard(step", "force_data_cards"):
        assert token in js, token
    assert 'id="workflow-scenarios"' in html
    assert ".ag-scenario-card" in css and ".ag-quick-badge" in css
    assert "workflow-scenarios" in js

def test_find_viruses_with_structures_tool():
    import agent_runtime.pvdb_tools as pvdb_tools

    class _FakeApi:
        def get_json(self, path, params=None):
            if path == "vectors/triplets":
                assert params.get("Virus Family") == "Caulimoviridae"
                assert params.get("Vector") == "Myzus persicae"
                return {"data": [
                    {"Virus Name": "Cauliflower mosaic virus", "Virus Genus": "Caulimovirus",
                     "Virus Family": "Caulimoviridae", "Vector": "Myzus persicae",
                     "Virus Host": "Brassica oleracea", "evidence_status": "verified_fulltext"},
                    {"Virus Name": "No-structure virus", "Virus Genus": "X",
                     "Virus Family": "Caulimoviridae", "Vector": "Myzus persicae",
                     "Virus Host": "Brassica oleracea", "evidence_status": "verified_fulltext"},
                ]}
            from urllib.parse import unquote
            if path.startswith("structures/uniprot/summary/"):
                who = unquote(path[len("structures/uniprot/summary/"):])
                if who == "Cauliflower mosaic virus":
                    return {"data": {"counts": {"pdb": 2, "afdb": 2, "rvpsd": 12, "total": 16},
                                     "species": [{"organism": "Cauliflower mosaic virus"}]}}
                raise ToolError("not_found", "no match")
            raise AssertionError("unexpected path " + str(path))

    out = pvdb_tools._find_structured_viruses(_FakeApi(), {
        "family": "Caulimoviridae", "vector": "Myzus persicae"})
    assert out["candidates"] == 2 and out["checked"] == 2
    assert [m["virus"] for m in out["matches"]] == ["Cauliflower mosaic virus"]
    assert out["matches"][0]["structure_index_counts"]["total"] == 16
    assert out["matches"][0]["evidence_status"] == ["verified_fulltext"]
    assert out["candidates_without_structure"] == ["No-structure virus"]
    with pytest.raises(ToolError):
        pvdb_tools._find_structured_viruses(_FakeApi(), {})


def test_quick_hint_is_wired_in_frontend():
    js = (ROOT / "src/web/site/agent/agent.js").read_text(encoding="utf-8")
    html = (ROOT / "src/web/site/agent/index.html").read_text(encoding="utf-8")
    css = (ROOT / "src/web/site/agent/agent.css").read_text(encoding="utf-8")
    assert 'id="quick-hint"' in html
    assert ".ag-quick-hint" in css
    assert "function updateQuickHint" in js and "updateQuickHint();" in js


def test_get_structures_family_coverage_counts():
    import agent_runtime.pvdb_tools as pvdb_tools

    class _FakeApi:
        def get_json(self, path, params=None):
            if path == "taxonomy/species":
                if params["Family"] != "Geminiviridae":
                    return {"meta": {"total": 0}, "data": []}
                return {"meta": {"total": 3}, "data": [
                    {"Species": "Begomovirus a", "Genus": "Begomovirus",
                     "Family": "Geminiviridae", "virus_id": "PVDB-V001"},
                    {"Species": "Begomovirus b", "Genus": "Begomovirus",
                     "Family": "Geminiviridae", "virus_id": "PVDB-V002"},
                    {"Species": "Mastrevirus c", "Genus": "Mastrevirus",
                     "Family": "Geminiviridae", "virus_id": "PVDB-V003"},
                ]}
            if path == "structures/uniprot.coverage":
                return {"meta": {"total": 3}, "data": [
                    {"organism": "Happy virus", "virus_id": "PVDB-V001", "n_proteins": 10,
                     "n_pdb": 1, "n_afdb": 0, "n_rvpsd": 2, "n_af3": 1, "n_esm": 0,
                     "n_homology": 5, "n_own_structure": 10, "n_any": 10, "n_none": 0},
                    {"organism": "Happy strain", "virus_id": "PVDB-V001", "n_proteins": 4,
                     "n_pdb": 0, "n_afdb": 0, "n_rvpsd": 0, "n_af3": 0, "n_esm": 4,
                     "n_homology": 0, "n_own_structure": 4, "n_any": 4, "n_none": 0},
                    {"organism": "Other family virus", "virus_id": "PVDB-V999",
                     "n_proteins": 99, "n_pdb": 9, "n_any": 99},
                ]}
            raise AssertionError("unexpected path " + str(path))

    out = pvdb_tools._get_structures_family(_FakeApi(), "Geminiviridae")
    assert out["level"] == "family" and out["found"] is True
    assert out["counts"]["species"] == 3 and out["counts"]["genera"] == 2
    assert out["counts"]["coverage_rows"] == 2
    assert out["counts"]["virus_ids_with_coverage"] == 1
    assert out["counts"]["taxonomy_species_without_coverage"] == 2
    assert out["field_totals"]["n_proteins"] == 14
    assert out["field_totals"]["n_pdb"] == 1
    assert out["source_rows"]["any"] == 2 and out["source_rows"]["none"] == 0
    assert out["sample_coverage_rows"][0]["organism"] == "Happy virus"
    missing = pvdb_tools._get_structures_family(_FakeApi(), "NoSuchFamily")
    assert missing["found"] is False


def test_control_measure_argument_tolerance_and_catalog_warning():
    import agent_runtime.pvdb_tools as pvdb_tools

    class _FakeApi:
        def __init__(self):
            self.calls = []

        def get_json(self, path, params=None):
            self.calls.append((path, dict(params or {})))
            if path == "":
                return {"modules": {"taxonomy": {"datasets": ["taxonomy.species"]}},
                        "custom_endpoints": []}
            if path == "control/records":
                if params.get("virus"):
                    return {"meta": {"total": 0}, "data": []}
                return {"meta": {"total": 2}, "data": [{"id": "m1"}, {"id": "m2"}]}
            raise AssertionError("unexpected path " + str(path))

    api = _FakeApi()
    res = pvdb_tools._get_control_measures(api, {
        "page_size": 500, "virus": "Tomato yellow leaf curl virus",
        "category": "Management", "evidence": "official_status,unknown_class",
    })
    assert res["meta"]["total"] == 2 and "fallback" in res["meta"]
    last = api.calls[-1][1]
    assert last["page_size"] == 100
    assert "category" not in last and "virus" not in last
    assert last["q"] == "Tomato yellow leaf curl virus"
    assert last["evidence"] == "official_status"
    cat = pvdb_tools._api_catalog(api, {"module": "structure"})
    assert cat["requested_module"] == "structure"
    assert "unknown module" in cat["warning"] and "taxonomy" in cat["warning"]
    assert "modules" in cat

