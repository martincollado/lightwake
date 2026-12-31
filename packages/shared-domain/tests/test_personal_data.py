# SPDX-License-Identifier: AGPL-3.0-or-later
"""The personal data export (ADR-055): what is in it, what must never be, and that a new column
about a person cannot be forgotten."""

from datetime import UTC, datetime, timedelta
import json
import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_domain.enums import Role
from lightwake_domain.errors import NotFoundError
from lightwake_domain.persistence.cine_models import CineNote
from lightwake_domain.persistence.models import (
    AssistantMessage,
    AssistantThread,
    AuditEntry,
    AuditEvent,
    AuthAccount,
    AuthSession,
    AuthUser,
    CaptureReceipt,
    ClientShare,
    Comment,
    CommentThread,
    GearModel,
    Generation,
    Invitation,
    McpToken,
    Member,
    Notification,
    NotificationPref,
    Place,
    Project,
    ProjectBrief,
    ProjectMember,
    Proposal,
    ScimUser,
    SpaceKey,
    Team,
    TeamMember,
)
from lightwake_domain.persistence.oauth_models import McpOAuthClient, McpOAuthGrant
from lightwake_domain.services import accounts, personal_data

#: values that must never reach an export, wherever they are stored
SECRETS = [
    "SENTINEL-SESSION-TOKEN",
    "SENTINEL-ACCESS-TOKEN",
    "SENTINEL-REFRESH-TOKEN",
    "SENTINEL-ID-TOKEN",
    "SENTINEL-PASSWORD-HASH",
    "SENTINEL-TOKEN-HASH",
    "SENTINEL-SALT",
    "SENTINEL-SHARE-HASH",
    "SENTINEL-INVITE-HASH",
    "SENTINEL-SUSPENSION-REASON",
]
OTHERS = [  # other people's data
    "bob@example.org",
    "SENTINEL-BOB-COMMENT",
    "SENTINEL-BOB-NOTE",
    "SENTINEL-BOB-CHAT",
    "Bob Builder",
    "SENTINEL-BOB-EXCERPT",
    "SENTINEL-BOB-PLACE",
]


async def _seed(engines) -> dict[str, uuid.UUID]:
    """Ana (editor) and Bob in workspace A; Ana also owns workspace B on her own."""
    now = datetime.now(UTC)
    async with AsyncSession(engines[0]) as s, s.begin():
        from lightwake_domain.persistence.models import Workspace

        a, b = Workspace(name="Studio A"), Workspace(name="Ana's own")
        s.add_all([a, b])
        await s.flush()
        s.add_all(
            [
                AuthUser(
                    id="ana",
                    email="ana@example.org",
                    name="Ana",
                    emailVerified=True,
                    suspended_at=now,
                    suspended_reason="SENTINEL-SUSPENSION-REASON",
                ),
                AuthUser(id="bob", email="bob@example.org", name="Bob Builder", emailVerified=True),
            ]
        )
        await s.flush()
        ana_a = Member(
            workspace_id=a.id, user_id="ana", email="ana@example.org", name="Ana", role=Role.EDITOR
        )
        bob_a = Member(
            workspace_id=a.id,
            user_id="bob",
            email="bob@example.org",
            name="Bob Builder",
            role=Role.OWNER,
        )
        ana_b = Member(workspace_id=b.id, user_id="ana", email="ana@example.org", role=Role.OWNER)
        s.add_all([ana_a, bob_a, ana_b])
        project = Project(workspace_id=a.id, slug="film", title="The film")
        s.add(project)
        await s.flush()
        s.add_all(
            [
                AuthSession(
                    id="s1",
                    token="SENTINEL-SESSION-TOKEN",
                    userId="ana",
                    expiresAt=now + timedelta(days=1),
                    ipAddress="203.0.113.7",
                    userAgent="TestAgent/1",
                    active_workspace_id=a.id,
                ),
                AuthAccount(
                    id="acc1",
                    accountId="google-123",
                    providerId="google",
                    userId="ana",
                    accessToken="SENTINEL-ACCESS-TOKEN",
                    refreshToken="SENTINEL-REFRESH-TOKEN",
                    idToken="SENTINEL-ID-TOKEN",
                    password="SENTINEL-PASSWORD-HASH",
                ),
                McpToken(
                    workspace_id=a.id,
                    user_id="ana",
                    name="My laptop",
                    prefix="rdj_abc",
                    salt="SENTINEL-SALT",
                    token_hash="SENTINEL-TOKEN-HASH",
                ),
                SpaceKey(
                    workspace_id=b.id,
                    user_id="ana",
                    name="Aerset",
                    prefix="lws_abc",
                    salt="SENTINEL-SALT",
                    token_hash="SENTINEL-TOKEN-HASH",
                    scopes=["projects:create"],
                    monthly_quota=5,
                ),
            ]
        )
        client = McpOAuthClient(client_name="Claude", redirect_uris=["https://claude.example/cb"])
        s.add(client)
        await s.flush()
        s.add(
            McpOAuthGrant(
                workspace_id=a.id, client_id=client.id, user_id="ana", scope="lightwake:read"
            )
        )
        team = Team(workspace_id=a.id, name="Camera")
        s.add(team)
        await s.flush()
        s.add_all(
            [
                TeamMember(workspace_id=a.id, team_id=team.id, member_id=ana_a.id),
                TeamMember(workspace_id=a.id, team_id=team.id, member_id=bob_a.id),
                ProjectMember(
                    workspace_id=a.id, project_id=project.id, member_id=ana_a.id, role="editor"
                ),
                NotificationPref(
                    workspace_id=a.id, member_id=ana_a.id, kind="mention", in_app=True, email=True
                ),
                Notification(
                    workspace_id=a.id,
                    recipient=ana_a.id,
                    kind="approval_request",
                    project_id=project.id,
                    payload={
                        "generation_id": "g1",
                        "label": "Music · part 2",
                        "cost": "1.20",
                        "excerpt": "SENTINEL-BOB-EXCERPT",
                        "requester": str(bob_a.id),
                        "by": str(bob_a.id),
                    },
                ),
                Notification(
                    workspace_id=a.id,
                    recipient=bob_a.id,
                    kind="mention",
                    payload={"excerpt": "SENTINEL-BOB-EXCERPT"},
                ),
            ]
        )
        thread = CommentThread(
            workspace_id=a.id,
            project_id=project.id,
            anchor_kind="canvas",
            status="resolved",
            created_by=bob_a.id,
            resolved_by=ana_a.id,
            resolved_at=now,
        )
        s.add(thread)
        await s.flush()
        s.add_all(
            [
                Comment(
                    workspace_id=a.id,
                    thread_id=thread.id,
                    author=ana_a.id,
                    body=f"thanks @[Bob Builder]({bob_a.id}), shot 3 is fine",
                ),
                Comment(
                    workspace_id=a.id,
                    thread_id=thread.id,
                    author=bob_a.id,
                    body="SENTINEL-BOB-COMMENT",
                    mentions=[ana_a.id],
                ),
                ProjectBrief(workspace_id=a.id, project_id=project.id, updated_by=ana_a.id),
            ]
        )
        mine = AssistantThread(
            workspace_id=a.id,
            project_id=project.id,
            specialist="director",
            user_id="ana",
            title="Ideas",
        )
        his = AssistantThread(
            workspace_id=a.id, project_id=project.id, specialist="director", user_id="bob"
        )
        s.add_all([mine, his])
        await s.flush()
        s.add_all(
            [
                AssistantMessage(
                    workspace_id=a.id, thread_id=mine.id, role="user", content="Which lens?"
                ),
                AssistantMessage(
                    workspace_id=a.id,
                    thread_id=mine.id,
                    role="assistant",
                    content="A 35 mm.",
                    trace_id="t" * 32,
                ),
                AssistantMessage(
                    workspace_id=a.id, thread_id=his.id, role="user", content="SENTINEL-BOB-CHAT"
                ),
                CineNote(
                    workspace_id=a.id,
                    user_id="ana",
                    title="Lens notes",
                    body="Fast primes.",
                    language="en",
                    topics=["lenses"],
                ),
                CineNote(
                    workspace_id=a.id,
                    user_id="bob",
                    title="SENTINEL-BOB-NOTE",
                    body="x",
                    language="en",
                    topics=[],
                ),
                CaptureReceipt(
                    workspace_id=a.id,
                    user_id="ana",
                    idempotency_key="k1",
                    request_hash="h",
                    outcome="saved",
                ),
                Invitation(
                    workspace_id=b.id,
                    email="ANA@example.org",
                    role="editor",
                    token_hash="SENTINEL-INVITE-HASH",
                    expires_at=now + timedelta(days=3),
                ),
                ScimUser(
                    workspace_id=a.id,
                    user_name="ana@example.org",
                    display_name="Ana",
                    given_name="Ana",
                    family_name="Lopez",
                ),
                Place(workspace_id=a.id, owner_member_id=ana_a.id, name="Ana's kitchen"),
                Place(workspace_id=a.id, owner_member_id=bob_a.id, name="SENTINEL-BOB-PLACE"),
                AuditEntry(
                    workspace_id=a.id,
                    actor="web:ana",
                    action="member.invite",
                    target="bob@example.org",
                    detail={"email": "bob@example.org"},
                ),
                AuditEntry(
                    workspace_id=a.id, actor="web:bob", action="SENTINEL-BOB-ACTION", target="x"
                ),
                AuditEvent(
                    id=uuid.uuid4(),
                    product="lightwake",
                    env="dev",
                    category="security",
                    action="auth.login",
                    actor_type="user",
                    actor_id="ana",
                    ip="203.0.113.7",
                    user_agent="TestAgent/1",
                    details={"method": "google"},
                ),
                AuditEvent(
                    id=uuid.uuid4(),
                    product="lightwake",
                    env="dev",
                    category="user",
                    action="SENTINEL-BOB-EVENT",
                    actor_type="user",
                    actor_id="bob",
                ),
                Generation(
                    workspace_id=a.id,
                    project_id=project.id,
                    provider="gemini",
                    kind="image",
                    estimated_cost=1,
                    status="approved",
                    approved_by="web:ana",
                    approved_at=now,
                ),
                Proposal(
                    workspace_id=a.id,
                    project_id=project.id,
                    request="Add a drone shot",
                    created_by="web:ana",
                ),
                ClientShare(
                    workspace_id=a.id,
                    project_id=project.id,
                    label="For the client",
                    prefix="shr_abc",
                    salt="SENTINEL-SALT",
                    token_hash="SENTINEL-SHARE-HASH",
                    created_by="web:ana",
                    expires_at=now + timedelta(days=7),
                ),
                GearModel(
                    workspace_id=a.id,
                    brand="DJI",
                    model="Mini 5",
                    status="accepted",
                    accepted_by="web:ana",
                    accepted_at=now,
                ),
            ]
        )
        return {"a": a.id, "b": b.id, "project": project.id}


async def _export(engines, user_id: str = "ana") -> dict:
    async with AsyncSession(engines[0]) as s, s.begin():
        return await personal_data.export_personal_data(s, user_id=user_id)


def test_every_column_of_the_inventory_is_in_the_export_or_left_out_with_a_reason():
    assert set(accounts.USER_COLUMNS) - set(personal_data.COVERAGE) == set(), (
        "USER_COLUMNS gained a column: put its data in services/personal_data.py "
        "(and in COVERAGE), or say in COVERAGE why it is left out"
    )
    assert set(personal_data.COVERAGE) - set(accounts.USER_COLUMNS) == set(), "COVERAGE has strays"
    for column, how in personal_data.COVERAGE.items():
        assert how.isidentifier() or (how.startswith("omitted: ") and len(how) > 30), column


async def test_every_section_the_inventory_promises_is_in_the_export_and_has_data(engines):
    await _seed(engines)
    out = await _export(engines)
    sections = {v for v in personal_data.COVERAGE.values() if not v.startswith("omitted: ")}
    assert sections <= set(out), sections - set(out)
    empty = {name for name in sections if not out[name]}
    assert empty == set(), f"the seeded person has data for every section: {empty}"
    assert out["format"] == personal_data.FORMAT


async def test_it_is_json_and_holds_no_secret_and_nobody_elses_data(engines):
    await _seed(engines)
    out = await _export(engines)
    text = json.dumps(out)  # no `default=`: everything is already plain JSON
    for secret in SECRETS:
        assert secret not in text, secret
    for other in OTHERS:
        assert other not in text, other
    for column in ("token_hash", "salt", "password", "accessToken", "refreshToken", "idToken"):
        assert column not in text
    assert "suspended" not in text and "trace_id" not in text


async def test_what_is_the_persons_own_is_there(engines):
    ids = await _seed(engines)
    out = await _export(engines)
    assert out["account"]["email"] == "ana@example.org" and out["account"]["name"] == "Ana"
    assert [m["workspace_name"] for m in out["memberships"]] == ["Studio A", "Ana's own"]
    assert {m["role"] for m in out["memberships"]} == {"editor", "owner"}
    (session,) = out["sessions"]
    assert session["user_agent"] == "TestAgent/1" and "token" not in session
    assert out["linked_sign_ins"][0]["provider"] == "google"
    assert (
        out["mcp_tokens"][0]["name"] == "My laptop" and out["mcp_tokens"][0]["prefix"] == "rdj_abc"
    )
    assert out["space_keys"][0]["scopes"] == ["projects:create"]
    assert out["oauth_grants"][0]["client_name"] == "Claude"
    assert out["teams"][0]["team_name"] == "Camera"
    assert out["project_access"][0]["project_title"] == "The film"
    assert out["notification_prefs"][0]["email"] is True
    (note,) = out["notifications"]
    assert note["details"] == {"generation_id": "g1", "label": "Music · part 2", "cost": "1.20"}
    (comment,) = out["comments"]
    assert comment["body"] == "thanks @[mention], shot 3 is fine"  # their words, not Bob's name
    (mention,) = out["mentioned_in"]  # Bob's comment names her: where and when, not what it says
    assert set(mention) == {"id", "thread_id", "created_at", "workspace_id"}
    assert [t["resolved_by_you"] for t in out["comment_threads"]] == [True]
    assert [t["started_by_you"] for t in out["comment_threads"]] == [False]
    (chat,) = out["assistant_chats"]
    assert [m["content"] for m in chat["messages"]] == ["Which lens?", "A 35 mm."]
    assert out["private_notes"][0]["title"] == "Lens notes"
    assert out["invitations"][0]["workspace_id"] == str(ids["b"])
    assert out["identity_provider_records"][0]["family_name"] == "Lopez"
    assert [a["action"] for a in out["actions"]] == ["member.invite"]
    assert "target" not in out["actions"][0]  # it names Bob
    (event,) = out["audit_events"]  # hers only; `metadata` and `target_id` are not exported
    assert (event["action"], event["ip"], event["user_agent"]) == (
        "auth.login",
        "203.0.113.7",
        "TestAgent/1",
    )
    assert "metadata" not in event and "SENTINEL-BOB-EVENT" not in json.dumps(out)
    assert out["generations_approved"][0]["status"] == "approved"
    assert out["proposals"][0]["request"] == "Add a drone shot"
    assert out["client_shares"][0]["label"] == "For the client"
    assert out["gear_models_accepted"][0]["model"] == "Mini 5"
    assert out["briefs_edited"][0]["project_id"] == str(ids["project"])


async def test_bob_gets_his_own_and_not_anas(engines):
    await _seed(engines)
    out = await _export(engines, "bob")
    text = json.dumps(out)
    assert "SENTINEL-BOB-NOTE" in text and "SENTINEL-BOB-COMMENT" in text
    assert "ana@example.org" not in text and "Lens notes" not in text and "Which lens?" not in text
    assert [t["started_by_you"] for t in out["comment_threads"]] == [True]


async def test_an_unknown_account_is_not_found(engines):
    with pytest.raises(NotFoundError):
        await _export(engines, "nobody")


async def test_deleting_the_account_deletes_the_events_they_caused_and_only_those(engines):
    await _seed(engines)
    async with AsyncSession(engines[0]) as s, s.begin():
        await accounts._delete_private_rows(s, "ana")
    async with AsyncSession(engines[0]) as s:
        left = list((await s.execute(select(AuditEvent.actor_id))).scalars())
    assert left == ["bob"]
