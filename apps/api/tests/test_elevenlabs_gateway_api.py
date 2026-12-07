# SPDX-License-Identifier: AGPL-3.0-or-later
"""ElevenLabs voice served by the instance's LiteLLM gateway (ADR-053), over the API: settings,
integrations, and a voice run that needs no workspace key while music keeps it. No network."""

import json
from pathlib import Path

from pydantic import SecretStr
import pytest

from lightwake_api import providers
from lightwake_api.providers import get_generator_factory
from lightwake_api.settings import Settings
from lightwake_domain.ai.generators import ElevenLabs, FakeGenerator
from lightwake_domain.ai.transport import HttpResponse

from .conftest import ACCEPT

EXAMPLE = json.loads(
    (Path(__file__).resolve().parents[3] / "fixtures/example/planos.json").read_text("utf-8")
)
GW = {
    "ai_backend": "litellm",
    "vertex_project": "gw-project",
    "vertex_location": "eu",
    "litellm_base_url": "http://gw.invalid:4000",
}


@pytest.fixture(scope="module")
def app(client):
    from lightwake_api.main import app

    return app


@pytest.fixture
def gateway_voice(app):
    """The running app as a LiteLLM instance that serves ElevenLabs voice."""
    s = app.state.settings
    names = (*GW, "litellm_api_key", "litellm_elevenlabs_voice", "ai_network_enabled")
    before = {n: getattr(s, n) for n in names}
    for name, value in GW.items():
        setattr(s, name, value)
    s.litellm_api_key, s.litellm_elevenlabs_voice = SecretStr("sk-instance"), True
    s.ai_network_enabled = True
    yield s
    for name, value in before.items():
        setattr(s, name, value)


def test_the_switch_serves_voice_only_on_a_gateway():
    on = Settings(**GW, litellm_api_key="sk-x", litellm_elevenlabs_voice=True)
    assert set(on.managed_providers) == {"gemini"}
    assert on.managed_providers.kinds == {("elevenlabs", "voice")}
    assert "elevenlabs" not in on.refused_providers  # its key is still taken (music, effects)
    off = Settings(**GW, litellm_api_key="sk-x")
    assert off.managed_providers.kinds == frozenset()
    vertex = Settings(ai_backend="vertex", vertex_project="p", litellm_elevenlabs_voice=True)
    assert vertex.managed_providers.kinds == frozenset()  # ignored without the gateway


def test_the_factory_sends_voice_through_the_gateway_only_without_a_key():
    vertex = Settings(**GW, litellm_api_key="sk-x").vertex
    gw = providers.default_generator_factory(
        "elevenlabs", "voice", None, vertex=vertex, voice_gateway=True
    )
    assert isinstance(gw, ElevenLabs)
    req = gw.build_request({"text": "Hola", "voice_id": "v1"})
    assert req.url == "http://gw.invalid:4000/v1/audio/speech"
    keyed = providers.default_generator_factory(
        "elevenlabs", "voice", "xi-k" * 3, vertex=vertex, voice_gateway=True
    )
    assert keyed.build_request({"text": "Hola", "voice_id": "v1"}).url.startswith(
        "https://api.elevenlabs.io/"
    )
    off = providers.default_generator_factory("elevenlabs", "voice", None, vertex=vertex)
    assert off.build_request({"text": "Hola", "voice_id": "v1"}).url.startswith(
        "https://api.elevenlabs.io/"
    )


async def test_settings_and_integrations_say_the_instance_serves_the_voice(client, gateway_voice):
    info = (await client.get("/v1/settings")).json()["ai_backend"]
    assert info["providers"] == {"gemini": "vertex", "anthropic": "not_used"}
    assert info["instance_kinds"] == {"elevenlabs": ["voice"]}
    el = (await client.get("/v1/integrations/elevenlabs")).json()
    assert el["origin"] == "workspace" and el["instance_capabilities"] == ["tts"]
    gem = (await client.get("/v1/integrations/gemini")).json()
    assert gem["origin"] == "instance" and gem["instance_capabilities"] == []
    caps = (await client.get("/v1/integrations/capabilities")).json()["capabilities"]
    assert "tts" in caps  # no workspace key, the voice still works
    # music and effects still need the workspace key: it can be stored
    put = await client.put(
        "/v1/settings/provider-keys/elevenlabs", json={**ACCEPT, "api_key": "k" * 20}
    )
    assert put.status_code == 200
    await client.delete("/v1/settings/provider-keys/elevenlabs")
    gateway_voice.litellm_elevenlabs_voice = False
    assert (await client.get("/v1/settings")).json()["ai_backend"]["instance_kinds"] == {}
    el = (await client.get("/v1/integrations/elevenlabs")).json()
    assert el["instance_capabilities"] == []
    caps = (await client.get("/v1/integrations/capabilities")).json()["capabilities"]
    assert "tts" not in caps


async def test_a_voice_run_goes_through_the_gateway_and_music_keeps_the_key(
    client, app, gateway_voice
):
    slug = (await client.post("/v1/import/v0", json=EXAMPLE)).json()["slug"]
    sent, keys = [], {}

    async def gateway(req):
        sent.append(req)
        return HttpResponse(
            200, b"MP3", headers={"content-type": "audio/mpeg", "x-litellm-response-cost": "0.004"}
        )

    def factory(provider: str, kind: str, api_key: str | None):
        keys[kind] = api_key
        if kind == "voice":
            return providers.default_generator_factory(
                provider, kind, api_key, gateway, vertex=gateway_voice.vertex, voice_gateway=True
            )
        return FakeGenerator(kind, provider=provider)

    app.dependency_overrides[get_generator_factory] = lambda: factory
    await client.put(
        "/v1/settings/provider-keys/elevenlabs", json={**ACCEPT, "api_key": "xi-workspace-key-0001"}
    )
    try:

        async def go(kind, params):
            gen = (
                await client.post(
                    f"/v1/projects/{slug}/generations",
                    json={"kind": kind, "provider": "elevenlabs", "target": {}, "params": params},
                )
            ).json()
            base = f"/v1/projects/{slug}/generations/{gen['id']}"
            assert (await client.post(f"{base}/approve")).status_code == 200
            ran = await client.post(f"{base}/run")
            assert ran.status_code == 200, ran.text
            return gen, ran.json()

        gen, ran = await go(
            "voice", {"text": "[warmly] Hola", "voice_id": "v1", "model_id": "eleven_v4"}
        )
        assert gen["model"] == "eleven_v4"
        assert ran["status"] == "completed" and ran["actual_cost"] == pytest.approx(0.004)
        assert keys["voice"] is None  # the instance serves it, even with a workspace key stored
        assert sent[0].url == "http://gw.invalid:4000/v1/audio/speech"
        assert sent[0].json_body["input"] == "[warmly] Hola"
        assert sent[0].headers["x-litellm-api-key"] == "Bearer sk-instance"  # Community: one key
        await go("music", {"prompt": "y", "music_length_ms": 5000})
        assert keys["music"] == "xi-workspace-key-0001"
        # switched off in the workspace: the switch governs its key (music, effects), not the
        # instance's voice (ADR-053)
        off = await client.put("/v1/integrations/elevenlabs/state", json={"enabled": False})
        assert off.status_code == 200 and not off.json()["enabled"]
        keys.clear()
        _, ran = await go("voice", {"text": "Hola", "voice_id": "v1"})
        assert ran["status"] == "completed" and keys["voice"] is None
        gen = (
            await client.post(
                f"/v1/projects/{slug}/generations",
                json={
                    "kind": "music",
                    "provider": "elevenlabs",
                    "target": {},
                    "params": {"prompt": "z", "music_length_ms": 5000},
                },
            )
        ).json()
        base = f"/v1/projects/{slug}/generations/{gen['id']}"
        assert (await client.post(f"{base}/approve")).status_code == 200
        refused = await client.post(f"{base}/run")
        assert refused.status_code == 409 and keys.get("music") is None
    finally:
        await client.put("/v1/integrations/elevenlabs/state", json={"enabled": True})
        app.dependency_overrides.pop(get_generator_factory, None)
        await client.delete("/v1/settings/provider-keys/elevenlabs")
