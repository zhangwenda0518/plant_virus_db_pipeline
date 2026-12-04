"""Bounded retrieval-correction loop (Agentic-RAG style).

The loop is deliberately small and bounded:

    retrieve → grade → answer
                     ↘ rewrite (step_back | hyde) → retrieve → merge → grade → answer/refuse

At most **one** rewrite, so the worst case is 2 retrievals + 2 grades instead
of an unbounded agent loop.  (Before this module the corrective path ran after
generation and could regenerate twice: ``multi_hop``.)

Refusal contract: when the final grade says the corpus does not address the
question, the loop returns an **empty** chunk list.  The generator already maps
"no chunks" to its refusal template, so the refusal is structurally enforced
instead of being left to prompt obedience.
"""

from typing import Literal

from pydantic import BaseModel

from neblab_rag.logging_config import get_logger
from neblab_rag.providers.llm.base import ChatMessage, ChatRequest, LLMProvider
from neblab_rag.rag.evidence_grader import EvidenceGrade, grade_evidence
from neblab_rag.rag.retriever import RetrievedChunk, Retriever

log = get_logger(__name__)

STEP_BACK_PROMPT = """You are a query abstraction engine for a plant virus knowledge base.

Rewrite the user's specific question as a more general question that targets
the underlying biological principle or mechanism, so that retrieval can find
the conceptual evidence the specific question depends on.

Rules:
1. Output ONLY the rewritten English question — no quotes, no commentary.
2. Keep the virus / host / process named if it is essential; generalise the
   aspect being asked about.
3. One sentence."""

HYDE_PROMPT = """You write hypothetical encyclopedic passages for retrieval.

Given a question, write the passage that WOULD answer it if it existed in a
plant virology reference work.  The passage is used only as a search query —
it does not need to be true, but it must use the vocabulary, virus names,
methods and units that a real answer would contain.

Rules:
1. Output ONLY the passage — no quotes, no preamble, no citations.
2. 2-3 sentences, English, dense with domain terms.
3. Do not hedge or say "unknown"."""


class RetrievalRound(BaseModel):
    query: str
    strategy: Literal["initial", "step_back", "hyde"]
    n_chunks: int
    grade: EvidenceGrade | None = None


class EvidenceTrace(BaseModel):
    """What the loop did — safe to expose (no hidden chain-of-thought)."""

    rounds: list[RetrievalRound] = []
    final_action: Literal["answer", "refuse", "ungraded"] = "ungraded"
    refused: bool = False


class EvidenceLoop:
    """Retrieve → grade → (one) rewrite → merge.

    ``max_rewrites=1`` is the only supported value for now; the parameter
    exists so a future multi-strategy run (step_back then hyde) is a config
    change rather than a rewrite.
    """

    def __init__(
        self,
        *,
        max_rewrites: int = 1,
        max_merged_chunks: int | None = None,
    ):
        self._max_rewrites = max(0, max_rewrites)
        self._max_merged_chunks = max_merged_chunks

    async def run(
        self,
        *,
        query: str,
        retrieval_query: str,
        retriever: Retriever,
        llm: LLMProvider,
        top_k: int = 12,
        candidate_k: int = 30,
    ) -> tuple[list[RetrievedChunk], EvidenceTrace]:
        """Return the chunks the generator should see, plus the trace."""
        trace = EvidenceTrace()
        chunks = await retriever.retrieve(
            query=retrieval_query, top_k=top_k, candidate_k=candidate_k
        )
        grade = await grade_evidence(query, chunks, llm)
        trace.rounds.append(
            RetrievalRound(
                query=retrieval_query,
                strategy="initial",
                n_chunks=len(chunks),
                grade=grade,
            )
        )

        if grade is None:
            # Grader unavailable → keep legacy behaviour, do not refuse.
            trace.final_action = "ungraded"
            return chunks, trace

        if grade.next_action == "refuse":
            trace.final_action = "refuse"
            trace.refused = True
            log.info("evidence_loop_refused", query=query, reason=grade.reason)
            return [], trace

        if grade.next_action != "rewrite" or self._max_rewrites == 0:
            trace.final_action = "answer"
            return chunks, trace

        strategy = grade.rewrite_strategy if grade.rewrite_strategy != "none" else "step_back"
        rewritten = grade.rewritten_query.strip()
        if not rewritten:
            rewritten = await _rewrite(query, strategy, llm)
        if not rewritten or rewritten == query:
            trace.final_action = "answer"
            return chunks, trace

        second = await retriever.retrieve(
            query=rewritten, top_k=top_k, candidate_k=candidate_k
        )
        merged = _merge(chunks, second, cap=self._max_merged_chunks or top_k * 2)
        # Re-grade the merged set: the rewrite may have pulled in genuinely new
        # evidence, or nothing useful at all.  One extra call, still bounded.
        final_grade = await grade_evidence(query, merged, llm)
        trace.rounds.append(
            RetrievalRound(
                query=rewritten,
                strategy=strategy,  # type: ignore[arg-type]
                n_chunks=len(merged),
                grade=final_grade,
            )
        )

        if final_grade is not None and final_grade.next_action == "refuse":
            trace.final_action = "refuse"
            trace.refused = True
            log.info(
                "evidence_loop_refused_after_rewrite",
                query=query,
                strategy=strategy,
                reason=final_grade.reason,
            )
            return [], trace

        trace.final_action = "answer"
        log.info(
            "evidence_loop_rewrote",
            strategy=strategy,
            first=len(chunks),
            second=len(second),
            merged=len(merged),
        )
        return merged, trace


async def _rewrite(query: str, strategy: str, llm: LLMProvider) -> str:
    """Step-back abstraction or HyDE passage; falls back to the original query."""
    prompt = HYDE_PROMPT if strategy == "hyde" else STEP_BACK_PROMPT
    try:
        resp = await llm.chat(
            ChatRequest(
                messages=[
                    ChatMessage(role="system", content=prompt),
                    ChatMessage(role="user", content=query),
                ],
                temperature=0.2 if strategy == "hyde" else 0.0,
                max_tokens=256,
            )
        )
    except Exception as exc:
        log.warning("evidence_rewrite_failed", strategy=strategy, error=str(exc))
        return ""
    return resp.content.strip().strip('"').strip("'").strip()


def _merge(
    first: list[RetrievedChunk],
    second: list[RetrievedChunk],
    *,
    cap: int,
) -> list[RetrievedChunk]:
    """Deduplicate by (doc_id, chunk_id), keeping the first ranking's order.

    A structured record and a paper can share a chunk_id (separate id spaces in
    Postgres), so both ids participate in the key.
    """
    seen: set[tuple[int, int]] = set()
    out: list[RetrievedChunk] = []
    for c in [*first, *second]:
        key = (c.doc_id, c.chunk_id)
        if key in seen:
            continue
        seen.add(key)
        out.append(c)
        if len(out) >= cap:
            break
    return out
