"""Ranking + routing metrics for RAG evaluation.

The existing ``metrics.py`` measures structure (citation validity, answered
rate, refusal honesty) and LLM-judged citation faithfulness.  It deliberately
had no retrieval quality metric — the README says as much ("当前无
ground-truth correctness 指标").  The Agentic-RAG reference evaluates route
accuracy, Recall@K, MRR and nDCG; this module adds those, as pure functions so
they work with any labelled question set.

Everything here is deterministic and free (no LLM calls).  A case contributes
only when the question set carries the relevant label:

* ``relevant_doc_ids`` → Recall@K / MRR / nDCG@K
* ``expected_task_type`` → route accuracy

Unlabelled cases are skipped, not counted as misses, so a partially labelled
set still produces honest numbers.
"""

import math
from collections.abc import Iterable, Sequence


def recall_at_k(retrieved: Sequence[int], relevant: Iterable[int], k: int) -> float:
    """Fraction of relevant ids present in the first ``k`` retrieved ids."""
    rel = set(relevant)
    if not rel:
        return 0.0
    top = list(retrieved)[:k]
    return len(rel & set(top)) / len(rel)


def mrr(retrieved: Sequence[int], relevant: Iterable[int]) -> float:
    """Reciprocal rank of the first relevant hit (0.0 when none)."""
    rel = set(relevant)
    if not rel:
        return 0.0
    for rank, doc_id in enumerate(retrieved, start=1):
        if doc_id in rel:
            return 1.0 / rank
    return 0.0


def ndcg_at_k(retrieved: Sequence[int], relevant: Iterable[int], k: int) -> float:
    """Binary-gain nDCG@K (relevant = 1, everything else = 0)."""
    rel = set(relevant)
    if not rel:
        return 0.0
    dcg = 0.0
    for rank, doc_id in enumerate(list(retrieved)[:k], start=1):
        if doc_id in rel:
            dcg += 1.0 / math.log2(rank + 1)
    ideal_hits = min(len(rel), k)
    idcg = sum(1.0 / math.log2(rank + 1) for rank in range(1, ideal_hits + 1))
    return dcg / idcg if idcg else 0.0


def route_accuracy(
    expected: Sequence[str | None], predicted: Sequence[str | None]
) -> tuple[float, int]:
    """Accuracy over cases where an expected route is labelled.

    Returns ``(accuracy, n_labelled)``.  ``n_labelled == 0`` means the set has
    no route labels — callers should print "n/a", not 0%.
    """
    pairs = [
        (e.lower(), p.lower())
        for e, p in zip(expected, predicted, strict=False)
        if e and p
    ]
    if not pairs:
        return 0.0, 0
    return sum(1 for e, p in pairs if e == p) / len(pairs), len(pairs)


def retrieval_summary(
    retrieved: Sequence[Sequence[int]],
    relevant: Sequence[Iterable[int]],
    *,
    k: int = 10,
) -> dict[str, float | int]:
    """Aggregate retrieval metrics over labelled cases.

    Returns ``n_labelled == 0`` when no case carries ``relevant_doc_ids`` —
    the caller must not present that as a score.
    """
    rows = [
        (list(r), set(rel))
        for r, rel in zip(retrieved, relevant, strict=False)
        if rel
    ]
    if not rows:
        return {"n_labelled": 0, "recall_at_k": 0.0, "mrr": 0.0, "ndcg_at_k": 0.0}
    n = len(rows)
    return {
        "n_labelled": n,
        "recall_at_k": sum(recall_at_k(r, rel, k) for r, rel in rows) / n,
        "mrr": sum(mrr(r, rel) for r, rel in rows) / n,
        "ndcg_at_k": sum(ndcg_at_k(r, rel, k) for r, rel in rows) / n,
    }
