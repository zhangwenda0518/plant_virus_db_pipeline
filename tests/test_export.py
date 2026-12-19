# -*- coding: utf-8 -*-
"""Export + visualization tests (agent_runtime/export.py and export_task_result)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
API_DIR = ROOT / "src/web/api_gateway"
if str(API_DIR) not in sys.path:
    sys.path.insert(0, str(API_DIR))

from agent_runtime.envelope import ToolError  # noqa: E402
from agent_runtime.export import (export_report, newick_to_svg, parse_newick,  # noqa: E402
                                  render_html_report, render_markdown_report)
from agent_runtime.pvdb_tools import ApiClient, build_registry  # noqa: E402
from agent_runtime.registry import CallContext  # noqa: E402
from agent_runtime.tasks import TaskStore  # noqa: E402
from agent_runtime.task_service import TaskService  # noqa: E402

EXAMPLE = ROOT / "src/web/site" / "examples" / "output" / "end_to_end" / "blocks.json"
PAYLOAD = json.loads(EXAMPLE.read_text(encoding="utf-8"))


class FakeResp:
    def __init__(self, status=200, payload=None):
        self.status_code = status
        self._payload = payload if payload is not None else {}
        self.headers = {}
        self.text = json.dumps(self._payload)

    def json(self):
        return self._payload


class ExportApi:
    """Provider API that only supports the absolute-URL helper (real ApiClient shape)."""

    def __init__(self, payload=None):
        self.urls = []
        self.payload = payload or PAYLOAD

    def get_json_url(self, url, params=None):
        self.urls.append((url, params))
        return self.payload

    def get_json(self, url, params=None):
        raise ToolError("invalid_arguments", "absolute URLs are not accepted")


# ---------------------------------------------------------------------------
# Pure export formats
# ---------------------------------------------------------------------------

def test_exports_from_real_example_payload():
    task = {"task_id": "task_demo", "title": "TMV example", "job_id": "anl_demo"}
    html_out = export_report(PAYLOAD, "html", task=task, filename_stem="tmv_report")
    assert html_out["filename"] == "tmv_report.html"
    assert html_out["media_type"].startswith("text/html")
    assert html_out["bytes"] == len(html_out["content"].encode("utf-8"))
    assert len(html_out["sha256"]) == 64
    html = html_out["content"]
    assert "<!DOCTYPE html>" in html and "<svg" in html
    assert "NC_001367.1" in html and "Tobamovirus tabaci" in html
    assert "role=\"img\"" in html and "query_NC_001367.1" in html
    assert "table-wrap" in html and "barnum" in html  # ORF/host bars present
    assert "task_demo" in html and "data version 2026-12-07" in html
    assert "100%%" not in html and 'width="100%" height="100%"' in html

    md_out = export_report(PAYLOAD, "markdown", task=task)
    md = md_out["content"]
    assert md.startswith("# PVDB analysis report")
    assert "| query_id |" in md and "```newick" in md and "Hosts, vectors & transmission" in md
    assert "Tobamovirus tabaci" in md and "task_demo" in md

    csv_out = export_report(PAYLOAD, "csv", task=task)
    assert csv_out["filename"].endswith(".csv")
    assert csv_out["content"].splitlines()[0].startswith("query_id,")
    assert "NC_001367.1" in csv_out["content"].splitlines()[1]
    tsv_out = export_report(PAYLOAD, "tsv", task=task)
    assert tsv_out["content"].splitlines()[0].startswith("query_id\t")

    json_out = export_report(PAYLOAD, "json", task=task)
    doc = json.loads(json_out["content"])
    assert doc["task"]["task_id"] == "task_demo"
    assert doc["result"]["primary_query_id"] == "NC_001367.1"

    svg_out = export_report(PAYLOAD, "svg", task=task)
    assert svg_out["media_type"].startswith("image/svg+xml")
    assert svg_out["content"].startswith("<svg")
    assert "query_NC_001367.1" in svg_out["content"]
    assert "ref_NC_028478.1" in svg_out["content"]

    with pytest.raises(ValueError):
        export_report(PAYLOAD, "xlsx")


def test_html_escapes_untrusted_values_and_bad_newick_is_safe():
    evil = {
        "title": "<script>alert(1)</script>",
        "data_version": "2026-12-07",
        "summary": {"n_sequences": 1, "n_classified": 1, "n_uncertain": 0,
                    "rows": [{"query_id": "<img src=x onerror=alert(1)>", "status": "classified"}]},
        "blocks": {
            "host_vector": {"hosts": [{"name": "<b>evil</b>", "count": 2, "source": "x"}]},
            "phylogeny": {"newick": "(a:1,b:2);", "method": "<i>m</i>"},
        },
        "sources": [{"dataset": "<u>ds</u>", "layer": "x", "n": 1, "version": "1"}],
    }
    html = render_html_report(evil)
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html
    assert "<img src=x" not in html and "&lt;img src=x" in html
    assert "<b>evil</b>" not in html and "&lt;b&gt;evil&lt;/b&gt;" in html

    bad_svg = newick_to_svg("(", title="bad <tree>")
    assert bad_svg.startswith("<svg") and "unavailable" in bad_svg
    assert "<tree>" not in bad_svg  # title is escaped

    root = parse_newick("(A:0.5,(B:0.2,C:0.3):0.1);")
    assert len(root.children) == 2
    assert root.children[0].name == "A" and root.children[0].length == 0.5

    md = render_markdown_report(evil)
    assert "# PVDB analysis report" in md and "```newick" in md


# ---------------------------------------------------------------------------
# TaskService.export + export_task_result tool
# ---------------------------------------------------------------------------

def test_task_service_export_and_tool(tmp_path):
    api = ExportApi()
    store = TaskStore(str(tmp_path / "tasks.db"))
    task, _ = store.submit("tok", "TMV export", kind="analyze",
                           input={"title": "TMV example", "tool": "end_to_end"})
    store.update("tok", task["task_id"], status="completed", provider_job_id="anl_demo")
    svc = TaskService(store, api, analyze_url="http://analyze.test")
    out = svc.export("tok", task["task_id"], fmt="html", max_rows=5)
    assert out["format"] == "html" and out["filename"].endswith(".html")
    assert "<svg" in out["content"] and "NC_001367.1" in out["content"]
    assert any(str(u[0]).endswith("/jobs/anl_demo/result") for u in api.urls)
    with pytest.raises(ToolError) as exc:
        svc.export("tok", task["task_id"], fmt="nope")
    assert exc.value.code == "invalid_arguments"
    with pytest.raises(ToolError):
        svc.export("other", task["task_id"], fmt="html")

    # registry tool wrapper: envelope + token isolation
    store2 = TaskStore(str(tmp_path / "tasks2.db"))
    reg = build_registry(api=ExportApi(), task_store=store2, analyze_url="http://analyze.test")
    t, _ = store2.submit("tok_tool", "TMV", kind="analyze", input={"title": "TMV"})
    store2.update("tok_tool", t["task_id"], status="completed", provider_job_id="anl_demo")
    text, err = reg.call("export_task_result",
                         {"task_id": t["task_id"], "format": "markdown"},
                         CallContext(token_id="tok_tool"))
    env = json.loads(text)
    assert err is False and env["data"]["format"] == "markdown"
    assert env["data"]["filename"].endswith(".md")
    assert env["data"]["content"].startswith("# PVDB analysis report")
    assert env["provenance"]["snapshot"]["checked_on"]

    text2, err2 = reg.call("export_task_result", {"task_id": t["task_id"]},
                           CallContext(token_id="other"))
    assert err2 is True and json.loads(text2)["error"]["code"] == "not_found"


def test_api_client_absolute_url_helper():
    class Session:
        def __init__(self):
            self.urls = []

        def get(self, url, **kwargs):
            self.urls.append((url, kwargs))
            return FakeResp(200, {"ok": 1})

    sess = Session()
    api = ApiClient("http://api.test/api/v1", session=sess)
    assert api.get_json_url("http://127.0.0.1:8073/jobs/anl_1") == {"ok": 1}
    assert sess.urls[0][0] == "http://127.0.0.1:8073/jobs/anl_1"
    with pytest.raises(ToolError):
        api.get_json_url("file:///etc/passwd")
    # normal relative API paths still go through the configured base
    assert api.get_json("search") == {"ok": 1}
    assert sess.urls[-1][0] == "http://api.test/api/v1/search"
