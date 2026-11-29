# pyright: reportUnknownVariableType=false, reportUnknownMemberType=false, reportMissingTypeStubs=false
"""POST /query and GET /query/stream endpoints for plant virus RAG.

Sprint 5e: supports both single-turn (``query``) and multi-turn
(``messages``) request formats.

2026-10-24: the endpoints now go through ``PvRouter`` instead of calling the
pipeline directly.  Before this, ``classify()`` was used only to *label* the
response: a META question ("how many viruses are in the database") still paid
for a full retrieval + generator round-trip, and the PLANNING prompt could
never run because the generator's task type stayed at its QA default.  The
router also makes the executed path visible in the response, mirroring the
route/retrieval trace the reference Agentic-RAG supervisor exposes.
"""

import json
from collections.abc import AsyncIterator
from functools import lru_cache
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, field_validator
from sse_starlette.sse import EventSourceResponse

from neblab_rag.db.engine import get_session
from neblab_rag.rag.answer_validator import AnswerValidation
from neblab_rag.rag.retriever import RetrievedChunk
from plant_virus_rag.db.models import PvDocument, PvRecord
from plant_virus_rag.rag.conversation import ConvMessage, latest_user_message
from plant_virus_rag.rag.router import PvRouter
from plant_virus_rag.rag.task_classifier import TaskType, classify

router = APIRouter(tags=["rag"])


class QueryRequest(BaseModel):
    query: str = ""  # single-turn (backward-compat)
    messages: list[ConvMessage] | None = None  # multi-turn (Sprint 5e)
    top_k: int = 12

    @field_validator("top_k")
    @classmethod
    def _clamp_top_k(cls, v: int) -> int:
        """Clamp top_k into 1..20.

        2026-10-03 audit (P1): top_k was accepted unbounded — a single
        anonymous request could ask for a huge candidate pool and drive
        retrieval/rerank cost. Out-of-range values are clamped, not rejected,
        to stay backward compatible with existing callers.
        """
        try:
            v = int(v)
        except (TypeError, ValueError):
            return 12
        return max(1, min(v, 20))

    def effective_query(self) -> str:
        if self.messages:
            return latest_user_message(self.messages)
        return self.query


class CitationOut(BaseModel):
    number: int
    doc_id: int
    title: str
    chunk_text: str = ""
    authors: list[str] | None = None
    venue: str | None = None
    year: int | None = None
    doi: str | None = None
    ama: str
    # Structured records (ICTV/ViralZone/NCBI/plant_insect) live in
    # pv_records, not pv_documents. doc_id is then -record_id; these two
    # fields let a client tell the two citation kinds apart.
    record_id: int | None = None
    source_type: str | None = None


class QueryResponse(BaseModel):
    answer: str
    citations: list[CitationOut]
    citation_valid: bool
    task_type: str = "qa"
    # Which path actually executed: "meta" (no retrieval/LLM), "qa", "planning".
    route: str = "qa"
    # Only set when the retriever-side query was rewritten.
    rewritten_query: str | None = None
    # Semantic citation-fidelity check (LLM-judged).  ``fidelity_score`` is
    # None when the validator could not run or its output could not be parsed —
    # that means "validation unavailable", NOT a pass (see answer_validator).
    answer_validation: AnswerValidation | None = None


def _format_ama(citation: "CitationOut") -> str:
    """Build an AMA-style citation string (records get a compact form)."""
    if citation.record_id is not None:
        # Structured record: no authors/venue/year semantics — name + source.
        src = citation.source_type or "database"
        return f"{citation.title}. {src} record."

    parts: list[str] = []

    # Authors
    if citation.authors:
        formatted_authors: list[str] = []
        for a in citation.authors:
            parts_names = a.split(", ")
            if len(parts_names) >= 2:
                last = parts_names[0]
                initials = "".join(
                    n[0].upper() for n in parts_names[1].split() if n
                )
                formatted_authors.append(f"{last} {initials}")
            else:
                formatted_authors.append(a)
        if len(formatted_authors) <= 6:
            parts.append(", ".join(formatted_authors))
        else:
            parts.append(", ".join(formatted_authors[:6]) + ", et al.")

    # Title
    parts.append(citation.title + ".")

    # Venue
    if citation.venue:
        parts[-1] = parts[-1][:-1]
        parts.append(f"{citation.venue}.")

    # Year
    if citation.year:
        parts[-1] = parts[-1][:-1]
        parts.append(f"{citation.year}.")

    # DOI
    if citation.doi:
        parts.append(f"https://doi.org/{citation.doi}")

    return " ".join(parts)


def _enrich_citations(
    chunks: list[RetrievedChunk],
) -> list[CitationOut]:
    """Build citations with full metadata from pv_documents / pv_records.

    Structured records used to be invisible here: their payload carries no
    ``doc_id``, so every record chunk arrived as ``doc_id=-1``, deduplicated
    into one citation, and the pv_documents lookup for id -1 found nothing.
    The retriever now exposes records as ``doc_id=-record_id`` and sets
    ``record_id``; this function resolves both kinds.
    """
    doc_ids = list({c.doc_id for c in chunks if c.doc_id >= 0})
    record_ids = list({c.record_id for c in chunks if c.record_id is not None})

    docs_by_id: dict[int, PvDocument] = {}
    if doc_ids:
        with get_session() as session:
            stmt = session.query(PvDocument).where(PvDocument.id.in_(doc_ids))
            for doc in session.execute(stmt).scalars().all():
                docs_by_id[doc.id] = doc

    records_by_id: dict[int, PvRecord] = {}
    if record_ids:
        with get_session() as session:
            stmt = session.query(PvRecord).where(PvRecord.id.in_(record_ids))
            for rec in session.execute(stmt).scalars().all():
                records_by_id[rec.id] = rec

    citations: list[CitationOut] = []
    seen: set[int] = set()
    cited_number = 0
    for c in chunks:
        if c.doc_id in seen:
            continue
        seen.add(c.doc_id)
        cited_number += 1

        if c.record_id is not None:
            rec = records_by_id.get(c.record_id)
            cit = CitationOut(
                number=cited_number,
                doc_id=c.doc_id,
                title=(rec.virus_name if rec else c.title),
                chunk_text=c.text,
                source_type=(str(rec.source_type) if rec else (c.search_source or None)),
                record_id=c.record_id,
                ama="",
            )
        else:
            doc = docs_by_id.get(c.doc_id)
            cit = CitationOut(
                number=cited_number,
                doc_id=c.doc_id,
                title=c.title,
                chunk_text=c.text,
                authors=doc.authors if doc else None,
                venue=doc.venue if doc else None,
                year=doc.year if doc else None,
                doi=doc.doi if doc else None,
                ama="",
            )
        cit.ama = _format_ama(cit)
        citations.append(cit)

    return citations


@lru_cache(maxsize=1)
def _build_router() -> PvRouter:
    from plant_virus_rag.rag.pipeline import build_pv_router

    return build_pv_router(with_rewriter=True, with_bm25=True)


def get_router_dep() -> PvRouter:
    return _build_router()


RouterDep = Annotated[PvRouter, Depends(get_router_dep)]


@router.post("/query", response_model=QueryResponse)
async def query(req: QueryRequest, pv_router: RouterDep) -> QueryResponse:
    effective = req.effective_query()

    routed = await pv_router.answer_detailed(query=effective, top_k=req.top_k)

    if routed.task_type == TaskType.META:
        # No retrieval, no LLM, no citations — a corpus-stat question must not
        # be answered by the creative generator.
        return QueryResponse(
            answer=routed.meta_answer or "",
            citations=[],
            citation_valid=True,
            task_type=TaskType.META.value,
            route=routed.route_detail or TaskType.META.value,
            answer_validation=None,
        )

    result = routed.result
    if result is None:
        # Defensive: a non-META route must carry a pipeline result.  Raising is
        # better than returning an empty 200 that looks like a real answer.
        raise RuntimeError(f"router returned no result for route={routed.task_type}")
    citations = _enrich_citations(result.chunks)
    return QueryResponse(
        answer=result.answer.content,
        citations=citations,
        citation_valid=result.citation_validation.is_valid,
        task_type=routed.task_type.value,
        route=routed.route_detail or routed.task_type.value,
        rewritten_query=result.rewritten_query,
        # 透出语义校验结果（此前被丢弃）——前端可据此显示可信度；
        # fidelity_score=None / is_reliable=False 表示"校验不可用"而非"通过"。
        answer_validation=result.answer_validation,
    )


@router.get("/query/stream")
async def stream(
    # Depends 已包含在 Annotated 里（fastapi>=0.139 不再允许 Annotated+默认值双写）；
    # 无默认值的参数必须排在带默认值的参数之前。
    pv_router: RouterDep,
    query: str = "",
    top_k: int = Query(12, ge=1, le=20),  # 与 QueryRequest 相同的 1..20 上限
) -> EventSourceResponse:
    """SSE streaming endpoint for PV RAG.

    Emits in order:
      - ``task_type`` event — "qa" / "planning" / "meta"
      - ``citations`` event with JSON citation ledger
      - ``delta`` events with answer fragments
      - ``done`` event when complete

    META questions emit the canned/system answer as one delta and stop —
    before 2026-10-24 they went through retrieval + streaming generation even
    though the answer does not depend on the corpus.

    Supports ``?query=...`` for backward compat.
    """
    task = classify(query)
    pipeline = pv_router.pipeline

    if task == TaskType.META:
        # Same canned answer as POST /query, from the router's own provider
        # (no per-request DB handle construction).
        text = await pv_router.meta_answer(query)

        async def meta_generator() -> AsyncIterator[dict[str, str]]:
            yield {"event": "task_type", "data": TaskType.META.value}
            yield {"event": "citations", "data": "[]"}
            yield {"event": "delta", "data": text}
            yield {"event": "done", "data": ""}

        return EventSourceResponse(meta_generator())

    # QA / PLANNING: keep the pipeline's generator task type in sync with the
    # route so the streaming answer uses the same prompt as POST /query.
    from plant_virus_rag.rag.generator import PvAnswerGenerator

    if isinstance(pipeline.generator, PvAnswerGenerator):
        pipeline.generator.set_context(task, None)

    chunks = await pipeline.retriever.retrieve(query=query, top_k=top_k)

    async def event_generator() -> AsyncIterator[dict[str, str]]:
        yield {"event": "task_type", "data": task.value}
        citations = _enrich_citations(chunks)
        yield {
            "event": "citations",
            "data": json.dumps([c.model_dump() for c in citations]),
        }

        async for delta in pipeline.generator.stream(query=query, chunks=chunks):
            yield {"event": "delta", "data": delta}

        yield {"event": "done", "data": ""}

    return EventSourceResponse(event_generator())
