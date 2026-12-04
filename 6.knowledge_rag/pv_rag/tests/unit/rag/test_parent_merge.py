"""Tests for L1 parent auto-merging (sibling hits → one parent passage)."""

from unittest.mock import MagicMock

from neblab_rag.rag.retriever import RetrievedChunk, _auto_merge


def _chunk(chunk_id: int, parent_id: int | None, text: str = "child") -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=chunk_id,
        doc_id=10,
        chunk_index=chunk_id,
        openalex_id=None,
        title="tmv",
        text=text,
        score=1.0 - chunk_id * 0.01,
        parent_id=parent_id,
        section="Host Range",
    )


def test_no_parents_means_no_change() -> None:
    chunks = [_chunk(1, None), _chunk(2, None)]
    loader = MagicMock()

    assert _auto_merge(chunks, loader, 2) == chunks
    loader.assert_not_called()


def test_siblings_are_replaced_by_one_parent_passage() -> None:
    chunks = [_chunk(1, 7), _chunk(2, 7), _chunk(3, 8)]
    loader = MagicMock(return_value={7: ("Full parent section text", "Host Range")})

    merged = _auto_merge(chunks, loader, 2)

    assert len(merged) == 2
    assert merged[0].chunk_id == 1  # first sibling keeps identity for citations
    assert merged[0].text == "Full parent section text"
    assert merged[0].merged_children == 2
    assert merged[0].score == chunks[0].score
    assert merged[1].chunk_id == 3  # untouched group
    loader.assert_called_once_with([7])


def test_group_below_threshold_is_kept() -> None:
    chunks = [_chunk(1, 7), _chunk(2, 8)]
    loader = MagicMock(return_value={7: ("p", "")})

    merged = _auto_merge(chunks, loader, 2)

    assert merged == chunks
    loader.assert_not_called()


def test_loader_failure_falls_back_to_children() -> None:
    chunks = [_chunk(1, 7), _chunk(2, 7)]
    loader = MagicMock(side_effect=RuntimeError("db down"))

    assert _auto_merge(chunks, loader, 2) == chunks


def test_missing_parent_row_falls_back_for_that_group() -> None:
    chunks = [_chunk(1, 7), _chunk(2, 7)]
    loader = MagicMock(return_value={})  # parent row gone

    assert _auto_merge(chunks, loader, 2) == chunks


def test_three_siblings_merge_and_keep_rank_order() -> None:
    chunks = [_chunk(1, 7), _chunk(2, 9), _chunk(3, 7), _chunk(4, 7)]
    loader = MagicMock(return_value={7: ("parent 7", "Transmission")})

    merged = _auto_merge(chunks, loader, 2)

    assert [c.chunk_id for c in merged] == [1, 2]
    assert merged[0].merged_children == 3
    assert merged[0].section == "Transmission"
    assert merged[1].chunk_id == 2
