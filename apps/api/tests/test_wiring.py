# SPDX-License-Identifier: AGPL-3.0-or-later
"""Exports, assistant, criteria, generations, provider keys and runner packages over the API.

Nothing here reaches a provider: the assistant is the fake, generators are `FakeGenerator`
(injected through dependency overrides) and the network switch is off unless a test flips it.
"""

from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from .conftest import ACCEPT, OWNER

SECRET = "sk-ant-super-secret-key-9f3a"


@pytest.fixture(scope="module")
def app(client):
    from lightwake_api.main import app

    return app


@pytest.fixture
def network(app):
    """Flips AI_NETWORK_ENABLED for one test."""
    app.state.settings.ai_network_enabled = True
    yield
    app.state.settings.ai_network_enabled = False


@pytest.fixture
def fake_generators(app):
    from lightwake_api.providers import get_generator_factory
    from lightwake_domain.ai.generators import FakeGenerator

    created: list[FakeGenerator] = []

    def factory(provider: str, kind: str, api_key: str | None):
        assert provider == "gemini"
        gen = FakeGenerator(kind=kind, provider=provider, cost_per_unit=Decimal("0.05"))
        created.append(gen)
        return gen

    app.dependency_overrides[get_generator_factory] = lambda: factory
    yield created
    app.dependency_overrides.pop(get_generator_factory, None)


@pytest.fixture(scope="module")
async def viewer(make_member):
    return await make_member("viewer")


@pytest.fixture(scope="module")
async def editor(make_member):
    return await make_member("editor")


async def new_project(client, title: str, shots: list[dict] | None = None) -> str:
    slug = (await client.post("/v1/projects", json={"title": title})).json()["slug"]
    if shots:
        r = await client.put(f"/v1/projects/{slug}/shots", json=shots)
        assert r.status_code == 200, r.text
    return slug


# ── Exports ─────────────────────────────────────────────────────────────────


async def test_export_enqueues_the_job_the_worker_expects(client, viewer):
    slug = await new_project(client, "Exports", [{"code": "1.1", "what": "A"}])
    r = await client.post(
        f"/v1/projects/{slug}/exports", json={"kind": "guide", "dates": ["2026-11-25"]}
    )
    assert r.status_code == 202, r.text
    body = r.json()
    assert body["status"] == "pending"
    assert body["kind"] == "guide_html"
    assert body["asset_id"] is None

    engine = create_async_engine(OWNER)
    async with engine.connect() as conn:
        row = (
            await conn.execute(
                text("SELECT kind, status, payload FROM jobs WHERE id = :i"), {"i": body["job_id"]}
            )
        ).one()
    await engine.dispose()
    assert row.kind == "generate_guide"
    assert row.status == "pending"
    assert row.payload == {
        "project": slug,
        "export_id": body["id"],
        "dates": ["2026-11-25"],
    }

    r = await client.post(f"/v1/projects/{slug}/exports", json={"kind": "project_json"})
    assert r.status_code == 202
    listed = (await client.get(f"/v1/projects/{slug}/exports")).json()
    assert {e["kind"] for e in listed} == {"guide_html", "project_json"}
    assert all(e["status"] == "pending" and e["asset_id"] is None for e in listed)

    # a viewer reads the list but cannot queue work
    assert (await client.get(f"/v1/projects/{slug}/exports", headers=viewer)).status_code == 200
    r = await client.post(f"/v1/projects/{slug}/exports", json={"kind": "guide"}, headers=viewer)
    assert r.status_code == 403


async def test_export_rejects_unknown_kind(client):
    slug = await new_project(client, "Exports bad kind")
    r = await client.post(f"/v1/projects/{slug}/exports", json={"kind": "pdf"})
    assert r.status_code == 422


# ── Assistant ───────────────────────────────────────────────────────────────


async def test_ask_uses_fake_assistant_without_network(client, viewer):
    slug = await new_project(client, "Ask")
    r = await client.post(f"/v1/projects/{slug}/ask", json={"request": "crea parte Amanecer"})
    assert r.status_code == 201, r.text
    prop = r.json()
    assert prop["status"] == "pending"
    assert prop["origin"] == "canvas"
    assert prop["changes"][0]["op"] == "create_part"
    r = await client.post(
        f"/v1/projects/{slug}/ask", json={"request": "crea parte X"}, headers=viewer
    )
    assert r.status_code == 403


async def test_ask_with_key_and_network_maps_provider_errors_to_502(
    client, app, network, monkeypatch
):
    from pydantic_ai.exceptions import ModelHTTPError
    from pydantic_ai.models.function import FunctionModel

    from lightwake_api.routes import ai as ai_routes
    from lightwake_domain.ai.agents import AgentAssistant, ModelChoice

    seen: list[str] = []

    async def failing(messages, info):
        seen.append("asked")
        raise ModelHTTPError(status_code=500, model_name="fm", body=f"boom {SECRET}")

    real = ai_routes.assistant_for

    async def through_the_agent(db, actor, settings, transport):
        # the factory still decides by key and network: only the model is swapped for a script
        provider = await real(db, actor, settings, transport)
        assert isinstance(provider, AgentAssistant) and provider.name == "anthropic"
        return AgentAssistant(ModelChoice(FunctionModel(function=failing), "anthropic", "fm", "fm"))

    monkeypatch.setattr(ai_routes, "assistant_for", through_the_agent)
    assert (
        await client.put("/v1/settings/provider-keys/anthropic", json={**ACCEPT, "api_key": SECRET})
    ).status_code == 200
    slug = await new_project(client, "Ask real")
    try:
        r = await client.post(f"/v1/projects/{slug}/ask", json={"request": "crea parte Y"})
    finally:
        await client.delete("/v1/settings/provider-keys/anthropic")
    assert r.status_code == 502, r.text
    assert r.headers["content-type"].startswith("application/problem+json")
    assert r.json()["code"] == "provider_error"
    assert seen == ["asked"]  # the real factory was chosen and the model was asked once
    assert SECRET not in r.text


# ── Criteria ────────────────────────────────────────────────────────────────


async def test_criteria_findings_and_active_list(client):
    slug = await new_project(client, "Criteria", [{"code": "1.1", "what": "A"}])
    r = await client.get(f"/v1/projects/{slug}/criteria", params={"locale": "en"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["locale"] == "en"
    assert body["criteria"] and {"key", "name", "explanation"} <= set(body["criteria"][0])
    assert isinstance(body["findings"], list)
    keys = {c["key"] for c in body["criteria"]}
    assert {f["criterion"] for f in body["findings"]} <= keys
    es = (await client.get(f"/v1/projects/{slug}/criteria", params={"locale": "es"})).json()
    assert es["criteria"][0]["name"] != body["criteria"][0]["name"]


# ── Generations ─────────────────────────────────────────────────────────────


async def test_generation_lifecycle_run_stores_asset_and_frame(
    client, viewer, app, fake_generators
):
    slug = await new_project(client, "Gen", [{"code": "1.1", "what": "A"}])
    base = f"/v1/projects/{slug}/generations"
    r = await client.post(
        base,
        json={
            "kind": "image",
            "provider": "gemini",
            "target": {"shot": "1.1"},
            "params": {"prompt": "cliff at dawn"},
        },
    )
    assert r.status_code == 201, r.text
    gen = r.json()
    assert gen["status"] == "budgeted" and gen["estimated_cost"] == 0.05
    assert sum(g.calls for g in fake_generators) == 0  # budgeting spends and calls nothing

    # a viewer can neither budget nor approve
    r = await client.post(
        base, json={"kind": "image", "provider": "gemini", "params": {}}, headers=viewer
    )
    assert r.status_code == 403
    r = await client.post(f"{base}/{gen['id']}/approve", headers=viewer)
    assert r.status_code == 403

    assert (await client.post(f"{base}/{gen['id']}/approve")).json()["status"] == "approved"

    # run is refused while the instance has the network disabled, and nothing is called
    r = await client.post(f"{base}/{gen['id']}/run")
    assert r.status_code == 409
    assert r.headers["content-type"].startswith("application/problem+json")
    assert sum(g.calls for g in fake_generators) == 0

    # the stored key is loaded to build the generator, even though the fake ignores it
    await client.put("/v1/settings/provider-keys/gemini", json={**ACCEPT, "api_key": SECRET})
    app.state.settings.ai_network_enabled = True
    try:
        r = await client.post(f"{base}/{gen['id']}/run")
    finally:
        app.state.settings.ai_network_enabled = False
        await client.delete("/v1/settings/provider-keys/gemini")
    assert r.status_code == 200, r.text
    assert SECRET not in r.text
    done = r.json()
    assert done["status"] == "completed" and done["asset_id"]
    assert sum(g.calls for g in fake_generators) == 1
    frames = (await client.get(f"/v1/projects/{slug}/shots/1.1/frames")).json()
    assert len(frames) == 1 and frames[0]["asset"] == done["asset_id"] and frames[0]["active"]
    assert (await client.get(f"/v1/assets/{done['asset_id']}")).content.startswith(b"fake-")

    assert [g["id"] for g in (await client.get(base)).json()] == [gen["id"]]
    assert (await client.get(base, headers=viewer)).status_code == 200
    assert (await client.post(f"{base}/{gen['id']}/discard")).status_code == 409
    spend = (await client.get("/v1/spend")).json()
    assert spend["month_to_date"] >= 0.05


async def test_run_with_a_bad_target_fails_before_the_provider_is_called(
    client, network, fake_generators
):
    slug = await new_project(client, "Gen bad target", [{"code": "1.1", "what": "A"}])
    base = f"/v1/projects/{slug}/generations"
    await client.put("/v1/settings/provider-keys/gemini", json={**ACCEPT, "api_key": SECRET})
    try:
        for shot, status in (("9.9", 404), ("1", 422)):
            gen = (
                await client.post(
                    base,
                    json={
                        "kind": "image",
                        "provider": "gemini",
                        "target": {"shot": shot},
                        "params": {"prompt": "x"},
                    },
                )
            ).json()
            await client.post(f"{base}/{gen['id']}/approve")
            r = await client.post(f"{base}/{gen['id']}/run")
            assert r.status_code == status, r.text
    finally:
        await client.delete("/v1/settings/provider-keys/gemini")
    assert sum(g.calls for g in fake_generators) == 0  # nothing paid, nothing to re-run twice
    approved = (await client.get(base, params={"status": "approved"})).json()
    assert len(approved) == 2


async def test_discard_budgeted_generation_and_unapproved_run(client, network, fake_generators):
    slug = await new_project(client, "Gen discard")
    base = f"/v1/projects/{slug}/generations"
    gen = (
        await client.post(
            base, json={"kind": "voice", "provider": "gemini", "params": {"text": "hola"}}
        )
    ).json()
    r = await client.post(f"{base}/{gen['id']}/run")  # network on, but never approved
    assert r.status_code == 402
    assert (await client.post(f"{base}/{gen['id']}/discard")).json()["status"] == "discarded"
    assert sum(g.calls for g in fake_generators) == 0


async def test_budget_for_real_provider_estimates_without_key_or_network(client):
    slug = await new_project(client, "Gen gemini")
    r = await client.post(
        f"/v1/projects/{slug}/generations",
        json={"kind": "image", "provider": "gemini", "params": {"prompt": "x", "n": 2}},
    )
    assert r.status_code == 201, r.text
    assert r.json()["estimated_cost"] == pytest.approx(0.08)
    r = await client.post(
        f"/v1/projects/{slug}/generations", json={"kind": "image", "provider": "nope", "params": {}}
    )
    assert r.status_code == 422


# ── Provider keys ───────────────────────────────────────────────────────────


async def test_provider_keys_owner_only_and_never_returned(client, editor):
    r = await client.put("/v1/settings/provider-keys/gemini", json={**ACCEPT, "api_key": SECRET})
    assert r.status_code == 200
    assert r.json()["last4"] == SECRET[-4:]
    assert SECRET not in r.text

    r = await client.get("/v1/settings/provider-keys")
    assert SECRET not in r.text and "ciphertext" not in r.text
    assert [k["provider"] for k in r.json()] == ["gemini"]

    # an editor can neither list, replace nor delete keys
    assert (await client.get("/v1/settings/provider-keys", headers=editor)).status_code == 403
    r = await client.put(
        "/v1/settings/provider-keys/gemini", json={**ACCEPT, "api_key": "x" * 20}, headers=editor
    )
    assert r.status_code == 403
    assert (
        await client.delete("/v1/settings/provider-keys/gemini", headers=editor)
    ).status_code == 403

    assert (await client.delete("/v1/settings/provider-keys/gemini")).status_code == 204
    assert (await client.delete("/v1/settings/provider-keys/gemini")).status_code == 404
    r = await client.put("/v1/settings/provider-keys/unknown", json={**ACCEPT, "api_key": SECRET})
    assert r.status_code == 422

    # the key is also absent from what the database exposes to the app as readable text
    engine = create_async_engine(OWNER)
    async with engine.connect() as conn:
        dump = (
            await conn.execute(text("SELECT string_agg(detail::text, ' ') FROM audit_log"))
        ).scalar()
    await engine.dispose()
    assert SECRET not in (dump or "")


# ── Runner packages ─────────────────────────────────────────────────────────


async def test_runner_package_round_trip(client, viewer):
    slug = await new_project(
        client,
        "Runner",
        [
            {"code": "1.1", "what": "A", "start_s": 0, "end_s": 6},
            {"code": "1.2", "what": "B", "start_s": 6, "end_s": 14},
            {"code": "1.3", "what": "no times"},
        ],
    )
    png = b"\x89PNG\r\n\x1a\n" + b"2" * 16
    asset = (
        await client.post(
            f"/v1/projects/{slug}/assets",
            files={"file": ("f.png", png, "image/png")},
            data={"kind": "frame"},
        )
    ).json()["id"]
    await client.post(f"/v1/projects/{slug}/shots/1.1/frames", json={"asset_id": asset})

    r = await client.post(f"/v1/projects/{slug}/runner/packages")
    assert r.status_code == 201, r.text
    pkg = r.json()
    assert pkg["kind"] == "resolve_package" and pkg["status"] == "pending"
    pid = pkg["package_id"]

    manifest = (await client.get(f"/v1/runner/packages/{pid}")).json()
    assert manifest["format"] == "lightwake-resolve-package/1"
    assert manifest["package_id"] == pid
    assert [s["code"] for s in manifest["shots"]] == ["1.1", "1.2"]  # no-times shot is left out
    assert manifest["shots"][0]["frame"]["url"] == f"/v1/assets/{asset}"
    assert manifest["shots"][1]["frame"] is None
    assert manifest["content_end_s"] == 14

    # the manifest is exactly what the local runner parses
    package = pytest.importorskip("lightwake_local.package")
    parsed = package.PackageManifest.model_validate(manifest)
    assert parsed.timeline_name == "Animatic v1"
    plan = package.build_plan(parsed, "/tmp/work")
    downloads = [
        a for st in plan.steps for a in st.actions if isinstance(a, package.DownloadAction)
    ]
    assert [d.url for d in downloads] == [f"/v1/assets/{asset}"]
    assert downloads[0].dest.startswith("/tmp/work/assets/000-")  # runner sanitises the name

    # a viewer may read the package but not create one
    assert (await client.get(f"/v1/runner/packages/{pid}", headers=viewer)).status_code == 200
    assert (
        await client.post(f"/v1/projects/{slug}/runner/packages", headers=viewer)
    ).status_code == 403
    r = await client.put(
        f"/v1/runner/packages/{pid}/report",
        json={"package_id": pid, "dry_run": True},
        headers=viewer,
    )
    assert r.status_code == 403

    assert (await client.get(f"/v1/runner/packages/{pid}/report")).json() is None
    report = {"package_id": pid, "dry_run": True, "steps": [{"n": "1"}], "warnings": ["w"]}
    r = await client.put(f"/v1/runner/packages/{pid}/report", json=report)
    assert r.status_code == 200 and r.json()["status"] == "pending"
    assert (await client.get(f"/v1/runner/packages/{pid}/report")).json() == report

    done = {**report, "dry_run": False}
    assert (await client.put(f"/v1/runner/packages/{pid}/report", json=done)).json()[
        "status"
    ] == "done"
    other = {**report, "package_id": "00000000-0000-0000-0000-000000000000"}
    assert (await client.put(f"/v1/runner/packages/{pid}/report", json=other)).status_code == 422

    listed = (await client.get(f"/v1/projects/{slug}/exports")).json()
    assert [e["status"] for e in listed if e["kind"] == "resolve_package"] == ["done"]

    v2 = (await client.post(f"/v1/projects/{slug}/runner/packages")).json()
    assert v2["version"] == 2


async def test_runner_package_needs_timed_shots_and_a_real_id(client):
    slug = await new_project(client, "Runner empty", [{"code": "1.1", "what": "A"}])
    assert (await client.post(f"/v1/projects/{slug}/runner/packages")).status_code == 422
    missing = "00000000-0000-0000-0000-000000000000"
    assert (await client.get(f"/v1/runner/packages/{missing}")).status_code == 404
