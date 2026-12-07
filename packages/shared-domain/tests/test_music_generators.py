# SPDX-License-Identifier: AGPL-3.0-or-later
"""Music and sound-effect adapters (Lyria on Vertex, ElevenLabs): request shape, estimate, parse and
errors, all over fake transports. Nothing here reaches the network."""

import base64
from decimal import Decimal
import io
import json
import wave

import pytest

from lightwake_domain.ai import music_models
from lightwake_domain.ai.endpoints import GeminiEndpoint, VertexConfig
from lightwake_domain.ai.generators import ElevenLabsMusic, ElevenLabsSfx, LyriaMusic
from lightwake_domain.ai.transport import HttpRequest, HttpResponse, ProviderError, no_network
from lightwake_domain.errors import ValidationError

TOKEN = "ya29.secret-token"


class Token:
    async def token(self) -> str:
        return TOKEN


def vertex(location: str = "global") -> VertexConfig:
    return VertexConfig("proj", location, auth=Token())


def wav(seconds: float = 2.0, rate: int = 8000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"\x00\x00" * int(seconds * rate))
    return buf.getvalue()


class Recorder:
    def __init__(self, response: HttpResponse) -> None:
        self.response, self.requests = response, []

    async def __call__(self, request: HttpRequest) -> HttpResponse:
        self.requests.append(request)
        return self.response


def lyria(transport, location="global") -> LyriaMusic:
    return LyriaMusic(transport, GeminiEndpoint(vertex=vertex(location)))


def test_lyria_request_shape_and_no_seed():
    req = lyria(no_network, "us-central1").build_request(
        {"prompt": " calm piano ", "negative_prompt": "drums", "seed": 7, "duration_seconds": 5}
    )
    assert req.url == (
        "https://us-central1-aiplatform.googleapis.com/v1/projects/proj/locations/us-central1/"
        "publishers/google/models/lyria-002:predict"
    )
    assert req.json_body == {
        "instances": [{"prompt": "calm piano", "negative_prompt": "drums"}],
        "parameters": {"sample_count": 1},
    }
    assert req.timeout_s >= 120 and "authorization" not in {k.lower() for k in req.headers}


def test_lyria_global_url_and_needs_a_prompt():
    gen = lyria(no_network)
    assert gen.build_request({"prompt": "x"}).url.startswith(
        "https://aiplatform.googleapis.com/v1/projects/proj/locations/global/"
    )
    with pytest.raises(ValidationError):
        gen.build_request({"prompt": "  "})


def test_lyria_estimate_is_one_clip_priced_over_the_longest_documented_clip():
    est = lyria(no_network).estimate({"prompt": "x", "duration_seconds": 300})
    assert est.cost == Decimal("0.0656") and est.unit == "USD"
    assert est.cost >= Decimal("0.06")  # never below the list price per 30 s
    assert est.detail["clips"] == 1


def test_lyria_refuses_the_key_path():
    with pytest.raises(ValidationError):
        LyriaMusic(no_network, GeminiEndpoint("AIza-key"))


async def test_lyria_generates_and_sends_the_bearer():
    audio = wav(2.0)
    body = {
        "predictions": [{"audioContent": base64.b64encode(audio).decode(), "mimeType": "audio/wav"}]
    }
    transport = Recorder(HttpResponse.of_json(body))
    out = await lyria(transport).generate({"prompt": "calm"})
    assert out.content == audio and out.mime == "audio/wav"
    assert out.external_ids["duration_s"] == 2.0 and out.model == "lyria-002"
    assert transport.requests[0].headers["Authorization"] == f"Bearer {TOKEN}"
    assert TOKEN not in json.dumps(transport.requests[0].redacted())


def test_wav_duration_trusts_the_bytes_not_a_lying_header():
    from lightwake_domain.ai.generators import _wav_duration

    good = wav(2.0)
    assert _wav_duration(good) == 2.0
    # Lyria's real files declare twice the data that follows: the duration must still be 2 s
    liar = bytearray(good)
    declared = int.from_bytes(liar[40:44], "little") * 2
    liar[40:44] = declared.to_bytes(4, "little")
    liar[4:8] = (declared + 36).to_bytes(4, "little")
    assert _wav_duration(bytes(liar)) == 2.0
    assert _wav_duration(b"not a wav") is None


def test_lyria_parse_accepts_the_vertex_alias_and_rejects_empty():
    gen = lyria(no_network)
    raw = base64.b64encode(b"RIFFxxxx").decode()
    ok = gen.parse(json.dumps({"predictions": [{"bytesBase64Encoded": raw}]}).encode(), 200)
    assert (
        ok.content == b"RIFFxxxx" and ok.mime == "audio/wav" and "duration_s" not in ok.external_ids
    )
    for bad in (
        b"not json",
        b"{}",
        json.dumps({"predictions": []}).encode(),
        json.dumps({"predictions": [{}]}).encode(),
    ):
        with pytest.raises(ProviderError):
            gen.parse(bad, 200)


async def test_lyria_provider_error_carries_status_not_the_token():
    transport = Recorder(HttpResponse(403, b'{"error": "denied"}'))
    with pytest.raises(ProviderError) as err:
        await lyria(transport).generate({"prompt": "calm"})
    assert err.value.context["status"] == 403 and TOKEN not in str(err.value)


# ── ElevenLabs sound effects ────────────────────────────────────────────────────────────────


def test_sfx_request_estimate_and_validation():
    sfx = ElevenLabsSfx("xi-secret", no_network)
    req = sfx.build_request(
        {"text": " door slam ", "duration_seconds": 2.5, "prompt_influence": 0.6}
    )
    assert req.url == "https://api.elevenlabs.io/v1/sound-generation?output_format=mp3_44100_128"
    assert req.json_body == {
        "text": "door slam",
        "duration_seconds": 2.5,
        "model_id": "eleven_text_to_sound_v2",
        "prompt_influence": 0.6,
    }
    assert req.redacted()["headers"]["xi-api-key"] == "***"
    assert sfx.estimate({"duration_seconds": 10}).cost == Decimal("0.0800")
    assert (
        "prompt_influence" not in sfx.build_request({"text": "x", "duration_seconds": 1}).json_body
    )
    for bad in (
        {"text": "x"},  # the duration is required: the estimate must be exact
        {"text": "x", "duration_seconds": 0.1},
        {"text": "x", "duration_seconds": 31},
        {"text": "x", "duration_seconds": "soon"},
        {"text": "x", "duration_seconds": 2, "prompt_influence": 2},
        {"text": " ", "duration_seconds": 2},
    ):
        with pytest.raises(ValidationError):
            sfx.build_request(bad)
    with pytest.raises(ValidationError):
        sfx.estimate({"text": "x"})


async def test_sfx_generate_parse_and_errors():
    out = await ElevenLabsSfx("k" * 10, Recorder(HttpResponse(200, b"MP3"))).generate(
        {"text": "x", "duration_seconds": 3}
    )
    assert out.content == b"MP3" and out.mime == "audio/mpeg"
    assert out.external_ids == {"duration_s": 3.0}
    with pytest.raises(ProviderError):
        await ElevenLabsSfx("k" * 10, Recorder(HttpResponse(200, b""))).generate(
            {"text": "x", "duration_seconds": 3}
        )
    with pytest.raises(ProviderError) as err:
        await ElevenLabsSfx("k" * 10, Recorder(HttpResponse(401, b"no"))).generate(
            {"text": "x", "duration_seconds": 3}
        )
    assert err.value.context["status"] == 401


async def test_a_provider_error_names_its_http_status():
    """The stored reason carries the status, so the panel can tell a rate limit (429) or an
    outage (5xx) from a refusal, without a new column."""
    for status in (429, 503):
        with pytest.raises(ProviderError) as err:
            await ElevenLabsSfx("k" * 10, Recorder(HttpResponse(status, b"busy"))).generate(
                {"text": "x", "duration_seconds": 3}
            )
        assert str(err.value) == f"generation provider error (HTTP {status})"


# ── ElevenLabs music ────────────────────────────────────────────────────────────────────────


def test_music_request_estimate_and_validation():
    music = ElevenLabsMusic("xi-secret", no_network)
    req = music.build_request({"prompt": "slow strings", "music_length_ms": 30000})
    assert req.url == "https://api.elevenlabs.io/v1/music?output_format=mp3_44100_128"
    assert req.json_body == {
        "prompt": "slow strings",
        "music_length_ms": 30000,
        "model_id": "music_v1",
        "force_instrumental": True,
    }
    assert (
        music.build_request(
            {"prompt": "x", "music_length_ms": 3000, "force_instrumental": False}
        ).json_body["force_instrumental"]
        is False
    )
    assert music.estimate({"music_length_ms": 60000}).cost == Decimal("0.1800")
    for bad in (
        {"prompt": "x"},
        {"prompt": "x", "music_length_ms": 2999},
        {"prompt": "x", "music_length_ms": 600001},
        {"prompt": "", "music_length_ms": 5000},
    ):
        with pytest.raises(ValidationError):
            music.build_request(bad)


async def test_music_generate_reports_requested_duration():
    out = await ElevenLabsMusic("k" * 10, Recorder(HttpResponse(200, b"MP3"))).generate(
        {"prompt": "x", "music_length_ms": 12000}
    )
    assert out.content == b"MP3" and out.external_ids == {"duration_s": 12.0}


def test_price_table_is_dated_and_sourced():
    assert music_models.LYRIA_PRICE.as_of == "2026-11-24"
    assert music_models.LYRIA_SOURCE.startswith("https://docs.cloud.google.com/")
    assert all(p.source.startswith("https://") and p.as_of for p in music_models.PRICES.values())
    assert music_models.seconds_cost("unknown-model", Decimal(10)) == Decimal("0.0800")
