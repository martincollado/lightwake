# SPDX-License-Identifier: AGPL-3.0-or-later
"""`/v1/support` (ADR-046, `SupportDesk`): Community answers that there is no desk and refuses the
writes with 409 `support_unavailable`; a fake desk stands in for an edition's to check that the
routes reach it with the session's person. The base never imports Cloud.

Database `lightwake_test_api_support` (or the TEST_* env vars).
"""

from datetime import UTC, datetime
import uuid

import pytest

from lightwake_domain.extensions import (
    SupportContext,
    SupportMessage,
    SupportThread,
    SupportTicket,
    get_extensions,
    reset_extensions,
)

from .conftest import database_urls, running_app

OWNER, APP = database_urls("api", "support")
NOW = datetime(2026, 12, 4, tzinfo=UTC)


class Desk:
    def __init__(self) -> None:
        self.contexts: list[SupportContext] = []
        self.ticket: SupportTicket | None = None

    def available(self) -> bool:
        return True

    async def open_ticket(self, context, kind, subject, body):
        self.contexts.append(context)
        self.ticket = SupportTicket(uuid.uuid4(), kind, subject, "new", NOW, NOW, 1)
        return self.ticket

    async def my_tickets(self, user_id):
        return [self.ticket] if self.ticket else []

    async def thread(self, user_id, ticket_id):
        if self.ticket is None or ticket_id != self.ticket.id:
            return None
        return SupportThread(self.ticket, [SupportMessage(uuid.uuid4(), "user", "b", NOW)])

    async def reply(self, user_id, ticket_id, body):
        if self.ticket is None or ticket_id != self.ticket.id:
            return None
        return SupportMessage(uuid.uuid4(), "user", body, NOW)


@pytest.fixture(scope="module")
async def client(tmp_path_factory):
    async with running_app(OWNER, APP, tmp_path_factory.mktemp("storage")) as c:
        yield c


@pytest.fixture
def desk():
    reset_extensions()
    fake = Desk()
    get_extensions().support = fake
    yield fake
    reset_extensions()


async def test_community_says_there_is_no_desk(client) -> None:
    reset_extensions()
    try:
        info = await client.get("/v1/support")
        assert info.json() == {"available": False}
        assert (await client.get("/v1/support/tickets")).json() == []
        r = await client.post(
            "/v1/support/tickets", json={"kind": "problem", "subject": "s", "body": "b"}
        )
        assert r.status_code == 409 and r.json()["code"] == "support_unavailable"
    finally:
        reset_extensions()


async def test_a_desk_is_reached_with_the_sessions_person(client, desk) -> None:
    r = await client.post(
        "/v1/support/tickets",
        json={
            "kind": "problem",
            "subject": " No guarda ",
            "body": "b",
            "path": "/p/x",
            "locale": "en",
        },
    )
    assert r.status_code == 201 and r.json()["subject"] == "No guarda"
    context = desk.contexts[0]
    assert context.role == "owner" and context.path == "/p/x" and context.locale == "en"
    ticket_id = r.json()["id"]
    assert [t["id"] for t in (await client.get("/v1/support/tickets")).json()] == [ticket_id]
    assert (await client.get(f"/v1/support/tickets/{ticket_id}")).json()["ticket"][
        "id"
    ] == ticket_id
    sent = await client.post(f"/v1/support/tickets/{ticket_id}/messages", json={"body": "más"})
    assert sent.status_code == 201 and sent.json()["sender"] == "user"
    missing = await client.get(f"/v1/support/tickets/{uuid.uuid4()}")
    assert missing.status_code == 404


async def test_an_unknown_kind_is_refused_before_the_desk(client, desk) -> None:
    r = await client.post(
        "/v1/support/tickets", json={"kind": "complaint", "subject": "s", "body": "b"}
    )
    assert r.status_code == 422 and desk.contexts == []
