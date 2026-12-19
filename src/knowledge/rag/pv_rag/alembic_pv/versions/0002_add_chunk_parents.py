"""add pv_chunk_parents + pv_chunks.parent_id (L1/L2 hierarchical indexing)

Revision ID: 0002
Revises: 0001
Create Date: 2026-10-24

Additive and backward compatible: ``parent_id`` stays NULL for every chunk
indexed the old (flat) way, and the retriever only auto-merges chunks that
carry a parent.  Run this migration before re-indexing with
``pv-ingest index --hierarchical``.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0002"
down_revision: str | Sequence[str] | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "pv_chunk_parents",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("source_type", sa.String(20), nullable=False, index=True),
        sa.Column(
            "record_id",
            sa.Integer(),
            sa.ForeignKey("pv_records.id", ondelete="CASCADE"),
            index=True,
            nullable=True,
        ),
        sa.Column(
            "document_id",
            sa.Integer(),
            sa.ForeignKey("pv_documents.id", ondelete="CASCADE"),
            index=True,
            nullable=True,
        ),
        sa.Column("parent_index", sa.Integer(), nullable=False),
        sa.Column("level", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("section", sa.String(500), nullable=False, server_default=""),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("start_offset", sa.Integer(), nullable=False),
        sa.Column("end_offset", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now()),
        sa.UniqueConstraint(
            "record_id", "parent_index", name="uq_pv_chunk_parents_record_idx"
        ),
        sa.UniqueConstraint(
            "document_id", "parent_index", name="uq_pv_chunk_parents_doc_idx"
        ),
    )

    op.add_column("pv_chunks", sa.Column("parent_id", sa.Integer(), nullable=True))
    op.create_index("ix_pv_chunks_parent_id", "pv_chunks", ["parent_id"])
    op.create_foreign_key(
        "fk_pv_chunks_parent_id",
        "pv_chunks",
        "pv_chunk_parents",
        ["parent_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint("fk_pv_chunks_parent_id", "pv_chunks", type_="foreignkey")
    op.drop_index("ix_pv_chunks_parent_id", table_name="pv_chunks")
    op.drop_column("pv_chunks", "parent_id")
    op.drop_table("pv_chunk_parents")
