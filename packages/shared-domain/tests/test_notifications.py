# SPDX-License-Identifier: AGPL-3.0-or-later
"""Notifications, spend approval requests, preferences, retention and the activity feed
(ADR-038 v2). Real PostgreSQL through the app role (RLS on). No provider is ever called: the only
generator is the offline fake and approving never runs it."""

import asyncio
from datetime import UTC, datetime, timedelta
from decimal import Decimal
import json
import uuid

import asyncpg
import pytest
from sqlalchemy import select, update

from lightwake_domain import live
from lightwake_domain.ai.generators import FakeGenerator
from lightwake_domain.enums import Role
from lightwake_domain.errors import (
    BudgetError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
    ValidationError,
)
from lightwake_domain.persistence.models import Notification, ProjectMember
from lightwake_domain.schemas import PartIn, ProjectIn, ShotIn
from lightwake_domain.services import access, activity, approvals, comments, notifications, teams
from lightwake_domain.services import generations as g
from lightwake_domain.services import projects as svc
from lightwake_domain.services import settings as st
from lightwake_domain.testing import database_urls

OWNER_URL, _ = database_urls("shared_domain")


async def _world(scope, owner, member_of):
    boss = await member_of(owner, Role.OWNER, "boss", projects=[])
    async with scope(boss) as s:
        p = await svc.create_project(s, boss, ProjectIn(title="Faro"))
        slug = p.slug
        gen = await g.budget(
            s,
            boss,
            "image",
            {"label": "Música parte 2"},
            {"prompt": "x"},
            FakeGenerator(cost_per_unit=Decimal("0.9")),
            project_ref=slug,
        )
        gen_id = gen.id
    ed = await member_of(owner, Role.EDITOR, "ed", projects=[slug])
    ed2 = await member_of(owner, Role.EDITOR, "ed2", projects=[slug])
    return boss, ed, ed2, slug, gen_id


async def _list(scope, who, **kw):
    async with scope(who) as s:
        return await notifications.list_notifications(s, who, **kw)


async def test_non_owner_asks_and_the_owner_approves_with_the_cap_and_the_requester_is_told(
    scope, owner, member_of
):
    boss, ed, ed2, slug, gen_id = await _world(scope, owner, member_of)
    async with scope(ed) as s:
        res = await approvals.approve_or_request(
            s, ed, gen_id, managed=()
        )  # owner_only: becomes a request
        assert "requested" in res and res["requested"]["status"] == "pending"
        again = await approvals.approve_or_request(s, ed, gen_id, managed=())
        assert again["requested"]["already"] is True  # idempotent
    # the owner sees ONE request with the cost and the buttons; the requester sees theirs, no buttons
    inbox = await _list(scope, boss, filter="approvals")
    [req] = inbox["items"]
    assert req["kind"] == "approval_request" and req["actionable"] is True
    assert req["payload"]["cost"] == "0.9000" and req["payload"]["generation_id"] == str(gen_id)
    assert inbox["counts"]["approvals"] == 1 and inbox["unread"] == 1
    mine = (await _list(scope, ed, filter="approvals"))["items"]
    assert (
        len(mine) == 1
        and mine[0]["actionable"] is False
        and mine[0]["payload"]["status"] == "pending"
    )
    assert mine[0]["read"] is True
    assert (await _list(scope, ed2))["items"] == []  # nobody else hears about it
    # an editor cannot answer it, not even by guessing the id
    async with scope(ed) as s:
        with pytest.raises(ForbiddenError):
            await approvals.approve_request(s, ed, uuid.UUID(req["id"]), managed=())
    # the monthly cap still rules: over the cap the request stays pending
    async with scope(boss) as s:
        await st.put_section(s, boss, "spend_policy", {})
        ws_cap = Decimal("0.5")
        from lightwake_domain.services import spend

        await spend.set_cap(s, boss, ws_cap)
    async with scope(boss) as s:
        with pytest.raises(BudgetError):
            await approvals.approve_request(s, boss, uuid.UUID(req["id"]), managed=())
    assert (await _list(scope, boss, filter="approvals"))["items"][0]["actionable"] is True
    async with scope(boss) as s:
        await spend.set_cap(s, boss, Decimal("5"))
    async with scope(boss) as s:
        gen = await approvals.approve_request(s, boss, uuid.UUID(req["id"]), managed=())
        assert gen.status == "approved" and gen.approved_by.endswith("boss")
    done = (await _list(scope, boss, filter="approvals"))["items"][0]
    assert done["payload"]["status"] == "approved" and done["actionable"] is False
    told = (await _list(scope, ed, filter="approvals"))["items"]
    assert any(
        i["kind"] == "approval_result" and i["payload"]["status"] == "approved" for i in told
    )
    async with scope(boss) as s:
        with pytest.raises(ConflictError):  # already answered
            await approvals.approve_request(s, boss, uuid.UUID(req["id"]), managed=())


async def test_reject_discards_and_notifies_and_another_road_settles_the_request(
    scope, owner, member_of
):
    boss, ed, _, slug, gen_id = await _world(scope, owner, member_of)
    async with scope(ed) as s:
        await approvals.request_approval(s, ed, gen_id)
    [req] = (await _list(scope, boss, filter="approvals"))["items"]
    async with scope(boss) as s:
        gen = await approvals.reject_request(s, boss, uuid.UUID(req["id"]))
        assert gen.status == "discarded"
    told = [i for i in (await _list(scope, ed))["items"] if i["kind"] == "approval_result"]
    assert told and told[0]["payload"]["status"] == "rejected"
    # a second generation approved directly (the sheet's button) also closes its request
    async with scope(boss) as s:
        gen2 = await g.budget(
            s, boss, "image", {"label": "otra"}, {"prompt": "y"}, FakeGenerator(), project_ref=slug
        )
        gen2_id = gen2.id
    async with scope(ed) as s:
        await approvals.request_approval(s, ed, gen2_id)
    async with scope(boss) as s:
        await g.approve(s, boss, gen2_id, managed=())
    items = (await _list(scope, boss, filter="approvals"))["items"]
    assert all(not i["actionable"] for i in items)
    assert sum(1 for i in (await _list(scope, ed))["items"] if i["kind"] == "approval_result") == 2


async def test_the_owner_has_nobody_to_ask_and_a_viewer_cannot_ask(scope, owner, member_of):
    boss, ed, _, slug, gen_id = await _world(scope, owner, member_of)
    viewer = await member_of(owner, Role.VIEWER, "viewer", projects=[slug])
    async with scope(boss) as s:
        with pytest.raises(ConflictError):
            await approvals.request_approval(s, boss, gen_id)
    async with scope(viewer) as s:
        with pytest.raises(ForbiddenError):
            await approvals.request_approval(s, viewer, gen_id)
    async with scope(owner) as s:  # no member row, like the MCP key
        with pytest.raises(ForbiddenError):
            await approvals.request_approval(s, owner, gen_id)


async def test_approval_requests_ignore_the_in_app_preference_but_mentions_honour_it(
    scope, owner, member_of
):
    boss, ed, ed2, slug, gen_id = await _world(scope, owner, member_of)
    async with scope(boss) as s:
        with pytest.raises(ValidationError):
            await notifications.set_pref(s, boss, "approval_request", in_app=False)
        await notifications.set_pref(s, boss, "approval_request", email=True)
        pref = await notifications.set_pref(s, boss, "mention", in_app=False)
        assert pref == {"kind": "mention", "in_app": False, "email": False, "locked": False}
        prefs = {p["kind"]: p for p in await notifications.get_prefs(s, boss)}
        assert prefs["approval_request"]["in_app"] is True and prefs["approval_request"]["locked"]
        assert prefs["approval_request"]["email"] is True  # stored for the day mail exists
        assert prefs["reply"]["in_app"] is True and prefs["reply"]["email"] is False
        with pytest.raises(ValidationError):
            await notifications.set_pref(s, boss, "nope", in_app=True)
    async with scope(ed) as s:
        await approvals.request_approval(s, ed, gen_id)
        boss_id = (await access.member_of(s, boss)).id
        await comments.create_thread(
            s,
            ed,
            slug,
            anchor_kind="canvas",
            canvas_x=1,
            canvas_y=1,
            body=f"@[Boss]({boss_id}) ¿miras?",
        )
    kinds = [i["kind"] for i in (await _list(scope, boss))["items"]]
    assert kinds == ["approval_request"]  # the mention was switched off, the request was not


async def test_mark_read_is_yours_only_and_counts_follow(scope, owner, member_of):
    boss, ed, ed2, slug, gen_id = await _world(scope, owner, member_of)
    ed2_id = await _member_of(scope, ed2)
    async with scope(ed) as s:
        for n in range(3):
            await comments.create_thread(
                s,
                ed,
                slug,
                anchor_kind="canvas",
                canvas_x=n,
                canvas_y=n,
                body=f"@[E]({ed2_id}) {n}",
            )
    inbox = await _list(scope, ed2)
    assert inbox["unread"] == 3 and [i["read"] for i in inbox["items"]] == [False] * 3
    first = uuid.UUID(inbox["items"][0]["id"])
    async with scope(boss) as s:  # somebody else's notification is simply not found
        with pytest.raises(NotFoundError):
            await notifications.mark_read(s, boss, [first])
    async with scope(ed2) as s:
        assert await notifications.mark_read(s, ed2, [first]) == 1
        assert await notifications.unread_count(s, ed2) == 2
        assert await notifications.mark_all_read(s, ed2) == 2
        assert await notifications.unread_count(s, ed2) == 0
    only_unread = await _list(scope, ed2, unread_only=True)
    assert only_unread["items"] == [] and only_unread["counts"]["all"] == 3


async def _member_of(scope, actor):
    async with scope(actor) as s:
        return (await access.member_of(s, actor)).id


async def test_losing_access_hides_a_project_notification(scope, owner, member_of):
    boss, ed, ed2, slug, gen_id = await _world(scope, owner, member_of)
    ed2_id = await _member_of(scope, ed2)
    async with scope(ed) as s:
        await comments.create_thread(
            s,
            ed,
            slug,
            anchor_kind="canvas",
            canvas_x=1,
            canvas_y=1,
            body=f"@[E]({ed2_id}) secreto",
        )
    assert len((await _list(scope, ed2))["items"]) == 1
    async with scope(boss) as s:
        row = (
            await s.execute(select(ProjectMember).where(ProjectMember.member_id == ed2_id))
        ).scalar_one()
        await teams.remove_project_member(s, boss, slug, row.id)
    inbox = await _list(scope, ed2)
    assert inbox["items"] == [] and inbox["unread"] == 0


async def test_access_granted_and_proposal_accepted_notify_the_people_affected(
    scope, owner, member_of
):
    boss = await member_of(owner, Role.OWNER, "boss", projects=[])
    async with scope(boss) as s:
        p = await svc.create_project(s, boss, ProjectIn(title="Nuevo"))
        slug = p.slug
    ed = await member_of(owner, Role.EDITOR, "ed", projects=[])
    ed_id = await _member_of(scope, ed)
    async with scope(boss) as s:
        await teams.add_project_member(s, boss, slug, "editor", member_id=ed_id)
    [n] = (await _list(scope, ed))["items"]
    assert n["kind"] == "access_granted" and n["payload"]["role"] == "editor"
    assert n["project"]["slug"] == slug and n["by"]["name"] == "boss"
    # the owner who granted it is not notified of their own action
    assert (await _list(scope, boss))["items"] == []


async def test_proposal_accepted_tells_the_person_who_asked(scope, owner, member_of):
    from lightwake_domain.schemas import ChangeIn, ProposalIn
    from lightwake_domain.services import proposals

    boss, ed, ed2, slug, _ = await _world(scope, owner, member_of)
    async with scope(ed) as s:
        prop = await proposals.propose(
            s,
            ed,
            slug,
            ProposalIn(
                request="Añade una parte",
                summary="Nueva parte",
                changes=[ChangeIn(op="create_part", data={"order": 1, "name": "Uno"})],
            ),
        )
        pid = prop.id
    async with scope(ed2) as s:
        await proposals.accept(s, ed2, slug, pid)
    [n] = (await _list(scope, ed))["items"]
    assert n["kind"] == "proposal_accepted" and n["payload"]["summary"] == "Nueva parte"
    assert n["by"]["name"] == "ed2"


async def test_retention_removes_only_old_rows_of_its_own_workspace(
    scope, owner, member_of, stranger
):
    boss, ed, _, slug, gen_id = await _world(scope, owner, member_of)
    async with scope(ed) as s:
        await approvals.request_approval(s, ed, gen_id)
    async with scope(boss) as s:
        await s.execute(
            update(Notification).values(created_at=datetime.now(UTC) - timedelta(days=91))
        )
        # one fresh row too
        await notifications.notify(
            s,
            ed,
            [(await access.member_of(s, boss)).id],
            "access_granted",
            None,
            {"role": "editor"},
        )
        assert (
            await notifications.delete_older_than(s, boss.workspace_id) == 2
        )  # request + own copy
        left = (await s.execute(select(Notification))).scalars().all()
        assert len(left) == 1 and left[0].kind == "access_granted"
    # another workspace is untouched by a delete bound to this one (and an unbound one deletes nothing)
    async with scope(stranger) as s:
        assert await notifications.delete_older_than(s, stranger.workspace_id) == 0


async def test_a_notification_emits_a_per_member_live_event(scope, owner, member_of):
    boss, ed, _, slug, gen_id = await _world(scope, owner, member_of)
    conn = await asyncpg.connect(OWNER_URL.replace("+asyncpg", ""))
    heard: asyncio.Queue[dict] = asyncio.Queue()
    await conn.add_listener(
        live.CHANNEL, lambda _c, _p, _ch, payload: heard.put_nowait(json.loads(payload))
    )
    try:
        boss_id = await _member_of(scope, boss)
        async with scope(ed) as s:
            await approvals.request_approval(s, ed, gen_id)
        events = []
        async with asyncio.timeout(3):
            while not any(e["kind"] == live.NOTIFICATION for e in events):
                events.append(await heard.get())
        await asyncio.sleep(0.2)
        while not heard.empty():
            events.append(heard.get_nowait())
        mine = [e for e in events if e["kind"] == live.NOTIFICATION and e["ids"][0] == str(boss_id)]
        assert (
            len(mine) == 1 and len(mine[0]["ids"]) == 2
        )  # member id + notification id, nothing else
        assert mine[0]["ws"] == str(boss.workspace_id)
    finally:
        await conn.close()


# ── activity ────────────────────────────────────────────────────────────────


async def test_activity_is_the_project_audit_trail_with_filters_paging_and_access(
    scope, owner, member_of
):
    boss, ed, ed2, slug, gen_id = await _world(scope, owner, member_of)
    outsider = await member_of(owner, Role.EDITOR, "outsider", projects=[])
    async with scope(boss) as s:
        await svc.upsert_parts(s, boss, slug, [PartIn(order=1, name="Uno")])
        await svc.upsert_shots(s, boss, slug, [ShotIn(code="1.1", what="a")])
    async with scope(ed) as s:
        t = await comments.create_thread(
            s, ed, slug, anchor_kind="canvas", canvas_x=1, canvas_y=2, body="hola"
        )
        await approvals.request_approval(s, ed, gen_id)
    async with scope(ed2) as s:
        await comments.resolve(s, ed2, uuid.UUID(t["id"]))
    async with scope(boss) as s:
        await svc.upsert_shots(s, boss, slug, [ShotIn(code="1.2", what="b")])
        full = await activity.list_activity(s, boss, slug)
    types = {i["type"] for i in full["items"]}
    assert {"comentario", "hilo_resuelto", "gasto"} <= types
    assert (
        full["counts"]["all"]
        == len(full["items"])
        == sum(v for k, v in full["counts"].items() if k != "all")
    )
    ask = next(i for i in full["items"] if i["action"] == "generation.approval_requested")
    assert ask["pending"] is True and ask["actor"]["name"] == "ed" and ask["detail"]["cost"]
    assert ask["entity"]["kind"] == "generation"
    # assistant conversations (and anything not on the allowlist) never show
    async with scope(boss) as s:
        from lightwake_domain.services.common import audit

        audit(s, boss, "assistant.thread_deleted", slug, specialist="x")
        audit(s, boss, "something.unknown", slug)
    async with scope(boss) as s:
        again = await activity.list_activity(s, boss, slug)
        assert all(not i["action"].startswith(("assistant", "something")) for i in again["items"])
        ed_id = (await access.member_of(s, ed)).id
        only_ed = await activity.list_activity(s, boss, slug, person=ed_id)
        assert {i["actor"]["name"] for i in only_ed["items"]} == {"ed"}
        only_types = await activity.list_activity(s, boss, slug, types=["hilo_resuelto"])
        assert [i["action"] for i in only_types["items"]] == ["thread.resolved"]
        assert only_types["counts"]["comentario"] >= 1  # chips ignore the type filter
        page1 = await activity.list_activity(s, boss, slug, limit=2)
        page2 = await activity.list_activity(s, boss, slug, limit=2, cursor=page1["next"])
        ids = [i["id"] for i in page1["items"] + page2["items"]]
        assert len(ids) == len(set(ids)) == 4
        with pytest.raises(ValidationError):
            await activity.list_activity(s, boss, slug, types=["nope"])
        with pytest.raises(ValidationError):
            await activity.list_activity(s, boss, slug, cursor="garbage")
    async with scope(outsider) as s:  # a project they do not see has no activity
        with pytest.raises(NotFoundError):
            await activity.list_activity(s, outsider, slug)


async def test_approving_or_discarding_a_batch_settles_the_requests_of_its_images(
    scope, owner, member_of
):
    boss = await member_of(owner, Role.OWNER, "boss", projects=[])
    async with scope(boss) as s:
        p = await svc.create_project(s, boss, ProjectIn(title="Lote"))
        slug = p.slug
        await svc.upsert_parts(s, boss, slug, [PartIn(order=1, name="Uno")])
        await svc.upsert_shots(
            s, boss, slug, [ShotIn(code="1.1", what="a"), ShotIn(code="1.2", what="b")]
        )
        batch = await g.budget_batch(s, boss, slug, ["1.1", "1.2"], FakeGenerator())
        batch_id = uuid.UUID(batch[0].target["batch_id"])
        first, second = batch[0].id, batch[1].id
    ed = await member_of(owner, Role.EDITOR, "ed", projects=[slug])
    async with scope(ed) as s:
        await approvals.request_approval(s, ed, first)
        await approvals.request_approval(s, ed, second)
    async with scope(boss) as s:
        await g.approve_batch(s, boss, batch_id, slug, first_only=True, managed=())
    items = (await _list(scope, boss, filter="approvals"))["items"]
    by_gen = {
        i["payload"]["generation_id"]: i["payload"]["status"]
        for i in items
        if not i["payload"].get("own")
    }
    assert by_gen[str(first)] == "approved" and by_gen[str(second)] == "pending"
    async with scope(boss) as s:
        await g.discard_batch(s, boss, batch_id, slug, managed=())
    items = (await _list(scope, boss, filter="approvals"))["items"]
    assert all(i["payload"]["status"] != "pending" for i in items)
    assert all(not i["actionable"] for i in items)


# ── the operator's notices (`broadcast`) ────────────────────────────────────

NOTICE = {
    "title": {"es": "Mantenimiento el martes", "en": "Maintenance on Tuesday"},
    "body": {"es": "De 7 a 7:30.", "en": "From 7 to 7:30."},
    "severity": "warn",
    "href": "/ayuda",
}


async def _broadcast(engines, **kw) -> int:
    from sqlalchemy.ext.asyncio import AsyncSession

    async with AsyncSession(engines[0]) as s, s.begin():  # the owner role, as Cloud's console
        return await notifications.broadcast(s, **kw)


async def test_a_notice_reaches_every_bell_of_every_workspace_once(
    engines, scope, owner, stranger, member_of
):
    boss = await member_of(owner, Role.OWNER, "boss", projects=[])
    ed = await member_of(owner, Role.EDITOR, "ed", projects=[])
    other = await member_of(stranger, Role.OWNER, "other", projects=[])
    both = await member_of(stranger, Role.VIEWER, "ed", projects=[])  # ed is in both workspaces
    n = await _broadcast(engines, kind="announcement", reference="announcement:1", payload=NOTICE)
    assert n == 4
    # idempotent per reference: a retry writes nothing more
    assert (
        await _broadcast(engines, kind="announcement", reference="announcement:1", payload=NOTICE)
        == 0
    )
    for who in (boss, ed, other, both):
        items = (await _list(scope, who))["items"]
        assert [i["kind"] for i in items] == ["announcement"]
        assert items[0]["payload"]["title"]["en"] == "Maintenance on Tuesday"
        assert items[0]["payload"]["ref"] == "announcement:1"
        async with scope(who) as s:
            assert await notifications.unread_count(s, who) == 1


async def test_a_notice_can_be_narrowed_to_one_workspace_or_one_person(
    engines, scope, owner, stranger, member_of
):
    boss = await member_of(owner, Role.OWNER, "boss", projects=[])
    ed = await member_of(owner, Role.EDITOR, "ed", projects=[])
    ed_b = await member_of(stranger, Role.VIEWER, "ed", projects=[])
    other = await member_of(stranger, Role.OWNER, "other", projects=[])
    assert (
        await _broadcast(
            engines,
            kind="announcement",
            reference="announcement:ws",
            payload=NOTICE,
            workspace_id=owner.workspace_id,
        )
        == 2
    )
    # one person: in every workspace they belong to
    assert (
        await _broadcast(
            engines, kind="announcement", reference="announcement:me", payload=NOTICE, user_id="ed"
        )
        == 2
    )
    assert len((await _list(scope, boss))["items"]) == 1
    assert len((await _list(scope, ed))["items"]) == 2
    assert len((await _list(scope, ed_b))["items"]) == 1
    assert (await _list(scope, other))["items"] == []


async def test_a_support_reply_goes_to_one_person_in_one_workspace(
    engines, scope, owner, stranger, member_of
):
    ed = await member_of(owner, Role.EDITOR, "ed", projects=[])
    ed_b = await member_of(stranger, Role.VIEWER, "ed", projects=[])
    ticket = uuid.uuid4()
    n = await _broadcast(
        engines,
        kind="support_reply",
        reference="support_reply:m1",
        payload={
            "ticket_id": str(ticket),
            "subject": "No guarda",
            "href": f"/cuenta/soporte/{ticket}",
        },
        workspace_id=owner.workspace_id,
        user_id="ed",
    )
    assert n == 1
    item = (await _list(scope, ed))["items"][0]
    assert item["kind"] == "support_reply" and item["payload"]["ticket_id"] == str(ticket)
    assert (await _list(scope, ed_b))["items"] == []


async def test_operator_kinds_are_not_preferences_and_ignore_a_stale_one(
    engines, scope, owner, member_of
):
    ed = await member_of(owner, Role.EDITOR, "ed", projects=[])
    async with scope(ed) as s:
        kinds = {p["kind"] for p in await notifications.get_prefs(s, ed)}
        assert not kinds & {"announcement", "support_reply"}
        with pytest.raises(ValidationError):
            await notifications.set_pref(s, ed, "announcement", in_app=False)
    assert await _broadcast(engines, kind="announcement", reference="a:x", payload=NOTICE) == 1


@pytest.mark.parametrize(
    ("kind", "payload"),
    [
        ("mention", NOTICE),  # a member's kind is never broadcast
        ("announcement", {**NOTICE, "title": {"es": "Solo español"}}),
        ("announcement", {**NOTICE, "body": "not per language"}),
        ("announcement", {**NOTICE, "severity": "panic"}),
        ("announcement", {**NOTICE, "href": "https://evil.example"}),
        ("announcement", {**NOTICE, "href": "//evil.example"}),
        ("announcement", {**NOTICE, "title": {"es": "x" * 201, "en": "x"}}),
        ("support_reply", {"ticket_id": "nope", "subject": "s"}),
        ("support_reply", {"ticket_id": str(uuid.uuid4()), "subject": "  "}),
    ],
)
async def test_a_bad_notice_writes_nothing(engines, scope, owner, member_of, kind, payload):
    ed = await member_of(owner, Role.EDITOR, "ed", projects=[])
    with pytest.raises(ValidationError):
        await _broadcast(engines, kind=kind, reference="r:1", payload=payload)
    assert (await _list(scope, ed))["items"] == []


async def test_a_broadcast_keeps_only_the_fields_the_bell_reads(engines, scope, owner, member_of):
    ed = await member_of(owner, Role.EDITOR, "ed", projects=[])
    await _broadcast(
        engines,
        kind="announcement",
        reference="announcement:t",
        payload={**NOTICE, "by": "someone", "html": "<b>x</b>"},
    )
    payload = (await _list(scope, ed))["items"][0]["payload"]
    assert set(payload) == {"title", "body", "severity", "href", "ref"}
