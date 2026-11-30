# SPDX-License-Identifier: AGPL-3.0-or-later
"""cinematography knowledge corpus: cine_sources and cine_chunks with pgvector (ADR-030)

Revision ID: 0033
Revises: 0032
Create Date: 2026-11-23 12:00:00

Needs the `vector` extension (pgvector 0.8). It is not a trusted extension, so the migration role
(lightwake_owner, not a superuser) cannot create it: production creates it from the CNPG `Database`
resource and local dev from deploy/postgres/init-roles.sql. `rls.REQUIRE_VECTOR` creates it when
the migration does run as a superuser and otherwise stops with a message saying exactly that.

Both tables are instance-level (no `workspace_id`): an open-licence text is the same knowledge for
every workspace. They are still under row level security, ENABLE + FORCE with one `FOR SELECT`
policy: the app role reads every row and can write none (no write policy fails closed), whatever
the generic `GRANT ... ON ALL TABLES` of later migrations hands out. The owner role (BYPASSRLS)
loads and indexes them. HNSW (m 16, ef_construction 64, cosine) on the 384-d embedding and GIN on
the generated, weighted `tsv`.
"""

from collections.abc import Sequence

from alembic import op
from pgvector.sqlalchemy import Vector
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from lightwake_domain.persistence import rls

revision: str = "0033"
down_revision: str | None = "0032"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Instance-level, read-only tables: no workspace RLS policy (they get `rls.read_only_statements`).
WORKSPACE_TABLES: list[str] = []

DIMENSIONS = 384  # intfloat/multilingual-e5-small; changing it means a new column and a re-index
TSV = (
    "setweight(to_tsvector(ts_config, coalesce(section, '')), 'A') || "
    "setweight(to_tsvector(ts_config, body), 'B')"
)


def _ts(name: str) -> sa.Column:
    return sa.Column(
        name, sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
    )


def upgrade() -> None:
    op.execute(rls.REQUIRE_VECTOR)
    op.create_table(
        "cine_sources",
        sa.Column("key", sa.String(length=300), nullable=False),
        sa.Column("kind", sa.String(length=20), nullable=False),
        sa.Column("title", sa.String(length=300), nullable=False),
        sa.Column("author", sa.String(length=300), nullable=True),
        sa.Column("license", sa.String(length=120), nullable=False),
        sa.Column("license_url", sa.String(length=500), nullable=True),
        sa.Column("url", sa.String(length=1000), nullable=False),
        sa.Column("language", sa.String(length=8), nullable=False),
        sa.Column("published", sa.Date(), nullable=True),
        sa.Column("topics", postgresql.ARRAY(sa.String(length=40)), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("content_sha256", sa.String(length=64), nullable=False),
        sa.Column("indexed_sha256", sa.String(length=64), nullable=True),
        sa.Column("indexed_with", sa.String(length=200), nullable=True),
        sa.Column("indexed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        _ts("created_at"),
        _ts("updated_at"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_cine_sources")),
        sa.UniqueConstraint("key", name=op.f("uq_cine_sources_key")),
    )
    op.create_table(
        "cine_chunks",
        sa.Column("source_id", sa.UUID(), nullable=False),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("section", sa.String(length=300), nullable=True),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("token_count", sa.Integer(), nullable=False),
        sa.Column("language", sa.String(length=8), nullable=False),
        sa.Column("ts_config", postgresql.REGCONFIG(), nullable=False),
        sa.Column("tsv", postgresql.TSVECTOR(), sa.Computed(TSV, persisted=True), nullable=False),
        sa.Column("embedding", Vector(DIMENSIONS), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(
            ["source_id"],
            ["cine_sources.id"],
            name=op.f("fk_cine_chunks_source_id_cine_sources"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_cine_chunks")),
        sa.UniqueConstraint("source_id", "ordinal", name=op.f("uq_cine_chunks_source_id")),
    )
    op.create_index(op.f("ix_cine_chunks_source_id"), "cine_chunks", ["source_id"])
    op.create_index(
        "ix_cine_chunks_embedding",
        "cine_chunks",
        ["embedding"],
        postgresql_using="hnsw",
        postgresql_ops={"embedding": "vector_cosine_ops"},
        postgresql_with={"m": 16, "ef_construction": 64},
    )
    op.create_index("ix_cine_chunks_tsv", "cine_chunks", ["tsv"], postgresql_using="gin")
    for stmt in [*rls.read_only_statements(), *rls.grant_statements()]:
        op.execute(stmt)


def downgrade() -> None:
    op.drop_table("cine_chunks")
    op.drop_table("cine_sources")
    # The extension stays: it was created by the platform, not by this migration.
