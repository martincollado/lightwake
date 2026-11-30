# SPDX-License-Identifier: AGPL-3.0-or-later
"""ADR-038 §2: who may commit spend. `spend_policy` is owner_only (the default with more than one
member), per_user_cap, or open (the default for one person)."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
import uuid

import pytest

from lightwake_domain.ai.generators import FakeGenerator
from lightwake_domain.enums import Role
from lightwake_domain.errors import BudgetError, ForbiddenError, ValidationError
from lightwake_domain.persistence.models import Workspace
from lightwake_domain.schemas import ProjectIn, ShotIn
from lightwake_domain.services import generations as g
from lightwake_domain.services import projects as projects_svc
from lightwake_domain.services import settings as st
from lightwake_domain.services import spend
from lightwake_domain.services.spend import SpendNotAllowedError, UserCapError


async def _setup(scope, owner, member_of, *roles):
    """A project with N budgeted images and a member per role name (editor, ...)."""
    async with scope(owner) as s:
        project = await projects_svc.create_project(s, owner, ProjectIn(title="P"))
        gens = [
            await g.budget(
                s,
                owner,
                "image",
                {"shot": f"1.{i}"},
                {"prompt": "x"},
                FakeGenerator(),
                project_ref=project.slug,
            )
            for i in range(3)
        ]
        ids = [x.id for x in gens]
    members = [await member_of(owner, Role(r), f"u-{r}-{i}") for i, r in enumerate(roles)]
    return ids, members


async def _policy(scope, owner, **values):
    async with scope(owner) as s:
        await st.put_section(s, owner, "spend_policy", values)


async def test_a_solo_workspace_is_open_and_two_people_default_to_owner_only(
    scope, owner, member_of
):
    ids, _ = await _setup(scope, owner, member_of)  # nobody but the owner: no member rows at all
    async with scope(owner) as s:
        ws = await s.get(Workspace, owner.workspace_id)
        assert await spend.effective_policy(s, ws) == "open"
    boss = await member_of(owner, Role.OWNER, "boss", projects=[])
    async with scope(owner) as s:
        assert await spend.effective_policy(s, ws) == "open"  # one member: still a person alone
    editor = await member_of(owner, Role.EDITOR, "ed")
    async with scope(owner) as s:
        assert await spend.effective_policy(s, ws) == "owner_only"
        assert await spend.policy_for(s, editor) == "owner_only"
    async with scope(editor) as s:
        assert await spend.may_spend(s, editor) is False
        with pytest.raises(SpendNotAllowedError) as err:
            await g.approve(s, editor, ids[0], managed=())
        assert err.value.code == "spend_owner_only" and isinstance(err.value, ForbiddenError)
    async with scope(boss) as s:
        assert await spend.may_spend(s, boss) is True
    async with scope(owner) as s:
        assert (await g.approve(s, owner, ids[0], managed=())).status == "approved"


async def test_owner_only_blocks_batches_and_leaves_them_untouched(scope, owner, member_of):
    async with scope(owner) as s:
        project = await projects_svc.create_project(s, owner, ProjectIn(title="B"))
        await projects_svc.upsert_shots(
            s, owner, project.slug, [ShotIn(part=1, what="a"), ShotIn(part=1, what="b")]
        )
        rows = await g.budget_batch(s, owner, project.slug, ["1.1", "1.2"], FakeGenerator())
        batch_id = uuid.UUID(rows[0].target["batch_id"])
        ids = [r.id for r in rows]
    editor = await member_of(owner, Role.EDITOR, "ed")
    await member_of(owner, Role.OWNER, "boss", projects=[])
    async with scope(editor) as s:
        with pytest.raises(SpendNotAllowedError):
            await g.approve_batch(s, editor, batch_id, project.slug, managed=())
    async with scope(owner) as s:
        assert {(await g.get_generation(s, owner, i)).status for i in ids} == {"budgeted"}
        assert len(await g.approve_batch(s, owner, batch_id, project.slug, managed=())) == 2


async def test_an_explicit_open_policy_lets_editors_approve(scope, owner, member_of):
    ids, (editor, _) = await _setup(scope, owner, member_of, "editor", "editor")
    await _policy(scope, owner, policy="open")
    async with scope(editor) as s:
        assert (
            await g.approve(s, editor, ids[0], managed=())
        ).approved_by == f"web:{editor.user_id}"


async def test_per_user_cap_counts_each_person_across_surfaces(scope, owner, member_of):
    ids, (ana, bob) = await _setup(scope, owner, member_of, "editor", "editor")
    await _policy(scope, owner, policy="per_user_cap", per_user_daily_usd=0.07)
    async with scope(ana) as s:
        await g.approve(s, ana, ids[0], managed=())  # 0.05 of 0.07
    ana_mcp = replace(ana, via="mcp")
    async with scope(ana_mcp) as s:  # the same person through the MCP: 0.10 > 0.07
        with pytest.raises(UserCapError) as err:
            await g.approve(s, ana_mcp, ids[1], managed=())
        assert err.value.code == "spend_user_cap" and isinstance(err.value, BudgetError)
        assert (await spend.spent_today_by_user(s, ana)) == Decimal("0.05")
    async with scope(bob) as s:  # another person has their own limit
        await g.approve(s, bob, ids[1], managed=())
    async with scope(owner) as s:  # the owner is never limited
        await g.approve(s, owner, ids[2], managed=())
    # tomorrow the counter starts again
    async with scope(ana) as s:
        tomorrow = datetime.now(UTC) + timedelta(days=1, hours=1)
        assert await spend.spent_today_by_user(s, ana, tomorrow) == Decimal(0)


async def test_the_policy_section_is_owner_only_and_validated(scope, owner, member_of):
    editor = await member_of(owner, Role.EDITOR, "ed", projects=[])
    async with scope(owner) as s:
        with pytest.raises(ValidationError, match="needs"):
            await st.put_section(s, owner, "spend_policy", {"policy": "per_user_cap"})
        with pytest.raises(ValidationError):
            await st.put_section(s, owner, "spend_policy", {"policy": "everyone"})
        with pytest.raises(ValidationError):
            await st.put_section(s, owner, "spend_policy", {"per_user_daily_usd": -1})
        saved = await st.put_section(
            s, owner, "spend_policy", {"policy": "per_user_cap", "per_user_daily_usd": 2}
        )
        assert saved["policy"] == "per_user_cap"
        assert (await st.get_all(s, owner))["spend_policy"]["per_user_daily_usd"] == 2
    async with scope(editor) as s:
        with pytest.raises(ForbiddenError):
            await st.put_section(s, editor, "spend_policy", {"policy": "open"})


async def test_the_owner_reads_what_everyone_spent_today(scope, owner, member_of):
    ids, (ana, bob) = await _setup(scope, owner, member_of, "editor", "editor")
    await _policy(scope, owner, policy="open")
    async with scope(ana) as s:
        await g.approve(s, ana, ids[0], managed=())
    ana_mcp = replace(ana, via="mcp")
    async with scope(ana_mcp) as s:
        await g.approve(s, ana_mcp, ids[1], managed=())  # the same person through the MCP adds up
    async with scope(owner) as s:
        today = await spend.spent_today_by_everyone(s, owner)
        assert today[ana.user_id] == Decimal("0.10")
        assert bob.user_id not in today
        tomorrow = datetime.now(UTC) + timedelta(days=1, hours=1)
        assert await spend.spent_today_by_everyone(s, owner, tomorrow) == {}
    async with scope(bob) as s:  # only the owner reads the whole table
        with pytest.raises(ForbiddenError):
            await spend.spent_today_by_everyone(s, bob)
