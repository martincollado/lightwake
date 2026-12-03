# SPDX-License-Identifier: AGPL-3.0-or-later
"""Workspace settings (E20) and per-user MCP tokens."""

from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import text

from lightwake_domain import sun
from lightwake_domain.auth import Actor, AgentRef
from lightwake_domain.enums import ChecklistKind, Role
from lightwake_domain.errors import ForbiddenError, NotFoundError, ValidationError
from lightwake_domain.persistence.models import AuthUser, Member, Workspace
from lightwake_domain.schemas import ProjectIn
from lightwake_domain.services import mcp_tokens, projects, spend
from lightwake_domain.services import settings as st

LAT, LON, TZ = 51.4769, -0.0005, "Europe/London"


def test_empty_settings_give_the_default_thresholds_and_the_same_sun():
    for empty in (None, {}, {"sun_thresholds": None}, {"sun_thresholds": {"bad": 1}}):
        assert st.sun_thresholds(empty) == sun.Thresholds()
    day = date(2026, 6, 21)
    assert sun.solar_day(day, LAT, LON, TZ, st.sun_thresholds({})) == sun.solar_day(
        day, LAT, LON, TZ
    )


def test_custom_thresholds_move_the_windows():
    custom = st.sun_thresholds(
        {"sun_thresholds": {"night": -8, "blue": -3, "golden": 8, "low": 14}}
    )
    assert custom == sun.Thresholds(night=-8, blue=-3, golden=8, low=14)
    day = date(2026, 6, 21)
    default = sun.solar_day(day, LAT, LON, TZ)
    wider = sun.solar_day(day, LAT, LON, TZ, custom)
    assert wider.windows != default.windows


@pytest.mark.parametrize(
    "bad",
    [
        {"night": 0, "blue": -4, "golden": 6, "low": 10},
        {"night": -6, "blue": -4, "golden": 6, "low": 6},
        {"night": -60, "blue": -4, "golden": 6, "low": 10},
    ],
)
def test_sun_section_rejects_disordered_or_out_of_range_values(bad):
    with pytest.raises(ValueError):
        st.SunSettings(**bad)


async def test_only_the_owner_writes_and_other_keys_survive(scope, owner):
    editor = Actor(workspace_id=owner.workspace_id, user_id="e", role=Role.EDITOR)
    async with scope(owner) as s:
        await spend.set_cap(s, owner, Decimal(12))
        ws = await s.get(Workspace, owner.workspace_id)
        assert ws is not None
        ws.settings = {**ws.settings, "allowed_domains": ["example.org"]}
    async with scope(owner) as s:
        await st.put_section(s, owner, "sun", {"night": -7, "blue": -4, "golden": 6, "low": 11})
        await st.put_section(s, owner, "assistant", {"caps": {"writer": 3, "default": 5}})
        await st.put_section(s, owner, "weather", {"thresholds": {"wind_limit_ms": 14}})
        await st.put_section(s, owner, "tides", {"provider": None})
    async with scope(editor) as s:
        with pytest.raises(ForbiddenError):
            await st.put_section(s, editor, "sun", {})
        data = await st.get_all(s, editor)
    assert data["sun"]["night"] == -7
    assert data["tides"] == {"provider": None}
    async with scope(owner) as s:
        ws = await s.get(Workspace, owner.workspace_id)
        assert ws is not None
        assert ws.settings["monthly_cap_usd"] == 12
        assert ws.settings["allowed_domains"] == ["example.org"]
        assert ws.settings["assistant_daily_caps"] == {"writer": 3, "default": 5}
        assert ws.settings["weather_thresholds"] == {"wind_limit_ms": 14}
        assert ws.settings["sun_thresholds"]["low"] == 11


async def test_invalid_sections_are_refused(scope, owner):
    async with scope(owner) as s:
        with pytest.raises(ValidationError):
            await st.put_section(s, owner, "assistant", {"caps": {"intern": 1}})
        with pytest.raises(ValidationError):
            await st.put_section(s, owner, "assistant", {"caps": {"writer": -1}})
        with pytest.raises(ValidationError):
            await st.put_section(s, owner, "sun", {"night": 5, "blue": 1})
        with pytest.raises(ValidationError):
            await st.put_section(s, owner, "tides", {"provider": "Not A Slug"})
        with pytest.raises(NotFoundError):
            await st.put_section(s, owner, "nope", {})


async def test_templates_apply_to_a_project_and_are_idempotent(scope, owner):
    async with scope(owner) as s:
        await st.put_section(
            s,
            owner,
            "checklists",
            {"before_leaving": [" Batteries ", "Cards", "Batteries", ""], "sounds": ["Waves"]},
        )
        project = await projects.create_project(s, owner, ProjectIn(title="P"))
        assert await st.apply_templates(s, owner, project.id) == {
            "before_leaving": 2,
            "sounds": 1,
            "permits": 0,
        }
        assert await st.apply_templates(s, owner, project.id) == {
            "before_leaving": 0,
            "sounds": 0,
            "permits": 0,
        }
        await st.put_section(s, owner, "checklists", {"before_leaving": ["Batteries", "Tripod"]})
        assert (await st.apply_templates(s, owner, project.id, [ChecklistKind.BEFORE_LEAVING]))[
            "before_leaving"
        ] == 1
        texts = (
            await s.execute(text('select text from checklist_items order by list, "order"'))
        ).scalars()
        assert list(texts) == ["Batteries", "Cards", "Tripod", "Waves"]


async def _member(engines, workspace_id, uid: str, role: Role) -> Actor:
    owner_engine, _ = engines
    from sqlalchemy.ext.asyncio import AsyncSession

    async with AsyncSession(owner_engine) as s, s.begin():
        s.add(AuthUser(id=uid, email=f"{uid}@example.org", name=uid, emailVerified=True))
        await s.flush()
        s.add(Member(workspace_id=workspace_id, user_id=uid, email=f"{uid}@example.org", role=role))
    return Actor(workspace_id=workspace_id, user_id=uid, role=role)


async def test_tokens_are_hashed_listed_own_only_and_verified(engines, scope, owner):
    from sqlalchemy.ext.asyncio import AsyncSession

    alice = await _member(engines, owner.workspace_id, "alice", Role.EDITOR)
    bob = await _member(engines, owner.workspace_id, "bob", Role.VIEWER)
    async with scope(alice) as s:
        row, token = await mcp_tokens.create(s, alice, "Claude Code")
        assert token.startswith("rdj_") and row.prefix in token
        stored = (await s.execute(text("select salt, token_hash from mcp_tokens"))).one()
        assert token not in stored and token.split("_", 2)[2] not in "".join(stored)
    async with scope(bob) as s:
        assert await mcp_tokens.list_own(s, bob) == []
        with pytest.raises(NotFoundError):
            await mcp_tokens.revoke(s, bob, row.id)
    async with scope(alice) as s:
        listed = await mcp_tokens.list_own(s, alice)
        assert [t.name for t in listed] == ["Claude Code"]
        assert listed[0].last_used_at is None

    owner_engine, _ = engines
    async with AsyncSession(owner_engine) as s, s.begin():
        actor = await mcp_tokens.verify(s, token)
        assert actor is not None
        assert actor.agent == AgentRef(kind="mcp", client="API", token_id=str(row.id))
        assert replace(actor, agent=None) == Actor(
            workspace_id=owner.workspace_id, user_id="alice", role=Role.EDITOR, via="mcp"
        )
        assert await mcp_tokens.verify(s, token + "x") is None
        assert await mcp_tokens.verify(s, "rdj_zzzz_nope") is None
        assert await mcp_tokens.verify(s, "garbage") is None
    async with scope(alice) as s:
        assert (await mcp_tokens.list_own(s, alice))[0].last_used_at is not None

    # The role is read at use time: a demotion applies to the existing token.
    async with AsyncSession(owner_engine) as s, s.begin():
        await s.execute(text("update members set role='viewer' where user_id='alice'"))
    async with AsyncSession(owner_engine) as s, s.begin():
        actor = await mcp_tokens.verify(s, token)
        assert actor is not None and actor.role == Role.VIEWER

    async with scope(alice) as s:
        await mcp_tokens.revoke(s, alice, row.id)
        assert await mcp_tokens.list_own(s, alice) == []
    async with AsyncSession(owner_engine) as s, s.begin():
        assert await mcp_tokens.verify(s, token) is None


async def test_token_limits_and_name(engines, scope, owner):
    owner = await _member(engines, owner.workspace_id, "carol", Role.OWNER)
    async with scope(owner) as s:
        with pytest.raises(ValidationError):
            await mcp_tokens.create(s, owner, "  ")
        for i in range(mcp_tokens.MAX_ACTIVE):
            await mcp_tokens.create(s, owner, f"t{i}")
        with pytest.raises(ValidationError):
            await mcp_tokens.create(s, owner, "one too many")
