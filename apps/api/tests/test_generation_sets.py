# SPDX-License-Identifier: AGPL-3.0-or-later
"""E18 «Aprobar y generar todo»: approve, run and discard a set of a project's generations by id
(voices budgeted one by one have no batch). One yes for the set, the cap for all of it or none,
running approves nothing and needs the network, and a set never reaches outside its project.
Generators are `FakeGenerator`: nothing here ever reaches a provider.
Database `lightwake_test_api_gensets` (TEST_OWNER_DATABASE_URL / TEST_DATABASE_URL)."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from lightwake_domain.ai.generators import FakeGenerator

from .conftest import database_urls, running_app

OWNER, APP = database_urls("api_gensets")
PROVIDER = {"image": "gemini", "voice": "elevenlabs"}
VOICE_TEXT = "x" * 1000  # 1000 characters at 0.05 per 1000: 0.05, like one image


@pytest.fixture(scope="module")
async def client(tmp_path_factory):
    async with running_app(OWNER, APP, tmp_path_factory.mktemp("storage")) as c:
        yield c


@pytest.fixture(scope="module")
def app(client):
    from lightwake_api.main import app

    return app


async def _member(client, role: str) -> dict[str, str]:
    """A signed-in member of this module's own database with `role`."""
    engine = create_async_engine(OWNER)
    async with engine.begin() as conn:
        await conn.execute(
            text(
                """INSERT INTO "user"(id,name,email,"emailVerified")
                VALUES (:id,:role,:email,true)"""
            ),
            {"id": f"u-{role}", "role": role, "email": f"{role}@example.org"},
        )
        await conn.execute(
            text(
                """INSERT INTO session(id,"expiresAt",token,"userId")
                VALUES (:sid,:x,:tok,:uid)"""
            ),
            {
                "sid": f"s-{role}",
                "x": datetime.now(UTC) + timedelta(days=1),
                "tok": f"tok-{role}",
                "uid": f"u-{role}",
            },
        )
    await engine.dispose()
    inv = (
        await client.post("/v1/invitations", json={"email": f"{role}@example.org", "role": role})
    ).json()
    return {"Authorization": f"Bearer tok-{role}", "X-Invitation": inv["token"]}


@pytest.fixture(scope="module")
async def viewer(client):
    return await _member(client, "viewer")


@pytest.fixture(scope="module")
async def editor(client):
    return await _member(client, "editor")


class Recorder(FakeGenerator):
    def __init__(self, kind: str, sink: list[tuple[str, dict]], fail: bool) -> None:
        provider = PROVIDER[kind]
        super().__init__(kind=kind, provider=provider, cost_per_unit=Decimal("0.05"), fail=fail)
        self.sink = sink

    async def generate(self, params):
        self.sink.append((self.kind, params))
        return await super().generate(params)


@pytest.fixture
def generators(app):
    """`seen` lists every generate() call as (kind, params); `behaviour['fail']` breaks it."""
    from lightwake_api.providers import get_generator_factory

    seen: list[tuple[str, dict[str, Any]]] = []
    behaviour = {"fail": False}

    def factory(provider: str, kind: str, api_key: str | None):
        return Recorder(kind, seen, behaviour["fail"])

    app.dependency_overrides[get_generator_factory] = lambda: factory
    yield seen, behaviour
    app.dependency_overrides.pop(get_generator_factory, None)


@pytest.fixture
async def network(app, client):
    """The network on for one test, with stored keys; both are put back afterwards."""
    for provider in PROVIDER.values():
        await client.put(f"/v1/settings/provider-keys/{provider}", json={"api_key": "test-key"})
    app.state.settings.ai_network_enabled = True
    yield
    app.state.settings.ai_network_enabled = False
    for provider in PROVIDER.values():
        await client.delete(f"/v1/settings/provider-keys/{provider}")


@pytest.fixture(autouse=True)
async def reset_cap(client):
    yield
    await client.put("/v1/settings/monthly-cap", json={"monthly_cap_usd": None})


async def project(client, title: str) -> str:
    slug = (await client.post("/v1/projects", json={"title": title})).json()["slug"]
    rows = [{"code": f"1.{i}", "what": f"Shot {i}"} for i in (1, 2)]
    assert (await client.put(f"/v1/projects/{slug}/shots", json=rows)).status_code == 200
    return slug


async def budget(client, slug: str, kind: str, **target) -> str:
    params = {"prompt": "A frame"} if kind == "image" else {"text": VOICE_TEXT}
    r = await client.post(
        f"/v1/projects/{slug}/generations",
        json={"kind": kind, "provider": PROVIDER[kind], "target": target, "params": params},
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


async def loose(client, slug: str) -> list[str]:
    """Two frames and two voices, each budgeted on its own (no batch_id): 4 x 0.05."""
    return [
        await budget(client, slug, "image", shot="1.1"),
        await budget(client, slug, "image", shot="1.2"),
        await budget(client, slug, "voice", block="V1"),
        await budget(client, slug, "voice", block="V2"),
    ]


def url(slug: str, action: str) -> str:
    return f"/v1/projects/{slug}/generations/{action}"


def statuses(body: dict) -> list[str]:
    return [i["status"] for i in body["items"]]


async def committed(client) -> float:
    return (await client.get("/v1/spend/summary")).json()["committed"]


async def test_one_yes_approves_the_set_and_runs_nothing(client, generators):
    seen, _ = generators
    slug = await project(client, "Set approve")
    ids = await loose(client, slug)
    base = await committed(client)

    r = await client.post(url(slug, "approve"), json={"ids": ids})
    assert r.status_code == 200, r.text
    assert r.json()["approved"] == ids
    assert statuses(r.json()) == ["approved"] * 4
    assert await committed(client) == pytest.approx(base + 0.20)
    assert seen == []  # approving launches nothing

    # a second yes finds nothing waiting and charges nothing
    again = await client.post(url(slug, "approve"), json={"ids": ids})
    assert again.status_code == 409
    assert await committed(client) == pytest.approx(base + 0.20)


async def test_cap_is_checked_for_the_whole_set_or_none_of_it(client, generators):
    slug = await project(client, "Set cap")
    ids = await loose(client, slug)  # 0.20
    base = await committed(client)
    await client.put("/v1/settings/monthly-cap", json={"monthly_cap_usd": base + 0.15})

    r = await client.post(url(slug, "approve"), json={"ids": ids})
    assert r.status_code == 402, r.text
    listed = (await client.get(f"/v1/projects/{slug}/generations")).json()
    assert {g["status"] for g in listed} == {"budgeted"}  # not one of them was approved
    assert await committed(client) == pytest.approx(base)

    # a smaller selection fits
    r = await client.post(url(slug, "approve"), json={"ids": ids[:3]})
    assert r.status_code == 200 and statuses(r.json()) == ["approved"] * 3


async def test_run_generates_frames_and_voices_in_order(client, generators, network):
    seen, _ = generators
    slug = await project(client, "Set run")
    ids = await loose(client, slug)
    assert (await client.post(url(slug, "approve"), json={"ids": ids})).status_code == 200

    # the web sends a few at a time: two now, two later
    r = await client.post(url(slug, "run"), json={"ids": ids[:2]})
    assert r.status_code == 200, r.text
    assert [x["status"] for x in r.json()["ran"]] == ["completed", "completed"], r.text
    assert all(x["asset_id"] for x in r.json()["ran"])
    assert [k for k, _ in seen] == ["image", "image"]
    frames = (await client.get(f"/v1/projects/{slug}/shots/1.1/frames")).json()
    assert len(frames) == 1

    r = await client.post(url(slug, "run"), json={"ids": ids})  # the run ones are skipped
    assert [x["id"] for x in r.json()["ran"]] == ids[2:]
    assert statuses(r.json()) == ["completed"] * 4
    assert [k for k, _ in seen] == ["image", "image", "voice", "voice"]

    # claim-then-run: nothing is approved any more, nothing is paid twice
    assert (await client.post(url(slug, "run"), json={"ids": ids})).status_code == 409
    assert len(seen) == 4


async def test_run_approves_nothing_even_with_the_network(client, generators, network):
    seen, _ = generators
    slug = await project(client, "Set unapproved")
    ids = await loose(client, slug)
    # budgeted only, network on: run is not a way round the yes
    r = await client.post(url(slug, "run"), json={"ids": ids})
    assert r.status_code == 409, r.text
    listed = (await client.get(f"/v1/projects/{slug}/generations")).json()
    assert {g["status"] for g in listed} == {"budgeted"}
    assert seen == []


async def test_run_needs_the_network(client, generators):
    seen, _ = generators
    slug = await project(client, "Set offline")
    ids = await loose(client, slug)
    assert (await client.post(url(slug, "approve"), json={"ids": ids})).status_code == 200
    # approved, but the instance does not allow the network
    r = await client.post(url(slug, "run"), json={"ids": ids})
    assert r.status_code == 409, r.text
    listed = (await client.get(f"/v1/projects/{slug}/generations")).json()
    assert {g["status"] for g in listed} == {"approved"}
    assert seen == []


async def test_a_failure_stops_the_run_and_the_rest_stay_approved(client, generators, network):
    seen, behaviour = generators
    slug = await project(client, "Set failure")
    ids = await loose(client, slug)
    assert (await client.post(url(slug, "approve"), json={"ids": ids})).status_code == 200
    behaviour["fail"] = True
    r = await client.post(url(slug, "run"), json={"ids": ids})
    assert r.status_code == 200, r.text
    assert [x["status"] for x in r.json()["ran"]] == ["failed"]
    assert statuses(r.json()) == ["failed", "approved", "approved", "approved"]
    assert len(seen) == 1


async def test_discard_takes_back_what_has_not_run(client, generators, network):
    slug = await project(client, "Set discard")
    ids = await loose(client, slug)
    base = await committed(client)
    await client.post(url(slug, "approve"), json={"ids": ids[:1]})
    await client.post(url(slug, "run"), json={"ids": ids[:1]})
    await client.post(url(slug, "approve"), json={"ids": ids[1:2]})  # approved, then discarded

    r = await client.post(url(slug, "discard"), json={"ids": ids})
    assert r.status_code == 200, r.text
    assert r.json()["discarded"] == ids[1:]
    assert statuses(r.json()) == ["completed", "discarded", "discarded", "discarded"]
    assert await committed(client) == pytest.approx(base + 0.05)  # only what ran counts
    assert (await client.post(url(slug, "discard"), json={"ids": ids})).status_code == 409


async def test_a_set_stays_inside_its_project_and_its_roles(client, viewer, generators, network):
    slug = await project(client, "Set guards")
    other = await project(client, "Set guards other")
    ids = await loose(client, slug)
    foreign = await budget(client, other, "image", shot="1.1")

    # one id of another project and the whole call is refused, nothing approved
    for action in ("approve", "discard", "run"):
        r = await client.post(url(slug, action), json={"ids": [*ids, foreign]})
        assert r.status_code == 404, (action, r.text)
        r = await client.post(url(other, action), json={"ids": ids})
        assert r.status_code == 404, (action, r.text)
    r = await client.post(url(slug, "approve"), json={"ids": [str(uuid.uuid4())]})
    assert r.status_code == 404
    listed = (await client.get(f"/v1/projects/{slug}/generations")).json()
    assert {g["status"] for g in listed} == {"budgeted"}

    # a viewer reads but does not approve, discard or run
    for action in ("approve", "discard", "run"):
        r = await client.post(url(slug, action), json={"ids": ids}, headers=viewer)
        assert r.status_code in (403, 404), (action, r.text)

    # no ids, or too many, is a bad request
    assert (await client.post(url(slug, "approve"), json={"ids": []})).status_code == 422
    many = [str(uuid.uuid4()) for _ in range(201)]
    assert (await client.post(url(slug, "approve"), json={"ids": many})).status_code == 422


async def test_owner_only_policy_refuses_an_editor_set(client, editor, generators):
    """With more than one person the default rule is owner_only: an editor's set is refused as a
    whole (the per-row request flow stays the way to ask), and the owner's goes through."""
    slug = await project(client, "Set policy")
    ids = await loose(client, slug)
    r = await client.post(url(slug, "approve"), json={"ids": ids}, headers=editor)
    assert r.status_code == 403, r.text
    assert r.json()["code"] == "spend_owner_only"
    listed = (await client.get(f"/v1/projects/{slug}/generations")).json()
    assert {g["status"] for g in listed} == {"budgeted"}
    r = await client.post(url(slug, "approve"), json={"ids": ids})
    assert r.status_code == 200


async def test_a_set_refuses_kinds_with_their_own_runner(client, generators, network):
    """A gear sheet has its own runner and its own yes: a set that carries one is refused for
    every action, and nothing in it is approved, run or discarded."""
    slug = await project(client, "Set kinds")
    ids = await loose(client, slug)
    engine = create_async_engine(OWNER)
    async with engine.begin() as conn:
        ws, pid = (
            await conn.execute(
                text("SELECT workspace_id, id FROM projects WHERE slug = :s"), {"s": slug}
            )
        ).one()
        sheet = uuid.uuid4()
        await conn.execute(
            text(
                """INSERT INTO generations(id, workspace_id, project_id, provider, kind, target,
                params, external_ids, estimated_cost, cost_unit, status, created_at, updated_at)
                VALUES (:id, :ws, :pid, 'gemini', 'gear_specs', '{}', '{}', '{}', 0.01, 'USD',
                'approved', now(), now())"""
            ),
            {"id": sheet, "ws": ws, "pid": pid},
        )
    await engine.dispose()
    for action in ("approve", "discard", "run"):
        r = await client.post(url(slug, action), json={"ids": [*ids, str(sheet)]})
        assert r.status_code == 422, (action, r.text)
    listed = {
        g["id"]: g["status"] for g in (await client.get(f"/v1/projects/{slug}/generations")).json()
    }
    assert listed[str(sheet)] == "approved"
    assert {listed[i] for i in ids} == {"budgeted"}
    assert generators[0] == []


async def test_set_approvals_and_discards_show_in_the_activity(client, generators):
    slug = await project(client, "Set activity")
    ids = await loose(client, slug)
    await client.post(url(slug, "approve"), json={"ids": ids[:2]})
    await client.post(url(slug, "discard"), json={"ids": ids[2:]})
    feed = (await client.get(f"/v1/projects/{slug}/activity", params={"types": "gasto"})).json()
    actions = {e.get("action") for e in feed["items"]}
    assert {"generation.set_approved", "generation.set_discarded"} <= actions, feed
