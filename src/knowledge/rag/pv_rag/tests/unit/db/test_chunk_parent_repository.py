"""Repository tests for pv_chunk_parents + pv_chunks.parent_id (SQLite, offline)."""

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from neblab_rag.rag.chunker import HierarchicalChunk, ParentChunk
from plant_virus_rag.db.models import (
    PvBase,
    PvChunkParent,
    PvRecord,
    SourceType,
)
from plant_virus_rag.db.repositories import PvChunkParentRepository, PvChunkRepository


@pytest.fixture
def session():
    engine = create_engine("sqlite:///:memory:")
    PvBase.metadata.create_all(engine)
    s = sessionmaker(bind=engine)()
    yield s
    s.close()


def _record(session) -> PvRecord:
    rec = PvRecord(source_type=SourceType.ICTV, virus_name="Test virus A")
    session.add(rec)
    session.flush()
    return rec


def test_parents_persist_and_chunks_point_at_them(session) -> None:
    rec = _record(session)
    parents = PvChunkParentRepository(session).replace_for_record(
        rec.id,
        SourceType.ICTV,
        [
            ParentChunk(text="section one", start=0, end=11, section="Host Range"),
            ParentChunk(text="section two", start=11, end=22, section="Transmission", level=2),
        ],
    )
    assert [p.id for p in parents] == sorted(p.id for p in parents)

    chunks = PvChunkRepository(session).replace_for_record(
        rec.id,
        SourceType.ICTV,
        [
            HierarchicalChunk(text="c1", start=0, end=2, parent_index=0, section="Host Range"),
            HierarchicalChunk(text="c2", start=2, end=4, parent_index=1, section="Transmission"),
        ],
        parent_ids=[parents[0].id, parents[1].id],
    )
    session.commit()

    assert chunks[0].parent_id == parents[0].id
    assert chunks[1].parent_id == parents[1].id

    texts = PvChunkParentRepository(session).get_texts([parents[0].id, parents[1].id])
    assert texts[parents[0].id] == ("section one", "Host Range")
    assert texts[parents[1].id] == ("section two", "Transmission")


def test_flat_replace_clears_stale_parents(session) -> None:
    rec = _record(session)
    repo = PvChunkParentRepository(session)
    repo.replace_for_record(rec.id, SourceType.ICTV, [ParentChunk(text="old", start=0, end=3)])
    assert session.execute(select(PvChunkParent.id)).all()

    repo.delete_for_record(rec.id)
    session.commit()

    assert session.execute(select(PvChunkParent.id)).all() == []


def test_replace_is_idempotent(session) -> None:
    rec = _record(session)
    repo = PvChunkParentRepository(session)
    repo.replace_for_record(rec.id, SourceType.ICTV, [ParentChunk(text="a", start=0, end=1)])
    repo.replace_for_record(rec.id, SourceType.ICTV, [ParentChunk(text="b", start=0, end=1)])
    session.commit()

    rows = session.execute(select(PvChunkParent.id)).all()
    assert len(rows) == 1
