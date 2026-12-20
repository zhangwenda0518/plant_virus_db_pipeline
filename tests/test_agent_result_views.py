"""Offline regression checks for table previews, history and bibliographic requests."""

import json
import sys
from pathlib import Path
from unittest.mock import MagicMock, Mock

import pytest

ROOT = Path(__file__).resolve().parents[1]
for folder in ("src/tools/virus_primer", "src/web/tools", "src/web/api_gateway"):
    if str(ROOT / folder) not in sys.path:
        sys.path.insert(0, str(ROOT / folder))

from agent_runtime import wisp_literature as literature  # noqa: E402
from agent_runtime.agent_loop import _build_display  # noqa: E402
from agent_runtime.envelope import ToolError  # noqa: E402
from agent_workspace import MAX_META_BYTES, WorkspaceStore  # noqa: E402


def _table(rows, *, tool="report_table", truncated=False):
    payload = {
        "data": {"meta": {"dataset": "Annual reports", "total": len(rows)}, "data": rows},
        "limits": {"truncated": truncated},
        "provenance": {"source": "Index", "retrieved_at": "2026-01-01T12:00:00Z"},
    }
    return _build_display(tool, json.dumps(payload))


@pytest.mark.parametrize("count", [0, 6, 100, 101])
def test_table_row_limit_does_not_change_source_counts(count):
    rows = [{"year": 1900 + i, "papers": i} for i in range(count)]
    table = _table(rows)
    assert table["type"] == "table"
    assert table["rows"] == rows[:100]
    assert table["total"] == table["returned"] == count
    assert table["preview_limited"] is (count > 100)
    assert table["source"] == "Index"
    assert table["retrieved_at"] == "2026-01-01T12:00:00Z"


def test_table_unions_columns_and_flags_incomplete_fields():
    table = _table([{"year": 2024}, {"year": 2025, "papers": 0}])
    assert table["columns"] == ["year", "papers"]
    assert table["rows"][1]["papers"] == 0
    assert _table([{"year": 2024}], truncated=True)["preview_limited"]
    wide = _table([{f"field{i}": i for i in range(13)}])
    assert len(wide["columns"]) == 12 and wide["preview_limited"]
    assert "field12" not in wide["rows"][0]
    title = "文" * 200
    regular = _table([{"title": title}])
    assert regular["rows"][0]["title"] == title[:119] + "…"
    assert regular["preview_limited"]
    paper = _table([{"title": title}], tool="pubmed_search")
    assert paper["rows"][0]["title"] == title and not paper["preview_limited"]


def test_table_respects_utf8_byte_budget():
    row = {"title": "年" * 300}
    table = _table([row] * 100, tool="openalex_search_works")
    assert table["preview_limited"] and 0 < len(table["rows"]) < 100
    row_bytes = len(json.dumps(row, ensure_ascii=False).encode("utf-8"))
    assert row_bytes * len(table["rows"]) <= 40000


def test_workspace_restores_small_cards_even_after_oversized_metadata(tmp_path):
    store = WorkspaceStore(tmp_path / "history.sqlite")
    owner = "viewer"
    cid = store.create_conversation(owner)["id"]
    card = _table([{"year": 2025, "papers": 18}])
    large = {"type": "raw", "preview": "文" * (MAX_META_BYTES // 2)}
    meta = {"presentation": [large, card], "steps": [{"display": large, "result_preview": "p" * 500}]}
    store.append_message(owner, cid, "assistant", "Summary", meta)
    restored = store.get_conversation_detail(owner, cid)["messages"][0]["meta"]
    assert restored["meta_truncated"] and restored["presentation"] == [card]
    assert restored["steps"] == [{"result_preview": "p" * 200}]
    assert len(json.dumps(restored, ensure_ascii=False).encode("utf-8")) <= MAX_META_BYTES


@pytest.mark.parametrize("url,statuses,expected_error", [
    (literature.EPMC, (502, 200), None),
    (literature.EPMC, (503, 200), None),
    (literature.EPMC, (504, 503), "literature_transient"),
    (literature.EPMC, (429,), "literature_http"),
    (literature.EPMC, (404,), "literature_http"),
    (literature.ARXIV, (503,), "literature_http"),
])
def test_literature_retries_once_only_for_transient_gateways(monkeypatch, url, statuses, expected_error):
    responses = []
    for status in statuses:
        response = MagicMock()
        response.__enter__.return_value = response
        response.status_code = status
        response.iter_content.return_value = [b'{"count":1}']
        responses.append(response)
    get = Mock(side_effect=responses)
    pause = Mock()
    monkeypatch.setattr(literature.requests, "get", get)
    monkeypatch.setattr(literature.time, "sleep", pause)
    params = {"query": "metadata"}
    if expected_error:
        with pytest.raises(ToolError) as error:
            literature._fetch(url, params)
        assert error.value.code == expected_error
    else:
        assert literature._fetch(url, params) == {"count": 1}
    assert get.call_count == len(statuses)
    assert pause.call_count == len(statuses) - 1
    assert all(c.args == (url,) and c.kwargs["params"] == params for c in get.call_args_list)
