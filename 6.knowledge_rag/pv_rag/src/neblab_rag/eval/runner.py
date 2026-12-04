"""Async eval runner: loop questions through a RAGPipeline, collect metrics.

The runner doesn't decide WHICH pipeline — caller injects one. In CLI use,
we build the production pipeline (real DeepSeek/Qwen3/Qdrant); in tests,
we inject a MagicMock. Same code path either way.

Sequential by design: real-API runs already saturate provider rate limits,
and we want each question's latency measured without contention. Parallel
runs would speed wall clock but distort latency_p95 — wrong tradeoff for
an eval harness whose job is to produce trustworthy numbers.

Optional ``judge`` (Sprint 4 v0.2) runs LLM-as-judge on each answer's
citations after retrieval+generation. Adds ~5-15 LLM calls per case.
"""

import time
from collections.abc import Callable, Sequence

from pydantic import BaseModel

from neblab_rag.eval.data import EvalCase
from neblab_rag.eval.judge import CitationJudge
from neblab_rag.eval.metrics import AggregateMetrics, CaseResult, aggregate
from neblab_rag.logging_config import get_logger
from neblab_rag.rag.pipeline import RAGPipeline

log = get_logger(__name__)


class EvalReport(BaseModel):
    eval_set_version: str
    sprint_label: str  # e.g. "sprint-2-baseline" — written into the report filename
    timestamp_utc: str  # ISO 8601
    cases: list[CaseResult]
    metrics: AggregateMetrics


async def run_eval(
    cases: Sequence[EvalCase],
    pipeline: RAGPipeline,
    *,
    top_k: int = 12,
    judge: CitationJudge | None = None,
    route_fn: Callable[[str], str] | None = None,
) -> list[CaseResult]:
    """Run each case through the pipeline. Failures are caught per-case so
    one broken question doesn't abort the whole eval.

    ``route_fn`` (optional) is applied to the question to record the predicted
    route — pass ``lambda q: classify(q).value`` for the plant-virus router.
    Without it, route accuracy stays "not measured" (n_routed == 0).
    """
    results: list[CaseResult] = []
    for case in cases:
        log.info("eval_case_start", case_id=case.id)
        t0 = time.perf_counter()
        predicted_route = route_fn(case.text) if route_fn else None
        try:
            rag_result = await pipeline.answer(query=case.text, top_k=top_k)
            elapsed = time.perf_counter() - t0
            judgments_raw: list[dict[str, object]] = []
            if judge is not None:
                judgments = await judge.judge_answer(
                    case_id=case.id,
                    answer=rag_result.answer.content,
                    chunks=rag_result.chunks,
                )
                judgments_raw = [j.model_dump() for j in judgments]
            results.append(
                CaseResult(
                    case_id=case.id,
                    question=case.text,
                    answer=rag_result.answer.content,
                    citation_valid=rag_result.citation_validation.is_valid,
                    citations_count=len(rag_result.answer.citations),
                    chunks_retrieved=len(rag_result.chunks),
                    latency_seconds=elapsed,
                    expected_coverage=case.corpus_coverage_expected,
                    judgments=judgments_raw,
                    expected_route=case.expected_task_type,
                    relevant_doc_ids=list(case.relevant_doc_ids),
                    route=predicted_route,
                    retrieved_doc_ids=_ranked_doc_ids(rag_result.chunks),
                )
            )
            log.info(
                "eval_case_done",
                case_id=case.id,
                latency=round(elapsed, 2),
                citation_valid=rag_result.citation_validation.is_valid,
                n_judgments=len(judgments_raw),
            )
        except Exception as exc:
            elapsed = time.perf_counter() - t0
            results.append(
                CaseResult(
                    case_id=case.id,
                    question=case.text,
                    answer="",
                    citation_valid=False,
                    citations_count=0,
                    chunks_retrieved=0,
                    latency_seconds=elapsed,
                    expected_coverage=case.corpus_coverage_expected,
                    error=f"{type(exc).__name__}: {exc}",
                    expected_route=case.expected_task_type,
                    relevant_doc_ids=list(case.relevant_doc_ids),
                    route=predicted_route,
                )
            )
            log.warning("eval_case_error", case_id=case.id, error=str(exc))
    return results


def _ranked_doc_ids(chunks: Sequence[object]) -> list[int]:
    """Unique doc ids in retrieval order (papers: doc_id, records: -record_id).

    Deduplicated because several chunks of the same document would otherwise
    inflate MRR/nDCG for a single hit.
    """
    seen: set[int] = set()
    out: list[int] = []
    for c in chunks:
        doc_id = getattr(c, "doc_id", None)
        if doc_id is None or doc_id in seen:
            continue
        seen.add(doc_id)
        out.append(int(doc_id))
    return out


def build_report(
    *,
    eval_set_version: str,
    sprint_label: str,
    timestamp_utc: str,
    results: list[CaseResult],
) -> EvalReport:
    return EvalReport(
        eval_set_version=eval_set_version,
        sprint_label=sprint_label,
        timestamp_utc=timestamp_utc,
        cases=results,
        metrics=aggregate(results),
    )
