"""Structured evidence grading for the plant virus RAG pipeline.

Why this exists (2026-10-24, borrowed from the Agentic-RAG reference design):
the previous pipeline always retrieved once and always generated.  The only
corrective step ran *after* a full answer had been written (``multi_hop``:
answer → gap detector → optional second retrieval → regenerate), which means a
hopeless query still paid for two generations, and a query whose evidence was
merely tangential still got an answer built out of adjacent facts.

This module grades the retrieved evidence **before** generation and returns a
routing verdict:

    answer  → evidence is sufficient (or at least answerable as-is)
    rewrite → retrieval found relevant signal but not enough of it
    refuse  → nothing in the corpus addresses the question

The grader is deliberately a *single* structured LLM call (JSON only).  It
does not loop; the bounded retry lives in ``correction.py``.
"""

from typing import Literal

from pydantic import BaseModel

from neblab_rag.logging_config import get_logger
from neblab_rag.providers.llm.base import ChatMessage, ChatRequest, LLMProvider
from neblab_rag.rag.retriever import RetrievedChunk

log = get_logger(__name__)

Relevance = Literal["none", "weak", "partial", "strong"]
Answerability = Literal["yes", "partial", "no"]
NextAction = Literal["answer", "rewrite", "refuse"]
RewriteStrategy = Literal["step_back", "hyde", "none"]


class EvidenceGrade(BaseModel):
    """Verdict on one retrieval round."""

    relevance: Relevance
    answerability: Answerability
    # True when the question itself is under-specified (e.g. "how do I control
    # it?" with no referent).  Kept for traces / future clarification UX; the
    # current pipeline still answers with whatever evidence exists.
    ambiguity: bool = False
    missing: list[str] = []
    next_action: NextAction
    rewrite_strategy: RewriteStrategy = "none"
    rewritten_query: str = ""
    reason: str = ""


EVIDENCE_GRADER_PROMPT = """You grade retrieval evidence for a plant virus knowledge base.

Given a QUESTION and numbered FRAGMENTS retrieved from the corpus, decide
whether the fragments support answering the question.  Do NOT answer the
question — only grade the evidence.

Definitions:
- relevance "strong": at least one fragment directly addresses the question's
  specific subject (same virus/host/method/process), not just the topic area.
- "partial": fragments cover the topic but miss the specific aspect asked.
- "weak": only tangential overlap (same family, different virus; general
  background).
- "none": unrelated.

- answerability "yes": the fragments contain the specific facts requested.
  "partial": some can be answered, key parts cannot.
  "no": the question's core fact is absent.

- next_action "answer": generate from these fragments now.
  "rewrite": there IS relevant signal, but a differently-angled query could
  retrieve the missing evidence.  Use this only when a rewrite has a concrete
  chance — not when the corpus plainly lacks the fact.
  "refuse": the corpus does not address the question; a rewrite would only
  fetch adjacent facts and invite fabrication.

- rewrite_strategy: when next_action="rewrite", choose exactly one:
  "step_back" (ask the more general underlying question) or
  "hyde" (write the encyclopedic passage that would contain the answer).
  Otherwise "none".

- rewritten_query: when strategy="step_back", the general query in English;
  when "hyde", a 2-3 sentence hypothetical passage in English.  Empty
  otherwise.

Bias: prefer "refuse" over answering from tangential evidence.  A short
"information not found" is a better outcome than a confident answer built from
a neighbouring virus or an unrelated method.

Output ONLY this JSON object, no markdown:
{
  "relevance": "none|weak|partial|strong",
  "answerability": "yes|partial|no",
  "ambiguity": true|false,
  "missing": ["...", "..."],
  "next_action": "answer|rewrite|refuse",
  "rewrite_strategy": "step_back|hyde|none",
  "rewritten_query": "",
  "reason": "one sentence"
}"""


def _format_fragments(chunks: list[RetrievedChunk], *, max_chars: int) -> str:
    lines: list[str] = []
    for i, c in enumerate(chunks, 1):
        src = f" [{c.search_source}]" if c.search_source else ""
        text = c.text if len(c.text) <= max_chars else c.text[:max_chars] + " …"
        lines.append(f"[{i}]{src} {c.title}\n{text}")
    return "\n\n".join(lines)


async def grade_evidence(
    query: str,
    chunks: list[RetrievedChunk],
    llm: LLMProvider,
    *,
    max_fragment_chars: int = 700,
) -> EvidenceGrade | None:
    """Grade one retrieval round.  Returns None when grading is unavailable.

    ``None`` is intentionally *not* "refuse": a grader outage must not turn the
    whole service into a refusal machine.  Callers keep the legacy
    retrieve-once-and-generate behaviour in that case, and the trace records
    that grading was unavailable.
    """
    import json as _json
    import re as _re

    if not chunks:
        # No fragments at all is a definite "refuse" — no LLM call needed.
        return EvidenceGrade(
            relevance="none",
            answerability="no",
            next_action="refuse",
            reason="retrieval returned no fragments",
        )

    try:
        resp = await llm.chat(
            ChatRequest(
                messages=[
                    ChatMessage(role="system", content=EVIDENCE_GRADER_PROMPT),
                    ChatMessage(
                        role="user",
                        content=(
                            f"QUESTION:\n{query}\n\n"
                            f"FRAGMENTS:\n{_format_fragments(chunks, max_chars=max_fragment_chars)}\n\n"
                            "Grade the evidence and output the JSON object."
                        ),
                    ),
                ],
                temperature=0.0,
                max_tokens=400,
            )
        )
        text = resp.content.strip()
        if text.startswith("```"):
            text = _re.sub(r"^```(?:json)?\s*", "", text)
            text = _re.sub(r"```\s*$", "", text)
        # Tolerate a leading/trailing sentence around the JSON object.
        start, end = text.find("{"), text.rfind("}")
        if start == -1 or end == -1:
            raise ValueError("no JSON object in grader output")
        grade = EvidenceGrade.model_validate(_json.loads(text[start : end + 1]))
    except Exception as exc:
        log.warning("evidence_grade_failed", error=str(exc), query=query)
        return None

    log.info(
        "evidence_graded",
        relevance=grade.relevance,
        answerability=grade.answerability,
        next_action=grade.next_action,
        strategy=grade.rewrite_strategy,
        n_chunks=len(chunks),
    )
    return grade
