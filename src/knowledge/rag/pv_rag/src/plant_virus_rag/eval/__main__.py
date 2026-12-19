"""CLI: ``python -m plant_virus_rag.eval --questions evals/pv_v1/questions.json``.

Reuses neblab_rag.eval runner/metrics/judge infrastructure; only the pipeline
construction is PV-specific (separate Qdrant collection + generator prompt).
"""

import argparse
import asyncio
import sys
from datetime import UTC, datetime
from pathlib import Path

from neblab_rag.eval.data import load_eval_set
from neblab_rag.eval.judge import CitationJudge
from neblab_rag.eval.runner import EvalReport, build_report, run_eval
from neblab_rag.providers.factory import build_llm_provider
from plant_virus_rag.rag.pipeline import build_pv_pipeline
from plant_virus_rag.rag.task_classifier import classify


def _print_summary(report_path: Path, report: EvalReport) -> None:
    m = report.metrics
    print(f"\n=== PV Eval summary ({report.sprint_label}) ===")
    print(f"  cases:                    {m.n_cases}")
    print(f"  errors:                   {m.n_errors}")
    print(f"  citation_validity_rate:   {m.citation_validity_rate:.1%}")
    print(f"  answered_rate:            {m.answered_rate:.1%}")
    print(f"  expected_yes_answered:    {m.expected_yes_answered_rate:.1%}")
    print(f"  expected_no_refused:      {m.expected_no_refused_rate:.1%}")
    print(f"  avg_citations_per_answer: {m.avg_citations_per_answer:.2f}")
    print(f"  avg_chunks_retrieved:     {m.avg_chunks_retrieved:.2f}")
    print(f"  latency_p50:              {m.latency_p50:.2f}s")
    print(f"  latency_p95:              {m.latency_p95:.2f}s")
    if m.n_judgments:
        print(f"\n  --- judge ({m.n_judgments} citations judged) ---")
        print(f"  citation_supported_rate:  {m.citation_supported_rate:.1%}")
        print(f"  citation_partial_rate:    {m.citation_partial_rate:.1%}")
        print(f"  citation_not_supported:   {m.citation_not_supported_rate:.1%}")
    # "not measured" must never look like a genuine 0% score.
    if m.n_routed:
        print(f"\n  --- routing ({m.n_routed} labelled) ---")
        print(f"  route_accuracy:           {m.route_accuracy:.1%}")
    else:
        print("\n  --- routing: not measured (no expected_task_type labels) ---")
    if m.n_retrieval_labelled:
        print(f"\n  --- retrieval ({m.n_retrieval_labelled} labelled, k=10) ---")
        print(f"  recall@10:                {m.recall_at_k:.1%}")
        print(f"  mrr:                      {m.mrr:.3f}")
        print(f"  ndcg@10:                  {m.ndcg_at_k:.3f}")
    else:
        print("  --- retrieval: not measured (no relevant_doc_ids labels) ---")
    print(f"\nFull report -> {report_path}\n")


async def _run(args: argparse.Namespace) -> int:
    eval_set = load_eval_set(Path(args.questions))
    pipeline = build_pv_pipeline(
        with_rewriter=not args.no_rewriter,
        with_bm25=not args.no_bm25,
        hierarchical=args.hierarchical,
        with_evidence_loop=args.evidence_loop,
    )
    judge = CitationJudge(llm=build_llm_provider()) if args.judge else None

    print(
        f"Running {len(eval_set.cases)} PV cases from {eval_set.version} "
        f"(judge={'on' if judge else 'off'}, "
        f"rewriter={'off' if args.no_rewriter else 'on'}, "
        f"bm25={'off' if args.no_bm25 else 'on'}, "
        f"evidence_loop={'on' if args.evidence_loop else 'off'}, "
        f"retriever={'hierarchical' if args.hierarchical else 'flat'}) ..."
    )
    results = await run_eval(
        eval_set.cases,
        pipeline=pipeline,
        top_k=args.top_k,
        judge=judge,
        # Route accuracy is computed from the classifier alone; it does not
        # require META cases to actually execute, so it is always measured.
        route_fn=lambda q: classify(q).value,
    )

    timestamp = datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")
    report = build_report(
        eval_set_version=eval_set.version,
        sprint_label=args.label,
        timestamp_utc=timestamp,
        results=results,
    )

    out_path = Path(args.out_dir) / f"{args.label}-{timestamp.replace(':', '')}.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(report.model_dump_json(indent=2), encoding="utf-8")

    _print_summary(out_path, report)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="pv-eval", description=__doc__)
    parser.add_argument(
        "--questions",
        default="evals/pv_v1/questions.json",
        help="Path to question set JSON (default: %(default)s)",
    )
    parser.add_argument(
        "--label",
        required=True,
        help="Label for the report filename, e.g. 'pv-baseline'",
    )
    parser.add_argument("--out-dir", default="evals/runs", help="Where to write the JSON report")
    parser.add_argument("--top-k", type=int, default=7)
    parser.add_argument(
        "--no-rewriter",
        action="store_true",
        help="Disable query rewriter (zh->en)",
    )
    parser.add_argument(
        "--no-bm25",
        action="store_true",
        help="Disable BM25 sparse retrieval",
    )
    parser.add_argument(
        "--judge",
        action="store_true",
        help="Enable LLM-as-judge for citation faithfulness",
    )
    parser.add_argument(
        "--hierarchical",
        action="store_true",
        help="Use HierarchicalRetriever instead of HybridRetriever",
    )
    parser.add_argument(
        "--evidence-loop",
        action="store_true",
        help=(
            "Grade evidence before generation and allow ONE step_back/HyDE "
            "retrieval retry (adds 1-2 LLM calls per case; replaces multi-hop)"
        ),
    )
    args = parser.parse_args(argv)
    return asyncio.run(_run(args))


if __name__ == "__main__":
    sys.exit(main())
