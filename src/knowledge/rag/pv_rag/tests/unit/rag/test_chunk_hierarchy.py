"""Tests for L1/L2 hierarchical chunking (parent windows + searchable children)."""

import pytest

from neblab_rag.rag.chunker import chunk_hierarchy, chunk_text


def test_short_text_is_one_parent_one_child() -> None:
    tree = chunk_hierarchy("A short passage.")

    assert len(tree.parents) == 1
    assert len(tree.children) == 1
    assert tree.parents[0].text == "A short passage."
    assert tree.children[0].text == "A short passage."
    assert tree.children[0].parent_index == 0


def test_empty_text_yields_empty_tree() -> None:
    tree = chunk_hierarchy("")

    assert tree.parents == []
    assert tree.children == []


def test_headings_start_new_parents_and_propagate_section() -> None:
    text = (
        "# Big virus\n\nIntro text.\n\n"
        "## Host Range\n\nHosts include tomato and pepper.\n\n"
        "## Transmission\n\nTransmitted by the whitefly Bemisia tabaci."
    )
    tree = chunk_hierarchy(text)

    assert [p.section for p in tree.parents] == ["Big virus", "Host Range", "Transmission"]
    assert all(c.section == tree.parents[c.parent_index].section for c in tree.children)
    # The Host Range child must not contain the Transmission heading.
    host_children = [c for c in tree.children if c.section == "Host Range"]
    assert host_children
    assert "Transmission" not in "".join(c.text for c in host_children)


def test_long_section_splits_into_multiple_parents_with_overlap() -> None:
    text = "x" * 6000
    tree = chunk_hierarchy(text, parent_size=2400, parent_overlap=400, child_size=1000, child_overlap=200)

    assert len(tree.parents) >= 3
    assert tree.parents[0].end == 2400
    assert tree.parents[1].start == 2000  # 2400 - 400 overlap
    assert tree.parents[1].level == 2


def test_children_never_span_two_parents() -> None:
    text = ("abcdefghij" * 700)  # 7000 chars, no headings
    tree = chunk_hierarchy(
        text, parent_size=2000, parent_overlap=200, child_size=800, child_overlap=100
    )

    for child in tree.children:
        parent = tree.parents[child.parent_index]
        assert parent.start <= child.start
        assert child.end <= parent.end


def test_large_text_last_windows_are_clamped_to_source_length() -> None:
    text = "y" * 5000
    tree = chunk_hierarchy(text, parent_size=2400, parent_overlap=400, child_size=1500, child_overlap=300)

    assert tree.parents[-1].end == 5000
    assert tree.children[-1].end == 5000
    assert all(c.end <= len(text) for c in tree.children)


def test_hierarchy_children_match_flat_chunks_when_no_headings() -> None:
    """With no headings and one parent window, child windows are the flat ones."""
    text = "z" * 4000
    flat = chunk_text(text, chunk_size=1500, overlap=300)
    tree = chunk_hierarchy(
        text,
        child_size=1500,
        child_overlap=300,
        parent_size=10000,  # one parent for the whole text
        parent_overlap=0,
    )

    assert [(c.start, c.end) for c in tree.children] == [(c.start, c.end) for c in flat]


def test_invalid_overlap_is_rejected() -> None:
    with pytest.raises(ValueError):
        chunk_hierarchy("text", child_size=100, child_overlap=100)
    with pytest.raises(ValueError):
        chunk_hierarchy("text", parent_size=100, parent_overlap=100)
