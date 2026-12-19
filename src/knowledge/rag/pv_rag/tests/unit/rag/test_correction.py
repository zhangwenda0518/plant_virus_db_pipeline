"""Tests for the bounded evidence-grading correction loop.

The loop's contract:
  * refuse → empty chunk list (the generator's refusal path), no generation;
  * answer → the first retrieval's chunks unchanged;
  * rewrite → exactly one extra retrieval, merged + deduplicated, then re-graded;
  * grader unavailable → legacy behaviour (keep chunks), never a silent refusal.

No real LLM/retriever: both are mocked, so this runs offline.
"""

import json
from unittest.mock import AsyncMock, MagicMock

import pytest

from neblab_rag.providers.llm.base import ChatResponse
from neblab_rag.rag.correction import EvidenceLoop, _merge
from neblab_rag.rag.retriever import RetrievedChunk


def _chunk(chunk_id: int, doc_id: int) -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=chunk_id,
        doc_id=doc_id,
        chunk_index=0,
        openalex_id=None,
        title=f"doc {doc_id}",
        text=f"text {chunk_id}",
        score=1.0,
    )


def _grade(**overrides: object) -> str:
    payload = {
        "relevance": "partial",
        "answerability": "partial",
        "ambiguity": False,
        "missing": [],
        "next_action": "answer",
        "rewrite_strategy": "none",
        "rewritten_query": "",
        "reason": "test",
    }
    payload.update(overrides)
    return json.dumps(payload)


def _llm(*responses: str) -> MagicMock:
    llm = MagicMock()
    llm.chat = AsyncMock(
        side_effect=[
            ChatResponse(content=r, model="m", finish_reason="stop") for r in responses
        ]
    )
    return llm


def test_merge_deduplicates_and_caps() -> None:
    merged = _merge(
        [_chunk(1, 10), _chunk(2, 10)],
        [_chunk(2, 10), _chunk(3, 20)],
        cap=10,
    )
    assert [c.chunk_id for c in merged] == [1, 2, 3]

    capped = _merge([_chunk(1, 10), _chunk(2, 10)], [_chunk(3, 20)], cap=2)
    assert [c.chunk_id for c in capped] == [1, 2]


@pytest.mark.asyncio
async def test_refuse_returns_no_chunks() -> None:
    retriever = MagicMock()
    retriever.retrieve = AsyncMock(return_value=[_chunk(1, 10)])
    llm = _llm(
        _grade(relevance="none", answerability="no", next_action="refuse"),
    )

    chunks, trace = await EvidenceLoop().run(
        query="q", retrieval_query="q", retriever=retriever, llm=llm
    )

    assert chunks == []
    assert trace.refused is True
    assert trace.final_action == "refuse"
    assert len(trace.rounds) == 1
    # No rewrite retrieval happened.
    assert retriever.retrieve.await_count == 1


@pytest.mark.asyncio
async def test_answer_returns_first_round_chunks() -> None:
    first = [_chunk(1, 10)]
    retriever = MagicMock()
    retriever.retrieve = AsyncMock(return_value=first)
    llm = _llm(_grade(relevance="strong", answerability="yes", next_action="answer"))

    chunks, trace = await EvidenceLoop().run(
        query="q", retrieval_query="q", retriever=retriever, llm=llm
    )

    assert chunks == first
    assert trace.final_action == "answer"
    assert trace.refused is False
    assert retriever.retrieve.await_count == 1


@pytest.mark.asyncio
async def test_rewrite_triggers_one_extra_retrieval_and_merges() -> None:
    first = [_chunk(1, 10)]
    second = [_chunk(2, 20)]
    retriever = MagicMock()
    retriever.retrieve = AsyncMock(side_effect=[first, second])
    llm = _llm(
        _grade(
            next_action="rewrite",
            rewrite_strategy="step_back",
            rewritten_query="broader question",
        ),
        _grade(relevance="strong", answerability="yes", next_action="answer"),
    )

    chunks, trace = await EvidenceLoop().run(
        query="q", retrieval_query="q", retriever=retriever, llm=llm
    )

    assert [c.chunk_id for c in chunks] == [1, 2]
    assert trace.final_action == "answer"
    assert retriever.retrieve.await_count == 2
    assert trace.rounds[1].strategy == "step_back"
    assert trace.rounds[1].query == "broader question"


@pytest.mark.asyncio
async def test_rewrite_then_still_insufficient_refuses() -> None:
    retriever = MagicMock()
    retriever.retrieve = AsyncMock(side_effect=[[_chunk(1, 10)], [_chunk(2, 20)]])
    llm = _llm(
        _grade(next_action="rewrite", rewritten_query="broader"),
        _grade(relevance="none", answerability="no", next_action="refuse"),
    )

    chunks, trace = await EvidenceLoop().run(
        query="q", retrieval_query="q", retriever=retriever, llm=llm
    )

    assert chunks == []
    assert trace.final_action == "refuse"
    assert trace.refused is True


@pytest.mark.asyncio
async def test_grader_failure_keeps_legacy_behaviour() -> None:
    first = [_chunk(1, 10)]
    retriever = MagicMock()
    retriever.retrieve = AsyncMock(return_value=first)
    llm = MagicMock()
    llm.chat = AsyncMock(side_effect=RuntimeError("provider down"))

    chunks, trace = await EvidenceLoop().run(
        query="q", retrieval_query="q", retriever=retriever, llm=llm
    )

    # A grader outage must not turn the service into a refusal machine.
    assert chunks == first
    assert trace.final_action == "ungraded"
    assert trace.refused is False


@pytest.mark.asyncio
async def test_empty_retrieval_refuses_without_calling_llm() -> None:
    retriever = MagicMock()
    retriever.retrieve = AsyncMock(return_value=[])
    llm = MagicMock()
    llm.chat = AsyncMock()

    chunks, trace = await EvidenceLoop().run(
        query="q", retrieval_query="q", retriever=retriever, llm=llm
    )

    assert chunks == []
    assert trace.refused is True
    llm.chat.assert_not_called()
