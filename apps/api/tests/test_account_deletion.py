# SPDX-License-Identifier: AGPL-3.0-or-later
"""Deleting your own account (`DELETE /v1/me`, docs/account-deletion.md), on its own database.

The deletion runs as the owner role, which row-level security does not stop, so these tests check
the whole database: every table of a workspace that goes ends up empty for it, nothing of the
person stays anywhere, and nobody else loses a row."""

from datetime import UTC, datetime, timedelta
import json
import uuid

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from lightwake_domain.enums import Role
from lightwake_domain.extensions import get_extensions, reset_extensions
from lightwake_domain.extensions.community import CommunityEntitlements
from lightwake_domain.extensions.protocols import DeletionBlocker
from lightwake_domain.persistence import rls
from lightwake_domain.persistence.base import Base
from lightwake_domain.persistence.models import (
    AssistantMessage,
    AssistantThread,
    AuditEntry,
    AuthAccount,
    AuthSession,
    AuthUser,
    AuthVerification,
    CaptureReceipt,
    CineNote,
    Comment,
    CommentThread,
    Invitation,
    Job,
    McpToken,
    Member,
    Notification,
    Project,
    ScimUser,
    StoragePurge,
    Workspace,
)
from lightwake_domain.testing import database_urls
from lightwake_domain.testing_access import seed_rows
from lightwake_domain.testing_entitlements import OldEntitlements

from .conftest import ROOT, running_app

OWNER, APP = database_urls("api", "account")
EXAMPLE = json.loads((ROOT / "fixtures/example/planos.json").read_text())


@pytest.fixture
async def client(tmp_path):
    reset_extensions()
    async with running_app(OWNER, APP, tmp_path, legacy_access=False) as c:
        # the instance's own workspace, owned by the development user
        assert (await c.get("/v1/me")).status_code == 200
        yield c
    reset_extensions()


@pytest.fixture
async def db(client):
    engine = create_async_engine(OWNER)
    async with AsyncSession(engine, expire_on_commit=False) as session:
        yield session
    await engine.dispose()


async def _instance(db) -> uuid.UUID:
    stmt = select(Workspace.id).order_by(Workspace.created_at).limit(1)
    return (await db.execute(stmt)).scalar_one()


async def _workspace(db, name: str) -> uuid.UUID:
    ws = Workspace(name=name)
    db.add(ws)
    await db.commit()
    return ws.id


async def _person(db, name: str, memberships: dict[uuid.UUID, Role], active=None) -> dict:
    """A login with a web session, and its memberships. Returns the request headers."""
    db.add(AuthUser(id=f"u-{name}", name=name, email=f"{name}@example.org", emailVerified=True))
    await db.flush()
    db.add(
        AuthSession(
            id=f"s-{name}",
            token=f"tok-{name}",
            userId=f"u-{name}",
            expiresAt=datetime.now(UTC) + timedelta(days=1),
            active_workspace_id=active or next(iter(memberships), None),
        )
    )
    for ws, role in memberships.items():
        db.add(
            Member(
                workspace_id=ws,
                user_id=f"u-{name}",
                email=f"{name}@example.org",
                name=name,
                role=role,
            )
        )
    await db.commit()
    return {"Authorization": f"Bearer tok-{name}"}


async def _delete(client, headers, email: str):
    return await client.request("DELETE", "/v1/me", headers=headers, json={"confirm_email": email})


async def _count(db, model, *where) -> int:
    return (await db.execute(select(func.count()).select_from(model).where(*where))).scalar_one()


async def _rows_of_workspace(db, ws) -> dict[str, int]:
    out = {}
    for name in rls.workspace_tables():
        table = Base.metadata.tables[name]
        out[name] = (
            await db.execute(
                select(func.count()).select_from(table).where(table.c.workspace_id == ws)
            )
        ).scalar_one()
    return out


async def _private_rows(db, ws, name: str) -> None:
    """What a person keeps for themselves in a workspace, plus what mentions them."""
    uid, email = f"u-{name}", f"{name}@example.org"
    member = (
        await db.execute(select(Member).where(Member.workspace_id == ws, Member.user_id == uid))
    ).scalar_one()
    thread = AssistantThread(workspace_id=ws, specialist="director", user_id=uid)
    db.add(thread)
    await db.flush()
    db.add(AssistantMessage(workspace_id=ws, thread_id=thread.id, role="user", content=name))
    db.add(CineNote(workspace_id=ws, user_id=uid, title=name, body=name, language="en", topics=[]))
    db.add(
        CaptureReceipt(
            workspace_id=ws,
            user_id=uid,
            idempotency_key=f"key-{name}",
            request_hash="0" * 64,
        )
    )
    db.add(
        McpToken(
            workspace_id=ws,
            user_id=uid,
            name=name,
            prefix=f"p-{name}",
            salt="s",
            token_hash="h",
        )
    )
    db.add(
        AuthAccount(id=f"a-{name}", accountId=name, providerId="google", userId=uid, scope="openid")
    )
    db.add(
        AuthVerification(
            id=f"v-{name}",
            identifier=f"link-{name}",
            value=json.dumps({"email": email, "name": name}, separators=(",", ":")),
            expiresAt=datetime.now(UTC) + timedelta(minutes=5),
        )
    )
    invitation = Invitation(
        workspace_id=ws,
        email=email,
        role=Role.EDITOR,
        token_hash=uuid.uuid4().hex * 2,
        expires_at=datetime.now(UTC) + timedelta(days=1),
    )
    db.add(invitation)
    # the identity provider's copy of the person (Enterprise SCIM): email, display name
    db.add(ScimUser(workspace_id=ws, user_name=email.lower(), display_name=name, active=True))
    await db.flush()
    db.add(
        Job(
            workspace_id=ws,
            kind="send_email",
            payload={"key": f"invitation:{invitation.id}", "token": "t"},
        )
    )
    notification = Notification(workspace_id=ws, recipient=member.id, kind="mention", payload={})
    db.add(notification)
    await db.flush()
    db.add(
        Job(
            workspace_id=ws,
            kind="send_email",
            status="done",
            payload={"key": f"notification:{notification.id}"},
            result={"status": "failed", "error": f"refused: {email}"},
        )
    )
    db.add(
        AuditEntry(
            workspace_id=ws,
            actor=f"web:{uid}",
            action="member.invited",
            target=email,
            detail={"owner": email.upper()},
        )
    )
    await db.commit()
    return member.id


async def test_the_confirmation_must_be_the_account_email(client, db):
    ws = await _instance(db)
    ana = await _person(db, "ana", {ws: Role.EDITOR})
    r = await _delete(client, ana, "someone@example.org")
    assert r.status_code == 422 and r.json()["code"] == "confirmation_mismatch", r.text
    assert await _count(db, AuthUser, AuthUser.id == "u-ana") == 1
    assert (await client.get("/v1/me", headers=ana)).status_code == 200
    # case and spaces do not matter
    assert (await _delete(client, ana, "  ANA@Example.org ")).status_code == 204


async def test_only_a_web_session_deletes_an_account(client, db):
    ws = await _instance(db)
    await _person(db, "ana", {ws: Role.EDITOR})
    r = await _delete(client, {"Authorization": "Bearer rdj_abc_def"}, "ana@example.org")
    assert r.status_code == 403
    r = await _delete(client, {"Authorization": "Bearer nonsense"}, "ana@example.org")
    assert r.status_code == 401
    assert await _count(db, AuthUser, AuthUser.id == "u-ana") == 1


async def test_a_signed_in_person_without_a_workspace_can_still_leave(client, db):
    nobody = await _person(db, "nobody", {})
    preview = (await client.get("/v1/me/deletion", headers=nobody)).json()
    assert preview == {"email": "nobody@example.org", "blockers": [], "deletes": [], "leaves": []}
    assert (await _delete(client, nobody, "nobody@example.org")).status_code == 204
    # nobody joined anything on the way
    assert await _count(db, Member, Member.user_id == "u-nobody") == 0


async def test_the_sole_owner_of_a_shared_workspace_must_hand_it_over_first(client, db):
    team = await _workspace(db, "Shared crew")
    ana = await _person(db, "ana", {team: Role.OWNER})
    await _person(db, "ben", {team: Role.EDITOR})
    preview = (await client.get("/v1/me/deletion", headers=ana)).json()
    blocker = {
        "code": "sole_owner",
        "workspace_id": str(team),
        "workspace_name": "Shared crew",
    }
    assert preview["blockers"] == [blocker] and preview["deletes"] == []

    r = await _delete(client, ana, "ana@example.org")
    assert r.status_code == 409, r.text
    assert r.json()["code"] == "account_deletion_blocked" and r.json()["blockers"] == [blocker]
    assert await _count(db, Member, Member.workspace_id == team) == 2
    assert await _count(db, StoragePurge) == 0

    # the way out: make the other person an owner (what the Team screen does)
    ben_id = (await db.execute(select(Member.id).where(Member.user_id == "u-ben"))).scalar_one()
    r = await client.patch(f"/v1/members/{ben_id}", headers=ana, json={"role": "owner"})
    assert r.status_code == 200, r.text
    assert (await _delete(client, ana, "ana@example.org")).status_code == 204
    assert await _count(db, Member, Member.workspace_id == team) == 1
    assert await _count(db, Workspace, Workspace.id == team) == 1
    assert await _count(db, StoragePurge) == 0


async def test_a_workspace_of_one_goes_and_nothing_of_the_person_stays(client, db, tmp_path):
    from lightwake_api.main import app

    shared = await _instance(db)
    solo = await _workspace(db, "Ana alone")
    ana = await _person(db, "ana", {solo: Role.OWNER, shared: Role.EDITOR}, active=solo)
    await _person(db, "ben", {shared: Role.EDITOR})

    # a workspace with one real row of every kind, files included
    imported = await client.post("/v1/import/v0", headers=ana, json=EXAMPLE)
    assert imported.status_code == 201, imported.text
    slug = imported.json()["slug"]
    pid = (
        await db.execute(
            select(Project.id).where(Project.workspace_id == solo, Project.slug == slug)
        )
    ).scalar_one()
    await db.commit()
    await seed_rows(OWNER, app.state.app_factory, app.state.storage, solo, slug, pid, "ana-solo")
    ana_in_shared = await _private_rows(db, shared, "ana")
    await _private_rows(db, shared, "ben")
    ben_member = (await db.execute(select(Member.id).where(Member.user_id == "u-ben"))).scalar_one()
    # somebody else's comment that names her, and one of hers, on a project of the shared space
    project = Project(workspace_id=shared, slug="kept", title="Kept")
    db.add(project)
    await db.flush()
    talk = CommentThread(
        workspace_id=shared, project_id=project.id, anchor_kind="canvas", status="open"
    )
    db.add(talk)
    await db.flush()
    naming = Comment(
        workspace_id=shared,
        thread_id=talk.id,
        author=ben_member,
        body=f"ask @[Ana García]({ana_in_shared}) and @[Ben]({ben_member})",
        mentions=[ana_in_shared, ben_member],
    )
    hers = Comment(workspace_id=shared, thread_id=talk.id, author=ana_in_shared, body="I will")
    long_name = Comment(
        workspace_id=shared,
        thread_id=talk.id,
        author=ben_member,
        body=f"@[{'x' * 150}]({ana_in_shared}) too",
        mentions=[ana_in_shared],
    )
    # names an import left as plain text, for people who were not members when it ran
    imported_hers = Comment(
        workspace_id=shared, thread_id=talk.id, body="old", author_name=" ANA ", mentions=[]
    )
    imported_other = Comment(
        workspace_id=shared, thread_id=talk.id, body="old", author_name="Ana Other", mentions=[]
    )
    imported_talk = CommentThread(
        workspace_id=shared,
        project_id=project.id,
        anchor_kind="canvas",
        status="resolved",
        created_by_name="Ana",
        resolved_by_name="Somebody Else",
    )
    db.add_all([naming, hers, long_name, imported_hers, imported_other, imported_talk])
    await db.flush()
    told = Notification(
        workspace_id=shared,
        recipient=ben_member,
        kind="mention",
        payload={"comment_id": str(naming.id), "excerpt": "ask @Ana García and @Ben"},
    )
    db.add(told)
    await db.commit()
    naming_id, hers_id, long_id, told_id = naming.id, hers.id, long_name.id, told.id
    imported_ids = imported_hers.id, imported_other.id, imported_talk.id

    # a workspace she never was in, or left long ago, still has her address in its audit trail
    former = await _workspace(db, "Left long ago")
    db.add(
        AuditEntry(
            workspace_id=former,
            actor="web:u-someone",
            action="member.removed",
            target="ana@example.org",
            detail={},
        )
    )
    await db.commit()

    before_solo = await _rows_of_workspace(db, solo)
    filled = [t for t, n in before_solo.items() if n]
    assert len(filled) > 25, filled  # a thin seed would prove little about the cascade
    before_shared = await _rows_of_workspace(db, shared)
    await db.commit()

    preview = (await client.get("/v1/me/deletion", headers=ana)).json()
    assert [w["id"] for w in preview["deletes"]] == [str(solo)]
    assert [w["id"] for w in preview["leaves"]] == [str(shared)]
    assert (await client.get("/v1/me", headers=ana)).status_code == 200  # now cached

    assert (await _delete(client, ana, "ana@example.org")).status_code == 204
    assert (await client.get("/v1/me", headers=ana)).status_code == 401  # at once, cache and all
    db.expire_all()

    # the workspace of one: gone from every table, its files noted for the worker
    assert await _count(db, Workspace, Workspace.id == solo) == 0
    left = {t: n for t, n in (await _rows_of_workspace(db, solo)).items() if n}
    assert left == {}
    assert list((await db.execute(select(StoragePurge.purged_workspace_id))).scalars()) == [solo]

    # the login and everything that was only hers, in the workspace that stays
    for model, column in [
        (AuthUser, AuthUser.id),
        (AuthSession, AuthSession.userId),
        (AuthAccount, AuthAccount.userId),
        (Member, Member.user_id),
        (AssistantThread, AssistantThread.user_id),
        (CineNote, CineNote.user_id),
        (CaptureReceipt, CaptureReceipt.user_id),
        (McpToken, McpToken.user_id),
    ]:
        assert await _count(db, model, column == "u-ana") == 0, model.__tablename__
        if model not in (AuthAccount,):
            assert await _count(db, model, column == "u-ben") >= 1, model.__tablename__
    assert await _count(db, AuthAccount, AuthAccount.userId == "u-ben") == 1
    assert await _count(db, Invitation, Invitation.email == "ana@example.org") == 0
    assert await _count(db, Invitation, Invitation.email == "ben@example.org") == 1
    assert {v for v in (await db.execute(select(AuthVerification.id))).scalars()} == {"v-ben"}
    # Ben keeps his two queued mails (invitation and notification); hers are gone
    assert await _count(db, Job, Job.workspace_id == shared, Job.kind == "send_email") == 2

    # no table holds her address any more (the audit trail stays, without it)
    for table in Base.metadata.sorted_tables:
        found = (
            await db.execute(
                text(
                    f'SELECT count(*) FROM "{table.name}" t '
                    "WHERE strpos(lower(t::text), 'ana@example.org') > 0"
                )
            )
        ).scalar_one()
        assert found == 0, table.name
    assert (
        await _count(
            db, AuditEntry, AuditEntry.workspace_id == shared, AuditEntry.actor == "web:u-ana"
        )
        >= 1
    )

    # comments stay, without her name
    naming = await db.get(Comment, naming_id)
    assert naming.body == f"ask @— and @[Ben]({ben_member})"
    assert naming.mentions == [ben_member] and naming.author == ben_member
    hers = await db.get(Comment, hers_id)
    assert hers.body == "I will" and hers.author is None
    assert (await db.get(Comment, long_id)).body == "@\u2014 too"
    assert (await db.get(Notification, told_id)).payload["excerpt"] == "ask @\u2014 and @Ben"
    imported_hers, imported_other, imported_talk = imported_ids
    assert (await db.get(Comment, imported_hers)).author_name is None
    assert (await db.get(Comment, imported_other)).author_name == "Ana Other"
    imported_talk = await db.get(CommentThread, imported_talk)
    assert imported_talk.created_by_name is None
    assert imported_talk.resolved_by_name == "Somebody Else"

    # the identity provider's copy of her in the workspace she only LEAVES is gone too
    assert await _count(db, ScimUser, ScimUser.workspace_id == shared) == 1  # Ben's remains
    assert (
        await _count(
            db, ScimUser, ScimUser.workspace_id == shared, ScimUser.user_name == "ana@example.org"
        )
        == 0
    )

    # nobody else lost a row: only what was hers went from the shared workspace
    after_shared = await _rows_of_workspace(db, shared)
    lost = {t: before_shared[t] - n for t, n in after_shared.items() if before_shared[t] != n}
    assert lost == {
        "members": 1,
        "assistant_threads": 1,
        "assistant_messages": 1,
        "cine_notes": 1,
        "capture_receipts": 1,
        "mcp_tokens": 1,
        "invitations": 1,
        "scim_users": 1,
        "notifications": 1,
        "jobs": 2,
    }


async def test_the_instance_workspace_is_not_deleted_while_others_exist(client, db):
    await _workspace(db, "Another company")
    preview = (await client.get("/v1/me/deletion")).json()
    assert [b["code"] for b in preview["blockers"]] == ["instance_workspace"]
    r = await _delete(client, {}, "dev@localhost")
    assert r.status_code == 409, r.text


async def test_the_only_person_of_an_instance_takes_its_workspace_along(client, db):
    ws = await _instance(db)
    await db.commit()
    assert (await _delete(client, {}, "dev@localhost")).status_code == 204
    db.expire_all()
    assert await _count(db, Workspace, Workspace.id == ws) == 0


class _Billing:
    """What Cloud answers: a subscription that would keep billing on a workspace they own."""

    def __init__(self) -> None:
        self.asked: list[tuple[str, list[uuid.UUID]]] = []

    async def editor_seat_limit(self, workspace_id):
        return None

    async def allows(self, workspace_id, feature):
        return False

    async def account_deletion_blockers(self, session, user_id, owned_workspace_ids):
        self.asked.append((user_id, list(owned_workspace_ids)))
        return [DeletionBlocker("subscription_active", w) for w in owned_workspace_ids]


async def test_the_edition_can_hold_a_deletion_back(client, db):
    paid = await _workspace(db, "Paid")
    shared = await _instance(db)
    ana = await _person(db, "ana", {paid: Role.OWNER, shared: Role.EDITOR}, active=paid)
    both = await _workspace(db, "Co-owned")
    db.add(Member(workspace_id=both, user_id="u-ana", email="ana@example.org", role=Role.OWNER))
    await _person(db, "ben", {both: Role.OWNER})
    billing = _Billing()
    get_extensions().entitlements = billing
    r = await _delete(client, ana, "ana@example.org")
    assert r.status_code == 409, r.text
    assert {(b["code"], b["workspace_name"]) for b in r.json()["blockers"]} == {
        ("subscription_active", "Paid"),
        ("subscription_active", "Co-owned"),
    }
    # all she owns, the co-owned one she would only leave included; not where she only edits
    assert [(who, set(owned)) for who, owned in billing.asked] == [("u-ana", {paid, both})]
    db.expire_all()
    assert await _count(db, AuthUser, AuthUser.id == "u-ana") == 1


async def test_an_edition_that_cannot_answer_blocks_the_deletion(client, db):
    ws = await _instance(db)
    ana = await _person(db, "ana", {ws: Role.EDITOR})
    get_extensions().entitlements = OldEntitlements()
    r = await _delete(client, ana, "ana@example.org")
    assert r.status_code == 409, r.text
    assert [b["code"] for b in r.json()["blockers"]] == ["billing_unchecked"]


async def test_an_answer_inherited_from_another_edition_does_not_count(client, db):
    """A billing edition built on Community's class must not inherit its "nothing blocks"."""

    class _Inherits(CommunityEntitlements):
        pass

    ws = await _instance(db)
    ana = await _person(db, "ana", {ws: Role.EDITOR})
    get_extensions().entitlements = _Inherits(get_extensions().edition)
    r = await _delete(client, ana, "ana@example.org")
    assert r.status_code == 409, r.text
    assert [b["code"] for b in r.json()["blockers"]] == ["billing_unchecked"]


async def test_the_answer_expires_the_sign_in_cookies(client, db):
    ws = await _instance(db)
    await _person(db, "ana", {ws: Role.EDITOR})
    cookies = (
        "better-auth.session_token=tok-ana.signature; better-auth.session_data.0=x; theme=dark"
    )
    r = await _delete(client, {"Cookie": cookies}, "ana@example.org")
    assert r.status_code == 204, r.text
    expired = {h.split("=", 1)[0]: h.lower() for h in r.headers.get_list("set-cookie")}
    assert set(expired) == {
        "better-auth.session_token",
        "__Secure-better-auth.session_token",
        "better-auth.session_data",
        "__Secure-better-auth.session_data",
        "better-auth.session_data.0",
    }
    for name, header in expired.items():
        assert "max-age=0" in header and "path=/" in header, header
        assert ("secure" in header.split("; ")) == name.startswith("__Secure-"), header


async def test_a_refused_deletion_leaves_the_cookies_alone(client, db):
    ws = await _instance(db)
    ana = await _person(db, "ana", {ws: Role.EDITOR})
    r = await _delete(client, ana, "someone@example.org")
    assert r.status_code == 422 and "set-cookie" not in r.headers


async def test_a_role_cached_before_losing_ownership_changes_no_roles(client, db):
    """The API keeps an actor for 15 s: who is an owner is read again from the row."""
    team = await _workspace(db, "Shared crew")
    ana = await _person(db, "ana", {team: Role.OWNER})
    await _person(db, "ben", {team: Role.OWNER})
    assert (await client.get("/v1/me", headers=ana)).json()["role"] == "owner"  # now cached
    await db.execute(text("UPDATE members SET role = 'editor' WHERE user_id = 'u-ana'"))
    await db.commit()
    ben_id = (await db.execute(select(Member.id).where(Member.user_id == "u-ben"))).scalar_one()
    for role in ("editor", "owner"):
        r = await client.patch(f"/v1/members/{ben_id}", headers=ana, json={"role": role})
        assert r.status_code == 403, r.text
    db.expire_all()
    assert (
        await db.execute(select(Member.role).where(Member.user_id == "u-ben"))
    ).scalar_one() == "owner"


async def test_the_scans_do_not_hold_the_membership_lock(client, db, monkeypatch):
    """They read whole tables or whole workspaces: they run before the lock that every join
    waits for, and not at all when the deletion is refused up front."""
    from lightwake_domain.services import accounts

    order: list[str] = []

    def spy(name: str, label: str) -> None:
        real = getattr(accounts, name)

        async def wrapped(*args):
            order.append(label)
            return await real(*args)

        monkeypatch.setattr(accounts, name, wrapped)

    for name, label in [
        ("_redact_audit", "audit"),
        ("_scrub_workspace", "workspace"),
        ("_delete_sign_in_links", "links"),
        ("_delete_private_rows", "private"),
        ("_find_invitations", "invitations"),
        ("lock_memberships", "lock"),
    ]:
        spy(name, label)
    ws = await _instance(db)
    ana = await _person(db, "ana", {ws: Role.EDITOR})
    assert (await _delete(client, ana, "someone@example.org")).status_code == 422
    assert order == []
    assert (await _delete(client, ana, "ana@example.org")).status_code == 204
    assert order == ["audit", "workspace", "links", "private", "invitations", "lock"]


async def test_a_refusal_under_the_lock_undoes_the_redaction(client, db):
    """Something may change between the first look and the lock: nothing must stay redacted."""

    class _LateBlock(_Billing):
        async def account_deletion_blockers(self, session, user_id, owned_workspace_ids):
            self.asked.append((user_id, list(owned_workspace_ids)))
            return [] if len(self.asked) == 1 else [DeletionBlocker("subscription_active")]

    ws = await _instance(db)
    ana = await _person(db, "ana", {ws: Role.EDITOR})
    await _private_rows(db, ws, "ana")
    mine = (await db.execute(select(Member.id).where(Member.user_id == "u-ana"))).scalar_one()
    project = Project(workspace_id=ws, slug="p", title="P")
    db.add(project)
    await db.flush()
    talk = CommentThread(
        workspace_id=ws, project_id=project.id, anchor_kind="canvas", status="open"
    )
    db.add(talk)
    await db.flush()
    note = Comment(workspace_id=ws, thread_id=talk.id, body=f"@[Ana]({mine})", mentions=[mine])
    db.add(note)
    await db.commit()
    note_id = note.id
    billing = _LateBlock()
    get_extensions().entitlements = billing
    assert (await _delete(client, ana, "ana@example.org")).status_code == 409
    assert len(billing.asked) == 2
    db.expire_all()
    assert await _count(db, AuditEntry, AuditEntry.target == "ana@example.org") == 1
    assert (await db.get(Comment, note_id)).body == f"@[Ana]({mine})"
    assert await _count(db, AuthVerification) == 1
    assert await _count(db, Job, Job.kind == "send_email") == 2


class _RevokingMetering:
    """A metering with the optional `revoke_gateway_key` companion. Remembers whether each
    workspace was already gone from the database when it was asked (the deletion had committed)."""

    def __init__(self, answers: dict[uuid.UUID, bool | Exception] | None = None) -> None:
        self.answers = answers or {}
        self.asked: list[uuid.UUID] = []
        self.gone_when_asked: list[bool] = []

    async def revoke_gateway_key(self, workspace_id: uuid.UUID) -> bool:
        self.asked.append(workspace_id)
        engine = create_async_engine(OWNER)
        async with AsyncSession(engine) as s:
            left = await _count(s, Workspace, Workspace.id == workspace_id)
        await engine.dispose()
        self.gone_when_asked.append(left == 0)
        answer = self.answers.get(workspace_id, True)
        if isinstance(answer, Exception):
            raise answer
        return answer


async def test_the_gateway_key_of_each_deleted_workspace_is_revoked_after_the_commit(client, db):
    shared = await _instance(db)
    one = await _workspace(db, "Ana one")
    two = await _workspace(db, "Ana two")
    ana = await _person(db, "ana", {one: Role.OWNER, two: Role.OWNER, shared: Role.EDITOR})
    await _person(db, "ben", {shared: Role.EDITOR})
    meter = get_extensions().metering = _RevokingMetering()
    assert (await _delete(client, ana, "ana@example.org")).status_code == 204
    assert set(meter.asked) == {one, two} and len(meter.asked) == 2
    assert meter.gone_when_asked == [True, True]  # asked after the commit, never inside it


async def test_a_failing_or_refused_revoke_never_fails_the_deletion(client, db):
    shared = await _instance(db)
    one = await _workspace(db, "Ana one")
    two = await _workspace(db, "Ana two")
    three = await _workspace(db, "Ana three")
    ana = await _person(
        db, "ana", {one: Role.OWNER, two: Role.OWNER, three: Role.OWNER, shared: Role.EDITOR}
    )
    await _person(db, "ben", {shared: Role.EDITOR})
    meter = get_extensions().metering = _RevokingMetering(
        {one: RuntimeError("gateway down"), two: False}
    )
    assert (await _delete(client, ana, "ana@example.org")).status_code == 204
    assert set(meter.asked) == {one, two, three}  # one failure does not stop the others
    db.expire_all()
    assert await _count(db, AuthUser, AuthUser.id == "u-ana") == 0


async def test_a_refused_deletion_revokes_nothing(client, db):
    await _workspace(db, "Another company")
    meter = get_extensions().metering = _RevokingMetering()
    assert (await _delete(client, {}, "dev@localhost")).status_code == 409
    assert meter.asked == []


async def test_community_without_the_companion_deletes_as_before(client, db):
    ws = await _instance(db)
    await db.commit()
    assert not hasattr(get_extensions().metering, "revoke_gateway_key")
    assert (await _delete(client, {}, "dev@localhost")).status_code == 204
    db.expire_all()
    assert await _count(db, Workspace, Workspace.id == ws) == 0
