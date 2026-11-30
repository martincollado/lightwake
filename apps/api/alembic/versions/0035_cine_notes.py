# SPDX-License-Identifier: AGPL-3.0-or-later
"""private cinematography notes: cine_notes and cine_note_chunks (ADR-032)

Revision ID: 0035
Revises: 0033
Create Date: 2026-11-23 14:00:00

A member's own notes (director's notes, camera and drone settings, lessons from a shoot) searched
together with the open corpus. Unlike `cine_sources`/`cine_chunks` these are workspace data: both
tables carry `workspace_id` with ENABLE + FORCE row level security and the standard policy, and the
service also filters every read and write by the author (`user_id`), as MCP tokens and assistant
threads do. HNSW (cosine, 384-d) and GIN (generated weighted tsvector) as on the corpus chunks.

Also widens `cine_sources.license` from 120 to 300 characters: the official legal sources state
their reuse terms in a sentence (EUR-Lex: Decision 2011/833/EU plus the consolidation disclaimer),
which 120 cut. Widening a varchar is a catalogue-only change in PostgreSQL (no rewrite).
"""

from collections.abc import Sequence

from alembic import op
from pgvector.sqlalchemy import Vector
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from lightwake_domain.persistence import rls

revision: str = "0035"
# 0034 was reserved by the gear catalogue; this one landed first, so the catalogue came second as
# 0036_gear_catalogue and points its down_revision here. No migration is numbered 0034.
down_revision: str | None = "0033"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

WORKSPACE_TABLES = ["cine_notes", "cine_note_chunks"]

DIMENSIONS = 384
TSV = (
    "setweight(to_tsvector(ts_config, coalesce(section, '')), 'A') || "
    "setweight(to_tsvector(ts_config, body), 'B')"
)


def _ts(name: str) -> sa.Column:
    return sa.Column(
        name, sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
    )


def _workspace_fk(table: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        ["workspace_id"],
        ["workspaces.id"],
        name=op.f(f"fk_{table}_workspace_id_workspaces"),
        ondelete="CASCADE",
    )


def upgrade() -> None:
    op.alter_column(
        "cine_sources",
        "license",
        type_=sa.String(length=300),
        existing_type=sa.String(length=120),
        existing_nullable=False,
    )
    op.create_table(
        "cine_notes",
        sa.Column("user_id", sa.Text(), nullable=False),
        sa.Column("title", sa.String(length=300), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("language", sa.String(length=8), nullable=False),
        sa.Column("topics", postgresql.ARRAY(sa.String(length=40)), nullable=False),
        sa.Column("indexed_sha256", sa.String(length=64), nullable=True),
        sa.Column("indexed_with", sa.String(length=200), nullable=True),
        sa.Column("indexed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        _ts("created_at"),
        _ts("updated_at"),
        sa.Column("workspace_id", sa.UUID(), nullable=False),
        _workspace_fk("cine_notes"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_cine_notes")),
    )
    for col in ("user_id", "workspace_id"):
        op.create_index(op.f(f"ix_cine_notes_{col}"), "cine_notes", [col])
    op.create_table(
        "cine_note_chunks",
        sa.Column("note_id", sa.UUID(), nullable=False),
        sa.Column("user_id", sa.Text(), nullable=False),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("section", sa.String(length=300), nullable=True),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("token_count", sa.Integer(), nullable=False),
        sa.Column("language", sa.String(length=8), nullable=False),
        sa.Column("ts_config", postgresql.REGCONFIG(), nullable=False),
        sa.Column("tsv", postgresql.TSVECTOR(), sa.Computed(TSV, persisted=True), nullable=False),
        sa.Column("embedding", Vector(DIMENSIONS), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("workspace_id", sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(
            ["note_id"],
            ["cine_notes.id"],
            name=op.f("fk_cine_note_chunks_note_id_cine_notes"),
            ondelete="CASCADE",
        ),
        _workspace_fk("cine_note_chunks"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_cine_note_chunks")),
        sa.UniqueConstraint("note_id", "ordinal", name=op.f("uq_cine_note_chunks_note_id")),
    )
    for col in ("note_id", "user_id", "workspace_id"):
        op.create_index(op.f(f"ix_cine_note_chunks_{col}"), "cine_note_chunks", [col])
    op.create_index(
        "ix_cine_note_chunks_embedding",
        "cine_note_chunks",
        ["embedding"],
        postgresql_using="hnsw",
        postgresql_ops={"embedding": "vector_cosine_ops"},
        postgresql_with={"m": 16, "ef_construction": 64},
    )
    op.create_index("ix_cine_note_chunks_tsv", "cine_note_chunks", ["tsv"], postgresql_using="gin")
    for stmt in [*rls.enable_statements(WORKSPACE_TABLES, core=False), *rls.grant_statements()]:
        op.execute(stmt)


def downgrade() -> None:
    for stmt in rls.disable_statements(WORKSPACE_TABLES, core=False):
        op.execute(stmt)
    op.drop_table("cine_note_chunks")
    op.drop_table("cine_notes")
    # Back to 120 only if every stored licence fits; otherwise this fails loudly, never truncates.
    op.alter_column(
        "cine_sources",
        "license",
        type_=sa.String(length=120),
        existing_type=sa.String(length=300),
        existing_nullable=False,
    )
