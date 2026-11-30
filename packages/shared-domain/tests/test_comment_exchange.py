# SPDX-License-Identifier: AGPL-3.0-or-later
"""Comment threads travel with the project exchange document (ADR-038 v2, format 2): export,
import into another workspace, idempotence, privacy, unknown people and missing anchors."""

import copy
import uuid

import pytest
from sqlalchemy import select

from lightwake_domain import exchange
from lightwake_domain.enums import Role
from lightwake_domain.errors import NotFoundError, ValidationError
from lightwake_domain.persistence.models import Comment, CommentThread, Member, Shot
from lightwake_domain.schemas import PartIn, ProjectIn, ShotIn
from lightwake_domain.services import access, comments
from lightwake_domain.services import projects as svc


async def _mid(scope, actor):
    async with scope(actor) as s:
        return (await access.member_of(s, actor)).id


async def _source(scope, owner, member_of):
    boss = await member_of(owner, Role.OWNER, "boss", projects=[])
    async with scope(boss) as s:
        p = await svc.create_project(s, boss, ProjectIn(title="Faro"))
        await svc.upsert_parts(s, boss, p.slug, [PartIn(order=1, name="Uno")])
        await svc.upsert_shots(
            s, boss, p.slug, [ShotIn(code="1.1", what="Llegada", locations=["Faro"])]
        )
        slug = p.slug
        shot_id = (await s.execute(select(Shot).where(Shot.project_id == p.id))).scalar_one().id
    ed = await member_of(owner, Role.EDITOR, "ed", projects=[slug])
    viewer = await member_of(owner, Role.VIEWER, "viewer", projects=[slug])
    ids = {n: await _mid(scope, a) for n, a in {"boss": boss, "ed": ed, "viewer": viewer}.items()}
    async with scope(ed) as s:
        t1 = await comments.create_thread(
            s,
            ed,
            slug,
            anchor_kind="shot",
            target_id=shot_id,
            field="what",
            body=f"¿Ángulo? @[Boss]({ids['boss']}) @[Viewer]({ids['viewer']})",
        )
    async with scope(viewer) as s:
        await comments.reply(s, viewer, uuid.UUID(t1["id"]), "Mejor al amanecer")
    async with scope(viewer) as s:  # its own transaction: created_at differs, the order is stable
        gone = await comments.reply(s, viewer, uuid.UUID(t1["id"]), "secreto")
    async with scope(viewer) as s:
        await comments.delete_comment(s, viewer, uuid.UUID(gone["comments"][-1]["id"]))
    async with scope(boss) as s:
        await comments.create_thread(
            s, boss, slug, anchor_kind="canvas", canvas_x=120.5, canvas_y=-40, body="Aquí el mapa"
        )
        loc = await comments.create_thread(
            s, boss, slug, anchor_kind="location", target_ref="Faro", body="¿Permiso?"
        )
        await comments.resolve(s, boss, uuid.UUID(loc["id"]))
    return boss, ed, viewer, slug, shot_id


async def _target(scope, member_of, stranger, with_ed=True):
    boss2 = await member_of(stranger, Role.OWNER, "boss", projects=[])
    ed2 = await member_of(stranger, Role.EDITOR, "ed", projects=[]) if with_ed else None
    return boss2, ed2


async def _threads(scope, actor, slug):
    async with scope(actor) as s:
        return await comments.list_threads(s, actor, slug)


async def test_round_trip_keeps_threads_comments_anchors_and_status(
    scope, owner, stranger, member_of
):
    boss, _, _, slug, _ = await _source(scope, owner, member_of)
    async with scope(boss) as s:
        doc = await exchange.export_project(s, boss, slug, include_comments=True)
    assert doc["format"] == "lightwake/2" and len(doc["threads"]) == 3
    boss2, ed2 = await _target(scope, member_of, stranger)
    async with scope(boss2) as s:
        project = await exchange.import_project(s, boss2, doc)
        new_slug = project.slug
    got = await _threads(scope, boss2, new_slug)
    threads = got["threads"] if isinstance(got, dict) else got
    by_kind = {t["anchor"]["kind"]: t for t in threads}
    shot, canvas, loc = by_kind["shot"], by_kind["canvas"], by_kind["location"]
    assert shot["anchor"]["label"] == "1.1" and shot["anchor"]["field"] == "what"
    assert [c["deleted"] for c in shot["comments"]] == [False, False, True]
    assert shot["comments"][2]["body"] is None
    assert shot["comments"][1]["text"] == "Mejor al amanecer"
    assert (canvas["anchor"]["x"], canvas["anchor"]["y"]) == (120.5, -40.0)
    assert loc["status"] == "resolved" and loc["anchor"]["label"] == "Faro"
    ed2_id = await _mid(scope, ed2)
    assert shot["created_by"]["member_id"] == str(
        ed2_id
    )  # same email: the member of this workspace
    # the viewer is nobody here: a plain display name, no account, no access
    assert shot["comments"][1]["author"] is None and shot["comments"][1]["author_name"] == "viewer"
    async with scope(boss2) as s:
        assert not (
            await s.execute(select(Member).where(Member.email == "viewer@example.org"))
        ).all()


async def test_unknown_mentions_become_text_and_known_ones_stay(scope, owner, stranger, member_of):
    boss, _, _, slug, _ = await _source(scope, owner, member_of)
    async with scope(boss) as s:
        doc = await exchange.export_project(s, boss, slug, include_comments=True)
    boss2, ed2 = await _target(scope, member_of, stranger)  # ed2 has no access to the project
    async with scope(boss2) as s:
        new_slug = (await exchange.import_project(s, boss2, doc)).slug
    boss2_id = await _mid(scope, boss2)
    async with scope(boss2) as s:
        rows = list(
            (
                await s.execute(
                    select(Comment).join(CommentThread).where(CommentThread.anchor_kind == "shot")
                )
            ).scalars()
        )
    first = min(rows, key=lambda c: c.created_at)
    assert f"@[Boss]({boss2_id})" in first.body and "@Viewer" in first.body
    assert "@[Viewer]" not in first.body and first.mentions == [boss2_id]
    assert new_slug


async def test_import_is_idempotent_and_never_duplicates_in_the_source(
    scope, owner, stranger, member_of
):
    boss, _, _, slug, _ = await _source(scope, owner, member_of)
    async with scope(boss) as s:
        doc = await exchange.export_project(s, boss, slug, include_comments=True)
        before = await comments.list_threads(s, boss, slug)
        again = await comment_import(s, boss, slug, doc)
    assert again["threads"] == 0 and again["skipped"] == 3  # its own project: nothing to add
    async with scope(boss) as s:
        assert len(await comments.list_threads(s, boss, slug)) == len(before)
    boss2, _ = await _target(scope, member_of, stranger)
    async with scope(boss2) as s:
        new_slug = (await exchange.import_project(s, boss2, doc)).slug
        first = await comment_import(s, boss2, new_slug, doc)
    assert first["threads"] == 0 and first["skipped"] == 3
    got = await _threads(scope, boss2, new_slug)
    assert len(got["threads"] if isinstance(got, dict) else got) == 3


async def comment_import(s, actor, slug, doc):
    from lightwake_domain.services import comment_exchange

    return await comment_exchange.import_threads(s, actor, slug, doc)


async def test_a_thread_whose_row_is_missing_arrives_archived(scope, owner, stranger, member_of):
    boss, _, _, slug, _ = await _source(scope, owner, member_of)
    async with scope(boss) as s:
        doc = await exchange.export_project(s, boss, slug, include_comments=True)
    doc = copy.deepcopy(doc)
    doc["locations"] = []  # the place is not in the document: the thread has no row to hang from
    for t in doc["threads"]:
        if t["anchor"]["kind"] == "location":
            t["anchor"]["key"] = "Gone"
    boss2, _ = await _target(scope, member_of, stranger)
    async with scope(boss2) as s:
        new_slug = (await exchange.import_project(s, boss2, doc)).slug
    got = await _threads(scope, boss2, new_slug)
    threads = got["threads"] if isinstance(got, dict) else got
    loc = next(t for t in threads if t["anchor"]["kind"] == "location")
    assert loc["status"] == "archived" and len(loc["comments"]) == 1
    async with scope(boss2) as s:
        row = (
            await s.execute(select(CommentThread).where(CommentThread.anchor_kind == "location"))
        ).scalar_one()
    assert row.prev_status == "resolved" and row.target_id is None


async def test_an_older_document_without_comments_imports_with_none(
    scope, owner, stranger, member_of
):
    boss, _, _, slug, _ = await _source(scope, owner, member_of)
    async with scope(boss) as s:
        doc = await exchange.export_project(s, boss, slug)
    assert "threads" not in doc and "people" not in doc  # opt-in: internal readers never see them
    old = copy.deepcopy(doc)
    old["format"] = "lightwake/1"
    boss2, _ = await _target(scope, member_of, stranger)
    async with scope(boss2) as s:
        new_slug = (await exchange.import_project(s, boss2, old)).slug
    got = await _threads(scope, boss2, new_slug)
    assert not (got["threads"] if isinstance(got, dict) else got)
    async with scope(boss2) as s:
        with pytest.raises(ValidationError):
            await exchange.import_project(s, boss2, {**old, "format": "lightwake/9"})


async def test_privacy_private_project_export_and_emails(scope, owner, member_of):
    boss, ed, viewer, slug, _ = await _source(scope, owner, member_of)
    outsider = await member_of(owner, Role.EDITOR, "outsider", projects=[])
    async with scope(outsider) as s:  # a private project does not exist for who cannot see it
        with pytest.raises(NotFoundError):
            await exchange.export_project(s, outsider, slug, include_comments=True)
    async with scope(ed) as s:
        as_editor = await exchange.export_project(s, ed, slug, include_comments=True)
    async with scope(viewer) as s:
        as_viewer = await exchange.export_project(s, viewer, slug, include_comments=True)
    assert all(p["email"] for p in as_editor["people"])
    assert as_viewer["people"] and all(p["email"] is None for p in as_viewer["people"])
    # the deleted comment is a tombstone: no body, no mentions
    dead = [c for t in as_editor["threads"] for c in t["comments"] if c["deleted"]]
    assert dead and dead[0]["body"] is None and "secreto" not in str(as_editor)
