"""Tests for structured field-query routing (host/vector/family/genus)."""

from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from neblab_rag.rag.citation import CitationValidation
from neblab_rag.rag.generator import GeneratedAnswer
from neblab_rag.rag.pipeline import RAGResult
from plant_virus_rag.db.models import PvBase, PvRecord, SourceType
from plant_virus_rag.rag.router import PvRouter
from plant_virus_rag.rag.structured_router import (
    StructuredIntent,
    StructuredLookup,
    detect_structured_intent,
    format_record_text,
    lookup_records,
    records_to_chunks,
)


@pytest.mark.parametrize(
    "query,kind,value",
    [
        ("which viruses infect tomato", "host", "tomato"),
        ("哪些病毒感染番茄", "host", "番茄"),
        ("which viruses are transmitted by whitefly", "vector", "whitefly"),
        ("哪些病毒由烟粉虱传播", "vector", "烟粉虱"),
        ("viruses in family Geminiviridae", "family", "Geminiviridae"),
        ("Geminiviridae 科有哪些病毒", "family", "Geminiviridae"),
        ("Potyvirus 属有哪些病毒", "genus", "Potyvirus"),
    ],
)
def test_detects_field_queries(query: str, kind: str, value: str) -> None:
    intent = detect_structured_intent(query)

    assert intent is not None
    assert intent.kind == kind
    assert intent.value == value


@pytest.mark.parametrize(
    "query",
    [
        "Is TYLCV transmitted by whitefly?",  # yes/no, not a list
        "What is tomato yellow leaf curl virus?",
        "How is TYLCV transmitted?",
        "Describe the capsid structure of tobacco necrosis virus",
        "Is Geminiviridae a family of plant viruses?",  # yes/no
        "数据库有多少病毒",  # META, not a field query
    ],
)
def test_does_not_hijack_content_questions(query: str) -> None:
    assert detect_structured_intent(query) is None


def test_greedy_value_is_trimmed_to_first_noun_phrase() -> None:
    intent = detect_structured_intent("which viruses infect tomato and pepper")

    assert intent is not None
    assert intent.value == "tomato"


def _record(rec_id: int = 1, **overrides) -> PvRecord:
    rec = PvRecord(
        source_type=SourceType.ICTV,
        virus_name=overrides.pop("virus_name", "Tomato yellow leaf curl virus"),
        **overrides,
    )
    rec.id = rec_id
    return rec


def test_record_text_contains_every_field_the_llm_needs() -> None:
    rec = _record(
        virus_abbreviation="TYLCV",
        taxonomy={"family": "Geminiviridae", "genus": "Begomovirus"},
        host_species=["Solanum lycopersicum"],
        vector="Bemisia tabaci",
        transmission="Persistent circulative",
        symptoms=["yellowing", "leaf curl"],
        genome_type="ssDNA",
        genome_size_kb=2.8,
        description="A begomovirus of tomato.",
    )

    text = format_record_text(rec)

    for needle in (
        "Tomato yellow leaf curl virus",
        "Acronym: TYLCV",
        "family: Geminiviridae",
        "Hosts: Solanum lycopersicum",
        "Vector: Bemisia tabaci",
        "Symptoms: yellowing, leaf curl",
        "ssDNA (2.8 kb)",
        "structured ictv record",
    ):
        assert needle in text


def test_records_to_chunks_keeps_citation_identity_and_match_count() -> None:
    rec = _record(rec_id=42, host_species=["tomato"])
    lookup = StructuredLookup(
        intent=StructuredIntent(kind="host", value="tomato"),
        records=[rec],
        total=37,
    )

    chunks = records_to_chunks(lookup)

    assert len(chunks) == 1
    assert chunks[0].doc_id == -42
    assert chunks[0].record_id == 42
    assert chunks[0].title == "Tomato yellow leaf curl virus"
    assert "37 matching records" in chunks[0].text


@pytest.fixture
def session():
    engine = create_engine("sqlite:///:memory:")
    PvBase.metadata.create_all(engine)
    s = sessionmaker(bind=engine)()
    yield s
    s.close()


def _seed(session) -> None:
    session.add_all(
        [
            PvRecord(
                source_type=SourceType.ICTV,
                virus_name="Tomato yellow leaf curl virus",
                host_species=["Solanum lycopersicum"],
                vector="Bemisia tabaci",
                transmission="Persistent circulative",
                taxonomy={"family": "Geminiviridae", "genus": "Begomovirus"},
            ),
            PvRecord(
                source_type=SourceType.ICTV,
                virus_name="Potato virus Y",
                host_species=["Solanum tuberosum"],
                vector="Myzus persicae aphid",
                taxonomy={"family": "Potyviridae", "genus": "Potyvirus"},
            ),
        ]
    )
    session.commit()


@pytest.mark.parametrize(
    "kind,value,expected",
    [
        ("host", "lycopersicum", "Tomato yellow leaf curl virus"),
        ("vector", "Bemisia", "Tomato yellow leaf curl virus"),
        ("family", "Geminiviridae", "Tomato yellow leaf curl virus"),
        ("genus", "Potyvirus", "Potato virus Y"),
    ],
)
def test_lookup_records_matches_json_and_text_columns(
    session, kind: str, value: str, expected: str
) -> None:
    _seed(session)

    found = lookup_records(
        StructuredIntent(kind=kind, value=value), session  # type: ignore[arg-type]
    )

    assert found.total == 1
    assert [r.virus_name for r in found.records] == [expected]


def test_lookup_deduplicates_virus_names_but_counts_all_rows(session) -> None:
    for host in ("tomato", "pepper"):
        session.add(
            PvRecord(
                source_type=SourceType.NCBI_HOST,
                virus_name="Cucumber mosaic virus",
                host_species=[host],
            )
        )
    session.commit()

    found = lookup_records(StructuredIntent(kind="host", value="pepper"), session)

    assert found.total == 1
    assert len(found.records) == 1


def _pipeline() -> MagicMock:
    pipeline = MagicMock()
    pipeline.generator = MagicMock()  # not PvAnswerGenerator → no set_context
    pipeline.generator.generate = AsyncMock(
        return_value=GeneratedAnswer(content="Per [1].", citations=[])
    )
    pipeline.answer = AsyncMock(
        return_value=RAGResult(
            query="q",
            chunks=[],
            answer=GeneratedAnswer(content="rag answer", citations=[]),
            citation_validation=CitationValidation(
                is_valid=True, referenced_numbers=set(), invalid_numbers=set()
            ),
        )
    )
    return pipeline


def _info() -> MagicMock:
    info = MagicMock()
    info.get.return_value = MagicMock(
        records_by_source=[],
        documents_by_language=[],
        topics=[],
        sources=[],
    )
    return info


@pytest.mark.asyncio
async def test_router_answers_field_query_from_structured_lookup() -> None:
    rec = _record(rec_id=7, host_species=["tomato"])
    lookup = MagicMock(
        return_value=StructuredLookup(
            intent=StructuredIntent(kind="host", value="tomato"),
            records=[rec],
            total=1,
        )
    )
    pipeline = _pipeline()
    router = PvRouter(pipeline, _info(), structured_lookup=lookup)

    routed = await router.answer_detailed("which viruses infect tomato")

    assert routed.route_detail == "structured"
    assert routed.result is not None
    assert routed.result.answer.content == "Per [1]."
    assert routed.result.chunks[0].record_id == 7
    # The vector pipeline must not run for a satisfied field query.
    pipeline.answer.assert_not_awaited()


@pytest.mark.asyncio
async def test_router_falls_back_to_rag_when_lookup_is_empty() -> None:
    lookup = MagicMock(
        return_value=StructuredLookup(
            intent=StructuredIntent(kind="host", value="tomato"), records=[], total=0
        )
    )
    pipeline = _pipeline()
    router = PvRouter(pipeline, _info(), structured_lookup=lookup)

    routed = await router.answer_detailed("which viruses infect tomato")

    assert routed.route_detail == "qa"
    pipeline.answer.assert_awaited_once()


@pytest.mark.asyncio
async def test_router_falls_back_when_lookup_raises() -> None:
    lookup = MagicMock(side_effect=RuntimeError("db down"))
    pipeline = _pipeline()
    router = PvRouter(pipeline, _info(), structured_lookup=lookup)

    routed = await router.answer_detailed("which viruses infect tomato")

    assert routed.route_detail == "qa"
    pipeline.answer.assert_awaited_once()


@pytest.mark.asyncio
async def test_router_without_structured_lookup_stays_text_only() -> None:
    pipeline = _pipeline()
    router = PvRouter(pipeline, _info())

    routed = await router.answer_detailed("which viruses infect tomato")

    assert routed.route_detail == "qa"
    pipeline.answer.assert_awaited_once()


@pytest.mark.asyncio
async def test_planning_question_is_not_hijacked_by_the_field_route() -> None:
    """A planning question needs synthesis, not a bare record list."""
    rec = _record(rec_id=7)
    lookup = MagicMock(
        return_value=StructuredLookup(
            intent=StructuredIntent(kind="vector", value="whitefly"),
            records=[rec],
            total=1,
        )
    )
    pipeline = _pipeline()
    router = PvRouter(pipeline, _info(), structured_lookup=lookup)

    routed = await router.answer_detailed(
        "list whitefly-transmitted viruses and design a control plan"
    )

    assert routed.route_detail == "planning"
    lookup.assert_not_called()
    pipeline.answer.assert_awaited_once()
