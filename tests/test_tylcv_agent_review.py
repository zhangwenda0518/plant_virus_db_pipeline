# -*- coding: utf-8 -*-
"""Reviewer-pass regression tests for the TYLCV host/vector answer.

Covers the fixes after the 2026-12-20 review of
"Tell me about TYLCV and its hosts":

* the legacy TYLCV x Trialeurodes vaporariorum rows are removed (the cited
  DOI 10.1002/arch.21517 explicitly calls T. vaporariorum a nonvector);
* virus360 exposes a complete Host_List, host-list quality metadata, and a
  non-zero coverage.hosts count;
* dataset tools accept real dataset ids with dots/hyphens (e.g.
  taxonomy.begomovirus-components, structures.rvpsd.species);
* the evidence skill is selected for a host question and the system prompt
  carries the host-list/vector evidence rules.

Run::

    python -m pytest tests/test_tylcv_agent_review.py -q
"""
from __future__ import annotations

import csv
import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
API_DIR = ROOT / "src" / "web" / "api_gateway"
if str(API_DIR) not in sys.path:
    sys.path.insert(0, str(API_DIR))
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import virus360  # noqa: E402
from agent_runtime.agent_loop import SYSTEM_PROMPT, _build_display  # noqa: E402
from agent_runtime.pvdb_tools import ApiClient, build_registry  # noqa: E402
from agent_runtime.registry import validate_schema  # noqa: E402
from agent_runtime.skills import load_builtin_skills, select_skills  # noqa: E402
from agent_runtime.tasks import TaskStore  # noqa: E402


def _resolver():
    spec = importlib.util.spec_from_file_location("vn", str(ROOT / "virus_names.py"))
    vn = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(vn)
    return vn.names


def test_tylcv_nonvector_rows_removed_from_agent_sources():
    tsv = ROOT / "src/tools/plant_insect/virus_vector_host.tsv"
    with open(tsv, encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh, delimiter="\t"))
    tylcv = [r for r in rows if r.get("Virus Name") == "Tomato yellow leaf curl virus"]
    assert tylcv, "TYLCV vector rows missing"
    assert all(r.get("Vector") == "Bemisia tabaci" for r in tylcv), [
        r.get("Vector") for r in tylcv
    ]
    assert len(rows) == 2086

    net = json.loads((ROOT / "src/web/site/network/network.json").read_text(encoding="utf-8"))
    net_tylcv = [r for r in net["vh"] if r[0] == "Tomato yellow leaf curl virus"]
    assert net_tylcv and all(r[1] == "Bemisia tabaci" for r in net_tylcv)
    assert net["meta"]["stats"]["vh_triplets"] == len(net["vh"]) == 2086

    merged = json.loads(
        (ROOT / "src/tools/plant_insect/virus_vector_merged.json").read_text(encoding="utf-8")
    )
    card = next(v for v in merged["viruses"]
                if v.get("canonical_name") == "Tomato yellow leaf curl virus")
    assert card["vectors"] == ["Bemisia tabaci"]
    assert all(r.get("vector") != "Trialeurodes vaporariorum"
               for r in card["relationships"])


def test_virus360_tylcv_host_quality_and_coverage():
    resolver = _resolver()
    prof = virus360.build_profile("TYLCV", str(ROOT), resolver, "")
    assert prof["ok"] is True
    assert prof["coverage"]["hosts"] == 138
    assert prof["coverage"]["vectors"] == 6
    hosts = prof["sections"]["hosts"]
    assert hosts["num_hosts"] == 138
    assert hosts["host_list_entry_count"] == 138
    assert hosts["host_list_truncated"] is False
    assert "Solanum lycopersicum" in hosts["host_list"]
    quality = hosts["quality"]
    assert quality["taxonomy_resolved_taxids"] == 128
    assert quality["taxonomy_resolved_species_taxids"] == 125
    assert "Cucurbitaceae" in quality["higher_level_labels"]
    assert "Solanum lycopersicon" in quality["unresolved_labels"]
    assert all(v["vector"] == "Bemisia tabaci"
               for v in prof["sections"]["vectors"]["samples"])
    # bare isolate aliases must not be turned into sibling species
    ident = virus360._resolve("TYLCV", resolver)
    _species_n, related_n = virus360._split_needles(ident)
    assert not any(k in related_n for k in ("cuba", "almeria", "tylcv", "aichi"))


def test_profile_display_reports_real_host_section_count():
    resolver = _resolver()
    prof = virus360.build_profile("TYLCV", str(ROOT), resolver, "")
    envelope = {
        "tool": "virus_profile", "data": prof,
        "provenance": {"source": "PVDP API v1", "snapshot": {"checked_on": "2026-12-07"},
                       "retrieved_at": "2026-12-20T00:00:00Z"},
        "limits": {"returned_rows": None, "truncated": False}, "notes": [],
    }
    disp = _build_display("virus_profile", json.dumps(envelope))
    assert disp["sections"]["hosts"] == 138
    assert disp["sections"]["associations"] == prof["sections"]["associations"]["pairs"]
    assert disp["sections"]["vectors"] == 6


def test_dataset_schema_accepts_dotted_and_hyphenated_ids(tmp_path):
    reg = build_registry(api=ApiClient("http://127.0.0.1:1/api/v1"),
                         task_store=TaskStore(str(tmp_path / "tasks.db")))
    validate_schema({"dataset": "taxonomy.begomovirus-components",
                     "key": "Begomovirus coheni"}, reg.get("get_record").input_schema)
    validate_schema({"dataset": "structures.rvpsd.species"},
                    reg.get("dataset_query").input_schema)
    validate_schema({"dataset": "taxonomy.begomovirus-components",
                     "group_by": "Level"},
                    reg.get("aggregate_dataset").input_schema)
    validate_schema({"dataset": "hosts.range-summary"},
                    reg.get("cohort_report").input_schema)


def test_host_question_selects_evidence_skill_and_prompt_rules():
    skills = load_builtin_skills(ROOT / "skills")
    selected, unknown = select_skills("Tell me about TYLCV and its hosts", "", skills)
    assert unknown == []
    assert "plant-virus-evidence" in [s["name"] for s in selected]
    for needle in ("legacy_unverified", "nonvector", "Num_Hosts", "hosts.taxonomy",
                   "self-corrections", "exactly as returned", "n_rvpsd"):
        assert needle in SYSTEM_PROMPT
