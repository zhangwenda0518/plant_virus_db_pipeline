"""Structured-record identity: each pv_records row must keep its own identity.

Regression for the pre-2026-10-24 behaviour where record payloads had no
``doc_id``, so every record chunk collapsed to -1: the per-doc cap kept at most
3 record chunks for the entire corpus and citation enrichment merged them into
one entry.
"""

from unittest.mock import AsyncMock, MagicMock

import pytest

from neblab_rag.providers.embedding.base import EmbeddingProvider
from neblab_rag.providers.reranker.base import RerankerProvider, RerankResult
from neblab_rag.rag.bm25_index import BM25Hit
from neblab_rag.rag.retriever import (
    HybridRetriever,
    SearchHit,
    _cap_per_doc,
    _group_key,
    _to_retrieved_chunk,
)
from neblab_rag.vector import QdrantRepo


def _record_payload(record_id: int, chunk_id: int, virus: str) -> dict:
    return {
        "chunk_id": chunk_id,
        "record_id": record_id,
        "chunk_index": 0,
        "source_type": "ictv",
        "virus_name": virus,
        "text": f"{virus} description",
    }


def _paper_payload(doc_id: int, chunk_id: int) -> dict:
    return {
        "chunk_id": chunk_id,
        "doc_id": doc_id,
        "chunk_index": 0,
        "source_type": "openalex",
        "title": f"paper {doc_id}",
        "text": "paper text",
    }


def test_record_payload_gets_negative_doc_id_and_record_id() -> None:
    chunk = _to_retrieved_chunk(SearchHit(id=1, score=0.5, payload=_record_payload(7, 101, "TMV")), 0.5)

    assert chunk.doc_id == -7
    assert chunk.record_id == 7
    # Records have no ``title``; the virus name must be used instead of "".
    assert chunk.title == "TMV"
    assert chunk.search_source == "ictv"


def test_paper_payload_keeps_positive_doc_id_and_no_record_id() -> None:
    chunk = _to_retrieved_chunk(SearchHit(id=1, score=0.5, payload=_paper_payload(42, 200)), 0.5)

    assert chunk.doc_id == 42
    assert chunk.record_id is None
    assert chunk.title == "paper 42"


def test_group_key_separates_records_from_each_other_and_from_papers() -> None:
    assert _group_key(_record_payload(7, 101, "TMV")) == -7
    assert _group_key(_record_payload(8, 102, "CMV")) == -8
    assert _group_key(_paper_payload(7, 200)) == 7
    # Distinct namespaces: record 7 and paper 7 must not merge.
    assert _group_key(_record_payload(7, 101, "TMV")) != _group_key(_paper_payload(7, 200))


def test_cap_per_doc_keeps_three_chunks_per_record() -> None:
    # Two records × 5 chunks each. The old grouping (-1 for every record)
    # would keep only the first 3 chunks overall.
    candidates = [
        SearchHit(id=i, score=1.0, payload=_record_payload(rec, i, f"V{rec}"))
        for rec in (1, 2)
        for i in range(5)
    ]
    capped = _cap_per_doc(candidates, max_per_doc=3)

    assert len(capped) == 6
    assert {int(h.payload["record_id"]) for h in capped} == {1, 2}


@pytest.mark.asyncio
async def test_hybrid_retriever_does_not_starve_structured_records() -> None:
    """End-to-end: 4 distinct records survive the candidate pool."""

    dense = [
        SearchHit(id=i, score=1.0 - i * 0.01, payload=_record_payload(i, i, f"V{i}"))
        for i in range(1, 5)
    ]
    embed = MagicMock(spec=EmbeddingProvider)
    embed.embed = AsyncMock(return_value=[[0.1, 0.2]])
    qdrant = MagicMock(spec=QdrantRepo)
    qdrant.search.return_value = dense
    qdrant.fetch_by_ids.return_value = {}
    bm25 = MagicMock()
    bm25.search.return_value = [BM25Hit(chunk_id=1, score=5.0)]
    reranker = MagicMock(spec=RerankerProvider)
    reranker.rerank = AsyncMock(
        return_value=[RerankResult(index=i, score=1.0) for i in range(4)]
    )

    retriever = HybridRetriever(
        embedder=embed, qdrant=qdrant, reranker=reranker, bm25=bm25
    )
    chunks = await retriever.retrieve(query="q", top_k=4, candidate_k=10)

    assert len({c.doc_id for c in chunks}) == 4
    assert all(c.doc_id < 0 and c.record_id is not None for c in chunks)
