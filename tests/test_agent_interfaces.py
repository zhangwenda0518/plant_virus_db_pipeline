# -*- coding: utf-8 -*-
"""Contract tests for the agent-facing interfaces (REST, MCP, skills).

Run::

    python -m pytest tests/test_agent_interfaces.py -q

Guards regressions that are invisible at runtime but break external agents:

* OpenAPI: path params required, unique operationIds, sequence endpoint present.
* MCP: every ``@mcp.tool()`` is documented in the retrieval skill.
* Skills: frontmatter name matches directory, CLI compiles, dataset reference
  covers the modules advertised by the catalog.
* Sequence index: versioned/versionless lookup and invalid input.
"""
from __future__ import annotations

import py_compile
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
API = ROOT / "src/web/api_gateway"
SKILLS = ROOT / "skills"
sys.path.insert(0, str(API))

# Other test modules put tools/vgv_jobs on sys.path first; its store.py then
# shadows the API gateway's store.py that openapi.py imports.  Drop the stale
# module (already-bound references elsewhere stay valid) so this module gets
# the gateway store with `canon`.
if "store" in sys.modules and not hasattr(sys.modules["store"], "canon"):
    del sys.modules["store"]

import openapi  # noqa: E402
import sequences  # noqa: E402


def test_openapi_path_params_and_operation_ids():
    spec = openapi.build_openapi(str(ROOT), base_url="https://example.org")
    assert spec["paths"]
    seen = set()
    for path, ops in spec["paths"].items():
        for method, op in ops.items():
            oid = op.get("operationId")
            assert oid, (path, method, "missing operationId")
            assert oid not in seen, (path, method, "duplicate operationId", oid)
            seen.add(oid)
            for param in op.get("parameters", []):
                if param.get("in") == "path":
                    assert param.get("required") is True, (path, method, param.get("name"))


def test_openapi_exposes_sequence_retrieval():
    spec = openapi.build_openapi(str(ROOT))
    assert "/api/v1/reference/sequence/{accession}" in spec["paths"]
    assert "/api/v1/reference/sequence" in spec["paths"]
    assert "Sequence" in spec["components"]["schemas"]
    assert "Error" in spec["components"]["schemas"]


def test_skill_frontmatter_matches_directory():
    skills = sorted(SKILLS.glob("*/SKILL.md"))
    names = {p.parent.name for p in skills}
    assert {"plant-virus-db", "plant-virus-evidence", "plant-virus-workflow"} <= names
    for path in skills:
        text = path.read_text(encoding="utf-8")
        front = re.match(r"^---\n(.*?)\n---\n", text, re.S)
        assert front, "missing YAML frontmatter: %s" % path
        name = re.search(r"^name:\s*(\S+)\s*$", front.group(1), re.M)
        assert name and name.group(1) == path.parent.name, path
        assert re.search(r"^description:\s*\S", front.group(1), re.M), path


def test_every_mcp_tool_is_documented():
    src = (API / "mcp_server.py").read_text(encoding="utf-8")
    tools = set(re.findall(r"@mcp\.tool\([^)]*\)\s*\ndef\s+(\w+)", src, re.S))
    assert tools, "no MCP tools found"
    doc = (SKILLS / "plant-virus-db" / "SKILL.md").read_text(encoding="utf-8")
    missing = sorted(t for t in tools if ("`%s" % t) not in doc)
    assert not missing, "undocumented MCP tools: %s" % missing


def test_every_mcp_tool_has_example_data():
    """The executable example matrix must cover every registered tool."""
    sys.path.insert(0, str(API))
    import mcp_tool_examples  # noqa: E402

    src = (API / "mcp_server.py").read_text(encoding="utf-8")
    tools = set(re.findall(r"@mcp\.tool\([^)]*\)\s*\ndef\s+(\w+)", src, re.S))
    assert set(mcp_tool_examples.EXAMPLES) == tools, (
        "example matrix out of sync; missing=%s extra=%s"
        % (sorted(tools - set(mcp_tool_examples.EXAMPLES)),
           sorted(set(mcp_tool_examples.EXAMPLES) - tools)))
    for tool, cases in mcp_tool_examples.EXAMPLES.items():
        assert len(cases) >= 2, "%s has fewer than 2 example cases" % tool
        seen = set()
        for case in cases:
            assert case.get("case"), "%s: case id missing" % tool
            assert case["case"] not in seen, "%s: duplicate case %s" % (tool, case["case"])
            seen.add(case["case"])
            assert "args" in case, "%s/%s: args missing" % (tool, case["case"])
            assert case.get("expect"), "%s/%s: expect missing" % (tool, case["case"])
    assert len(mcp_tool_examples.RESOURCES) >= 6
    assert {p["name"] for p in mcp_tool_examples.PROMPTS} == {
        "virus_brief", "evidence_check", "dataset_recipe"}


def test_skill_cli_and_reference_exist(tmp_path):
    cli = SKILLS / "plant-virus-db" / "scripts" / "pvdb.py"
    gen = SKILLS / "plant-virus-db" / "scripts" / "gen_reference.py"
    for path in (cli, gen, SKILLS / "install.py"):
        py_compile.compile(str(path), cfile=str(tmp_path / (path.stem + ".pyc")),
                           doraise=True)
    ref = SKILLS / "plant-virus-db" / "references" / "datasets.md"
    text = ref.read_text(encoding="utf-8")
    assert "## reference" in text and "## primers" in text and "document" in text


def test_sequence_index_versioned_and_invalid(tmp_path, monkeypatch):
    (tmp_path / "s.fa").write_text(
        ">NC_000001.1 first record\nACGT\nACGT\n>MW000002.1 second\nTTTT\n",
        encoding="ascii")
    monkeypatch.setitem(sequences.SOURCES, "ref", "s.fa")
    idx = sequences.SequenceIndex(str(tmp_path), str(tmp_path / "cache"))
    hit = idx.get("NC_000001", source="ref")
    assert hit["accession"] == "NC_000001.1"
    assert hit["sequence"] == "ACGTACGT"
    assert hit["length"] == 8
    assert idx.get("MW000002.1", source="ref")["sequence"] == "TTTT"
    assert idx.get("NC_999999.1", source="ref") is None
    with pytest.raises(ValueError):
        idx.get("../etc/passwd", source="ref")
