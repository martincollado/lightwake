# SPDX-License-Identifier: AGPL-3.0-or-later
"""Suspension (ADR-054) at the MCP's door: a suspended person's token, a person of a suspended
workspace, and the instance key of a suspended workspace are refused with 403 and their code;
the same person's token in another workspace keeps working."""

import uuid

import httpx2
import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Route

from lightwake_domain.auth import Actor
from lightwake_domain.db import bind_workspace
from lightwake_domain.enums import Role
from lightwake_domain.persistence.models import AuthUser, Member, Workspace
from lightwake_domain.services import mcp_tokens, suspension
from lightwake_mcp.auth import Authenticator, AuthMiddleware

from .conftest import API_KEY

OP = "operator:ops@example.org"


async def _ok(request):
    return JSONResponse({"workspace": str(request.state.actor.workspace_id)})


@pytest.fixture
async def door(engines):
    factory = async_sessionmaker(engines, expire_on_commit=False)
    app = AuthMiddleware(Starlette(routes=[Route("/", _ok)]), Authenticator(factory, API_KEY))
    async with httpx2.AsyncClient(
        transport=httpx2.ASGITransport(app=app), base_url="http://mcp"
    ) as client:
        yield client


async def _setup(engines) -> tuple[uuid.UUID, uuid.UUID, str, str]:
    """`ana` is owner of two workspaces and holds a token in each."""
    async with AsyncSession(engines) as s, s.begin():
        a, b = Workspace(name="A"), Workspace(name="B")
        s.add_all([a, b])
        s.add(AuthUser(id="ana", email="ana@example.org", name="Ana", emailVerified=True))
        await s.flush()
        for ws in (a, b):
            s.add(Member(workspace_id=ws.id, user_id="ana", email="ana@example.org", role="owner"))
        await s.flush()
        tokens = []
        for ws in (a, b):
            await bind_workspace(s, ws.id)
            actor = Actor(workspace_id=ws.id, user_id="ana", role=Role.OWNER)
            tokens.append((await mcp_tokens.create(s, actor, "t"))[1])
        return a.id, b.id, tokens[0], tokens[1]


async def _run(engines, fn, *args, **kw):
    async with AsyncSession(engines) as s, s.begin():
        return await fn(s, *args, **kw)


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def test_a_suspended_workspace_refuses_its_token_and_the_key_but_not_another_workspace(
    engines, door
):
    a, b, in_a, in_b = await _setup(engines)
    assert (await door.get("/", headers=_bearer(in_a))).status_code == 200
    await _run(engines, suspension.suspend_workspace, a, reason="unpaid", operator=OP)
    res = await door.get("/", headers=_bearer(in_a))
    assert res.status_code == 403 and res.json()["error"] == "workspace_suspended"
    ok = await door.get("/", headers=_bearer(in_b))  # the same person, another workspace
    assert ok.status_code == 200 and ok.json()["workspace"] == str(b)


async def test_the_instance_key_is_refused_while_the_instance_workspace_is_suspended(engines, door):
    await _setup(engines)
    ok = await door.get("/", headers=_bearer(API_KEY))
    assert ok.status_code == 200
    instance = uuid.UUID(ok.json()["workspace"])  # the key acts in the instance's workspace
    await _run(engines, suspension.suspend_workspace, instance, reason="unpaid", operator=OP)
    res = await door.get("/", headers=_bearer(API_KEY))
    assert res.status_code == 403 and res.json()["error"] == "workspace_suspended"


async def test_a_suspended_person_is_refused_whatever_the_workspace(engines, door):
    _, _, in_a, in_b = await _setup(engines)
    await _run(engines, suspension.suspend_user, "ana", reason="abuse", operator=OP)
    for token in (in_a, in_b):
        res = await door.get("/", headers=_bearer(token))
        assert res.status_code == 403 and res.json()["error"] == "account_suspended"
    await _run(engines, suspension.reactivate_user, "ana", reason="sorted", operator=OP)
    assert (await door.get("/", headers=_bearer(in_a))).status_code == 200
