"""Lightweight task router for plant virus RAG.

Classify the user query → dispatch to the right handler:
  - META     → canned system_info answer (no retrieval, no LLM)
  - QA       → retrieves + generates with strict evidence-bound prompt
  - PLANNING → retrieves + generates with labeled-reasoning prompt

Supports both single-turn (query: str) and multi-turn (messages: list[ConvMessage]).
"""

from __future__ import annotations

from collections.abc import Callable

from pydantic import BaseModel

from neblab_rag.logging_config import get_logger
from neblab_rag.rag.citation import validate_citations
from neblab_rag.rag.generator import GeneratedAnswer
from neblab_rag.rag.pipeline import RAGPipeline, RAGResult
from neblab_rag.rag.retriever import RetrievedChunk
from plant_virus_rag.rag.conversation import ConvMessage, latest_user_message
from plant_virus_rag.rag.generator import PvAnswerGenerator
from plant_virus_rag.rag.structured_router import (
    StructuredIntent,
    StructuredLookup,
    detect_structured_intent,
    records_to_chunks,
)
from plant_virus_rag.rag.system_info import (
    IDENTITY_ANSWER,
    PvSystemInfoProvider,
    format_meta_answer,
    is_identity_query,
)
from plant_virus_rag.rag.task_classifier import TaskType, classify

log = get_logger(__name__)

StructuredLookupFn = Callable[[StructuredIntent], StructuredLookup | None]


class RoutedAnswer(BaseModel):
    """What the router actually did, without hiding which path ran.

    ``result`` is None for META (no retrieval, no LLM); the canned/system
    answer is carried in ``meta_answer``.  QA/PLANNING/structured carry the
    full RAGResult so the API can still expose rewritten query, citation
    validation and the answer-fidelity check.
    """

    task_type: TaskType
    result: RAGResult | None = None
    meta_answer: str | None = None
    # Concrete path: "meta" | "structured" | "qa" | "planning".
    route_detail: str | None = None

    @property
    def content(self) -> str:
        if self.result is not None:
            return self.result.answer.content
        return self.meta_answer or ""


class PvRouter:
    """Task router with multi-turn support.

    Single-turn callers pass ``query``; multi-turn callers pass ``messages``
    (the latest user message is extracted for classification + retrieval).
    """

    def __init__(
        self,
        pipeline: RAGPipeline,
        info_provider: PvSystemInfoProvider,
        *,
        structured_lookup: StructuredLookupFn | None = None,
    ):
        self._pipeline = pipeline
        self._info = info_provider
        # Optional exact-field lookup (host/vector/family/genus). None keeps
        # the router exactly as before — text RAG only.
        self._structured_lookup = structured_lookup

    @property
    def pipeline(self) -> RAGPipeline:
        """Underlying pipeline — the streaming endpoint needs retriever+generator."""
        return self._pipeline

    def classify(self, query: str) -> TaskType:
        return classify(query)

    async def meta_answer(self, query: str) -> str:
        """Canned answer for a META question — no retrieval, no generator.

        Public because the SSE endpoint needs it too; keeping one
        implementation stops the two HTTP paths from drifting.
        """
        if is_identity_query(query):
            return IDENTITY_ANSWER
        return format_meta_answer(self._info.get())

    async def answer_detailed(
        self,
        query: str | None = None,
        *,
        messages: list[ConvMessage] | None = None,
        top_k: int = 12,
    ) -> RoutedAnswer:
        """Route and answer, keeping the route + full pipeline result.

        This is the path the HTTP API uses: unlike ``answer()`` it preserves
        rewritten-query / citation / fidelity metadata and makes it explicit
        when META skipped retrieval entirely.  ``answer()`` remains the
        tuple-shaped convenience wrapper for existing callers.
        """
        if messages:
            effective = latest_user_message(messages)
            history = messages
        else:
            effective = query or ""
            history = None

        task = classify(effective)
        if task == TaskType.META:
            return RoutedAnswer(
                task_type=task,
                meta_answer=await self.meta_answer(effective),
                route_detail="meta",
            )

        # ── Structured field query (host / vector / family / genus) ──
        # Runs before the vector pipeline: these questions ask for an exact
        # set of records, which an indexed ILIKE answers better than
        # similarity search.  Restricted to QA: a PLANNING question
        # ("list whitefly-transmitted viruses and design a control plan")
        # needs synthesis, not a bare list.  Empty result → fall through to RAG.
        if task == TaskType.QA and self._structured_lookup is not None:
            intent = detect_structured_intent(effective)
            if intent is not None:
                found: StructuredLookup | None = None
                try:
                    found = self._structured_lookup(intent)
                except Exception as exc:
                    log.warning(
                        "structured_lookup_failed", kind=intent.kind, error=str(exc)
                    )
                if found is not None and found.records:
                    return await self._structured_answer(effective, found)

        if isinstance(self._pipeline.generator, PvAnswerGenerator):
            self._pipeline.generator.set_context(task, history)

        result = await self._pipeline.answer(query=effective, top_k=top_k)
        return RoutedAnswer(
            task_type=task, result=result, route_detail=task.value
        )

    async def _structured_answer(
        self, query: str, found: StructuredLookup
    ) -> RoutedAnswer:
        """Answer from structured records via the normal generator + citations."""
        if isinstance(self._pipeline.generator, PvAnswerGenerator):
            self._pipeline.generator.set_context(TaskType.QA, None)
        chunks = records_to_chunks(found)
        generator = self._pipeline.generator
        answer = await generator.generate(query=query, chunks=chunks)
        result = RAGResult(
            query=query,
            chunks=chunks,
            answer=answer,
            citation_validation=validate_citations(
                answer.content, num_chunks=len(chunks)
            ),
        )
        log.info(
            "structured_route_answered",
            kind=found.intent.kind,
            value=found.intent.value,
            total=found.total,
            shown=len(chunks),
        )
        return RoutedAnswer(
            task_type=TaskType.QA, result=result, route_detail="structured"
        )

    async def answer(
        self,
        query: str | None = None,
        *,
        messages: list[ConvMessage] | None = None,
        top_k: int = 12,
    ) -> tuple[str, list[RetrievedChunk], GeneratedAnswer, TaskType]:
        """Route and answer.

        When ``messages`` is provided, the latest user message is used for
        classification and retrieval; the full history is passed to the
        generator.
        """
        effective = latest_user_message(messages) if messages else (query or "")

        task = classify(effective)
        if task == TaskType.META:
            return await self._meta_answer(effective)

        # QA or PLANNING: set the generator's task_type + history, then delegate
        if isinstance(self._pipeline.generator, PvAnswerGenerator):
            self._pipeline.generator.set_context(task, messages)

        # Note: the pipeline's QueryRewriter only sees the effective query.
        # For full multi-turn rewrite, use PvQueryRewriter.rewrite_with_context
        # before calling this method, or upgrade the pipeline.
        result = await self._pipeline.answer(query=effective, top_k=top_k)
        return (result.answer.content, result.chunks, result.answer, task)

    async def _meta_answer(
        self, query: str
    ) -> tuple[str, list[RetrievedChunk], GeneratedAnswer, TaskType]:
        text = await self.meta_answer(query)
        return (
            text,
            [],
            GeneratedAnswer(content=text, citations=[]),
            TaskType.META,
        )
