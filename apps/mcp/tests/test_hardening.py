# SPDX-License-Identifier: AGPL-3.0-or-later
"""Audit regressions for the MCP layer: OWNER_EMAIL gate, short auth cache, negative cost."""

from datetime import UTC, datetime, timedelta

from fastmcp.exceptions import ToolError
import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from lightwake_domain.enums import Role
from lightwake_domain.persistence.models import AuthSession, AuthUser
from lightwake_mcp import auth as mcp_auth
from lightwake_mcp.auth import Authenticator, UnauthorizedError

from .conftest import API_KEY


async def _user(engines, uid: str, email: str) -> str:
    async with AsyncSession(engines) as s, s.begin():
        s.add(AuthUser(id=uid, email=email, name=uid, emailVerified=True))
        await s.flush()
        s.add(
            AuthSession(
                id=f"s-{uid}",
                token=f"tok-{uid}",
                userId=uid,
                expiresAt=datetime.now(UTC) + timedelta(days=1),
            )
        )
    return f"tok-{uid}"


async def test_only_owner_email_can_claim_an_empty_instance(engines):
    factory = async_sessionmaker(engines, expire_on_commit=False)
    intruder = await _user(engines, "u1", "intruder@example.org")
    me = await _user(engines, "u2", "me@example.org")
    auth = Authenticator(factory, None, owner_email="me@example.org")
    with pytest.raises(UnauthorizedError) as exc:
        await auth.actor_for(intruder)
    assert exc.value.status == 403
    actor = await auth.actor_for(me)
    assert actor.role == Role.OWNER


async def test_without_owner_email_first_session_still_owns(engines):
    factory = async_sessionmaker(engines, expire_on_commit=False)
    tok = await _user(engines, "u1", "a@example.org")
    assert (await Authenticator(factory, None).actor_for(tok)).role == Role.OWNER


def test_session_cache_is_short():
    assert mcp_auth._TTL <= 15


async def test_negative_external_cost_is_refused(connect):
    async with connect(API_KEY) as c:
        with pytest.raises(ToolError, match="validation_error"):
            await c.call_tool(
                "register_external_generation",
                {"kind": "voice", "provider": "elevenlabs", "cost": -5, "external_ids": {}},
            )


def test_litellm_backend_needs_a_gateway_key_and_project():
    from lightwake_mcp.settings import Settings

    base = {"ai_backend": "litellm", "vertex_project": "gw-project", "vertex_location": "eu"}
    with pytest.raises(ValueError, match="LITELLM_BASE_URL and LITELLM_API_KEY"):
        Settings(**base, litellm_base_url="http://gw:4000")
    with pytest.raises(ValueError, match="VERTEX_PROJECT"):
        Settings(ai_backend="litellm", litellm_base_url="http://gw:4000", litellm_api_key="k")
    s = Settings(**base, litellm_base_url="http://gw:4000", litellm_api_key="sk-secret")
    assert s.managed_providers == {"gemini"} and s.vertex.gateway.base_url == "http://gw:4000"
    assert "sk-secret" not in repr(s)
