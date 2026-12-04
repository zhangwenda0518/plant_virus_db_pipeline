"""Tests for the plant-virus ``POST /query`` route.

Covers:
  * ``answer_validation`` from the pipeline is surfaced in the response JSON
    (previously silently dropped), including the "validation unavailable"
    shape (``fidelity_score=None``, ``is_reliable=False``);
  * ``top_k`` is clamped to 1..20 by the ``QueryRequest`` validator;
  * 2026-10-24: the route goes through ``PvRouter`` — a META question must
    short-circuit with zero retrieval/LLM calls, and the executed route is
    echoed back as ``route``.

The DB-backed citation enrichment is stubbed — no Postgres needed.
"""

from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi.testclient import TestClient

import plant_virus_rag.api.routes.query as qroutes
from neblab_rag.rag.answer_validator import AnswerValidation
from neblab_rag.rag.citation import CitationValidation
from neblab_rag.rag.generator import GeneratedAnswer
from neblab_rag.rag.pipeline import RAGResult
from neblab_rag.rag.retriever import RetrievedChunk
from plant_virus_rag.api.main import create_pv_app
from plant_virus_rag.api.routes.query import QueryRequest, get_router_dep
from plant_virus_rag.rag.router import RoutedAnswer
from plant_virus_rag.rag.task_classifier import TaskType


def _result(*, validation: AnswerValidation | None) -> RAGResult:
    return RAGResult(
        query="q",
        chunks=[
            RetrievedChunk(
                chunk_id=1, doc_id=1, chunk_index=0, openalex_id=None, title="t", text="x", score=1.0
            )
        ],
        answer=GeneratedAnswer(content="Per [1].", citations=[]),
        citation_validation=CitationValidation(
            is_valid=True, referenced_numbers={1}, invalid_numbers=set()
        ),
        answer_validation=validation,
        rewritten_query="rewritten q",
    )


@pytest.fixture
def client(monkeypatch) -> TestClient:
    monkeypatch.setattr(qroutes, "_enrich_citations", lambda chunks: [])
    return TestClient(create_pv_app())


def _override(client: TestClient, routed: RoutedAnswer) -> MagicMock:
    fake = MagicMock()
    fake.answer_detailed = AsyncMock(return_value=routed)
    client.app.dependency_overrides[get_router_dep] = lambda: fake
    return fake


def test_top_k_is_clamped_to_1_20() -> None:
    assert QueryRequest(query="q", top_k=999).top_k == 20
    assert QueryRequest(query="q", top_k=0).top_k == 1
    assert QueryRequest(query="q", top_k=-3).top_k == 1
    assert QueryRequest(query="q", top_k=7).top_k == 7


def test_query_surfaces_answer_validation(client: TestClient) -> None:
    validation = AnswerValidation(
        claims=[], fidelity_score=0.5, is_reliable=False, note=None
    )
    _override(
        client,
        RoutedAnswer(
            task_type=TaskType.QA, result=_result(validation=validation)
        ),
    )

    resp = client.post("/query", json={"query": "Who first described TMV?"})

    assert resp.status_code == 200
    payload = resp.json()
    assert payload["answer_validation"]["fidelity_score"] == 0.5
    assert payload["answer_validation"]["is_reliable"] is False
    assert payload["route"] == "qa"
    assert payload["rewritten_query"] == "rewritten q"


def test_query_surfaces_unavailable_validation_as_none_score(client: TestClient) -> None:
    validation = AnswerValidation(
        claims=[], fidelity_score=None, is_reliable=False, note="validator error: RuntimeError"
    )
    _override(
        client,
        RoutedAnswer(
            task_type=TaskType.QA, result=_result(validation=validation)
        ),
    )

    payload = client.post("/query", json={"query": "Who first described TMV?"}).json()

    assert payload["answer_validation"]["fidelity_score"] is None
    assert payload["answer_validation"]["is_reliable"] is False
    assert "validator error" in payload["answer_validation"]["note"]


def test_query_clamps_top_k_before_calling_router(client: TestClient) -> None:
    fake = _override(
        client, RoutedAnswer(task_type=TaskType.QA, result=_result(validation=None))
    )

    client.post("/query", json={"query": "Who first described TMV?", "top_k": 500})

    fake.answer_detailed.assert_awaited_once_with(
        query="Who first described TMV?", top_k=20
    )


def test_meta_query_short_circuits_without_generation(client: TestClient) -> None:
    fake = _override(
        client,
        RoutedAnswer(task_type=TaskType.META, meta_answer="Database: 94,737 records."),
    )

    payload = client.post("/query", json={"query": "数据库有多少病毒"}).json()

    assert payload["route"] == "meta"
    assert payload["task_type"] == "meta"
    assert payload["answer"] == "Database: 94,737 records."
    assert payload["citations"] == []
    assert payload["citation_valid"] is True
    assert payload["answer_validation"] is None
    # The router saw the request, but no retrieval/generation result was built.
    fake.answer_detailed.assert_awaited_once()
