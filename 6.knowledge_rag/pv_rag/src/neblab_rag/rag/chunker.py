"""Fixed-size character chunking with overlap, plus a hierarchical variant.

For Sprint 2 we ship the simplest baseline: split on character count, with
a configurable overlap window so claims spanning a chunk boundary still
have full context in at least one chunk. Char-based (not token-based) on
purpose — works for Chinese and English uniformly without a tokenizer
dependency. Sprint 4 evaluation will tell us whether sentence-aware or
token-based splitting actually moves the quality needle.

Returns ``Chunk`` records with start/end offsets so we can recover the
exact source span (useful for citation cards and overlap math).

2026-10-24: added ``chunk_hierarchy`` — a two-level (L1 parent / L2 child)
scheme modelled on the Agentic-RAG reference.  Children stay the searchable
unit (1500/300 by default); parents (~2400 chars, bounded by markdown
headings) exist so the retriever can replace several sibling hits with their
shared parent (auto-merging) instead of feeding the LLM three overlapping
fragments of the same passage.
"""

import re

from pydantic import BaseModel


class Chunk(BaseModel):
    text: str
    start: int  # inclusive
    end: int  # exclusive


class ParentChunk(BaseModel):
    """A context unit shown to the LLM when its children are retrieved."""

    text: str
    start: int
    end: int
    section: str = ""
    # 1 = whole section, 2 = a continuation window of a long section.
    level: int = 1


class HierarchicalChunk(BaseModel):
    """A searchable leaf that points at one parent."""

    text: str
    start: int
    end: int
    parent_index: int
    section: str = ""


class ChunkTree(BaseModel):
    parents: list[ParentChunk]
    children: list[HierarchicalChunk]


_HEADING_RE = re.compile(r"^(#{1,6})[ \t]+(.+?)[ \t]*$", re.MULTILINE)


def chunk_text(text: str, *, chunk_size: int = 1500, overlap: int = 300) -> list[Chunk]:
    if chunk_size <= 0:
        raise ValueError(f"chunk_size must be > 0, got {chunk_size}")
    if overlap >= chunk_size:
        raise ValueError(
            f"overlap ({overlap}) must be smaller than chunk_size ({chunk_size}); "
            "otherwise the window never advances"
        )
    if not text:
        return []

    stride = chunk_size - overlap
    chunks: list[Chunk] = []
    start = 0
    n = len(text)
    while start < n:
        end = min(start + chunk_size, n)
        chunks.append(Chunk(text=text[start:end], start=start, end=end))
        if end >= n:
            break
        start += stride
    return chunks


def _sections(text: str) -> list[tuple[int, int, str]]:
    """Split ``text`` at markdown headings → [(start, end, title)].

    Text before the first heading becomes a section with an empty title.
    With no headings at all the whole text is one section — the hierarchy then
    degenerates to fixed windows, matching the flat behaviour.
    """
    matches = list(_HEADING_RE.finditer(text))
    if not matches:
        return [(0, len(text), "")] if text else []

    sections: list[tuple[int, int, str]] = []
    if matches[0].start() > 0:
        sections.append((0, matches[0].start(), ""))
    for i, m in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        sections.append((m.start(), end, m.group(2).strip()))
    return sections


def chunk_hierarchy(
    text: str,
    *,
    child_size: int = 1500,
    child_overlap: int = 300,
    parent_size: int = 2400,
    parent_overlap: int = 400,
) -> ChunkTree:
    """Build L1 parent windows and L2 searchable children.

    Parents are bounded by markdown headings, so an LLM that receives a merged
    parent never sees two different sections glued together.  Children are the
    same fixed-size windows ``chunk_text`` already produced, with their
    document-relative offsets preserved.
    """
    if child_size <= 0 or parent_size <= 0:
        raise ValueError("chunk_size/parent_size must be > 0")
    if child_overlap >= child_size:
        raise ValueError("child_overlap must be smaller than child_size")
    if parent_overlap >= parent_size:
        raise ValueError("parent_overlap must be smaller than parent_size")
    if not text:
        return ChunkTree(parents=[], children=[])

    parents: list[ParentChunk] = []
    children: list[HierarchicalChunk] = []

    for sec_start, sec_end, title in _sections(text):
        # Parent windows inside this section.
        local = sec_start
        window_no = 0
        while local < sec_end:
            p_end = min(local + parent_size, sec_end)
            parents.append(
                ParentChunk(
                    text=text[local:p_end],
                    start=local,
                    end=p_end,
                    section=title,
                    level=1 if window_no == 0 else 2,
                )
            )
            if p_end >= sec_end:
                break
            local += parent_size - parent_overlap
            window_no += 1
        first_parent = len(parents) - (window_no + 1)

        # Children inside each parent window, clamped to that window so a
        # child never spans two parents (otherwise auto-merging is ambiguous).
        for offset in range(window_no + 1):
            p = parents[first_parent + offset]
            local = p.start
            while local < p.end:
                c_end = min(local + child_size, p.end)
                children.append(
                    HierarchicalChunk(
                        text=text[local:c_end],
                        start=local,
                        end=c_end,
                        parent_index=first_parent + offset,
                        section=title,
                    )
                )
                if c_end >= p.end:
                    break
                local += child_size - child_overlap

    return ChunkTree(parents=parents, children=children)
