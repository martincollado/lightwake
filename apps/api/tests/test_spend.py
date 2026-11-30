# SPDX-License-Identifier: AGPL-3.0-or-later
"""E18 spend routes: month totals against the cap, rows, external registrations, owner-only cap.

Run against its own database:
    TEST_OWNER_DATABASE_URL=postgresql+asyncpg://lightwake:lightwake@localhost:5440/lightwake_test_spend
    TEST_DATABASE_URL=postgresql+asyncpg://lightwake_app:lightwake_app@localhost:5440/lightwake_test_spend
"""

from datetime import UTC, datetime
from decimal import Decimal
import uuid

import pytest

from lightwake_domain.auth import Actor
from lightwake_domain.db import bind_workspace
from lightwake_domain.enums import Role
from lightwake_domain.persistence.models import Generation
from lightwake_domain.services import generations


@pytest.fixture(scope="module")
def app(client):
    from lightwake_api.main import app

    return app


@pytest.fixture(scope="module")
async def viewer(make_member):
    return await make_member("viewer")


@pytest.fixture(scope="module")
async def editor(make_member):
    return await make_member("editor")


@pytest.fixture(autouse=True)
async def reset_cap(client):
    yield
    await client.put("/v1/settings/monthly-cap", json={"monthly_cap_usd": None})


async def new_project(client, title: str) -> str:
    return (await client.post("/v1/projects", json={"title": title})).json()["slug"]


async def budget(client, slug: str, shot: str | None = None) -> dict:
    r = await client.post(
        f"/v1/projects/{slug}/generations",
        json={
            "kind": "image",
            "provider": "gemini",
            "target": {"shot": shot} if shot else {},
            "params": {"prompt": "x"},
        },
    )
    assert r.status_code == 201, r.text
    return r.json()


async def seed(app, client, **fields) -> uuid.UUID:
    """A generation row in a given month, as the app role inside the workspace."""
    me = (await client.get("/v1/me")).json()
    ws = uuid.UUID(me["workspace"]["id"])
    async with app.state.app_factory() as session, session.begin():
        await bind_workspace(session, ws)
        gen = Generation(workspace_id=ws, kind="image", cost_unit="USD", **fields)
        session.add(gen)
        await session.flush()
        return gen.id


async def test_month_summary_rows_and_cap(client, app):
    slug = await new_project(client, "Spend")
    # a month far from "now" keeps the assertions independent of other tests
    when = datetime(2031, 3, 10, 12, tzinfo=UTC)
    ok = await seed(
        app,
        client,
        provider="gemini",
        status="completed",
        estimated_cost=Decimal("0.05"),
        actual_cost=Decimal("0.04"),
        approved_at=when,
        created_at=when,
        target={"shot": "1.1"},
    )
    await seed(
        app,
        client,
        provider="gemini",
        status="approved",
        estimated_cost=Decimal("0.10"),
        approved_at=when,
        created_at=when,
    )
    await seed(
        app,
        client,
        provider="elevenlabs",
        status="completed",
        approved_at=when,
        created_at=when,
    )  # imported without any amount
    await seed(
        app,
        client,
        provider="gemini",
        status="budgeted",
        estimated_cost=Decimal("0.30"),
        created_at=when,
    )
    await seed(
        app,
        client,
        provider="gemini",
        status="discarded",
        estimated_cost=Decimal("9"),
        created_at=when,
    )
    await seed(
        app,
        client,
        provider="gemini",
        status="completed",
        estimated_cost=Decimal("1"),
        actual_cost=Decimal("1"),
        approved_at=datetime(2031, 2, 2, tzinfo=UTC),
        created_at=datetime(2031, 2, 2, tzinfo=UTC),
    )

    await client.put("/v1/settings/monthly-cap", json={"monthly_cap_usd": 0.2})
    s = (await client.get("/v1/spend/summary", params={"month": "2031-03"})).json()
    assert s["month"] == "2031-03" and s["cap"] == 0.2
    assert s["estimated_total"] == pytest.approx(0.15)  # discarded and budgeted do not count
    assert s["actual_total"] == pytest.approx(0.04)
    assert s["committed"] == pytest.approx(0.14)  # actual where known, else the estimate
    assert s["pending_estimated"] == pytest.approx(0.30)
    assert s["unrecorded_count"] == 1
    assert s["remaining"] == pytest.approx(0.06) and s["within_cap"] is True
    assert s["network_enabled"] is False and s["can_edit_cap"] is True
    assert {p["provider"]: p["count"] for p in s["by_provider"]} == {"gemini": 2, "elevenlabs": 1}
    assert [h["month"] for h in s["history"]][-2:] == ["2031-02", "2031-03"]
    assert s["history"][-2]["committed"] == pytest.approx(1.0)

    await client.put("/v1/settings/monthly-cap", json={"monthly_cap_usd": 0.1})
    s = (await client.get("/v1/spend/summary", params={"month": "2031-03"})).json()
    assert s["within_cap"] is False and s["remaining"] == pytest.approx(-0.04)

    rows = (await client.get("/v1/spend/generations", params={"month": "2031-03"})).json()
    assert len(rows) == 5
    by_id = {r["id"]: r for r in rows}
    assert by_id[str(ok)]["actual_cost"] == pytest.approx(0.04)
    assert by_id[str(ok)]["target"] == {"shot": "1.1"}
    nothing = next(r for r in rows if r["provider"] == "elevenlabs")
    assert nothing["estimated_cost"] is None and nothing["actual_cost"] is None
    assert slug  # project exists; rows without a project report null project fields
    assert all(r["project_slug"] is None for r in rows)


async def test_no_cap_means_null_and_bad_month_is_rejected(client):
    s = (await client.get("/v1/spend/summary", params={"month": "2032-01"})).json()
    assert s["cap"] is None and s["remaining"] is None and s["within_cap"] is None
    assert s["committed"] == 0 and len(s["history"]) == 6
    r = await client.get("/v1/spend/summary", params={"month": "2032-13"})
    assert r.status_code == 422
    assert (await client.get("/v1/spend/generations", params={"month": "nope"})).status_code == 422


async def test_cap_is_owner_only_validated_and_enforced_by_approve(client, viewer, editor):
    slug = await new_project(client, "Cap")
    r = await client.put("/v1/settings/monthly-cap", json={"monthly_cap_usd": 5}, headers=editor)
    assert r.status_code == 403
    r = await client.put("/v1/settings/monthly-cap", json={"monthly_cap_usd": 5}, headers=viewer)
    assert r.status_code == 403
    for bad in (-1, "abc", 10**9):
        r = await client.put("/v1/settings/monthly-cap", json={"monthly_cap_usd": bad})
        assert r.status_code in (422,), (bad, r.text)

    r = await client.put("/v1/settings/monthly-cap", json={"monthly_cap_usd": 0})
    assert r.json() == {"monthly_cap_usd": 0.0}
    gen = await budget(client, slug)
    r = await client.post(f"/v1/projects/{slug}/generations/{gen['id']}/approve")
    assert r.status_code == 402  # a zero cap blocks everything

    await client.put("/v1/settings/monthly-cap", json={"monthly_cap_usd": 100})
    r = await client.post(f"/v1/projects/{slug}/generations/{gen['id']}/approve")
    assert r.status_code == 200
    s = (await client.get("/v1/spend/summary", headers=viewer)).json()
    assert s["can_edit_cap"] is False and s["cap"] == 100


async def test_today_per_person_the_owner_sees_everyone_others_only_themselves(client, editor):
    r = await client.get("/v1/spend/today", headers=editor)
    assert r.status_code == 200
    mine = r.json()["people"]
    assert len(mine) == 1 and mine[0]["spent"] == 0.0 and mine[0]["member_id"]
    r = await client.get("/v1/spend/today")
    assert r.status_code == 200
    assert isinstance(r.json()["people"], list)
    for row in r.json()["people"]:
        assert set(row) == {"member_id", "user_id", "spent"}


async def test_rows_show_project_and_external_registrations(client, app):
    slug = await new_project(client, "Rows")
    gen = await budget(client, slug, "1.1")
    me = (await client.get("/v1/me")).json()
    ws = uuid.UUID(me["workspace"]["id"])
    actor = Actor(workspace_id=ws, user_id="x", role=Role.OWNER, via="mcp")  # the MCP key
    async with app.state.app_factory() as session, session.begin():
        await bind_workspace(session, ws)
        ext = await generations.register_external(
            session,
            actor,
            kind="voice",
            provider="elevenlabs",
            cost=None,
            external_ids={"voice": "v1"},
            project_ref=slug,
        )
        ext_id = str(ext.id)

    rows = (await client.get("/v1/spend/generations")).json()
    by_id = {r["id"]: r for r in rows}
    mine = by_id[gen["id"]]
    assert mine["project_slug"] == slug and mine["project_title"] == "Rows"
    assert mine["status"] == "budgeted" and mine["external"] is False
    assert by_id[ext_id]["external"] is True and by_id[ext_id]["status"] == "completed"
    assert by_id[ext_id]["estimated_cost"] is None  # shown as "sin registrar", never as 0
    s = (await client.get("/v1/spend/summary")).json()
    assert s["month"] == datetime.now(UTC).strftime("%Y-%m")
    assert s["unrecorded_count"] >= 1
