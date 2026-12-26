# -*- coding: utf-8 -*-
"""Per-turn citation registry for PVDP agent answers.

Inspired by CitrusScholarweb's TurnState: local knowledge/literature and
external academic results share one numbered registry so the model can cite a
stable [n] reference and the UI receives a separate citations event/payload.
"""
from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Optional

EXTERNAL_PREFIXES = ("pubmed_", "openalex_", "crossref_", "europepmc_", "arxiv_", "ols_")
LOCAL_LITERATURE_PREFIXES = ("literature.",)
MAX_CITATIONS = 40
MAX_FRESH_PER_CALL = 12
KNOWLEDGE_TOOLS = ("knowledge_query", "knowledge_search", "literature_fulltext")
MARKER_RE = re.compile(r"\[(\d{1,3})\]")
CODE_FENCE_RE = re.compile(r"```.*?```", re.S)
INLINE_CODE_RE = re.compile("`[^`\n]*`")


def strip_code_spans(text: str) -> str:
    """Remove fenced and inline code before validating [n] citation markers.

    Generated analysis scripts legitimately contain list/subscript expressions
    such as ``counts[0]`` or ``recs[1]``; those are not citations.
    """
    value = str(text or "")
    value = CODE_FENCE_RE.sub(" ", value)
    value = INLINE_CODE_RE.sub(" ", value)
    return value


def _first(row: Dict[str, Any], *keys: str) -> Any:
    for key in keys:
        if key in row and row.get(key) not in (None, ""):
            return row.get(key)
    return None


def _clean_doi(value: Any) -> str:
    raw = str(value or "").strip()
    raw = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", raw, flags=re.I)
    raw = re.sub(r"^doi:\s*", "", raw, flags=re.I)
    return raw.rstrip(".,;").strip()


def _clean_pmid(value: Any) -> str:
    raw = str(value or "").strip()
    raw = re.sub(r"^https?://pubmed\.ncbi\.nlm\.nih\.gov/", "", raw, flags=re.I)
    m = re.search(r"(\d{1,10})", raw)
    return m.group(1) if m else ""


def _string(value: Any, limit: int) -> str:
    if value is None:
        return ""
    if isinstance(value, (list, tuple)):
        value = "; ".join(str(v) for v in value if v not in (None, ""))
    return re.sub(r"\s+", " ", str(value)).strip()[:limit]


def _year(value: Any) -> Optional[int]:
    if isinstance(value, int):
        return value if 1000 <= value <= 2100 else None
    if isinstance(value, list) and value:
        return _year(value[0])
    m = re.search(r"(1[89]\d{2}|20\d{2}|21\d{2})", str(value or ""))
    return int(m.group(1)) if m else None


def _citation_from_row(row: Any, *, default_kind: str, default_source: str = "") -> Optional[Dict[str, Any]]:
    if isinstance(row, str):
        text = _string(row, 400)
        if len(text) < 8:
            return None
        return {"kind": default_kind, "title": text[:220], "authors": "", "year": None,
                "venue": "", "doi": "", "pmid": "", "url": "", "source": default_source,
                "snippet": text[:320]}
    if not isinstance(row, dict):
        return None
    title = _string(_first(row, "title", "Title", "name", "Name", "label"), 320)
    doi = _clean_doi(_first(row, "doi", "DOI"))
    pmid = _clean_pmid(_first(row, "pmid", "PMID", "pubmed_id"))
    authors = _string(_first(row, "authors", "Authors", "author", "first_author",
                             "author_name", "Author"), 220)
    year = _year(_first(row, "year", "Year", "pub_year", "publication_year",
                        "pubYear", "issued", "date", "pub_date"))
    venue = _string(_first(row, "journal", "Journal", "venue", "venue_name",
                           "journalTitle", "container_title", "source"), 160)
    url = _string(_first(row, "url", "URL", "link", "full_url"), 500)
    abstract = _string(_first(row, "abstract", "Abstract", "summary", "Summary"), 1200)
    excerpt = _string(_first(row, "excerpt", "snippet", "text", "content", "chunk", "definition"), 600)
    snippet = _string(_first(row, "excerpt", "snippet", "abstract", "Abstract", "text",
                             "content", "chunk", "definition"), 420)
    section = _string(_first(row, "section", "Section", "chapter"), 120)
    chunk_id = _string(_first(row, "chunk_id", "chunkId", "ChunkID"), 80)
    offset = _first(row, "offset", "start_offset", "char_offset")
    if isinstance(offset, bool) or not isinstance(offset, (int, str)):
        offset = None
    corpus_version = _string(_first(row, "corpus_version", "CorpusVersion"), 80)
    index_build_time = _string(_first(row, "index_build_time", "IndexBuildTime"), 64)
    document_snapshot = _string(_first(row, "document_snapshot", "DocumentSnapshot",
                                       "snapshot", "checked_on"), 64)
    source = _string(_first(row, "source", "Source", "provider"), 100) or default_source
    if not title:
        if doi:
            title = doi
        elif pmid:
            title = "PMID " + pmid
        elif snippet:
            title = snippet[:120]
        else:
            return None
    if not doi and not pmid and len(title) < 8:
        return None
    if not url:
        if doi:
            url = "https://doi.org/" + doi
        elif pmid:
            url = "https://pubmed.ncbi.nlm.nih.gov/" + pmid + "/"
    out = {"kind": default_kind, "title": title, "authors": authors, "year": year,
           "venue": venue, "doi": doi, "pmid": pmid, "url": url,
           "source": source, "snippet": snippet}
    if abstract:
        out["abstract"] = abstract
    if excerpt:
        out["excerpt"] = excerpt
    if section:
        out["section"] = section
    if chunk_id:
        out["chunk_id"] = chunk_id
    if offset is not None:
        out["offset"] = offset
    if corpus_version:
        out["corpus_version"] = corpus_version
    if index_build_time:
        out["index_build_time"] = index_build_time
    if document_snapshot:
        out["document_snapshot"] = document_snapshot
    return out


def _rewrite_plain_markers(segment: str, mapping: Dict[int, int]) -> str:
    def repl(match: "re.Match[str]") -> str:
        local_n = int(match.group(1))
        return "[%d]" % mapping.get(local_n, local_n)
    return MARKER_RE.sub(repl, segment)


def rewrite_markers_outside_code(text: str, mapping: Dict[int, int]) -> str:
    """Map local RAG fragment markers [n] to global turn citation numbers.

    Code fences and inline code are left untouched so Python subscripts such as
    ``items[1]`` are never rewritten.
    """
    if not mapping:
        return str(text or "")
    parts = re.split(r"(```.*?```)", str(text or ""), flags=re.S)
    out: List[str] = []
    for idx, part in enumerate(parts):
        if idx % 2 == 1:
            out.append(part)
            continue
        sub = re.split("(`[^`" + chr(10) + "]*`)", part)
        out.append("".join(piece if j % 2 == 1 else _rewrite_plain_markers(piece, mapping)
                           for j, piece in enumerate(sub)))
    return "".join(out)


class CitationRegistry:
    """Deduplicated [n] registry shared by all tools in one agent turn."""

    def __init__(self, limit: int = MAX_CITATIONS):
        self.rows: List[Dict[str, Any]] = []
        self._index: Dict[str, int] = {}
        self.limit = max(1, int(limit))

    @staticmethod
    def _key(row: Dict[str, Any]) -> str:
        if row.get("doi"):
            return "doi:" + str(row["doi"]).casefold()
        if row.get("pmid"):
            return "pmid:" + str(row["pmid"])
        return "title:" + str(row.get("title") or "").strip().casefold()

    def add(self, row: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        if len(self.rows) >= self.limit:
            return None
        key = self._key(row)
        if key in self._index:
            return None
        n = len(self.rows) + 1
        item = {"n": n, **row}
        self.rows.append(item)
        self._index[key] = n
        return item

    def ingest_tool_result(self, tool_name: str, payload: Any) -> List[Dict[str, Any]]:
        """Extract fresh citation rows from a successful PVDP tool envelope."""
        if not isinstance(payload, dict):
            return []
        data = payload.get("data")
        if not isinstance(data, dict):
            return []
        tool = str(tool_name or "")
        fresh: List[Dict[str, Any]] = []
        if tool in KNOWLEDGE_TOOLS:
            if tool == "knowledge_query":
                rows = data.get("sources") if isinstance(data.get("sources"), list) else []
                extra = data.get("literature") if isinstance(data.get("literature"), list) else []
                default_source = "PVDP knowledge base"
            elif tool == "knowledge_search":
                rows = data.get("results") if isinstance(data.get("results"), list) else []
                extra = []
                default_source = "PVDP knowledge search"
            else:
                rows = data.get("items") if isinstance(data.get("items"), list) else []
                extra = []
                default_source = "PVDP curated literature"
            for row in list(rows)[:MAX_FRESH_PER_CALL] + list(extra)[:MAX_FRESH_PER_CALL]:
                item = _citation_from_row(row, default_kind="library",
                                          default_source=default_source)
                if item:
                    added = self.add(item)
                    if added:
                        fresh.append(added)
            return fresh

        meta = data.get("meta") if isinstance(data.get("meta"), dict) else {}
        dataset = str(meta.get("dataset") or "")
        is_external = tool.startswith(EXTERNAL_PREFIXES)
        is_local_lit = dataset.startswith(LOCAL_LITERATURE_PREFIXES)
        if not is_external and not is_local_lit:
            return []
        rows = data.get("data")
        if not isinstance(rows, list):
            if isinstance(data, dict) and (_first(data, "title", "doi", "pmid") is not None):
                rows = [data]
            else:
                return []
        kind = "paper" if is_external else "library"
        default_source = dataset or ("external academic database" if is_external else "PVDP literature")
        for row in rows[:MAX_FRESH_PER_CALL]:
            item = _citation_from_row(row, default_kind=kind, default_source=default_source)
            if item:
                added = self.add(item)
                if added:
                    fresh.append(added)
        return fresh

    def remap_knowledge_payload(self, tool_name: str, payload: Any) -> Any:
        """Rewrite RAG-local [ref] markers to this turn's global citation numbers.

        ``knowledge_query`` answers cite the RAG service's own fragment numbering.
        If earlier tools already registered citations (or duplicate sources were
        deduplicated), those local numbers differ from the global registry [n].
        The returned payload carries ``citation_map`` and rewritten answer/fragments.
        """
        if tool_name not in ("knowledge_query",) or not isinstance(payload, dict):
            return payload
        data = payload.get("data")
        if not isinstance(data, dict):
            return payload
        mapping: Dict[int, int] = {}
        for row in data.get("sources") or []:
            if not isinstance(row, dict):
                continue
            try:
                local_ref = int(row.get("ref"))
            except (TypeError, ValueError):
                continue
            item = _citation_from_row(row, default_kind="library",
                                      default_source="PVDP knowledge base")
            if not item:
                continue
            global_n = self._index.get(self._key(item))
            if global_n:
                mapping[local_ref] = global_n
        if not mapping:
            return payload
        data["citation_map"] = [{"rag_ref": k, "citation_n": v}
                                for k, v in sorted(mapping.items())]
        if isinstance(data.get("answer"), str):
            data["answer"] = rewrite_markers_outside_code(data["answer"], mapping)
        frags = data.get("fragments")
        if isinstance(frags, list):
            data["fragments"] = [rewrite_markers_outside_code(str(f), mapping)
                                 if isinstance(f, str) else f
                                 for f in frags[:12]]
        return payload

    def brief(self, rows: Optional[Iterable[Dict[str, Any]]] = None) -> List[Dict[str, Any]]:
        """Compact citation numbers for insertion into a tool result sent to the model."""
        out = []
        for row in (rows if rows is not None else self.rows):
            out.append({k: row.get(k) for k in (
                "n", "kind", "title", "year", "doi", "pmid", "source", "section",
                "chunk_id", "offset", "document_snapshot", "corpus_version")
                        if row.get(k) not in (None, "")})
        return out

    def to_list(self) -> List[Dict[str, Any]]:
        return [dict(row) for row in self.rows]

    def validate_answer(self, answer: str) -> Dict[str, Any]:
        """Check bracket [n] markers against the turn's registered citations."""
        markers = [int(x) for x in MARKER_RE.findall(strip_code_spans(str(answer or "")))]
        invalid = sorted({n for n in markers if n < 1 or n > len(self.rows)})
        problems = []
        if invalid:
            problems.append("citation marker(s) %s are not in this turn's citation registry (1-%d)"
                            % (", ".join("[%d]" % n for n in invalid[:8]), len(self.rows)))
        if markers and not self.rows:
            problems.append("answer uses [n] citation markers but no citations were registered")
        return {"total": len(markers), "unique": len(set(markers)),
                "invalid": invalid, "problems": problems}
