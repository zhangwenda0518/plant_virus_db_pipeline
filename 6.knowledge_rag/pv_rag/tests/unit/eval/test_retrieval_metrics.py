"""Tests for ranking/routing metrics (pure functions, no LLM)."""

from neblab_rag.eval.retrieval_metrics import (
    mrr,
    ndcg_at_k,
    recall_at_k,
    retrieval_summary,
    route_accuracy,
)


def test_recall_at_k_counts_fraction_of_relevant_found() -> None:
    assert recall_at_k([1, 2, 3], {2, 9}, k=3) == 0.5
    assert recall_at_k([1, 2, 3], {2, 9}, k=1) == 0.0
    assert recall_at_k([9, 1], {9}, k=1) == 1.0
    assert recall_at_k([], {9}, k=10) == 0.0
    assert recall_at_k([1], set(), k=10) == 0.0  # no labels → nothing to score


def test_mrr_uses_the_first_relevant_rank() -> None:
    assert mrr([5, 4, 3], {3}) == 1 / 3
    assert mrr([1, 2], {2}) == 0.5
    assert mrr([1, 2], {7}) == 0.0
    assert mrr([], {7}) == 0.0


def test_ndcg_is_one_for_a_perfect_ranking() -> None:
    assert ndcg_at_k([1, 2, 3], {1, 2}, k=3) == 1.0
    # Only the second position hits: DCG = 1/log2(3); with a single relevant
    # item the ideal ranking puts it first, so IDCG = 1.
    assert abs(ndcg_at_k([9, 1], {1}, k=2) - 1 / 1.5849625007211562) < 1e-9
    assert ndcg_at_k([9, 8], {1}, k=2) == 0.0


def test_route_accuracy_ignores_unlabelled_cases() -> None:
    acc, n = route_accuracy(["qa", "meta", None], ["qa", "planning", "qa"])
    assert n == 2
    assert acc == 0.5


def test_route_accuracy_with_no_labels_is_not_reported_as_zero_score() -> None:
    acc, n = route_accuracy([None, None], ["qa", "meta"])
    assert (acc, n) == (0.0, 0)


def test_retrieval_summary_skips_unlabelled_cases() -> None:
    summary = retrieval_summary(
        [[1, 2, 3], [4], []],
        [{1}, set(), set()],
        k=10,
    )
    assert summary["n_labelled"] == 1
    assert summary["recall_at_k"] == 1.0
    assert summary["mrr"] == 1.0
