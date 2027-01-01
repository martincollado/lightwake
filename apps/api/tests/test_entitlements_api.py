# SPDX-License-Identifier: AGPL-3.0-or-later
"""The API answers what the edition refuses (ADR-046): problem+json 402 with a stable `code` and a
boolean `upgradable`, for projects, storage, the animatic and paid AI. The edition is a fake one
(`testing_entitlements`); Cloud itself is not needed. Approvals go through the real routes with a
managed backend (the instance serves Gemini) and with the workspace's own key."""

from decimal import Decimal

import pytest

from lightwake_domain.ai.generators import FakeGenerator
from lightwake_domain.extensions import get_extensions
from lightwake_domain.extensions.protocols import ANIMATIC
from lightwake_domain.integrations import Origin
from lightwake_domain.testing_entitlements import LimitedEntitlements, RecordingMetering

PNG = b"\x89PNG\r\n\x1a\n" + b"3" * 16


def _problem(r, code: str, *, upgradable: bool) -> dict:
    assert r.status_code == 402, r.text
    assert r.headers["content-type"].startswith("application/problem+json")
    body = r.json()
    assert body["code"] == code and body["status"] == 402
    assert body["type"] == f"about:blank#{code}"
    assert body["upgradable"] is upgradable  # a real boolean, not "True"
    return body


async def test_a_project_over_the_limit_is_a_402(client):
    get_extensions().entitlements = LimitedEntitlements(projects=1)
    first = await client.post("/v1/projects", json={"title": "Entitlement one"})
    assert first.status_code in (200, 201)
    second = await client.post("/v1/projects", json={"title": "Entitlement two"})
    body = _problem(second, "project_limit", upgradable=True)
    assert body["context"] == {"limit": "1", "used": str(await _active(client))}
    # nothing was created, and what exists is still readable
    assert (await client.get(f"/v1/projects/{first.json()['slug']}")).status_code == 200


async def _active(client) -> int:
    return len([p for p in (await client.get("/v1/projects")).json() if p["status"] != "archived"])


async def test_reactivating_an_archived_project_over_the_limit_is_a_402(client):
    get_extensions().entitlements = LimitedEntitlements(projects=100)
    slug = (await client.post("/v1/projects", json={"title": "Back from archive"})).json()["slug"]
    assert (
        await client.patch(f"/v1/projects/{slug}", json={"status": "archived"})
    ).status_code == 200
    get_extensions().entitlements = LimitedEntitlements(projects=0, upgradable=False)
    r = await client.patch(f"/v1/projects/{slug}", json={"status": "editing"})
    _problem(r, "project_limit", upgradable=False)
    r = await client.post(f"/v1/projects/{slug}/recover")
    _problem(r, "project_limit", upgradable=False)


async def test_an_upload_over_the_storage_limit_is_a_402(client):
    get_extensions().entitlements = LimitedEntitlements()
    slug = (await client.post("/v1/projects", json={"title": "Uploads"})).json()["slug"]
    ok = await client.post(
        f"/v1/projects/{slug}/assets",
        files={"file": ("a.png", PNG, "image/png")},
        data={"kind": "frame"},
    )
    assert ok.status_code == 201
    get_extensions().entitlements = LimitedEntitlements(storage=1)
    refused = await client.post(
        f"/v1/projects/{slug}/assets",
        files={"file": ("b.png", PNG + b"x", "image/png")},
        data={"kind": "frame"},
    )
    body = _problem(refused, "storage_limit", upgradable=True)
    assert body["context"]["limit"] == "1"


async def test_the_animatic_export_without_the_capability_is_a_402(client):
    get_extensions().entitlements = LimitedEntitlements(denied=frozenset({ANIMATIC}))
    slug = (await client.post("/v1/projects", json={"title": "Animatic gate"})).json()["slug"]
    r = await client.get(f"/v1/projects/{slug}/exports/otio")
    _problem(r, "feature_unavailable", upgradable=True)
    assert r.json()["context"] == {"feature": "animatic"}


@pytest.fixture
def instance_serves_gemini(client):
    from lightwake_api.main import app

    s = app.state.settings
    before = (s.ai_backend, s.vertex_project, s.vertex_location)
    s.ai_backend, s.vertex_project, s.vertex_location = "vertex", "lightwake", "global"
    yield
    s.ai_backend, s.vertex_project, s.vertex_location = before


@pytest.fixture
def fake_generator():
    from lightwake_api.main import app
    from lightwake_api.providers import get_generator_factory

    def factory(provider, kind, api_key):
        return FakeGenerator(kind=kind, provider=provider, cost_per_unit=Decimal("0.05"))

    app.dependency_overrides[get_generator_factory] = lambda: factory
    yield
    app.dependency_overrides.pop(get_generator_factory, None)


async def _budgeted(client, title: str) -> tuple[str, str]:
    slug = (await client.post("/v1/projects", json={"title": title})).json()["slug"]
    gen = await client.post(
        f"/v1/projects/{slug}/generations",
        json={"kind": "image", "provider": "gemini", "params": {"prompt": "a quay"}},
    )
    assert gen.status_code in (200, 201), gen.text
    return slug, gen.json()["id"]


async def test_approving_instance_ai_without_credits_is_a_402_and_charges_once_per_try(
    client, instance_serves_gemini, fake_generator
):
    meter = get_extensions().metering = RecordingMetering(refuse="credits_insufficient")
    slug, gid = await _budgeted(client, "Credits refused")
    r = await client.post(f"/v1/projects/{slug}/generations/{gid}/approve")
    _problem(r, "credits_insufficient", upgradable=False)
    [charge] = meter.charges
    assert charge.origin is Origin.INSTANCE and charge.reference == f"generation:{gid}"
    # still waiting for a yes: nothing was approved
    listed = (await client.get(f"/v1/projects/{slug}/generations")).json()
    assert [g["status"] for g in listed] == ["budgeted"]
    # credits arrive: the same approval now goes through
    get_extensions().metering = ok = RecordingMetering()
    done = await client.post(f"/v1/projects/{slug}/generations/{gid}/approve")
    assert done.status_code == 200 and done.json()["status"] == "approved"
    assert [c.reference for c in ok.charges] == [charge.reference]
    # and discarding an approved generation gives the charge back
    assert (await client.post(f"/v1/projects/{slug}/generations/{gid}/discard")).status_code == 200
    assert ok.refunds == [charge.reference]


async def test_approving_with_the_workspaces_own_key_is_never_stopped(client, fake_generator):
    meter = get_extensions().metering = RecordingMetering(refuse="credits_insufficient")
    slug, gid = await _budgeted(client, "Own key")  # backend `keys`: the instance serves nobody
    done = await client.post(f"/v1/projects/{slug}/generations/{gid}/approve")
    assert done.status_code == 200 and done.json()["status"] == "approved"
    assert [c.origin for c in meter.charges] == [Origin.WORKSPACE]


async def test_a_batch_approval_refused_by_the_metering_is_a_402(
    client, instance_serves_gemini, fake_generator
):
    get_extensions().metering = RecordingMetering(refuse="credits_cap_reached", upgradable=True)
    slug = (await client.post("/v1/projects", json={"title": "Batch credits"})).json()["slug"]
    rows = [{"code": f"1.{i}", "what": f"S{i}", "frame_prompt": f"p{i}"} for i in (1, 2)]
    assert (await client.put(f"/v1/projects/{slug}/shots", json=rows)).status_code == 200
    batch = await client.post(
        f"/v1/projects/{slug}/generations/batch", json={"shots": ["1.1", "1.2"]}
    )
    assert batch.status_code == 201, batch.text
    bid = batch.json()["batch_id"]
    r = await client.post(f"/v1/projects/{slug}/generations/batch/{bid}/approve")
    _problem(r, "credits_cap_reached", upgradable=True)
