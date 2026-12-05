# SPDX-License-Identifier: AGPL-3.0-or-later
"""E24 frame batches: one budget for N shots, one approval, the cap for all of it or none, the
«try with 1» test, discard, and no run without the network. Generators are `FakeGenerator`
(injected through dependency overrides): nothing here ever reaches a provider.
Database `lightwake_test_api_batch` (TEST_OWNER_DATABASE_URL / TEST_DATABASE_URL)."""

import base64
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from lightwake_domain.ai.generators import FakeGenerator

from .conftest import ACCEPT, database_urls, running_app

OWNER, APP = database_urls("api_batch")
PNG = b"\x89PNG\r\n\x1a\n" + b"2" * 16
STYLE = "Film still, 35mm, soft morning light"


@pytest.fixture(scope="module")
async def client(tmp_path_factory):
    async with running_app(OWNER, APP, tmp_path_factory.mktemp("storage")) as c:
        yield c


@pytest.fixture(scope="module")
def app(client):
    from lightwake_api.main import app

    return app


@pytest.fixture(scope="module")
async def viewer(client):
    """A signed-in viewer of this module's own database (the shared fixture targets another)."""
    engine = create_async_engine(OWNER)
    async with engine.begin() as conn:
        await conn.execute(
            text(
                """INSERT INTO "user"(id,name,email,"emailVerified")
                VALUES ('u-viewer','viewer','viewer@example.org',true)"""
            )
        )
        await conn.execute(
            text(
                """INSERT INTO session(id,"expiresAt",token,"userId")
                VALUES ('s-viewer',:x,'tok-viewer','u-viewer')"""
            ),
            {"x": datetime.now(UTC) + timedelta(days=1)},
        )
    await engine.dispose()
    inv = (
        await client.post("/v1/invitations", json={"email": "viewer@example.org", "role": "viewer"})
    ).json()
    return {"Authorization": "Bearer tok-viewer", "X-Invitation": inv["token"]}


class Recorder(FakeGenerator):
    """A fake that remembers the params it was asked to generate with."""

    def __init__(self, sink: list[dict[str, Any]], fail: bool = False) -> None:
        super().__init__(kind="image", provider="gemini", cost_per_unit=Decimal("0.05"), fail=fail)
        self.sink = sink

    async def generate(self, params):
        self.sink.append(params)
        return await super().generate(params)


@pytest.fixture
def generators(app):
    """`seen` lists the params every generate() received; `behaviour['fail']` breaks the provider."""
    from lightwake_api.providers import get_generator_factory

    seen: list[dict[str, Any]] = []
    behaviour = {"fail": False}

    def factory(provider: str, kind: str, api_key: str | None):
        assert (provider, kind) == ("gemini", "image")
        return Recorder(seen, fail=behaviour["fail"])

    app.dependency_overrides[get_generator_factory] = lambda: factory
    yield seen, behaviour
    app.dependency_overrides.pop(get_generator_factory, None)


@pytest.fixture
async def network(app, client):
    """The network on for one test, with a stored key; both are put back afterwards."""
    await client.put("/v1/settings/provider-keys/gemini", json={**ACCEPT, "api_key": "test-key"})
    app.state.settings.ai_network_enabled = True
    yield
    app.state.settings.ai_network_enabled = False
    await client.delete("/v1/settings/provider-keys/gemini")


@pytest.fixture(autouse=True)
async def reset_cap(client):
    yield
    await client.put("/v1/settings/monthly-cap", json={"monthly_cap_usd": None})


async def upload(client, slug: str, salt: int = 0) -> str:
    up = await client.post(
        f"/v1/projects/{slug}/assets",
        files={"file": ("f.png", PNG + bytes([salt]), "image/png")},
        data={"kind": "frame"},
    )
    assert up.status_code == 201, up.text
    return up.json()["id"]


async def project(client, title: str, shots: int = 3) -> str:
    slug = (await client.post("/v1/projects", json={"title": title, "frame_style": STYLE})).json()[
        "slug"
    ]
    rows = [
        {"code": f"1.{i}", "what": f"Shot {i}", "frame_prompt": f"Prompt of shot {i}"}
        for i in range(1, shots + 1)
    ]
    assert (await client.put(f"/v1/projects/{slug}/shots", json=rows)).status_code == 200
    return slug


async def make_batch(client, slug: str, codes=("1.1", "1.2", "1.3"), refs=()) -> dict:
    r = await client.post(
        f"/v1/projects/{slug}/generations/batch",
        json={"shots": list(codes), "reference_asset_ids": list(refs)},
    )
    assert r.status_code == 201, r.text
    return r.json()


def url(slug: str, batch: dict, action: str = "") -> str:
    return f"/v1/projects/{slug}/generations/batch/{batch['batch_id']}{action}"


async def committed(client) -> float:
    return (await client.get("/v1/spend/summary")).json()["committed"]


async def frames(client, slug: str, code: str) -> list[dict]:
    return (await client.get(f"/v1/projects/{slug}/shots/{code}/frames")).json()


async def test_budget_estimates_n_images_and_spends_and_sends_nothing(client, generators):
    seen, _ = generators
    slug = await project(client, "Batch budget")
    refs = [await upload(client, slug, 1), await upload(client, slug, 2)]
    batch = await make_batch(client, slug, refs=refs)

    assert batch["count"] == 3
    assert batch["per_image"] == pytest.approx(0.05)
    assert batch["estimated_total"] == pytest.approx(0.15)
    assert batch["unit"] == "USD" and batch["references"] == refs
    assert batch["counts"] == {"budgeted": 3}
    ids = {i["target"]["batch_id"] for i in batch["items"]}
    assert ids == {batch["batch_id"]}
    assert [i["target"]["shot"] for i in batch["items"]] == ["1.1", "1.2", "1.3"]
    assert [i["target"]["batch_index"] for i in batch["items"]] == [0, 1, 2]
    assert seen == []

    # the style travels in the prompt, the references as ids (never as bytes)
    listed = (await client.get(f"/v1/projects/{slug}/generations")).json()
    assert len(listed) == 3
    one = await client.get(url(slug, batch))
    assert one.status_code == 200 and one.json()["count"] == 3


async def test_prompt_is_shot_plus_project_style_plus_references(client, generators, network):
    seen, _ = generators
    slug = await project(client, "Batch prompt", shots=1)
    ref = await upload(client, slug, 9)
    batch = await make_batch(client, slug, codes=("1.1",), refs=[ref])
    assert (await client.post(url(slug, batch, "/approve"))).status_code == 200
    r = await client.post(url(slug, batch, "/run"))
    assert r.status_code == 200, r.text
    (params,) = seen
    assert params["prompt"].startswith("Prompt of shot 1")
    assert STYLE in params["prompt"] and "reference images" in params["prompt"]
    assert params["aspect_ratio"] == "16:9"
    # the reference reached the provider as an inline image, in memory only
    (image,) = params["reference_images"]
    assert image["mime"] == "image/png" and base64.b64decode(image["data"]) == PNG + bytes([9])
    stored = (await client.get("/v1/spend/generations")).json()
    assert all("reference_images" not in str(row) for row in stored)


async def test_cap_is_checked_for_the_whole_batch_or_none_of_it(client, generators):
    seen, _ = generators
    slug = await project(client, "Batch cap")
    batch = await make_batch(client, slug)  # 3 x 0.05 = 0.15
    base = await committed(client)  # earlier tests in this module already spent a little
    await client.put("/v1/settings/monthly-cap", json={"monthly_cap_usd": base + 0.12})

    r = await client.post(url(slug, batch, "/approve"))
    assert r.status_code == 402, r.text
    after = (await client.get(url(slug, batch))).json()
    assert after["counts"] == {"budgeted": 3}  # not one of them was approved
    assert await committed(client) == base and seen == []

    # the test image alone fits under the cap...
    r = await client.post(url(slug, batch, "/approve"), json={"first_only": True})
    assert r.status_code == 200, r.text
    assert r.json()["counts"] == {"approved": 1, "budgeted": 2}
    # ...and the rest (0.10 on top of 0.05) does not: still all or nothing
    r = await client.post(url(slug, batch, "/approve"))
    assert r.status_code == 402
    assert (await client.get(url(slug, batch))).json()["counts"] == {"approved": 1, "budgeted": 2}
    assert await committed(client) == pytest.approx(base + 0.05)

    await client.put("/v1/settings/monthly-cap", json={"monthly_cap_usd": base + 0.15})
    r = await client.post(url(slug, batch, "/approve"))
    assert r.status_code == 200 and r.json()["counts"] == {"approved": 3}
    assert await committed(client) == pytest.approx(base + 0.15)


async def test_one_approve_then_run_makes_every_image_a_frame_version(client, generators, network):
    seen, _ = generators
    slug = await project(client, "Batch run")
    old = await upload(client, slug, 5)
    assert (
        await client.post(f"/v1/projects/{slug}/shots/1.1/frames", json={"asset_id": old})
    ).status_code == 201
    batch = await make_batch(client, slug)

    # approving runs nothing
    assert (await client.post(url(slug, batch, "/approve"))).status_code == 200
    assert seen == []

    r = await client.post(url(slug, batch, "/run"))
    assert r.status_code == 200, r.text
    body = r.json()
    assert [x["status"] for x in body["ran"]] == ["completed"] * 3
    assert body["batch"]["counts"] == {"completed": 3} and len(seen) == 3
    # shot 1.1 already had an active frame: the new one is a new, inactive version
    one = await frames(client, slug, "1.1")
    assert [(f["version"], f["active"]) for f in one] == [(1, True), (2, False)]
    # shots without a frame get their first (active) version
    for code in ("1.2", "1.3"):
        (frame,) = await frames(client, slug, code)
        assert frame["version"] == 1 and frame["active"]

    # claim-then-run: a second run finds nothing approved and pays nothing
    again = await client.post(url(slug, batch, "/run"))
    assert again.status_code == 409 and len(seen) == 3


async def test_run_is_refused_without_the_network_and_calls_nothing(client, generators):
    seen, _ = generators
    slug = await project(client, "Batch offline")
    batch = await make_batch(client, slug)
    assert (await client.post(url(slug, batch, "/approve"))).status_code == 200
    r = await client.post(url(slug, batch, "/run"))
    assert r.status_code == 409, r.text
    assert seen == []
    assert (await client.get(url(slug, batch))).json()["counts"] == {"approved": 3}


async def test_try_with_one_runs_only_the_first_then_the_rest(client, generators, network):
    seen, _ = generators
    slug = await project(client, "Batch trial")
    batch = await make_batch(client, slug)

    r = await client.post(url(slug, batch, "/approve"), json={"first_only": True})
    assert r.status_code == 200 and r.json()["counts"] == {"approved": 1, "budgeted": 2}
    r = await client.post(url(slug, batch, "/run"))
    assert r.status_code == 200, r.text
    assert len(r.json()["ran"]) == 1 and len(seen) == 1
    items = r.json()["batch"]["items"]
    assert [i["status"] for i in items] == ["completed", "budgeted", "budgeted"]
    assert len(await frames(client, slug, "1.1")) == 1
    assert await frames(client, slug, "1.2") == []

    # a second «try» has nothing left to approve as the first
    r = await client.post(url(slug, batch, "/approve"), json={"first_only": True})
    assert r.status_code == 409

    # the rest: one more explicit yes, one more explicit run
    r = await client.post(url(slug, batch, "/approve"))
    assert r.status_code == 200 and r.json()["counts"] == {"completed": 1, "approved": 2}
    r = await client.post(url(slug, batch, "/run"))
    assert [x["status"] for x in r.json()["ran"]] == ["completed", "completed"]
    assert len(seen) == 3


async def test_a_failed_image_stops_the_batch_and_the_rest_stay_approved(
    client, generators, network
):
    seen, behaviour = generators
    slug = await project(client, "Batch failure")
    batch = await make_batch(client, slug)
    assert (await client.post(url(slug, batch, "/approve"))).status_code == 200
    behaviour["fail"] = True
    r = await client.post(url(slug, batch, "/run"))
    assert r.status_code == 200, r.text
    assert [x["status"] for x in r.json()["ran"]] == ["failed"]
    assert len(seen) == 1
    assert r.json()["batch"]["counts"] == {"failed": 1, "approved": 2}
    assert await frames(client, slug, "1.1") == []


async def test_discard_batch_keeps_what_already_ran(client, generators, network):
    slug = await project(client, "Batch discard")
    batch = await make_batch(client, slug)
    r = await client.post(url(slug, batch, "/discard"))
    assert r.status_code == 200 and r.json()["counts"] == {"discarded": 3}
    assert r.json()["estimated_total"] == 0  # a discarded batch costs nothing
    for action in ("/approve", "/discard", "/run"):
        assert (await client.post(url(slug, batch, action))).status_code == 409

    batch = await make_batch(client, slug)
    await client.post(url(slug, batch, "/approve"), json={"first_only": True})
    assert (await client.post(url(slug, batch, "/run"))).status_code == 200
    r = await client.post(url(slug, batch, "/discard"))
    assert r.json()["counts"] == {"completed": 1, "discarded": 2}


async def test_roles_unknown_shots_and_foreign_batches(client, viewer, generators):
    slug = await project(client, "Batch guards")
    other = await project(client, "Batch guards other")
    batch = await make_batch(client, slug)
    body = {"shots": ["1.1"]}

    assert (await client.get(url(slug, batch), headers=viewer)).status_code == 200
    r = await client.post(f"/v1/projects/{slug}/generations/batch", json=body, headers=viewer)
    assert r.status_code == 403
    assert (await client.post(url(slug, batch, "/approve"), headers=viewer)).status_code == 403
    assert (await client.post(url(slug, batch, "/discard"), headers=viewer)).status_code == 403

    # a bad shot budgets nothing at all
    before = len((await client.get(f"/v1/projects/{slug}/generations")).json())
    r = await client.post(f"/v1/projects/{slug}/generations/batch", json={"shots": ["1.1", "9.9"]})
    assert r.status_code == 404
    assert len((await client.get(f"/v1/projects/{slug}/generations")).json()) == before
    assert (
        await client.post(f"/v1/projects/{slug}/generations/batch", json={"shots": []})
    ).status_code == 422

    # a batch of one project is not reachable through another
    assert (await client.get(url(other, batch))).status_code == 404
    assert (await client.post(url(other, batch, "/approve"))).status_code == 404
