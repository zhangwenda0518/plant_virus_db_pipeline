"""Structured-database routing for exact field queries.

The Agentic-RAG reference routes time-sensitive questions to a web-search
tool.  For this project the higher-value "other source" is our own structured
tables: ``pv_records`` already holds host species, vectors, transmission,
symptoms and taxonomy for ~2.9K virus records.  Questions like

    哪些病毒由烟粉虱传播？ / Which viruses infect tomato?
    Geminiviridae 有哪些病毒？

are *field queries*, not semantic-similarity queries.  Embedding retrieval
answers them poorly (the answer is a list, not a passage), while a single
indexed SQL ``LIKE`` answers them exactly and cheaply.

Routing contract:
  * detection is rule-based and deliberately narrow — a false positive would
    replace a well-grounded RAG answer with a partial list;
  * when the lookup finds nothing, the router falls back to normal RAG
    (an empty exact match is not evidence that the corpus lacks the answer);
  * the lookup returns ORM rows; :func:`records_to_chunks` turns them into the
    same ``RetrievedChunk`` shape the generator already consumes, so answers
    keep the [N] citation discipline and the existing citation enrichment.
"""

# pyright: reportUnknownMemberType=false, reportUnknownArgumentType=false, reportUnknownVariableType=false

import re
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel
from sqlalchemy import Text, cast, func, or_, select
from sqlalchemy.orm import Session

from neblab_rag.rag.retriever import RetrievedChunk
from plant_virus_rag.db.models import PvRecord

IntentKind = Literal["host", "vector", "family", "genus"]


class StructuredIntent(BaseModel):
    kind: IntentKind
    value: str
    raw: str = ""


@dataclass
class StructuredLookup:
    intent: StructuredIntent
    records: list[PvRecord]
    total: int


# A query must ask for a list/count before host/vector routing is considered.
# Without this, "Is TYLCV transmitted by whitefly?" (a yes/no question) would
# be answered with a list of every whitefly-transmitted virus.
_LIST_ASK = re.compile(
    r"(哪些|什么|多少|几个|几种|列出|列表|清单|"
    r"\bwhich\b|\bwhat\b|\blist\b|\bhow many\b|\benumerate\b|\bname the\b)",
    re.IGNORECASE,
)

_HOST_PATTERNS = (
    re.compile(
        r"\b(?:which|what|list|name)\b[^?.]{0,40}?\b(?:viruses|virus species)\b"
        r"[^?.]{0,40}?\b(?:infect|infects|infecting|have as hosts?|occur in)\b\s+"
        r"(?P<value>[A-Za-z][A-Za-z.\- ]{2,40})",
        re.IGNORECASE,
    ),
    re.compile(
        r"(?:哪些|什么)(?:植物)?病毒[^？?]{0,20}?(?:感染|侵染|危害|寄生|宿主为)\s*"
        r"(?P<value>[\u4e00-\u9fffA-Za-z][\u4e00-\u9fffA-Za-z .\-]{1,20})"
    ),
)

_VECTOR_PATTERNS = (
    re.compile(
        r"\b(?:transmitted|vectored)\s+by\s+"
        r"(?P<value>[A-Za-z][A-Za-z.\- ]{2,40})",
        re.IGNORECASE,
    ),
    re.compile(
        r"\bvector(?:s)?\s+(?:is|are|include|includes)\s+"
        r"(?P<value>[A-Za-z][A-Za-z.\- ]{2,40})",
        re.IGNORECASE,
    ),
    re.compile(
        r"(?:由|经|通过)\s*(?P<value>[\u4e00-\u9fff]{2,10})\s*"
        r"(?:传播|传毒|介导)"
    ),
)

_FAMILY_PATTERNS = (
    re.compile(
        r"\b(?:family|in the family)\s+(?P<value>[A-Z][A-Za-z-]*viridae)\b"
    ),
    re.compile(
        r"\b(?:viruses|species|members)\s+(?:of|in)\s+(?:the\s+)?(?:family\s+)?"
        r"(?P<value>[A-Z][A-Za-z-]*viridae)\b",
        re.IGNORECASE,
    ),
    re.compile(r"\b(?P<value>[A-Z][A-Za-z-]*viridae)\s+(?:viruses|species|members)\b"),
    re.compile(
        r"(?P<value>[A-Z][A-Za-z-]*viridae)\s*科[^？?]{0,12}(?:有|包含|包括|哪些)"
    ),
)

_GENUS_PATTERNS = (
    re.compile(r"\bgenus\s+(?P<value>[A-Z][A-Za-z-]+virus)\b"),
    re.compile(
        r"\b(?:viruses|species|members)\s+(?:of|in)\s+(?:the\s+)?genus\s+"
        r"(?P<value>[A-Z][A-Za-z-]+virus)\b",
        re.IGNORECASE,
    ),
    re.compile(r"(?P<value>[A-Z][A-Za-z-]+virus)\s*属[^？?]{0,12}(?:有|包含|包括|哪些)"),
)

_VALUE_TAIL = re.compile(
    r"\s+(?:and|or|in|on|of|that|which|with|from)\b.*$", re.IGNORECASE
)


def _clean_value(value: str) -> str:
    """Take the first noun phrase out of a greedy match ("tomato and pepper")."""
    value = _VALUE_TAIL.sub("", value)
    value = value.split(",")[0]
    return value.strip(" .,;:?，。；：'\"()")


def detect_structured_intent(query: str) -> StructuredIntent | None:
    """Return a field-query intent, or None to keep normal RAG routing."""
    if not query:
        return None

    # Taxonomy patterns are self-limiting: they require a taxon suffix plus an
    # explicit members cue ("family X", "viruses of X", "X 科有哪些"), so they
    # do not need the generic list-ask gate. "Is Geminiviridae a family of
    # plant viruses?" deliberately does not match any of them.
    taxon_routes: tuple[tuple[tuple[re.Pattern[str], ...], IntentKind], ...] = (
        (_FAMILY_PATTERNS, "family"),
        (_GENUS_PATTERNS, "genus"),
    )
    for patterns, kind in taxon_routes:
        for p in patterns:
            m = p.search(query)
            if not m:
                continue
            value = _clean_value(m.group("value"))
            if value:
                return StructuredIntent(kind=kind, value=value, raw=query)

    # Host/vector routing needs an explicit list/count request; otherwise a
    # yes/no question ("Is TYLCV transmitted by whitefly?") would be answered
    # with a list of every whitefly-transmitted virus.
    if not _LIST_ASK.search(query):
        return None
    field_routes: tuple[tuple[tuple[re.Pattern[str], ...], IntentKind], ...] = (
        (_VECTOR_PATTERNS, "vector"),
        (_HOST_PATTERNS, "host"),
    )
    for patterns, kind in field_routes:
        for p in patterns:
            m = p.search(query)
            if not m:
                continue
            value = _clean_value(m.group("value"))
            if value:
                return StructuredIntent(kind=kind, value=value, raw=query)
    return None


def lookup_records(
    intent: StructuredIntent, session: Session, *, limit: int = 40
) -> StructuredLookup:
    """Run the field query against pv_records.

    JSON columns are cast to text and matched with ILIKE — portable between
    Postgres (json::text) and SQLite (used in tests) and good enough for a
    field lookup. ``total`` is the full match count; ``records`` is capped and
    deduplicated by virus name (one virus can have several host records).
    """
    stmt = select(PvRecord)
    needle = f"%{intent.value}%"

    if intent.kind == "host":
        stmt = stmt.where(cast(PvRecord.host_species, Text).ilike(needle))
    elif intent.kind == "vector":
        stmt = stmt.where(
            or_(
                PvRecord.vector.ilike(needle),
                PvRecord.transmission.ilike(needle),
            )
        )
    else:  # family | genus — taxonomy is a JSON dict {"family": "...", ...}
        stmt = stmt.where(cast(PvRecord.taxonomy, Text).ilike(needle))

    total = int(session.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    rows = session.execute(stmt.order_by(PvRecord.virus_name).limit(limit)).scalars().all()

    seen: set[str] = set()
    unique: list[PvRecord] = []
    for rec in rows:
        key = rec.virus_name.strip().lower()
        if key in seen:
            continue
        seen.add(key)
        unique.append(rec)
    return StructuredLookup(intent=intent, records=unique, total=total)


def _join(value: object) -> str:
    if isinstance(value, dict):
        return "; ".join(f"{k}: {v}" for k, v in value.items() if v)
    if isinstance(value, (list, tuple)):
        return ", ".join(str(v) for v in value if v)
    return str(value) if value else ""


def format_record_text(record: PvRecord) -> str:
    """Render one structured record as a self-contained evidence passage."""
    parts = [f"Virus: {record.virus_name}"]
    if record.virus_abbreviation:
        parts.append(f"Acronym: {record.virus_abbreviation}")
    if record.taxonomy:
        parts.append(f"Taxonomy: {_join(record.taxonomy)}")
    if record.host_species:
        parts.append(f"Hosts: {_join(record.host_species)}")
    if record.host_family:
        parts.append(f"Host family: {record.host_family}")
    if record.vector:
        parts.append(f"Vector: {record.vector}")
    if record.transmission:
        parts.append(f"Transmission: {record.transmission}")
    if record.symptoms:
        parts.append(f"Symptoms: {_join(record.symptoms)}")
    genome = record.genome_type or ""
    if record.genome_size_kb:
        genome = f"{genome} ({record.genome_size_kb} kb)".strip()
    if genome:
        parts.append(f"Genome: {genome}")
    if record.description:
        parts.append(f"Description: {record.description[:600]}")
    parts.append(f"Source: structured {record.source_type} record")
    return "\n".join(parts)


def records_to_chunks(
    lookup: StructuredLookup, *, max_records: int = 25
) -> list[RetrievedChunk]:
    """Turn lookup rows into the generator's normal evidence shape.

    Records use ``doc_id = -record_id`` (the same negative namespace as the
    vector index), so citation enrichment resolves them against pv_records.
    The first fragment carries the match count, so the model can answer
    "how many" without guessing from a truncated list.
    """
    chunks: list[RetrievedChunk] = []
    shown = lookup.records[:max_records]
    for i, rec in enumerate(shown):
        text = format_record_text(rec)
        if i == 0:
            text = (
                f"[Structured query: {lookup.intent.kind}={lookup.intent.value}; "
                f"{lookup.total} matching records, showing {len(shown)}]\n" + text
            )
        chunks.append(
            RetrievedChunk(
                chunk_id=int(rec.id),
                doc_id=-int(rec.id),
                chunk_index=0,
                openalex_id=None,
                title=rec.virus_name,
                text=text,
                score=1.0 - i * 0.01,
                search_source=str(rec.source_type),
                record_id=int(rec.id),
            )
        )
    return chunks
