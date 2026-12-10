# SPDX-License-Identifier: AGPL-3.0-or-later
"""The cinematography knowledge corpus (ADR-030): instance-level, read-only for the app.

Not workspace data: a source is an open-licence text (Wikipedia, Wikibooks, Wikisource, open docs)
shared by every workspace, so neither table has `workspace_id`. Isolation is still enforced by
PostgreSQL, not remembered by the app: both tables have ENABLE + FORCE row level security with a
single `FOR SELECT` policy (`rls.cine_statements`). The app role can read every row and write none,
whatever `grant_statements()` grants on ALL TABLES later; only the owner role (BYPASSRLS), which the
loader and the worker's `ingest_cine_source` use, writes.

Every chunk keeps its source's licence, attribution and permalink through `source_id`: a search
hit always cites where the text comes from and under which licence.

Personal notes (`cine_notes`, `cine_note_chunks`) are the opposite case: ordinary workspace data
with `workspace_id` and the standard workspace RLS, and private to their author on top of that:
every read and write filters by `user_id = actor.user_id` in the service, as MCP tokens and
assistant threads do. They are indexed by the worker in the workspace scope (app role), so they
never touch the global, read-only corpus tables.
"""

from datetime import date, datetime
import uuid

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    CheckConstraint,
    Computed,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import ARRAY, TSVECTOR, UUID
from sqlalchemy.orm import Mapped, mapped_column

from lightwake_domain.cine.embedding import DIMENSIONS
from lightwake_domain.persistence.base import Base, IdMixin, TimestampMixin, WorkspaceMixin

#: Weighted: the section title counts more than the body. `ts_config` is per chunk (spanish or
#: english stemming) and is TEXT, not regconfig: pg_upgrade refuses user columns of reg* types
#: (0064). `ts_config::regconfig` is not immutable, so the generated column maps the text to a
#: regconfig constant with a CASE (to_tsvector(regconfig, text) is immutable); the CHECK keeps the
#: CASE's ELSE from stemming a wrong value as English.
TS_CONFIG_EXPRESSION = (
    "CASE ts_config WHEN 'spanish' THEN 'spanish'::regconfig ELSE 'english'::regconfig END"
)
TSV_EXPRESSION = (
    f"setweight(to_tsvector({TS_CONFIG_EXPRESSION}, coalesce(section, '')), 'A') || "
    f"setweight(to_tsvector({TS_CONFIG_EXPRESSION}, body), 'B')"
)
TS_CONFIG_CHECK = "ts_config IN ('spanish', 'english')"


class CineSource(IdMixin, TimestampMixin, Base):
    """One text with its licence. `key` is the stable identity (e.g. "wikipedia:es:Hora dorada")
    the loader upserts by; `url` is the permalink of the exact revision that was indexed."""

    __tablename__ = "cine_sources"
    key: Mapped[str] = mapped_column(String(300), unique=True)
    kind: Mapped[str] = mapped_column(String(20))  # wikipedia, wikibooks, wikisource, docs, notes
    title: Mapped[str] = mapped_column(String(300))
    author: Mapped[str | None] = mapped_column(String(300))
    license: Mapped[str] = mapped_column(String(300))  # as the source states it (0035: was 120)
    license_url: Mapped[str | None] = mapped_column(String(500))
    url: Mapped[str] = mapped_column(String(1000))
    language: Mapped[str] = mapped_column(String(8))  # es, en
    published: Mapped[date | None] = mapped_column(Date)  # revision or edition date
    topics: Mapped[list[str]] = mapped_column(ARRAY(String(40)), default=list)
    content: Mapped[str] = mapped_column(Text)  # the full text as retrieved
    content_sha256: Mapped[str] = mapped_column(String(64))
    # What the chunks were built from: indexing is skipped when all three still match.
    indexed_sha256: Mapped[str | None] = mapped_column(String(64))
    indexed_with: Mapped[str | None] = mapped_column(String(200))  # model@revision/chunker vN
    indexed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class CineChunk(IdMixin, Base):
    """A section-aware slice of a source, with its embedding (passage side of E5)."""

    __tablename__ = "cine_chunks"
    __table_args__ = (
        UniqueConstraint("source_id", "ordinal"),
        # HNSW over cosine distance: `vector_cosine_ops` must match the `<=>` the query uses.
        Index(
            "ix_cine_chunks_embedding",
            "embedding",
            postgresql_using="hnsw",
            postgresql_ops={"embedding": "vector_cosine_ops"},
            postgresql_with={"m": 16, "ef_construction": 64},
        ),
        Index("ix_cine_chunks_tsv", "tsv", postgresql_using="gin"),
        CheckConstraint(TS_CONFIG_CHECK, name="ts_config"),
    )
    source_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("cine_sources.id", ondelete="CASCADE"), index=True
    )
    ordinal: Mapped[int] = mapped_column(Integer)
    section: Mapped[str | None] = mapped_column(String(300))
    body: Mapped[str] = mapped_column(Text)
    token_count: Mapped[int] = mapped_column(Integer)
    language: Mapped[str] = mapped_column(String(8))
    ts_config: Mapped[str] = mapped_column(Text)
    tsv: Mapped[str] = mapped_column(TSVECTOR, Computed(TSV_EXPRESSION, persisted=True))
    embedding: Mapped[list[float] | None] = mapped_column(Vector(DIMENSIONS))


class CineNote(IdMixin, TimestampMixin, WorkspaceMixin, Base):
    """A private note of one member (director's notes, camera and drone settings, lessons)."""

    __tablename__ = "cine_notes"
    user_id: Mapped[str] = mapped_column(Text, index=True)
    title: Mapped[str] = mapped_column(String(300))
    body: Mapped[str] = mapped_column(Text)
    language: Mapped[str] = mapped_column(String(8))
    topics: Mapped[list[str]] = mapped_column(ARRAY(String(40)), default=list)
    indexed_sha256: Mapped[str | None] = mapped_column(String(64))
    indexed_with: Mapped[str | None] = mapped_column(String(200))
    indexed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class CineNoteChunk(IdMixin, WorkspaceMixin, Base):
    """A chunk of a private note; `user_id` is copied so the search filters without a join."""

    __tablename__ = "cine_note_chunks"
    __table_args__ = (
        UniqueConstraint("note_id", "ordinal"),
        Index(
            "ix_cine_note_chunks_embedding",
            "embedding",
            postgresql_using="hnsw",
            postgresql_ops={"embedding": "vector_cosine_ops"},
            postgresql_with={"m": 16, "ef_construction": 64},
        ),
        Index("ix_cine_note_chunks_tsv", "tsv", postgresql_using="gin"),
        CheckConstraint(TS_CONFIG_CHECK, name="ts_config"),
    )
    note_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("cine_notes.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[str] = mapped_column(Text, index=True)
    ordinal: Mapped[int] = mapped_column(Integer)
    section: Mapped[str | None] = mapped_column(String(300))
    body: Mapped[str] = mapped_column(Text)
    token_count: Mapped[int] = mapped_column(Integer)
    language: Mapped[str] = mapped_column(String(8))
    ts_config: Mapped[str] = mapped_column(Text)
    tsv: Mapped[str] = mapped_column(TSVECTOR, Computed(TSV_EXPRESSION, persisted=True))
    embedding: Mapped[list[float] | None] = mapped_column(Vector(DIMENSIONS))
