# SPDX-License-Identifier: AGPL-3.0-or-later
"""Private cinematography notes (ADR-032): a member's own director's notes, camera and drone
settings and lessons from shoots, searched together with the open corpus.

Private to their author: every read and write filters by `user_id = actor.user_id` (RLS keeps them
to the workspace, this keeps them to the person), so another member, even the workspace owner,
neither lists nor finds them. Saving queues `index_cine_note` in the same transaction; the worker
chunks and embeds in the workspace scope. Indexing is idempotent by sha256 + model + chunker.
"""

import asyncio
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
import uuid

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_domain.auth import Actor
from lightwake_domain.cine import chunking
from lightwake_domain.errors import NotFoundError, ValidationError
from lightwake_domain.persistence.cine_models import CineNote, CineNoteChunk
from lightwake_domain.services import jobs
from lightwake_domain.services.cine import (
    EMBED_BATCH,
    LANGUAGES,
    TS_CONFIG,
    TextEmbedder,
    indexed_with,
    sha256_text,
)

JOB_KIND = "index_cine_note"
MAX_TITLE = 300
MAX_BODY = 100_000
MAX_TOPICS = 12


@dataclass(frozen=True)
class NoteIn:
    title: str
    body: str
    language: str = "es"
    topics: list[str] = field(default_factory=list)

    def clean(self) -> NoteIn:
        title, body = " ".join(self.title.split()), self.body.strip()
        if not 1 <= len(title) <= MAX_TITLE:
            raise ValidationError(
                f"a note needs a title of 1 to {MAX_TITLE} characters", field="title"
            )
        if not body or len(body) > MAX_BODY:
            raise ValidationError(
                f"a note needs a body of up to {MAX_BODY} characters", field="body"
            )
        if self.language not in LANGUAGES:
            raise ValidationError(
                f"language must be one of {', '.join(LANGUAGES)}", field="language"
            )
        topics = [t.strip()[:40] for t in self.topics if t.strip()][:MAX_TOPICS]
        return NoteIn(title, body, self.language, topics)


def _digest(n: CineNote) -> str:
    """What the chunks depend on: the language too (it picks the stemming config)."""
    return sha256_text(f"{n.language}\n{n.title}\n{n.body}")


def _out(n: CineNote) -> dict[str, Any]:
    return {
        "id": str(n.id),
        "title": n.title,
        "body": n.body,
        "language": n.language,
        "topics": list(n.topics or []),
        "indexed": n.indexed_sha256 == _digest(n),
        "created_at": n.created_at.isoformat() if n.created_at else None,
        "updated_at": n.updated_at.isoformat() if n.updated_at else None,
    }


async def _own(session: AsyncSession, actor: Actor, note_id: uuid.UUID) -> CineNote:
    note = (
        await session.execute(
            select(CineNote).where(CineNote.id == note_id, CineNote.user_id == actor.user_id)
        )
    ).scalar_one_or_none()
    if note is None:  # someone else's note answers exactly like a missing one
        raise NotFoundError("note not found", note_id=str(note_id))
    return note


async def list_notes(session: AsyncSession, actor: Actor) -> list[dict[str, Any]]:
    actor.read()
    rows = (
        await session.execute(
            select(CineNote)
            .where(CineNote.user_id == actor.user_id)
            .order_by(CineNote.updated_at.desc())
        )
    ).scalars()
    return [_out(n) for n in rows]


async def get_note(session: AsyncSession, actor: Actor, note_id: uuid.UUID) -> dict[str, Any]:
    actor.read()
    return _out(await _own(session, actor, note_id))


async def create_note(session: AsyncSession, actor: Actor, data: NoteIn) -> dict[str, Any]:
    actor.write()
    d = data.clean()
    note = CineNote(
        workspace_id=actor.workspace_id,
        user_id=actor.user_id,
        title=d.title,
        body=d.body,
        language=d.language,
        topics=d.topics,
    )
    session.add(note)
    await session.flush()
    await jobs.enqueue(session, actor, JOB_KIND, {"note_id": str(note.id)}, priority=150)
    await session.refresh(note)
    return _out(note)


async def update_note(
    session: AsyncSession, actor: Actor, note_id: uuid.UUID, data: NoteIn
) -> dict[str, Any]:
    actor.write()
    d = data.clean()
    note = await _own(session, actor, note_id)
    note.title, note.body, note.language, note.topics = d.title, d.body, d.language, d.topics
    await session.flush()
    await jobs.enqueue(session, actor, JOB_KIND, {"note_id": str(note.id)}, priority=150)
    await session.refresh(note)
    return _out(note)


async def delete_note(session: AsyncSession, actor: Actor, note_id: uuid.UUID) -> None:
    actor.write()
    note = await _own(session, actor, note_id)
    await session.delete(note)  # chunks go with it (ON DELETE CASCADE)
    await session.flush()


async def index_note(
    session: AsyncSession, note_id: uuid.UUID, embedder: TextEmbedder
) -> dict[str, Any]:
    """Worker side, app role in the note's workspace scope. A deleted note is not an error."""
    note = (
        await session.execute(select(CineNote).where(CineNote.id == note_id).with_for_update())
    ).scalar_one_or_none()
    if note is None:
        return {"status": "gone", "note": str(note_id)}
    version = indexed_with(embedder)
    digest = _digest(note)
    if note.indexed_sha256 == digest and note.indexed_with == version:
        return {"status": "unchanged", "note": str(note_id)}
    chunks = chunking.chunk_text(note.body, min_chars=1)
    vectors = []
    for i in range(0, len(chunks), EMBED_BATCH):
        batch = [c.embedding_text(note.title) for c in chunks[i : i + EMBED_BATCH]]
        vectors += await asyncio.to_thread(embedder.embed, batch, kind="passage")
    tokens = getattr(embedder, "token_count", None)
    await session.execute(delete(CineNoteChunk).where(CineNoteChunk.note_id == note.id))
    if chunks:
        await session.execute(
            insert(CineNoteChunk),
            [
                {
                    "id": uuid.uuid4(),
                    "workspace_id": note.workspace_id,
                    "note_id": note.id,
                    "user_id": note.user_id,
                    "ordinal": c.ordinal,
                    "section": c.section[:300] if c.section else None,
                    "body": c.body,
                    "token_count": tokens(c.embedding_text(note.title)) if tokens else 0,
                    "language": note.language,
                    "ts_config": TS_CONFIG[note.language],
                    "embedding": v.tolist(),
                }
                for c, v in zip(chunks, vectors, strict=True)
            ],
        )
    note.indexed_sha256 = digest
    note.indexed_with = version
    note.indexed_at = datetime.now(UTC)
    await session.flush()
    return {"status": "indexed", "note": str(note_id), "chunks": len(chunks)}
