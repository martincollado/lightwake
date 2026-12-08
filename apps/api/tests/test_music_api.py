# SPDX-License-Identifier: AGPL-3.0-or-later
"""Music and sound-effect generations over the API: factory wiring, budget, approve, run, the cue
candidate and its explicit activation. Fake generators only; nothing reaches a provider."""

from decimal import Decimal
import json
from pathlib import Path

import pytest

from lightwake_api import providers
from lightwake_api.providers import get_generator_factory
from lightwake_domain.ai.endpoints import VertexConfig
from lightwake_domain.ai.generators import (
    ElevenLabsMusic,
    ElevenLabsSfx,
    FakeGenerator,
    LyriaMusic,
)
from lightwake_domain.errors import ValidationError

from . import conftest
from .conftest import ACCEPT

DB = "audio"
EXAMPLE = json.loads(
    (Path(__file__).resolve().parents[3] / "fixtures/example/planos.json").read_text("utf-8")
)


@pytest.fixture(scope="module")
def _audio_db():
    owner, app = conftest.OWNER, conftest.APP
    conftest.OWNER, conftest.APP = conftest.database_urls("api", DB)
    yield
    conftest.OWNER, conftest.APP = owner, app


@pytest.fixture(scope="module")
async def client(_audio_db, client):
    return client


@pytest.fixture(scope="module")
def app(client):
    from lightwake_api.main import app

    return app


def test_factory_builds_each_adapter_and_lyria_needs_vertex():
    el_music = providers.default_generator_factory("elevenlabs", "music", "k" * 10)
    el_sfx = providers.default_generator_factory("elevenlabs", "sfx", "k" * 10)
    assert isinstance(el_music, ElevenLabsMusic) and isinstance(el_sfx, ElevenLabsSfx)
    with pytest.raises(ValidationError):  # the keys path has no Lyria
        providers.default_generator_factory("gemini", "music", None)
    vertex = VertexConfig("my-project", "global")
    lyria = providers.default_generator_factory(
        "gemini", "music", None, vertex=vertex, music_location="us-central1"
    )
    assert isinstance(lyria, LyriaMusic)
    assert lyria.build_request({"prompt": "x"}).url.startswith(
        "https://us-central1-aiplatform.googleapis.com/v1/projects/my-project/locations/us-central1/"
    )
    same = providers.default_generator_factory("gemini", "music", None, vertex=vertex)
    assert "/locations/global/" in same.build_request({"prompt": "x"}).url


async def _project(client):
    slug = (await client.post("/v1/import/v0", json=EXAMPLE)).json()["slug"]
    cue = await client.post(
        f"/v1/projects/{slug}/cues",
        json=[{"kind": "effect", "name": "puerta", "start_s": 2, "end_s": 4, "anchor_shot": "1.1"}],
    )
    assert cue.status_code == 201, cue.text
    view = (await client.get(f"/v1/projects/{slug}/audio")).json()
    return slug, next(c["id"] for c in view["cues"] if c["name"] == "puerta")


async def test_budget_estimates_in_usd_and_validates_the_target(client):
    slug, cue = await _project(client)
    sfx = await client.post(
        f"/v1/projects/{slug}/generations",
        json={
            "kind": "sfx",
            "provider": "elevenlabs",
            "target": {"cue_id": cue},
            "params": {"text": "door", "duration_seconds": 5},
        },
    )
    assert sfx.status_code == 201, sfx.text
    body = sfx.json()
    assert body["kind"] == "sfx" and body["status"] == "budgeted" and body["cost_unit"] == "USD"
    assert Decimal(str(body["estimated_cost"])) == Decimal("0.04")
    music = await client.post(
        f"/v1/projects/{slug}/generations",
        json={
            "kind": "music",
            "provider": "elevenlabs",
            "params": {"prompt": "strings", "music_length_ms": 20000},
        },
    )
    assert music.status_code == 201 and music.json()["estimated_cost"] == pytest.approx(0.06)
    for bad in (  # no cue, no duration, Lyria without Vertex
        {"kind": "sfx", "provider": "elevenlabs", "params": {"text": "d", "duration_seconds": 2}},
        {
            "kind": "sfx",
            "provider": "elevenlabs",
            "target": {"cue_id": cue},
            "params": {"text": "d"},
        },
        {"kind": "music", "provider": "gemini", "params": {"prompt": "x"}},
    ):
        r = await client.post(f"/v1/projects/{slug}/generations", json=bad)
        assert r.status_code == 422, r.text


async def test_music_and_sfx_run_register_and_activate(client, app):
    slug, cue = await _project(client)

    def factory(provider: str, kind: str, api_key: str | None):
        return FakeGenerator(kind, provider=provider)

    app.dependency_overrides[get_generator_factory] = lambda: factory
    app.state.settings.ai_network_enabled = True
    for provider in ("gemini", "elevenlabs"):
        await client.put(
            f"/v1/settings/provider-keys/{provider}",
            json={**ACCEPT, "api_key": "test-key-1234567890"},
        )
    try:

        async def go(kind, provider, target, params):
            gen = (
                await client.post(
                    f"/v1/projects/{slug}/generations",
                    json={"kind": kind, "provider": provider, "target": target, "params": params},
                )
            ).json()
            base = f"/v1/projects/{slug}/generations/{gen['id']}"
            assert (await client.post(f"{base}/approve")).status_code == 200
            ran = await client.post(f"{base}/run")
            assert ran.status_code == 200, ran.text
            return ran.json()

        await go("music", "gemini", {"name": "Tema"}, {"prompt": "x"})
        second = await go(
            "music", "elevenlabs", {"name": "Tema"}, {"prompt": "y", "music_length_ms": 5000}
        )
        assert second["status"] == "completed" and second["asset_id"]
        view = (await client.get(f"/v1/projects/{slug}/audio")).json()
        by_name = {v["name"]: v for v in view["music_versions"]}
        assert by_name["Tema"]["active"] and not by_name["Tema (2)"]["active"]
        put = await client.put(
            f"/v1/projects/{slug}/audio/music", json=[{"name": "Tema (2)", "active": True}]
        )
        assert [v["name"] for v in put.json()["music_versions"] if v["active"]] == ["Tema (2)"]

        fx = await go("sfx", "elevenlabs", {"cue_id": cue}, {"text": "d", "duration_seconds": 2})
        view = (await client.get(f"/v1/projects/{slug}/audio")).json()
        assert next(c for c in view["cues"] if c["id"] == cue)["asset_id"] is None
        [cand] = view["cue_versions"][cue]
        assert cand["asset_id"] == fx["asset_id"] and not cand["active"]
        used = await client.put(
            f"/v1/projects/{slug}/audio/cues/{cue}/asset", json={"asset_id": fx["asset_id"]}
        )
        assert used.status_code == 200 and used.json()["cue_versions"][cue][0]["active"]
        bad = await client.put(
            f"/v1/projects/{slug}/audio/cues/{cue}/asset",
            json={"asset_id": "00000000-0000-0000-0000-000000000001"},
        )
        assert bad.status_code == 404
    finally:
        app.state.settings.ai_network_enabled = False
        for provider in ("gemini", "elevenlabs"):
            await client.delete(f"/v1/settings/provider-keys/{provider}")
        app.dependency_overrides.pop(get_generator_factory, None)
