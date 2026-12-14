# SPDX-License-Identifier: AGPL-3.0-or-later
"""The AI spec-sheet search over HTTP (ADR-031 §6 bis): availability, lookup before spending,
budget -> approve (queues the job) -> poll, review with the regulatory rule, the catalogue merge,
roles, and the computed profile / pending_shots / kit checklist. No provider is ever reached."""

import json

import pytest

from lightwake_api.providers import get_specs_researcher_factory
from lightwake_domain.ai.specs_researchers import FakeSpecsResearcher

from .conftest import ACCEPT, database_urls, running_app
from .test_gear_api import _item, _member, _project, _sql

OWNER, APP = database_urls("api_gear")
OFFICIAL = "https://www.dji.com/global/testcopter-x1/specs"
SHOP = "https://shop.example.com/testcopter-x1"


@pytest.fixture(scope="module")
async def client(tmp_path_factory):
    async with running_app(OWNER, APP, tmp_path_factory.mktemp("storage")) as c:
        yield c


@pytest.fixture(scope="module")
def app(client):
    from lightwake_api.main import app

    return app


@pytest.fixture
def network(app):
    app.state.settings.ai_network_enabled = True
    yield
    app.state.settings.ai_network_enabled = False


@pytest.fixture
def fake(app):
    researcher = FakeSpecsResearcher()
    app.dependency_overrides[get_specs_researcher_factory] = lambda: (
        lambda provider, key: researcher
    )
    yield researcher
    app.dependency_overrides.pop(get_specs_researcher_factory, None)


@pytest.fixture
async def key(client):
    r = await client.put(
        "/v1/settings/provider-keys/anthropic", json={**ACCEPT, "api_key": "sk-ant-test-0123456789"}
    )
    assert r.status_code == 200, r.text
    yield
    await client.delete("/v1/settings/provider-keys/anthropic")


async def _proposed(client, **over) -> str:
    """A proposed sheet inserted directly (as the worker would): official weight, shop class."""
    fields = {
        "weight_g": {"value": 249, "source_url": OFFICIAL, "official": True, "confidence": "high"},
        "drone_class": {"value": "C0", "source_url": SHOP, "official": False, "confidence": "low"},
    }
    ws = (await _sql("SELECT id FROM workspaces LIMIT 1"))[0][0]
    row = await _sql(
        """INSERT INTO gear_models(id,workspace_id,brand,model,category,status,fields,sources,origin)
           VALUES (gen_random_uuid(), :w, :b, :m, 'drone', 'proposed', CAST(:f AS jsonb),
                   CAST(:s AS jsonb), 'ai_search') RETURNING id""",
        w=ws,
        b=over.get("brand", "DJI"),
        m=over.get("model", "Testcopter X1"),
        f=json.dumps(over.get("fields", fields)),
        s=json.dumps([{"url": OFFICIAL, "title": "Specs"}]),
    )
    return str(row[0][0])


async def test_availability_reasons_and_estimate(client, app, key):
    r = await client.get("/v1/gear/enrich/availability", params={"category": "drone"})
    assert r.status_code == 200
    assert r.json() == {
        "available": False,
        "reason": "network_off",
        "provider": "anthropic",
        "estimate": pytest.approx(0.12),
        "unit": "USD",
        "category": "drone",
    }
    app.state.settings.ai_network_enabled = True
    try:
        ok = (await client.get("/v1/gear/enrich/availability")).json()
        assert ok["available"] is True and ok["reason"] is None and ok["provider"] == "anthropic"
        await client.delete("/v1/settings/provider-keys/anthropic")
        none = (await client.get("/v1/gear/enrich/availability")).json()
        assert none["reason"] == "no_key" and none["provider"] is None and none["estimate"] is None
    finally:
        app.state.settings.ai_network_enabled = False


async def test_a_known_model_is_found_without_budgeting(client, network, key, fake):
    r = await client.post("/v1/gear/enrich", json={"query": "Mini 4 Pro"})
    assert r.status_code == 200
    body = r.json()
    assert body["generation"] is None and body["estimate"] is None
    assert any(m["key"] == "dji-mini-4-pro" and m["origin"] == "seed" for m in body["found"])
    assert fake.calls == 0
    assert (await _sql("SELECT count(*) FROM generations WHERE kind = 'gear_specs'"))[0][0] == 0


async def test_unavailable_is_a_409_with_the_reason_and_budgets_nothing(client, fake):
    r = await client.post("/v1/gear/enrich", json={"query": "Testcopter Z9"})  # no key, network off
    assert r.status_code == 409 and r.json()["context"]["reason"] == "network_off"
    assert (await _sql("SELECT count(*) FROM generations WHERE kind = 'gear_specs'"))[0][0] == 0


async def test_budget_then_approve_queues_the_job_then_poll_and_discard(client, network, key, fake):
    r = await client.post("/v1/gear/enrich", json={"query": "Testcopter Q7", "category": "drone"})
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["found"] == [] and body["provider"] == "anthropic"
    assert body["estimate"] == pytest.approx(0.12)
    gen = body["generation"]
    assert gen["kind"] == "gear_specs" and gen["status"] == "budgeted"
    assert gen["estimated_cost"] == pytest.approx(0.12) and gen["actual_cost"] is None
    assert gen["target"]["gear_model_query"] == "Testcopter Q7"

    poll = (await client.get(f"/v1/gear/enrich/{gen['id']}")).json()
    assert poll["generation"]["status"] == "budgeted" and poll["model_id"] is None

    ok = await client.post(f"/v1/gear/enrich/{gen['id']}/approve")
    assert ok.status_code == 200 and ok.json()["status"] == "approved"
    jobs = await _sql(
        "SELECT kind, payload FROM jobs WHERE payload->>'generation_id' = :g", g=gen["id"]
    )
    assert [(k, p["generation_id"]) for k, p in jobs] == [("enrich_gear", gen["id"])]
    assert fake.calls == 0  # the API never runs it: the worker does
    assert (await client.post(f"/v1/gear/enrich/{gen['id']}/approve")).status_code == 409
    assert (await client.post(f"/v1/gear/enrich/{gen['id']}/discard")).json()[
        "status"
    ] == "discarded"

    other = (await client.post("/v1/gear/enrich", json={"query": "Testcopter R8"})).json()
    d = await client.post(f"/v1/gear/enrich/{other['generation']['id']}/discard")
    assert d.status_code == 200 and d.json()["status"] == "discarded"
    assert (
        await client.get("/v1/gear/enrich/00000000-0000-0000-0000-000000000000")
    ).status_code == 404


async def test_the_cap_blocks_the_approval(client, network, key, fake):
    gen = (await client.post("/v1/gear/enrich", json={"query": "Testcopter C1"})).json()[
        "generation"
    ]
    await _sql("UPDATE workspaces SET settings = jsonb_set(settings, '{monthly_cap_usd}', '0.01')")
    try:
        assert (await client.get("/v1/gear/enrich/availability")).json()["reason"] == "cap_reached"
        r = await client.post(f"/v1/gear/enrich/{gen['id']}/approve")
        assert r.status_code >= 400 and "cap" in json.dumps(r.json())
        r2 = await client.post("/v1/gear/enrich", json={"query": "Testcopter C2"})
        assert r2.status_code == 409 and r2.json()["context"]["reason"] == "cap_reached"
    finally:
        await _sql("UPDATE workspaces SET settings = settings - 'monthly_cap_usd'")


async def test_review_rule_catalogue_merge_and_reject(client):
    mid = await _proposed(client)
    listed = (await client.get("/v1/gear/models", params={"status": "proposed"})).json()
    assert mid in [m["id"] for m in listed]
    got = (await client.get(f"/v1/gear/models/{mid}")).json()
    assert got["status"] == "proposed" and got["flags"] == {"drone_class": "red"}
    assert got["fields"]["weight_g"]["official"] is True and got["sources"]

    refused = await client.post(f"/v1/gear/models/{mid}/review", json={})
    assert refused.status_code == 422 and refused.json()["context"]["fields"] == "['drone_class']"
    assert (await client.get(f"/v1/gear/models/{mid}")).json()["status"] == "proposed"

    ok = await client.post(
        f"/v1/gear/models/{mid}/review", json={"accept_unofficial_regulatory": True}
    )
    assert ok.status_code == 200, ok.text
    out = ok.json()
    assert out["status"] == "accepted" and out["weight_g"] == 249 and out["drone_class"] == "C0"
    assert out["fields"]["drone_class"]["accepted_unofficial"] is True and out["accepted_at"]

    found = (await client.get("/v1/gear/catalog", params={"q": "testcopter"})).json()
    assert found[0]["key"] == f"model:{mid}" and found[0]["origin"] == "instance"
    made = await client.post("/v1/gear/from-catalog", json={"catalog_key": f"model:{mid}"})
    assert made.status_code == 201 and made.json()[0]["weight_g"] == 249
    assert made.json()[0]["profile"]["summary_key"] == "a1_light"

    mid2 = await _proposed(client, model="Testcopter Y2")
    rej = await client.post(f"/v1/gear/models/{mid2}/reject")
    assert rej.status_code == 200 and rej.json()["status"] == "rejected"
    assert (await client.post(f"/v1/gear/models/{mid2}/reject")).status_code == 409
    accepted = (await client.get("/v1/gear/models", params={"status": "accepted"})).json()
    assert mid in [m["id"] for m in accepted] and mid2 not in [m["id"] for m in accepted]
    assert (await client.get("/v1/gear/models", params={"status": "bogus"})).status_code == 422


async def test_roles(client, network, key, fake):
    mid = await _proposed(client, model="Testcopter V3")
    viewer = await _member(client, "viewer")
    assert (await client.get("/v1/gear/models", headers=viewer)).status_code == 200
    assert (await client.get(f"/v1/gear/models/{mid}", headers=viewer)).status_code == 200
    assert (await client.get("/v1/gear/enrich/availability", headers=viewer)).json()["available"]
    for method, url, kwargs in [
        ("post", "/v1/gear/enrich", {"json": {"query": "Testcopter W4"}}),
        ("post", f"/v1/gear/models/{mid}/review", {"json": {}}),
        ("post", f"/v1/gear/models/{mid}/reject", {}),
    ]:
        assert (await getattr(client, method)(url, headers=viewer, **kwargs)).status_code == 403
    cl = await _member(client, "client")
    assert (await client.get("/v1/gear/models", headers=cl)).status_code in (401, 403)
    assert (
        await client.post("/v1/gear/enrich", headers=cl, json={"query": "Testcopter W4"})
    ).status_code in (401, 403)


async def test_computed_profile_pending_shots_and_kit_checklist(client):
    slug = await _project(client, "Computed")
    drone = await _item(client, "Computed drone", "drone", weight_g=249, drone_class="C0")
    cam = await _item(client, "Computed cam", "camera")
    r = await client.put(
        f"/v1/projects/{slug}/shots/1.1/gear", json={"item_ids": [drone["id"], cam["id"]]}
    )
    assert r.status_code == 200, r.text
    rows = {i["id"]: i for i in (await client.get("/v1/gear")).json()}
    assert rows[drone["id"]]["profile"]["subcategories"] == ["A1"]
    assert set(rows[drone["id"]]["profile"]) == {
        "subcategories",
        "outside_open",
        "requirements",
        "summary_key",
    }
    assert rows[cam["id"]]["profile"] is None and rows[cam["id"]]["pending_shots"] == 1
    detail = (await client.get(f"/v1/gear/{drone['id']}")).json()
    assert detail["pending_shots"] == 1 and detail["profile"]["summary_key"] == "a1_light"

    kit = await client.post(
        "/v1/gear/kits", json={"name": "Computed kit", "item_ids": [drone["id"], cam["id"]]}
    )
    assert kit.status_code == 201
    body = kit.json()
    assert body["used_in_shots"] == 1
    assert {"key", "text_key", "params", "item_ids"} <= set(body["checklist"][0])
    assert "drone_zones" in [line["key"] for line in body["checklist"]]
    assert all("serial_number" not in i and "notes" not in i for i in body["items"])
    listed = [k for k in (await client.get("/v1/gear/kits")).json() if k["id"] == body["id"]]
    assert listed[0]["used_in_shots"] == 1 and listed[0]["checklist"]
    patched = await client.patch(f"/v1/gear/kits/{body['id']}", json={"item_ids": []})
    assert patched.json()["used_in_shots"] == 0 and patched.json()["checklist"] == []
