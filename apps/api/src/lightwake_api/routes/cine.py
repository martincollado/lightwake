# SPDX-License-Identifier: AGPL-3.0-or-later
"""Cinematography knowledge corpus: hybrid search with citations (ADR-030). Read-only here:
the corpus is loaded and indexed by the owner-side loader and the worker, never through the API."""

import asyncio
from collections.abc import Callable
from typing import Annotated
import uuid

from fastapi import APIRouter, Query, Response
from pydantic import BaseModel, Field

from lightwake_api.deps import CurrentActor, Db
from lightwake_domain.services import cine, cine_notes

router = APIRouter(prefix="/v1/cine", tags=["cine"])

#: The local E5 model for the query side (None = lexical only). Tests swap it.
EMBEDDER: Callable[[], cine.TextEmbedder | None] = cine.query_embedder


@router.get("/search")
async def search(
    actor: CurrentActor,
    db: Db,
    q: Annotated[str, Query(min_length=cine.MIN_QUERY, max_length=cine.MAX_QUERY)],
    limit: Annotated[int, Query(ge=1, le=cine.MAX_LIMIT)] = 8,
    lang: Annotated[str | None, Query(pattern="^(es|en)$")] = None,
) -> dict:
    embedder = await asyncio.to_thread(EMBEDDER)  # the first call loads the model
    return await cine.search(db, actor, q, limit=limit, lang=lang, embedder=embedder)


@router.get("/sources")
async def sources(actor: CurrentActor, db: Db) -> list[dict]:
    return await cine.list_sources(db, actor)


# ── Private notes (ADR-032): only their author lists, reads, edits or finds them ──


class NoteBody(BaseModel):
    title: str = Field(min_length=1, max_length=cine_notes.MAX_TITLE)
    body: str = Field(min_length=1, max_length=cine_notes.MAX_BODY)
    language: str = Field(default="es", pattern="^(es|en)$")
    topics: list[str] = Field(default_factory=list, max_length=cine_notes.MAX_TOPICS)

    def domain(self) -> cine_notes.NoteIn:
        return cine_notes.NoteIn(self.title, self.body, self.language, self.topics)


@router.get("/notes")
async def list_notes(actor: CurrentActor, db: Db) -> list[dict]:
    return await cine_notes.list_notes(db, actor)


@router.post("/notes", status_code=201)
async def create_note(actor: CurrentActor, db: Db, body: NoteBody) -> dict:
    return await cine_notes.create_note(db, actor, body.domain())


@router.get("/notes/{note_id}")
async def get_note(actor: CurrentActor, db: Db, note_id: uuid.UUID) -> dict:
    return await cine_notes.get_note(db, actor, note_id)


@router.put("/notes/{note_id}")
async def update_note(actor: CurrentActor, db: Db, note_id: uuid.UUID, body: NoteBody) -> dict:
    return await cine_notes.update_note(db, actor, note_id, body.domain())


@router.delete("/notes/{note_id}", status_code=204)
async def delete_note(actor: CurrentActor, db: Db, note_id: uuid.UUID) -> Response:
    await cine_notes.delete_note(db, actor, note_id)
    return Response(status_code=204)
