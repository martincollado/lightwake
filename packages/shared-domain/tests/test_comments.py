# SPDX-License-Identifier: AGPL-3.0-or-later
"""Comment threads (ADR-038 v2): who comments, who resolves, mentions, archive on delete, restore,
notifications and live events. Real PostgreSQL through the app role (RLS on)."""

import pytest
from sqlalchemy import select

from lightwake_domain.enums import Role
from lightwake_domain.errors import ConflictError, ForbiddenError, NotFoundError, ValidationError
from lightwake_domain.persistence.models import Comment, CommentThread, Shot
from lightwake_domain.schemas import PartIn, ProjectIn, ShotIn
from lightwake_domain.services import access, comments, deletes, notifications, snapshots
from lightwake_domain.services import projects as svc


async def _world(scope, owner, member_of):
    """A project with one shot, the owner as a person, an editor, a viewer, a client and an editor
    of ANOTHER project (who must never be mentionable here)."""
    boss = await member_of(owner, Role.OWNER, "boss", projects=[])
    async with scope(boss) as s:
        p = await svc.create_project(s, boss, ProjectIn(title="Faro"))
        await svc.upsert_parts(s, boss, p.slug, [PartIn(order=1, name="Uno")])
        await svc.upsert_shots(s, boss, p.slug, [ShotIn(code="1.1", what="Llegada")])
        other = await svc.create_project(s, boss, ProjectIn(title="Otro"))
        shot = (await s.execute(select(Shot).where(Shot.project_id == p.id))).scalar_one()
        slug, other_slug, shot_id = p.slug, other.slug, shot.id
    ed = await member_of(owner, Role.EDITOR, "ed", projects=[slug])
    ed2 = await member_of(owner, Role.EDITOR, "ed2", projects=[slug])
    viewer = await member_of(owner, Role.VIEWER, "viewer", projects=[slug])
    client = await member_of(owner, Role.CLIENT, "client", projects=[slug])
    outsider = await member_of(owner, Role.EDITOR, "outsider", projects=[other_slug])
    return boss, ed, ed2, viewer, client, outsider, slug, shot_id


async def _member_id(scope, actor):
    async with scope(actor) as s:
        return (await access.member_of(s, actor)).id


def _mark(name, member_id):
    return f"@[{name}]({member_id})"


async def test_anyone_with_access_comments_viewers_included_but_not_a_client(
    scope, owner, member_of
):
    boss, ed, _, viewer, client, outsider, slug, shot_id = await _world(scope, owner, member_of)
    for who in (boss, ed, viewer):
        async with scope(who) as s:
            out = await comments.create_thread(
                s, who, slug, anchor_kind="shot", target_id=shot_id, body="¿Ángulo?"
            )
            assert out["status"] == "open" and out["comments"][0]["text"] == "¿Ángulo?"
    async with scope(client) as s:
        with pytest.raises(ForbiddenError):
            await comments.create_thread(
                s, client, slug, anchor_kind="shot", target_id=shot_id, body="hola"
            )
    async with scope(outsider) as s:  # a project they do not see does not exist for them
        with pytest.raises(NotFoundError):
            await comments.create_thread(
                s, outsider, slug, anchor_kind="shot", target_id=shot_id, body="hola"
            )
        with pytest.raises(NotFoundError):
            await comments.list_threads(s, outsider, slug)


async def test_an_actor_with_no_member_cannot_comment(scope, owner, member_of):
    _, _, _, _, _, _, slug, shot_id = await _world(scope, owner, member_of)
    async with scope(owner) as s:  # the fixture owner has no members row (like the MCP API key)
        with pytest.raises(ForbiddenError):
            await comments.create_thread(
                s, owner, slug, anchor_kind="canvas", canvas_x=1, canvas_y=2, body="x"
            )


async def test_the_anchor_must_belong_to_this_project(scope, owner, member_of):
    boss, ed, _, _, _, _, slug, shot_id = await _world(scope, owner, member_of)
    async with scope(boss) as s:
        other = await svc.create_project(s, boss, ProjectIn(title="Tercero"))
        await svc.upsert_parts(s, boss, other.slug, [PartIn(order=1, name="U")])
        await svc.upsert_shots(s, boss, other.slug, [ShotIn(code="1.1", what="ajeno")])
        foreign = (await s.execute(select(Shot).where(Shot.project_id == other.id))).scalar_one()
        fid = foreign.id
    async with scope(ed) as s:
        with pytest.raises(NotFoundError):
            await comments.create_thread(s, ed, slug, anchor_kind="shot", target_id=fid, body="x")
        with pytest.raises(ValidationError):
            await comments.create_thread(s, ed, slug, anchor_kind="shot", body="x")
        with pytest.raises(ValidationError):
            await comments.create_thread(s, ed, slug, anchor_kind="canvas", body="x")
        with pytest.raises(ValidationError):
            await comments.create_thread(s, ed, slug, anchor_kind="nope", body="x")
        with pytest.raises(ValidationError):
            await comments.create_thread(
                s, ed, slug, anchor_kind="shot", target_id=shot_id, body="   "
            )


async def test_mentions_only_reach_people_who_see_the_project(scope, owner, member_of):
    boss, ed, ed2, viewer, client, outsider, slug, shot_id = await _world(scope, owner, member_of)
    ids = {
        n: await _member_id(scope, a)
        for n, a in {"ed2": ed2, "outsider": outsider, "client": client, "viewer": viewer}.items()
    }
    body = (
        f"{_mark('Ed2', ids['ed2'])} {_mark('Out', ids['outsider'])} "
        f"{_mark('Cli', ids['client'])} {_mark('Vi', ids['viewer'])}"
    )
    async with scope(ed) as s:
        out = await comments.create_thread(
            s, ed, slug, anchor_kind="shot", target_id=shot_id, body=body
        )
    assert sorted(out["ignored_mentions"]) == ["Cli", "Out"]
    c = out["comments"][0]
    assert sorted(c["mentions"]) == sorted([str(ids["ed2"]), str(ids["viewer"])])
    assert "@Out" in c["text"] and "](" not in c["body"].replace(f"]({ids['ed2']})", "").replace(
        f"]({ids['viewer']})", ""
    )
    for who, expected in ((ed2, 1), (viewer, 1), (outsider, 0), (client, 0)):
        async with scope(who) as s:
            if who is client:
                with pytest.raises(ForbiddenError):  # a client has no bell either
                    await notifications.list_notifications(s, who)
                continue
            assert len((await notifications.list_notifications(s, who))["items"]) == expected
    async with scope(ed2) as s:
        item = (await notifications.list_notifications(s, ed2))["items"][0]
        assert item["kind"] == "mention" and item["payload"]["label"] == "1.1"
        assert item["by"]["name"] == "ed"


async def test_replies_notify_the_others_and_a_mention_beats_a_reply(scope, owner, member_of):
    boss, ed, ed2, viewer, _, _, slug, shot_id = await _world(scope, owner, member_of)
    ed2_id = await _member_id(scope, ed2)
    async with scope(ed) as s:
        t = await comments.create_thread(
            s, ed, slug, anchor_kind="shot", target_id=shot_id, field="lens", body="¿35 mm?"
        )
    tid = __import__("uuid").UUID(t["id"])
    async with scope(ed2) as s:
        await comments.reply(s, ed2, tid, "sí")
    async with scope(viewer) as s:
        await comments.reply(s, viewer, tid, f"{_mark('Ed2', ed2_id)} mejor 50")
    async with scope(ed) as s:  # ed gets both replies, never their own comment
        kinds = [i["kind"] for i in (await notifications.list_notifications(s, ed))["items"]]
        assert kinds == ["reply", "reply"]
    async with scope(ed2) as s:  # ed2 was mentioned in the last one: one mention, no extra reply
        items = (await notifications.list_notifications(s, ed2))["items"]
        assert [i["kind"] for i in items] == ["mention", "reply"] or [i["kind"] for i in items] == [
            "mention"
        ]
        assert (
            sum(1 for i in items if i["payload"]["comment_id"] == items[0]["payload"]["comment_id"])
            == 1
        )
    async with scope(viewer) as s:  # the viewer wrote last: only the earlier replies reach them
        assert all(
            i["by"]["name"] != "viewer"
            for i in (await notifications.list_notifications(s, viewer))["items"]
        )


async def test_resolve_reopen_rules(scope, owner, member_of):
    boss, ed, ed2, viewer, _, _, slug, shot_id = await _world(scope, owner, member_of)
    async with scope(viewer) as s:
        t = await comments.create_thread(
            s, viewer, slug, anchor_kind="shot", target_id=shot_id, body="¿ok?"
        )
    tid = __import__("uuid").UUID(t["id"])
    async with scope(viewer) as s:  # the author resolves their own thread
        assert (await comments.resolve(s, viewer, tid))["status"] == "resolved"
        assert (await comments.reopen(s, viewer, tid))["status"] == "open"
    async with scope(ed) as s:  # an editor of the project can
        out = await comments.resolve(s, ed, tid)
        assert out["resolved_by"]["name"] == "ed"
    async with scope(ed2) as s:
        with pytest.raises(ConflictError):  # resolved: no replies until reopened
            await comments.reply(s, ed2, tid, "hola")
        await comments.reopen(s, ed2, tid)
        await comments.reply(s, ed2, tid, "hola")
    async with scope(boss) as s:  # the owner can
        assert (await comments.resolve(s, boss, tid))["status"] == "resolved"
    # a viewer who did not open it cannot
    async with scope(ed) as s:
        t2 = await comments.create_thread(
            s, ed, slug, anchor_kind="canvas", canvas_x=10, canvas_y=20, body="aquí"
        )
    async with scope(viewer) as s:
        with pytest.raises(ForbiddenError):
            await comments.resolve(s, viewer, __import__("uuid").UUID(t2["id"]))


async def test_edit_and_delete_only_your_own_comment(scope, owner, member_of):
    boss, ed, ed2, _, _, _, slug, shot_id = await _world(scope, owner, member_of)
    async with scope(ed) as s:
        t = await comments.create_thread(
            s, ed, slug, anchor_kind="shot", target_id=shot_id, body="uno"
        )
    cid = __import__("uuid").UUID(t["comments"][0]["id"])
    async with scope(ed2) as s:
        with pytest.raises(ForbiddenError):
            await comments.edit_comment(s, ed2, cid, "mío")
        with pytest.raises(ForbiddenError):
            await comments.delete_comment(s, ed2, cid)
    async with scope(boss) as s:  # not even the owner edits another person's words
        with pytest.raises(ForbiddenError):
            await comments.edit_comment(s, boss, cid, "mío")
    async with scope(ed) as s:
        out = await comments.edit_comment(s, ed, cid, "dos")
        assert out["comments"][0]["text"] == "dos" and out["comments"][0]["edited_at"]
        out = await comments.delete_comment(s, ed, cid)
        assert out["comments"][0]["deleted"] and out["comments"][0]["text"] is None
        row = await s.get(Comment, cid)
        assert row is not None and row.deleted_at is not None  # soft: the row stays


async def test_deleting_a_shot_archives_its_threads_and_a_restore_brings_them_back(
    scope, owner, member_of
):
    boss, ed, _, _, _, _, slug, shot_id = await _world(scope, owner, member_of)
    async with scope(ed) as s:
        t = await comments.create_thread(
            s, ed, slug, anchor_kind="shot", target_id=shot_id, body="antes de borrar"
        )
        await comments.resolve(s, ed, __import__("uuid").UUID(t["id"]))
    async with scope(ed) as s:  # never blocks the delete, and says so
        res = await deletes.delete_shots(s, ed, slug, ["1.1"])
        assert res.cascade["threads_archived"] == 1
        snap_id = res.snapshot_id
    async with scope(ed) as s:
        [th] = await comments.list_threads(s, ed, slug)
        assert th["status"] == "archived" and th["comments"][0]["text"] == "antes de borrar"
        with pytest.raises(ConflictError):
            await comments.reply(s, ed, __import__("uuid").UUID(th["id"]), "x")
        c = await comments.counts(s, ed, slug)
        assert c["archived"] == 1 and c["open"] == 0
    async with scope(
        boss
    ) as s:  # restore (owner only): the shot returns by its id, so do its threads
        await snapshots.restore(s, boss, slug, snap_id)
    async with scope(ed) as s:
        [th] = await comments.list_threads(s, ed, slug)
        assert th["status"] == "resolved"  # as it was before archiving
        assert th["anchor"]["target_id"] == str(shot_id)
        assert (await s.get(CommentThread, __import__("uuid").UUID(th["id"]))).archived_at is None


async def test_a_snapshot_keeps_threads_and_restoring_never_deletes_newer_talk(
    scope, owner, member_of
):
    boss, ed, _, _, _, _, slug, shot_id = await _world(scope, owner, member_of)
    async with scope(ed) as s:
        await comments.create_thread(
            s, ed, slug, anchor_kind="shot", target_id=shot_id, body="en la instantánea"
        )
    async with scope(boss) as s:
        snap = await snapshots.take(s, boss, slug, "manual")
        snap_id = snap.id
        assert snap.data["rows"]["comment_threads"] and snap.data["rows"]["comments"]
    async with scope(ed) as s:
        await comments.create_thread(
            s, ed, slug, anchor_kind="canvas", canvas_x=1, canvas_y=1, body="después"
        )
    async with scope(boss) as s:
        await snapshots.restore(s, boss, slug, snap_id)
    async with scope(ed) as s:
        bodies = sorted(
            c["text"] for t in await comments.list_threads(s, ed, slug) for c in t["comments"]
        )
        assert bodies == ["después", "en la instantánea"]


async def test_threads_of_a_hidden_project_are_invisible_and_workspaces_are_isolated(
    scope, owner, member_of, stranger
):
    boss, ed, _, _, _, outsider, slug, shot_id = await _world(scope, owner, member_of)
    async with scope(ed) as s:
        t = await comments.create_thread(
            s, ed, slug, anchor_kind="shot", target_id=shot_id, body="secreto"
        )
    tid = __import__("uuid").UUID(t["id"])
    async with scope(outsider) as s:
        with pytest.raises(NotFoundError):
            await comments.get_thread(s, outsider, tid)
        with pytest.raises(NotFoundError):
            await comments.reply(s, outsider, tid, "x")
    async with scope(stranger) as s:
        with pytest.raises(NotFoundError):
            await comments.get_thread(s, stranger, tid)
        rows = (await s.execute(select(CommentThread))).scalars().all()
        assert rows == []  # RLS


async def test_list_filters_and_counts(scope, owner, member_of):
    boss, ed, ed2, viewer, _, _, slug, shot_id = await _world(scope, owner, member_of)
    ed2_id = await _member_id(scope, ed2)
    async with scope(ed) as s:
        a = await comments.create_thread(
            s, ed, slug, anchor_kind="shot", target_id=shot_id, body=f"{_mark('Ed2', ed2_id)} mira"
        )
        await comments.create_thread(
            s, ed, slug, anchor_kind="canvas", canvas_x=5, canvas_y=6, body="vacío"
        )
        await comments.resolve(s, ed, __import__("uuid").UUID(a["id"]))
    async with scope(ed2) as s:
        assert len(await comments.list_threads(s, ed2, slug)) == 2
        assert [
            t["comments"][0]["text"]
            for t in await comments.list_threads(s, ed2, slug, status="open")
        ] == ["vacío"]
        [m] = await comments.list_threads(s, ed2, slug, mentions_me=True)
        assert m["mentions_me"] is True and m["unread"] is True
        assert await comments.list_threads(s, ed2, slug, mine=True) == []
        c = await comments.counts(s, ed2, slug)
        assert (
            c["targets"][f"shot:{shot_id}"]["resolved"] == 1 and c["targets"]["canvas"]["open"] == 1
        )
        assert c["open"] == 1 and c["mentions"] == 0 and c["unread"] == 1
        await comments.get_thread(s, ed2, __import__("uuid").UUID(a["id"]))  # opening reads it
        assert (await comments.counts(s, ed2, slug))["unread"] == 0


async def test_live_event_for_comments(scope, owner, member_of, monkeypatch):
    """The service emits one `comments` event per change, in the actor's transaction."""
    from lightwake_domain import live

    seen = []
    real = live.emit

    async def spy(session, project_id, kind, ids, actor):
        seen.append((kind, list(ids or [])))
        return await real(session, project_id, kind, ids, actor)

    monkeypatch.setattr(live, "emit", spy)
    boss, ed, _, _, _, _, slug, shot_id = await _world(scope, owner, member_of)
    seen.clear()
    async with scope(ed) as s:
        t = await comments.create_thread(
            s, ed, slug, anchor_kind="shot", target_id=shot_id, body="x"
        )
    assert [k for k, _ in seen if k == live.COMMENTS] == [live.COMMENTS]
    assert [str(i) for k, ids in seen if k == live.COMMENTS for i in ids] == [t["id"]]


def test_parse_mentions_is_pure():
    import uuid

    a, b = uuid.uuid4(), uuid.uuid4()
    body = f"hola @[Ana López]({a}) y @[Bo]({b}) otra vez @[Ana López]({a}) @[mal](no-uuid)"
    assert comments.parse_mentions(body) == [("Ana López", a), ("Bo", b)]
    assert comments.plain_text(body).startswith("hola @Ana López y @Bo")


async def test_a_sheet_gives_its_row_as_it_knows_it_and_labels_come_back(scope, owner, member_of):
    boss, ed, _, _, _, _, slug, shot_id = await _world(scope, owner, member_of)
    async with scope(ed) as s:
        t = await comments.create_thread(
            s, ed, slug, anchor_kind="shot", target_ref="1.1", field="camera", body="por código"
        )
        assert t["anchor"]["target_id"] == str(shot_id) and t["anchor"]["label"] == "1.1"
        assert t["anchor"]["field"] == "camera"
        by_ref = await comments.list_threads(s, ed, slug, anchor_kind="shot", target_ref="1.1")
        assert [x["id"] for x in by_ref] == [t["id"]]
        assert await comments.list_threads(s, ed, slug, anchor_kind="shot", target_ref="9.9") == []
        with pytest.raises(NotFoundError):
            await comments.create_thread(
                s, ed, slug, anchor_kind="shot", target_ref="9.9", body="x"
            )
        with pytest.raises(NotFoundError):  # the row's own id of ANOTHER project does not resolve
            await comments.create_thread(
                s, ed, slug, anchor_kind="location", target_ref=str(shot_id), body="x"
            )
