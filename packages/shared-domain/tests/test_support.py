# SPDX-License-Identifier: AGPL-3.0-or-later
"""Support tickets through the `SupportDesk` extension point (ADR-046). Community has no desk; a fake
desk stands in for an edition's (Cloud's lives in its own repository) to check what the base hands
it: the session's person, a context frozen from the session, cleaned text, and nothing else.
No database: the desk owns the storage."""

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
import uuid

import pytest

from lightwake_domain.auth import Actor
from lightwake_domain.enums import Role
from lightwake_domain.errors import (
    ForbiddenError,
    NotFoundError,
    SupportUnavailableError,
    ValidationError,
)
from lightwake_domain.extensions import (
    SupportContext,
    SupportDesk,
    SupportMessage,
    SupportThread,
    SupportTicket,
    get_extensions,
    reset_extensions,
)
from lightwake_domain.extensions.community import NoSupportDesk
from lightwake_domain.services import support

NOW = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)


@dataclass
class FakeDesk:
    opened: list[tuple[SupportContext, str, str, str]] = field(default_factory=list)
    replies: list[tuple[str, uuid.UUID, str]] = field(default_factory=list)
    tickets: dict[uuid.UUID, tuple[str, SupportTicket]] = field(default_factory=dict)

    def available(self) -> bool:
        return True

    async def open_ticket(
        self, context: SupportContext, kind: str, subject: str, body: str
    ) -> SupportTicket:
        self.opened.append((context, kind, subject, body))
        ticket = SupportTicket(uuid.uuid4(), kind, subject, "new", NOW, NOW, 1)
        self.tickets[ticket.id] = (context.user_id, ticket)
        return ticket

    async def my_tickets(self, user_id: str) -> Sequence[SupportTicket]:
        return [t for owner, t in self.tickets.values() if owner == user_id]

    async def thread(self, user_id: str, ticket_id: uuid.UUID) -> SupportThread | None:
        found = self.tickets.get(ticket_id)
        if found is None or found[0] != user_id:
            return None
        return SupportThread(found[1], [SupportMessage(uuid.uuid4(), "user", "hola", NOW)])

    async def reply(self, user_id: str, ticket_id: uuid.UUID, body: str) -> SupportMessage | None:
        found = self.tickets.get(ticket_id)
        if found is None or found[0] != user_id:
            return None
        self.replies.append((user_id, ticket_id, body))
        return SupportMessage(uuid.uuid4(), "user", body, NOW)


@pytest.fixture
def desk():
    reset_extensions()
    fake = FakeDesk()
    get_extensions().support = fake
    yield fake
    reset_extensions()


def _actor(user: str = "u-ana", role: Role = Role.EDITOR) -> Actor:
    return Actor(workspace_id=uuid.UUID(int=7), user_id=user, role=role)


def test_the_fake_and_community_satisfy_the_protocol() -> None:
    assert isinstance(FakeDesk(), SupportDesk)
    assert isinstance(NoSupportDesk(), SupportDesk)


async def test_community_has_no_desk() -> None:
    reset_extensions()
    try:
        assert support.desk_info() == {"available": False}
        assert await support.my_tickets(_actor()) == []
        with pytest.raises(SupportUnavailableError):
            await support.open_ticket(_actor(), kind="problem", subject="a", body="b")
        with pytest.raises(SupportUnavailableError):
            await support.get_thread(_actor(), uuid.uuid4())
        with pytest.raises(SupportUnavailableError):
            await support.reply(_actor(), uuid.uuid4(), "b")
    finally:
        reset_extensions()


async def test_the_context_is_frozen_from_the_session_and_the_text_is_cleaned(desk) -> None:
    out = await support.open_ticket(
        _actor(),
        kind="problem",
        subject="  No   guarda\x00 el plano\n ",
        body="  Al pulsar guardar\n\nno pasa nada \x07 ",
        path="/p/faro/planos/1.1",
        locale="en",
    )
    context, kind, subject, body = desk.opened[0]
    assert context == SupportContext(
        user_id="u-ana",
        workspace_id=uuid.UUID(int=7),
        role="editor",
        edition="community",
        locale="en",
        path="/p/faro/planos/1.1",
    )
    assert (kind, subject, body) == (
        "problem",
        "No guarda el plano",
        "Al pulsar guardar\n\nno pasa nada",
    )
    assert out["status"] == "new" and out["created_at"] == NOW.isoformat()


@pytest.mark.parametrize("path", ["https://evil.example/x", "//evil.example", "planos", "/a\x01b"])
async def test_a_path_that_is_not_a_studio_path_is_dropped(desk, path) -> None:
    await support.open_ticket(_actor(), kind="idea", subject="s", body="b", path=path)
    assert desk.opened[0][0].path is None


async def test_an_unknown_locale_falls_back_to_spanish(desk) -> None:
    await support.open_ticket(_actor(), kind="idea", subject="s", body="b", locale="fr")
    assert desk.opened[0][0].locale == "es"


@pytest.mark.parametrize(
    ("kind", "subject", "body"),
    [
        ("complaint", "s", "b"),
        ("problem", "   ", "b"),
        ("problem", "s", " \n "),
        ("problem", "x" * (support.MAX_SUBJECT + 1), "b"),
        ("problem", "s", "x" * (support.MAX_BODY + 1)),
    ],
)
async def test_bad_tickets_never_reach_the_desk(desk, kind, subject, body) -> None:
    with pytest.raises(ValidationError):
        await support.open_ticket(_actor(), kind=kind, subject=subject, body=body)
    assert desk.opened == []


async def test_a_person_only_ever_reaches_their_own_tickets(desk) -> None:
    mine = await support.open_ticket(_actor("u-ana"), kind="question", subject="s", body="b")
    ticket_id = uuid.UUID(mine["id"])
    assert [t["id"] for t in await support.my_tickets(_actor("u-ana"))] == [mine["id"]]
    # a teammate in the same workspace, even the owner, sees nothing and cannot name it
    boss = _actor("u-boss", Role.OWNER)
    assert await support.my_tickets(boss) == []
    with pytest.raises(NotFoundError):
        await support.get_thread(boss, ticket_id)
    with pytest.raises(NotFoundError):
        await support.reply(boss, ticket_id, "me too")
    thread = await support.get_thread(_actor("u-ana"), ticket_id)
    assert thread["ticket"]["id"] == mine["id"] and thread["messages"][0]["sender"] == "user"
    sent = await support.reply(_actor("u-ana"), ticket_id, "  más datos  ")
    assert sent["body"] == "más datos"
    assert desk.replies == [("u-ana", ticket_id, "más datos")]


async def test_a_viewer_can_ask_but_a_client_cannot_since_no_bell_would_tell_them(desk) -> None:
    await support.open_ticket(_actor("u-v", Role.VIEWER), kind="question", subject="s", body="b")
    client = _actor("u-c", Role.CLIENT)
    with pytest.raises(ForbiddenError):
        await support.open_ticket(client, kind="question", subject="s", body="b")
    with pytest.raises(ForbiddenError):
        await support.my_tickets(client)
    assert len(desk.opened) == 1


async def test_a_deleted_account_is_forgotten_by_a_desk_that_can(desk) -> None:
    forgotten: list[str] = []

    async def forget(user_id: str) -> None:
        forgotten.append(user_id)

    desk.forget = forget  # the optional companion
    await support.forget_person("u-ana")
    assert forgotten == ["u-ana"]


async def test_forgetting_never_fails_the_deletion(desk) -> None:
    async def forget(user_id: str) -> None:
        raise RuntimeError("desk down")

    desk.forget = forget
    await support.forget_person("u-ana")  # logged, not raised


async def test_community_has_nothing_to_forget() -> None:
    reset_extensions()
    await support.forget_person("u-ana")
