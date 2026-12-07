# SPDX-License-Identifier: AGPL-3.0-or-later
"""ElevenLabs voice: model choice, audio tags and the LiteLLM gateway route (ADR-053). No network."""

from decimal import Decimal
import pickle
import uuid

import pytest

from lightwake_domain.ai import voice_models
from lightwake_domain.ai.endpoints import (
    LiteLLMGateway,
    ManagedAI,
    VertexConfig,
    kinds_served,
    managed_providers,
    serves,
)
from lightwake_domain.ai.gateway_scope import GatewayCall, use_gateway
from lightwake_domain.ai.generators import ElevenLabs
from lightwake_domain.ai.transport import HttpResponse, no_network
from lightwake_domain.errors import ValidationError
from lightwake_domain.integrations import Origin
from lightwake_domain.services.entitlements import origin_of

GATEWAY = VertexConfig("proj", gateway=LiteLLMGateway("http://gw.invalid:4000/", "sk-instance"))
TAGGED = "[warmly] Bienvenidos a Alsar.  [pause] Empezamos."


# ── models and tags ─────────────────────────────────────────────────────────────────────────


def test_default_model_and_allow_list():
    assert voice_models.model(None).id == "eleven_multilingual_v2"
    assert voice_models.model("eleven_v4").audio_tags
    assert voice_models.model("eleven_v3").audio_tags
    with pytest.raises(ValidationError):
        voice_models.model("eleven_v9")


def test_tags_are_removed_only_for_a_model_that_reads_them_aloud():
    v2, v4 = voice_models.model("eleven_multilingual_v2"), voice_models.model("eleven_v4")
    assert voice_models.spoken_text(TAGGED, v2) == "Bienvenidos a Alsar. Empezamos."
    assert voice_models.spoken_text(TAGGED, v4) == TAGGED
    # SSML breaks, numbers in brackets and empty brackets are not tags
    plain = 'Uno <break time="1.0s" /> dos [1] tres []'
    assert voice_models.spoken_text(plain, v2) == plain
    assert voice_models.spoken_text("[sighs]\nHola", v2) == "Hola"


def test_estimate_counts_what_is_sent_and_says_tags_were_removed():
    el = ElevenLabs("xi-key", no_network)
    v2 = el.estimate({"text": TAGGED})
    sent = "Bienvenidos a Alsar. Empezamos."
    assert v2.detail == {
        "characters": len(sent),
        "model": "eleven_multilingual_v2",
        "audio_tags_removed": True,
    }
    req = el.build_request({"text": TAGGED, "voice_id": "v1"})
    assert req.json_body is not None and req.json_body["text"] == sent
    v4 = el.estimate({"text": TAGGED, "model_id": "eleven_v4"})
    assert v4.detail == {"characters": len(TAGGED), "model": "eleven_v4"}
    req = el.build_request({"text": TAGGED, "voice_id": "v1", "model_id": "eleven_v4"})
    assert req.json_body is not None
    assert req.json_body["model_id"] == "eleven_v4" and req.json_body["text"] == TAGGED
    with pytest.raises(ValidationError):
        el.estimate({"text": "Hola", "model_id": "nope"})


def test_price_per_1k_chars_override_still_applies():
    el = ElevenLabs("xi-key", no_network, price_per_1k_chars=Decimal("0.30"))
    assert el.estimate({"text": "x" * 1000}).cost == Decimal("0.30")


async def test_generate_reports_the_model_that_spoke():
    sent = []

    async def transport(req):
        sent.append(req)
        return HttpResponse(200, b"MP3")

    res = await ElevenLabs("xi-key", transport).generate(
        {"text": "Hola", "voice_id": "v1", "model_id": "eleven_v3"}
    )
    assert res.model == "eleven_v3" == sent[0].json_body["model_id"]


@pytest.mark.parametrize("bad", ["", [], {}, 3])
def test_a_model_id_given_must_name_a_model(bad):
    with pytest.raises(ValidationError):
        ElevenLabs("xi-key", no_network).estimate({"text": "Hola", "model_id": bad})


def test_text_left_empty_by_tag_removal_is_refused_when_budgeted():
    el = ElevenLabs("xi-key", no_network)
    with pytest.raises(ValidationError):
        el.estimate({"text": "[warmly] [pause]"})
    assert el.estimate({"text": "[warmly] [pause]", "model_id": "eleven_v4"}).cost > 0


# ── through the gateway ─────────────────────────────────────────────────────────────────────


def test_gateway_needs_a_litellm_gateway():
    with pytest.raises(ValidationError):
        ElevenLabs("", no_network, gateway=VertexConfig("proj"))


async def test_gateway_request_uses_the_workspace_virtual_key_and_reports_cost():
    seen = []

    async def transport(req):
        seen.append(req)
        return HttpResponse(
            200,
            b"MP3",
            headers={
                "content-type": "audio/mpeg",
                "x-litellm-response-cost": "0.0054",
                "x-litellm-call-id": "call-1",
            },
        )

    el = ElevenLabs("", transport, gateway=GATEWAY)
    ws = uuid.uuid4()
    call = GatewayCall(ws, key="sk-workspace", user="u1")
    with use_gateway(call):
        res = await el.generate(
            {"text": TAGGED, "voice_id": "v1", "model_id": "eleven_v4", "stability": 0.4}
        )
    req = seen[0]
    assert req.url == "http://gw.invalid:4000/v1/audio/speech"
    assert req.headers["x-litellm-api-key"] == "Bearer sk-workspace"
    assert req.headers["x-litellm-end-user-id"] == "u1"
    assert "xi-api-key" not in req.headers  # the ElevenLabs key lives in the gateway only
    assert req.json_body == {
        "model": "elevenlabs/eleven_v4",
        "input": TAGGED,
        "voice": "v1",
        "response_format": "mp3",
        "metadata": {"app": "lightwake", "lw_workspace": str(ws)},
        "extra_body": {"voice_settings": {"stability": 0.4}},
    }
    assert res.content == b"MP3" and res.actual_cost == Decimal("0.0054")
    assert res.external_ids["litellm_call_id"] == "call-1"
    assert call.total() == Decimal("0.0054")


async def test_gateway_without_scope_uses_the_instance_key_and_no_voice_settings():
    seen = []

    async def transport(req):
        seen.append(req)
        return HttpResponse(200, b"MP3")

    await ElevenLabs("", transport, gateway=GATEWAY).generate({"text": "Hola", "voice_id": "v1"})
    assert seen[0].headers["x-litellm-api-key"] == "Bearer sk-instance"
    assert "extra_body" not in seen[0].json_body
    assert seen[0].json_body["model"] == "elevenlabs/eleven_multilingual_v2"


# ── who serves what ─────────────────────────────────────────────────────────────────────────


def test_managed_providers_with_gateway_kinds():
    kinds = {("elevenlabs", "voice")}
    assert managed_providers("keys", kinds) == frozenset()
    vertex = managed_providers("vertex", kinds)
    assert set(vertex) == {"gemini"} and vertex.kinds == frozenset()
    gw = managed_providers("litellm", kinds | {("elevenlabs", "music")})  # only what it can serve
    assert set(gw) == {"gemini"} and gw.kinds == frozenset(kinds)
    assert serves(gw, "gemini") and serves(gw, "gemini", "image")
    assert serves(gw, "elevenlabs", "voice")
    assert not serves(gw, "elevenlabs") and not serves(gw, "elevenlabs", "music")
    assert "elevenlabs" not in gw  # plain membership still means "fully served"
    assert kinds_served(gw, "elevenlabs") == ("voice",)
    assert not serves(frozenset({"gemini"}), "elevenlabs", "voice")  # a plain set has no kinds
    assert pickle.loads(pickle.dumps(gw)).kinds == gw.kinds


def test_origin_of_charges_the_instance_for_voice_only():
    gw = ManagedAI({"gemini"}, {("elevenlabs", "voice")})
    assert origin_of("elevenlabs", gw, "voice") is Origin.INSTANCE
    assert origin_of("elevenlabs", gw, "music") is Origin.WORKSPACE
    assert origin_of("elevenlabs", gw) is Origin.WORKSPACE
    assert origin_of("gemini", gw, "image") is Origin.INSTANCE
