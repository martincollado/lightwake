# SPDX-License-Identifier: AGPL-3.0-or-later
"""Private notes (ADR-032): only their author lists, edits or finds them; indexing is idempotent."""

import uuid

import pytest
from sqlalchemy import select, text

from lightwake_domain.auth import Actor
from lightwake_domain.enums import Role
from lightwake_domain.errors import ForbiddenError, NotFoundError, ValidationError
from lightwake_domain.persistence.models import Job
from lightwake_domain.services import cine, cine_notes
from lightwake_domain.testing import HashEmbedder

NOTE = cine_notes.NoteIn(
    title="Dron al amanecer en costa",
    body="## Ajustes\nISO 100, obturación 1/50 a 25p, filtro ND16 y perfil plano.\n\n"
    "## Lección\nLlegar media hora antes para comprobar el viento en el acantilado.",
    language="es",
    topics=["dron", " luz ", ""],
)


async def _index_all(scope, actor):
    async with scope(actor) as s:
        jobs = (await s.execute(select(Job).where(Job.kind == cine_notes.JOB_KIND))).scalars()
        ids = [uuid.UUID(j.payload["note_id"]) for j in jobs]
    out = []
    for nid in ids:
        async with scope(actor) as s:
            out.append(await cine_notes.index_note(s, nid, HashEmbedder()))
    return out


async def test_create_queues_indexing_and_search_finds_only_the_authors_notes(scope, owner):
    colleague = Actor(workspace_id=owner.workspace_id, user_id="u-colleague", role=Role.OWNER)
    async with scope(owner) as s:
        note = await cine_notes.create_note(s, owner, NOTE)
    assert note["topics"] == ["dron", "luz"] and note["indexed"] is False
    results = await _index_all(scope, owner)
    assert results == [{"status": "indexed", "note": note["id"], "chunks": 2}]
    async with scope(owner) as s:
        mine = await cine.search(s, owner, "viento en el acantilado", embedder=HashEmbedder())
        assert (await cine_notes.list_notes(s, owner))[0]["indexed"] is True
    top = mine["results"][0]
    assert top["source"]["kind"] == "note" and top["source"]["id"] == note["id"]
    assert top["source"]["license"] is None and top["section"] == "Lección"
    async with scope(colleague) as s:  # same workspace, another member: nothing
        theirs = await cine.search(s, colleague, "viento en el acantilado", embedder=HashEmbedder())
        assert theirs["results"] == []
        assert await cine_notes.list_notes(s, colleague) == []
        with pytest.raises(NotFoundError):
            await cine_notes.get_note(s, colleague, uuid.UUID(note["id"]))
        with pytest.raises(NotFoundError):
            await cine_notes.update_note(s, colleague, uuid.UUID(note["id"]), NOTE)
        with pytest.raises(NotFoundError):
            await cine_notes.delete_note(s, colleague, uuid.UUID(note["id"]))


async def test_other_workspace_is_cut_by_rls(scope, owner, stranger):
    async with scope(owner) as s:
        await cine_notes.create_note(s, owner, NOTE)
    await _index_all(scope, owner)
    async with scope(stranger) as s:
        n = (await s.execute(text("SELECT count(*) FROM cine_note_chunks"))).scalar_one()
        assert n == 0


async def test_update_reindexes_once_and_delete_drops_chunks(scope, owner):
    async with scope(owner) as s:
        note = await cine_notes.create_note(s, owner, NOTE)
    await _index_all(scope, owner)
    nid = uuid.UUID(note["id"])
    async with scope(owner) as s:  # unchanged text: the job is a no-op
        assert (await cine_notes.index_note(s, nid, HashEmbedder()))["status"] == "unchanged"
        edited = cine_notes.NoteIn(NOTE.title, NOTE.body + "\n\nOtra cosa.", "es", [])
        assert (await cine_notes.update_note(s, owner, nid, edited))["indexed"] is False
        assert (await cine_notes.index_note(s, nid, HashEmbedder()))["status"] == "indexed"
        await cine_notes.delete_note(s, owner, nid)
        assert (await s.execute(text("SELECT count(*) FROM cine_note_chunks"))).scalar_one() == 0
        assert (await cine_notes.index_note(s, nid, HashEmbedder()))["status"] == "gone"


async def test_short_note_is_still_searchable(scope, owner):
    async with scope(owner) as s:
        await cine_notes.create_note(s, owner, cine_notes.NoteIn("ND", "ND16 en playa", "es"))
    [r] = await _index_all(scope, owner)
    assert r["chunks"] == 1


async def test_validation_and_roles(scope, owner):
    viewer = Actor(workspace_id=owner.workspace_id, user_id="u-v", role=Role.VIEWER)
    async with scope(owner) as s:
        with pytest.raises(ValidationError):
            await cine_notes.create_note(s, owner, cine_notes.NoteIn(" ", "x"))
        with pytest.raises(ValidationError):
            await cine_notes.create_note(s, owner, cine_notes.NoteIn("t", "x", language="fr"))
        with pytest.raises(ForbiddenError):
            await cine_notes.create_note(s, viewer, NOTE)


async def test_changing_only_the_language_reindexes_with_the_new_stemming(scope, owner):
    async with scope(owner) as s:
        note = await cine_notes.create_note(s, owner, NOTE)
    await _index_all(scope, owner)
    nid = uuid.UUID(note["id"])
    async with scope(owner) as s:
        english = cine_notes.NoteIn(NOTE.title, NOTE.body, "en", NOTE.topics)
        await cine_notes.update_note(s, owner, nid, english)
        assert (await cine_notes.index_note(s, nid, HashEmbedder()))["status"] == "indexed"
        cfgs = (
            await s.execute(text("SELECT DISTINCT ts_config::text FROM cine_note_chunks"))
        ).scalars()
        assert list(cfgs) == ["english"]
