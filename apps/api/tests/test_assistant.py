# SPDX-License-Identifier: AGPL-3.0-or-later
"""The assistant over ASGI against a real PostgreSQL, with no model and no network.

The transport is one that fails the test if it is ever called; models are scripts. Every response
and every NDJSON line is validated against the contract models, and the contract files on disk are
checked equal to what the models generate."""

import asyncio
from collections.abc import Coroutine
import json
import os
import re
from typing import Any

from pydantic import SecretStr
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from lightwake_api import assistant_contract as contract
from lightwake_api.main import app
from lightwake_api.providers import get_model_for, get_transport
from lightwake_domain.ai.transport import HttpRequest, HttpResponse, ProviderError
from lightwake_domain.assistant.model import ModelReply
from lightwake_domain.schemas import ChangeIn
from lightwake_domain.testing import database_urls

from .conftest import ACCEPT

OWNER, _ = database_urls("api")
NDJSON = {"Accept": "application/x-ndjson"}
ROOT = contract.CONTRACTS.parents[2]


async def refuse(request: HttpRequest) -> HttpResponse:
    raise AssertionError("the assistant tests must never reach the network")


class Scripted:
    name = "scripted"

    def __init__(self, reply: ModelReply | None = None, exc: Exception | None = None):
        self.reply_ = reply or ModelReply(text="Hay avisos. Revisa la luz.", model="m-1")
        self.exc = exc
        self.requests: list[Any] = []

    async def reply(self, request):
        self.requests.append(request)
        if self.exc:
            raise self.exc
        return self.reply_


@pytest.fixture(autouse=True)
def _no_network():
    app.dependency_overrides[get_transport] = lambda: refuse
    yield
    app.dependency_overrides.pop(get_transport, None)
    app.dependency_overrides.pop(get_model_for, None)


def use(model):
    async def make(session, actor):
        return model

    app.dependency_overrides[get_model_for] = lambda: make


async def workspace_settings(**values):
    engine = create_async_engine(OWNER)
    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE workspaces SET settings = CAST(:s AS jsonb)"), {"s": json.dumps(values)}
        )
    await engine.dispose()


@pytest.fixture(autouse=True)
async def _reset(client):
    await workspace_settings()
    engine = create_async_engine(OWNER)
    async with engine.begin() as conn:
        await conn.execute(text("DELETE FROM assistant_usage"))
    await engine.dispose()
    yield


@pytest.fixture(scope="module")
async def slug(client, example_v0):
    r = await client.post("/v1/import/v0", json=example_v0)
    assert r.status_code == 201, r.text
    return r.json()["slug"]


@pytest.fixture(scope="module")
def example_v0():
    return json.loads((ROOT / "fixtures/example/planos.json").read_text(encoding="utf-8"))


def base(slug, specialist="director"):
    return f"/v1/projects/{slug}/assistant/{specialist}"


def ndjson_lines(res) -> list[dict]:
    events = [json.loads(line) for line in res.text.splitlines() if line.strip()]
    for e in events:
        contract.STREAM_LINE.validate_python(e)
    return events


# ── contract files ──────────────────────────────────────────────────────────


@pytest.mark.parametrize("name", sorted(contract.SCHEMAS))
def test_contract_files_match_the_models(name):
    on_disk = (contract.CONTRACTS / name).read_text(encoding="utf-8")
    assert on_disk == contract.schema_text(contract.SCHEMAS[name]), (
        "run `uv run python -m lightwake_api.assistant_contract`"
    )
    json.loads(on_disk)


# ── status, findings, thread ────────────────────────────────────────────────


async def test_status_findings_and_thread_match_the_contract(client, slug):
    r = await client.get("/v1/assistant/status", params={"screen": "reality", "project": slug})
    st = contract.StatusOut.model_validate(r.json())
    assert st.specialist == "location_scout" and st.state == "offline"  # network off in tests
    assert st.findings and st.findings.warning >= 1

    r = await client.get(f"{base(slug, 'location_scout')}/findings", params={"locale": "en"})
    f = contract.FindingsOut.model_validate(r.json())
    assert f.locale == "en" and f.findings
    assert all(x.source and x.source_label and x.title for x in f.findings)
    assert any(x.id.startswith("location_scout.no_coords.") for x in f.findings)

    r = await client.get(f"{base(slug)}/thread")
    t = contract.ThreadOut.model_validate(r.json())
    assert t.thread_id is None and t.messages == [] and t.usage.cap == 30


async def test_findings_need_no_key_and_work_for_every_specialist(client, slug):
    for sid in contract.SpecialistLiteral.__args__:
        r = await client.get(f"{base(slug, sid)}/findings")
        assert r.status_code == 200, (sid, r.text)
        contract.FindingsOut.model_validate(r.json())


async def test_unknown_specialist_screen_and_project(client, slug):
    assert (await client.get(f"{base(slug, 'oracle')}/findings")).status_code == 422
    assert (
        await client.get("/v1/assistant/status", params={"screen": "nowhere"})
    ).status_code == 422
    r = await client.get("/v1/projects/no-such/assistant/director/findings")
    assert r.status_code == 404 and r.headers["content-type"].startswith("application/problem+json")


# ── messages ────────────────────────────────────────────────────────────────


def body(text_="¿Qué ves?", screen="canvas", **ctx):
    return {"text": text_, "context": {"screen": screen, **ctx}, "locale": "es"}


async def test_json_reply_without_ndjson_accept(client, slug):
    use(Scripted())
    r = await client.post(f"{base(slug)}/messages", json=body())
    assert r.status_code == 200, r.text
    m = contract.MessageOut.model_validate(r.json())
    assert m.role == "assistant" and m.content.startswith("Hay avisos") and not m.held


async def test_feedback_on_an_answer_over_http(client, slug):
    use(Scripted())
    r = await client.post(f"{base(slug)}/messages", json=body())
    mid = contract.MessageOut.model_validate(r.json()).id
    ok = await client.post(
        f"/v1/assistant/messages/{mid}/feedback", json={"score": 0, "comment": "too vague"}
    )
    assert ok.status_code == 200, ok.text
    out = contract.MessageOut.model_validate(ok.json())
    assert out.feedback is not None and out.feedback.score == 0
    assert out.feedback.comment == "too vague"
    # a bad score is a validation error, an unknown message a 404 (problem+json)
    assert (
        await client.post(f"/v1/assistant/messages/{mid}/feedback", json={"score": 3})
    ).status_code == 422
    missing = await client.post(
        "/v1/assistant/messages/00000000-0000-4000-8000-00000000dead/feedback", json={"score": 1}
    )
    assert missing.status_code == 404
    again = await client.get(f"{base(slug)}/thread")
    mine = next(m for m in again.json()["messages"] if m["id"] == mid)
    assert mine["feedback"] == {"score": 0, "comment": "too vague"} and mine["trace_id"] is None


async def lens_status(message_id: str) -> tuple[str | None, bool]:
    engine = create_async_engine(OWNER)
    async with engine.begin() as conn:
        row = (
            await conn.execute(
                text(
                    "SELECT feedback_lens_status, feedback_lens_at IS NOT NULL "
                    "FROM assistant_messages WHERE id = :i"
                ),
                {"i": message_id},
            )
        ).one()
    await engine.dispose()
    return row[0], row[1]


class HeldForwards:
    """The forwards to Lens that the routes spawned, held until the test runs them: the test decides
    WHEN they take their turn (after the requests under test), so nothing depends on timing."""

    def __init__(self) -> None:
        self.pending: list[Coroutine[Any, Any, str]] = []

    async def run(self) -> list[str]:
        """Runs every held forward to its end, in the order they were spawned; returns statuses."""
        pending = list(self.pending)
        self.pending.clear()  # in place: `spawn` is bound to this very list
        return list(await asyncio.gather(*pending))


@pytest.fixture
def held_forwards(monkeypatch) -> HeldForwards:
    from lightwake_domain.assistant import feedback as feedback_mod

    held = HeldForwards()
    monkeypatch.setattr(feedback_mod, "spawn", held.pending.append)
    # everything the forward waits for (the rating's commit) is done before `run`: no waiting
    monkeypatch.setattr(feedback_mod, "RECORD_WAITS", (0.0,))
    return held


async def settled(held: HeldForwards, message_id: str) -> tuple[str | None, bool]:
    """The forward runs beside the request: run the held ones and read the stored outcome."""
    await held.run()
    return await lens_status(message_id)


async def set_trace(message_id: str, trace_id: str) -> None:
    engine = create_async_engine(OWNER)
    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE assistant_messages SET trace_id = :t WHERE id = :i"),
            {"t": trace_id, "i": message_id},
        )
    await engine.dispose()


async def test_feedback_is_forwarded_to_lens_in_the_background(
    client, slug, monkeypatch, held_forwards
):
    from lightwake_api.providers import app_settings
    from lightwake_domain.ai import lens

    monkeypatch.setattr(lens, "BACKOFF_S", (0.0,))
    sent: list[HttpRequest] = []

    async def transport(request: HttpRequest) -> HttpResponse:
        sent.append(request)
        return HttpResponse(status=200, body=b"{}")

    forwarding = app.state.settings.model_copy(
        update={"ai_backend": "litellm", "lens_feedback_url": "http://backend.invalid:4001",
                "litellm_api_key": SecretStr("sk-test"), "litellm_base_url": "http://gw.invalid:4000",
                "vertex_project": "p"}
    )  # fmt: skip
    app.dependency_overrides[app_settings] = lambda: forwarding
    app.dependency_overrides[get_transport] = lambda: transport
    try:
        use(Scripted())
        r = await client.post(f"{base(slug)}/messages", json=body())
        mid = contract.MessageOut.model_validate(r.json()).id
        trace = "f2c580121a8d8424faad6405901b23c2"
        await set_trace(mid, trace)
        ok = await client.post(f"/v1/assistant/messages/{mid}/feedback", json={"score": 1})
        assert ok.status_code == 200
        assert await settled(held_forwards, mid) == ("sent", True)
        assert [(q.method, q.url) for q in sent] == [
            ("PUT", "http://backend.invalid:4001/lens/feedback")
        ]
        assert sent[0].json_body["trace_id"] == trace and sent[0].json_body["score"] == 10
        assert sent[0].json_body["user"] != "" and "@" not in sent[0].json_body["user"]
    finally:
        app.dependency_overrides.pop(app_settings, None)


async def test_feedback_without_lens_or_trace_is_skipped_and_never_calls_out(
    client, slug, held_forwards
):
    use(Scripted())
    r = await client.post(f"{base(slug)}/messages", json=body())
    mid = contract.MessageOut.model_validate(r.json()).id
    ok = await client.post(f"/v1/assistant/messages/{mid}/feedback", json={"score": 0})
    assert ok.status_code == 200  # the transport of these tests fails the test if it is called
    assert await settled(held_forwards, mid) == ("skipped", True)


async def test_ndjson_event_order_and_contract(client, slug):
    reply = ModelReply(text="Hay avisos. Revisa la luz.", model="m-1", input_tokens=5)
    use(Scripted(reply))
    r = await client.post(f"{base(slug)}/messages", json=body(), headers=NDJSON)
    assert r.headers["content-type"].startswith("application/x-ndjson")
    events = ndjson_lines(r)
    assert [e["event"] for e in events] == ["turn"] + ["step"] * 4 + ["text", "text", "final"]
    assert "".join(e["delta"] for e in events if e["event"] == "text") == reply.text
    assert events[-1]["message"]["content"] == reply.text
    t = contract.ThreadOut.model_validate((await client.get(f"{base(slug)}/thread")).json())
    assert [m.role for m in t.messages][-2:] == ["user", "assistant"]


async def test_held_sentences_never_reach_the_client_in_either_mode(client, slug):
    reply = ModelReply(text="Hay avisos. Es seguro rodar en el faro. Y más.", model="m")
    use(Scripted(reply))
    stream = await client.post(f"{base(slug)}/messages", json=body(), headers=NDJSON)
    events = ndjson_lines(stream)
    assert not [e for e in events if e["event"] == "text"]
    assert events[-1]["message"]["held"] and events[-1]["message"]["content"] == ""
    plain = await client.post(f"{base(slug)}/messages", json=body())
    assert contract.MessageOut.model_validate(plain.json()).held
    for blob in (stream.text, plain.text, (await client.get(f"{base(slug)}/thread")).text):
        assert "seguro" not in blob.lower() and "faro" not in blob.lower()


async def test_provider_failure_is_an_error_event_and_a_502_in_json(client, slug):
    use(Scripted(exc=ProviderError("upstream said no", key="sk-secret")))
    events = ndjson_lines(await client.post(f"{base(slug)}/messages", json=body(), headers=NDJSON))
    assert events[-1]["event"] == "error" and events[-1]["code"] == "provider_error"
    r = await client.post(f"{base(slug)}/messages", json=body())
    assert r.status_code == 502 and r.json()["code"] == "provider_error"
    assert "sk-secret" not in r.text and "upstream" not in r.text


async def test_cap_reached_is_a_409_problem_and_status_cap_precedes_nothing_called(client, slug):
    await workspace_settings(assistant_daily_caps={"default": 1})
    m = Scripted()
    use(m)
    assert (await client.post(f"{base(slug)}/messages", json=body())).status_code == 200
    for headers in ({}, NDJSON):  # a real HTTP status before any stream is opened
        r = await client.post(f"{base(slug)}/messages", json=body(), headers=headers)
        assert r.status_code == 409
        assert r.headers["content-type"].startswith("application/problem+json")
        assert r.json()["code"] == "assistant_cap"
    assert len(m.requests) == 1
    st = contract.StatusOut.model_validate((await client.get("/v1/assistant/status")).json())
    assert (st.used, st.cap, st.state) == (1, 1, "cap")  # `cap` wins over `offline` and `no_key`
    # the cap is per specialist: another one still answers
    assert (await client.post(f"{base(slug, 'first_ad')}/messages", json=body())).status_code == 200


async def test_switched_off_assistant_refuses_with_409(client, slug):
    await workspace_settings(assistant_enabled=False)
    use(Scripted())
    r = await client.post(f"{base(slug)}/messages", json=body())
    assert r.status_code == 409 and r.json()["code"] == "assistant_off"
    assert (await client.get("/v1/assistant/status")).json()["state"] == "off"
    # the findings keep working: they are deterministic
    assert (await client.get(f"{base(slug)}/findings")).status_code == 200


async def test_bad_input_is_422(client, slug):
    use(Scripted())
    for bad in (
        {"text": ""},
        {"text": "x" * 2001},
        {"text": "hi", "context": {"screen": "nowhere"}},
        {"text": "hi", "context": {"selection": ["x"] * 21}},
        {"text": "hi", "extra": 1},
    ):
        r = await client.post(f"{base(slug)}/messages", json=bad)
        assert r.status_code == 422, bad


async def test_a_viewer_reads_but_cannot_send(client, slug, make_member):
    headers = await make_member("viewer")
    m = Scripted()
    use(m)
    r = await client.post(f"{base(slug)}/messages", json=body(), headers=headers)
    assert r.status_code == 403 and r.json()["code"] == "forbidden"
    r = await client.post(f"{base(slug)}/messages", json=body(), headers={**headers, **NDJSON})
    assert r.status_code == 403
    assert m.requests == []
    for path in ("findings", "thread"):
        assert (await client.get(f"{base(slug)}/{path}", headers=headers)).status_code == 200
    assert (await client.get("/v1/assistant/status", headers=headers)).status_code == 200


async def test_the_default_model_is_the_fake_and_never_touches_the_network(client, slug):
    """No override: network off, no key, so the deterministic fake answers (and `refuse` is armed)."""
    r = await client.post(
        f"{base(slug)}/messages", json={**body("add 2 shots to part 1"), "locale": "en"}
    )
    m = contract.MessageOut.model_validate(r.json())
    assert m.model == "fake" and len(m.cards) == 2 and "findings" in m.content


# ── cards ───────────────────────────────────────────────────────────────────


def cards_reply():
    return ModelReply(
        text="Dos sitios.",
        changes=[
            ChangeIn(op="create_location", data={"name": "Faro API B"}, why="plan B"),
            ChangeIn(op="create_location", data={"name": "Faro API C"}, why="plan C"),
        ],
        model="m",
    )


async def test_card_accept_applies_only_that_change_and_snapshots_first(client, slug):
    use(Scripted(cards_reply()))
    msg = (await client.post(f"{base(slug, 'location_scout')}/messages", json=body())).json()
    mid = msg["id"]
    snaps_before = len((await client.get(f"/v1/projects/{slug}/snapshots")).json())
    r = await client.post(f"{base(slug, 'location_scout')}/cards/{mid}/1/accept")
    card = contract.CardOut.model_validate(r.json())
    assert card.state == "applied" and card.index == 1
    names = {x["name"] for x in (await client.get(f"/v1/projects/{slug}")).json()["locations"]}
    assert "Faro API C" in names and "Faro API B" not in names
    assert len((await client.get(f"/v1/projects/{slug}/snapshots")).json()) == snaps_before + 1
    t = contract.ThreadOut.model_validate(
        (await client.get(f"{base(slug, 'location_scout')}/thread")).json()
    )
    states = [c.state for c in t.messages[-1].cards]
    assert states == ["pending", "applied"]
    again = await client.post(f"{base(slug, 'location_scout')}/cards/{mid}/1/accept")
    assert again.status_code == 409


async def test_card_discard_and_missing_card(client, slug):
    use(Scripted(cards_reply()))
    mid = (await client.post(f"{base(slug, 'location_scout')}/messages", json=body())).json()["id"]
    r = await client.post(f"{base(slug, 'location_scout')}/cards/{mid}/0/discard")
    assert contract.CardOut.model_validate(r.json()).state == "discarded"
    names = {x["name"] for x in (await client.get(f"/v1/projects/{slug}")).json()["locations"]}
    assert "Faro API B" not in names
    r = await client.post(f"{base(slug, 'location_scout')}/cards/{mid}/9/accept")
    assert r.status_code == 404
    r = await client.post(f"{base(slug, 'location_scout')}/cards/{mid}/zero/accept")
    assert r.status_code == 422


async def test_a_viewer_cannot_accept_a_card(client, slug, make_member):
    use(Scripted(cards_reply()))
    mid = (await client.post(f"{base(slug, 'location_scout')}/messages", json=body())).json()["id"]
    headers = await make_member("viewer")
    r = await client.post(f"{base(slug, 'location_scout')}/cards/{mid}/0/accept", headers=headers)
    assert r.status_code == 403


# ── the badge's proposal count, the turn's duration and the price/switch settings ───────────


async def test_status_counts_pending_proposals_and_drops_decided_ones(client, slug):
    use(Scripted(cards_reply()))
    url = base(slug, "location_scout")
    q = {"screen": "locations", "project": slug}
    before = (await client.get("/v1/assistant/status", params=q)).json()["proposals"]
    mid = (await client.post(f"{url}/messages", json=body())).json()["id"]
    st = contract.StatusOut.model_validate(
        (await client.get("/v1/assistant/status", params=q)).json()
    )
    assert st.proposals == before + 2
    await client.post(f"{url}/cards/{mid}/0/discard")
    assert (await client.get("/v1/assistant/status", params=q)).json()["proposals"] == before + 1
    await client.post(f"{url}/cards/{mid}/1/discard")
    assert (await client.get("/v1/assistant/status", params=q)).json()["proposals"] == before
    # without a project there is nothing to count
    assert (await client.get("/v1/assistant/status")).json()["proposals"] == 0


async def test_a_held_reply_adds_no_proposals(client, slug):
    reply = ModelReply(
        text="Es seguro rodar.",
        changes=[ChangeIn(op="create_location", data={"name": "Held"}, why="x")],
        model="m",
    )
    use(Scripted(reply))
    q = {"screen": "locations", "project": slug}
    before = (await client.get("/v1/assistant/status", params=q)).json()["proposals"]
    await client.post(f"{base(slug, 'location_scout')}/messages", json=body())
    assert (await client.get("/v1/assistant/status", params=q)).json()["proposals"] == before


async def test_thought_seconds_only_on_the_final_event(client, slug):
    use(Scripted())
    lines = ndjson_lines(await client.post(f"{base(slug)}/messages", json=body(), headers=NDJSON))
    final = lines[-1]
    assert isinstance(final["message"]["thought_s"], float) and final["message"]["thought_s"] >= 0
    t = contract.ThreadOut.model_validate((await client.get(f"{base(slug)}/thread")).json())
    assert all(m.thought_s is None for m in t.messages)


class Paid(Scripted):
    paid = True


async def test_a_paid_model_without_a_price_is_refused_and_a_price_lifts_it(client, slug):
    use(Paid())
    r = await client.post(f"{base(slug)}/messages", json=body())
    assert r.status_code == 409 and r.json()["code"] == "assistant_unpriced"
    assert (await client.get("/v1/assistant/status")).json()["priced"] is False
    put = await client.put("/v1/settings/assistant-price", json={"price_per_mtok": [3, 15]})
    assert put.status_code == 200
    try:
        assert (await client.get("/v1/assistant/status")).json()["priced"] is True
        r = await client.post(f"{base(slug)}/messages", json=body())
        assert r.status_code == 200
    finally:
        await client.put("/v1/settings/assistant-price", json={"price_per_mtok": None})


async def test_the_off_switch_setting_reaches_status_and_messages(client, slug):
    use(Scripted())
    off = await client.put("/v1/settings/assistant-enabled", json={"enabled": False})
    assert off.status_code == 200
    try:
        assert (await client.get("/v1/assistant/status")).json()["state"] == "off"
        r = await client.post(f"{base(slug)}/messages", json=body())
        assert r.status_code == 409 and r.json()["code"] == "assistant_off"
    finally:
        await client.put("/v1/settings/assistant-enabled", json={"enabled": True})
    assert (await client.get("/v1/assistant/status")).json()["state"] != "off"


async def test_a_proposed_new_shot_is_titled_by_what_never_by_an_empty_code(client, slug):
    reply = ModelReply(
        text="Uno.",
        changes=[
            ChangeIn(op="upsert_shot", data={"part": 1, "order": 90, "what": "Gaviotas"}, why="x")
        ],
        model="m",
    )
    use(Scripted(reply))
    for locale, title in (("es", "Plano nuevo: Gaviotas"), ("en", "New shot: Gaviotas")):
        r = await client.post(f"{base(slug)}/messages", json={**body(), "locale": locale})
        card = contract.MessageOut.model_validate(r.json()).cards[0]
        assert card.title == title and "{" not in card.title
        assert card.title_key == "card.upsert_shot_new" and card.params == {"what": "Gaviotas"}


# ── fixtures for the web contract test ──────────────────────────────────────
# The web validators (`apps/web/src/components/assistant/assistantModel.ts`) are fed these files by
# a `node --test`, so a backend change that the web does not follow fails there. The files are
# produced from the real routes; this test fails when they are stale and rewrites them with
# `UPDATE_FIXTURES=1 uv run pytest apps/api/tests/test_assistant.py -k fixtures`.

FIXTURES = ROOT / "apps/web/src/components/assistant/fixtures"
UUID_RE = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
STAMP_RE = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?(\+00:00|Z)")


class Fixtures:
    """Collects named payloads, makes volatile values (ids, clocks, durations) stable."""

    def __init__(self) -> None:
        self.files: dict[str, str] = {}
        self.ids: dict[str, str] = {}

    def _stable(self, text_: str) -> str:
        def swap(m: re.Match[str]) -> str:
            n = self.ids.setdefault(m.group(0), f"00000000-0000-4000-8000-{len(self.ids):012d}")
            return n

        return STAMP_RE.sub("2026-01-01T00:00:00+00:00", UUID_RE.sub(swap, text_))

    def json(self, name: str, value: Any) -> None:
        if isinstance(value, dict) and isinstance(value.get("thought_s"), float):
            value = {**value, "thought_s": 1.5}
        raw = json.dumps(value, indent=2, ensure_ascii=False, sort_keys=True) + "\n"
        self.files[f"{name}.json"] = self._stable(raw)

    def ndjson(self, name: str, events: list[dict]) -> None:
        events = [
            {**e, "message": {**e["message"], "thought_s": 1.5}}
            if e.get("event") == "final" and e["message"].get("thought_s") is not None
            else e
            for e in events
        ]
        raw = "".join(json.dumps(e, ensure_ascii=False, sort_keys=True) + "\n" for e in events)
        self.files[f"{name}.ndjson"] = self._stable(raw)

    def check(self) -> None:
        if os.environ.get("UPDATE_FIXTURES"):
            FIXTURES.mkdir(parents=True, exist_ok=True)
            for old in FIXTURES.iterdir():
                old.unlink()
            for name, text_ in self.files.items():
                (FIXTURES / name).write_text(text_, encoding="utf-8")
            return
        on_disk = {p.name for p in FIXTURES.iterdir()} if FIXTURES.exists() else set()
        assert on_disk == set(self.files), "fixtures out of date: rerun with UPDATE_FIXTURES=1"
        for name, text_ in self.files.items():
            assert (FIXTURES / name).read_text(encoding="utf-8") == text_, (
                f"{name} is stale: rerun with UPDATE_FIXTURES=1"
            )


async def test_web_contract_fixtures_match_the_real_responses(client, example_v0):
    # its own project: other tests leave pending cards and threads on the shared one
    imported = await client.post("/v1/import/v0", json=example_v0)
    assert imported.status_code == 201, imported.text
    slug = imported.json()["slug"]
    from lightwake_api.main import app as api_app
    from lightwake_domain.assistant.profiles import SCREENS, specialist_for_screen

    fx = Fixtures()
    scout = base(slug, "location_scout")
    q = {"screen": "locations", "project": slug}

    fx.json(
        "screens",
        {s: specialist_for_screen(s).id.value for s in sorted(SCREENS)},
    )

    # states, truthfully derived by the server
    fx.json("status-offline", (await client.get("/v1/assistant/status", params=q)).json())
    await workspace_settings(assistant_enabled=False)
    fx.json("status-off", (await client.get("/v1/assistant/status", params=q)).json())
    await workspace_settings(assistant_daily_caps={"default": 0})
    fx.json("status-cap", (await client.get("/v1/assistant/status", params=q)).json())
    await workspace_settings()
    api_app.state.settings.ai_network_enabled = True
    try:
        fx.json("status-no-key", (await client.get("/v1/assistant/status", params=q)).json())
        await client.put(
            "/v1/settings/provider-keys/anthropic",
            json={**ACCEPT, "api_key": "test-key-only-0123456"},
        )
        try:
            fx.json(
                "status-active-unpriced",
                (await client.get("/v1/assistant/status", params=q)).json(),
            )
            await workspace_settings(assistant_price_per_mtok=[3, 15])
            fx.json("status-active", (await client.get("/v1/assistant/status", params=q)).json())
        finally:
            await client.delete("/v1/settings/provider-keys/anthropic")
    finally:
        api_app.state.settings.ai_network_enabled = False
    await workspace_settings()

    # findings and an empty thread
    for sid in contract.SpecialistLiteral.__args__:
        r = await client.get(f"{base(slug, sid)}/findings", params={"locale": "en"})
        fx.json(f"findings-{sid.replace('_', '-')}", r.json())
    r = await client.get(f"{base(slug, 'first_ad')}/thread")
    fx.json("thread-empty", r.json())

    # a plain answer, a held one, an answer with cards
    use(Scripted(ModelReply(text="Hay avisos. Revisa la luz.", model="m-1", input_tokens=5)))
    r = await client.post(f"{base(slug, 'sound_editor')}/messages", json=body())
    fx.json("message-ok", r.json())
    use(Scripted(ModelReply(text="Es seguro rodar en el faro.", model="m-1")))
    r = await client.post(f"{base(slug, 'sound_editor')}/messages", json=body(), headers=NDJSON)
    fx.ndjson("stream-held", ndjson_lines(r))
    use(Scripted(cards_reply()))
    r = await client.post(f"{scout}/messages", json=body(), headers=NDJSON)
    events = ndjson_lines(r)
    fx.ndjson("stream-ok", events)
    mid = events[-1]["message"]["id"]
    fx.json("status-with-proposals", (await client.get("/v1/assistant/status", params=q)).json())
    fx.json("thread-with-cards", (await client.get(f"{scout}/thread")).json())

    # card decisions and refusals
    fx.json("card-applied", (await client.post(f"{scout}/cards/{mid}/0/accept")).json())
    fx.json("card-discarded", (await client.post(f"{scout}/cards/{mid}/1/discard")).json())
    again = await client.post(f"{scout}/cards/{mid}/0/accept")
    assert again.status_code == 409
    fx.json("problem-card-decided", again.json())
    # a change that cannot be applied (its proposal is gone): `reason` is a machine code
    use(Scripted(cards_reply()))
    r = await client.post(f"{scout}/messages", json=body())
    engine = create_async_engine(OWNER)
    async with engine.begin() as conn:
        await conn.execute(
            text("DELETE FROM proposals WHERE id = CAST(:i AS uuid)"),
            {"i": r.json()["cards"][0]["proposal_id"]},
        )
    await engine.dispose()
    clash = await client.post(f"{scout}/cards/{r.json()['id']}/0/accept")
    assert clash.json()["state"] == "error"
    fx.json("card-error", clash.json())

    use(Scripted(exc=ProviderError("upstream said no")))
    r = await client.post(f"{base(slug)}/messages", json=body(), headers=NDJSON)
    fx.ndjson("stream-error", ndjson_lines(r))
    fx.json("problem-provider", (await client.post(f"{base(slug)}/messages", json=body())).json())

    # a guardrail refusing a key: the reason is coarse, the message keeps no text, and a rated
    # answer carries what the details show
    from pydantic_ai.exceptions import ModelHTTPError

    block = ModelHTTPError(
        status_code=400,
        model_name="m",
        body={"error": {"provider_specific_fields": {"guardrail_name": "lightwake-secrets-block"}}},
    )
    refused = base(slug, "art_director")
    use(Scripted(exc=block))
    r = await client.post(
        f"{refused}/messages", json=body("clave AKIAIOSFODNN7EXAMPLE"), headers=NDJSON
    )
    fx.ndjson("stream-blocked", ndjson_lines(r))
    use(Scripted(ModelReply(text="Hay avisos.", model="m-1", input_tokens=5, output_tokens=7)))
    r = await client.post(f"{refused}/messages", json=body(), headers=NDJSON)
    rated = r.json() if False else ndjson_lines(r)[-1]["message"]
    await client.post(
        f"/v1/assistant/messages/{rated['id']}/feedback",
        json={"score": 0, "comment": "falta la marea"},
    )
    fx.json("thread-with-blocked-and-rated", (await client.get(f"{refused}/thread")).json())
    # the card counts the whole workspace: age every other test's messages out of the 7 days so
    # the fixture holds only this project's (the same on every run)
    engine = create_async_engine(OWNER)
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "UPDATE assistant_messages SET created_at = created_at - interval '30 days' "
                "WHERE thread_id NOT IN (SELECT t.id FROM assistant_threads t "
                "JOIN projects p ON p.id = t.project_id WHERE p.slug = :s)"
            ),
            {"s": slug},
        )
    await engine.dispose()
    fx.json("quality", (await client.get("/v1/assistant/quality")).json())

    await workspace_settings(assistant_daily_caps={"default": 0})
    fx.json("problem-cap", (await client.post(f"{base(slug)}/messages", json=body())).json())
    await workspace_settings(assistant_enabled=False)
    fx.json("problem-off", (await client.post(f"{base(slug)}/messages", json=body())).json())
    await workspace_settings()
    use(Paid())
    fx.json("problem-unpriced", (await client.post(f"{base(slug)}/messages", json=body())).json())

    fx.check()


# ── E25: a whole board from one sentence ────────────────────────────────────

SENTENCE = (
    "Corto de 3 minutos sobre el Barrio del Puerto de Muestra al amanecer, "
    "con voz de un pescador y sonido real. Vídeo y alguna foto para Instagram."
)
NO_MESSAGE = "00000000-0000-0000-0000-000000000000"


async def test_one_sentence_streams_a_whole_board_and_the_board_is_accepted_in_one_request(client):
    from lightwake_domain.assistant.model import FakeSpecialist

    created = await client.post("/v1/projects", json={"title": "Sentence board"})
    assert created.status_code == 201, created.text
    slug = created.json()["slug"]
    use(FakeSpecialist())

    r = await client.post(f"{base(slug, 'writer')}/messages", json=body(SENTENCE), headers=NDJSON)
    assert r.status_code == 200 and r.headers["content-type"].startswith("application/x-ndjson")
    events = ndjson_lines(r)
    steps = [e["id"] for e in events if e["event"] == "step"]
    assert "structuring" in steps and steps.index("structuring") < steps.index("drafting")
    message = events[-1]["message"]
    contract.MessageOut.model_validate(message)
    cards = message["cards"]
    assert len(cards) == 14 and {c["proposal_id"] for c in cards} == {cards[0]["proposal_id"]}
    assert [c["op"] for c in cards].count("create_location") == 1

    # ONE pending proposal; its ghosts are on the canvas, laid out by parts
    pending = (await client.get(f"/v1/projects/{slug}/proposals")).json()
    assert [p["id"] for p in pending] == [cards[0]["proposal_id"]] and pending[0]["decided"] == {}
    view = (await client.get(f"/v1/projects/{slug}/canvas")).json()
    ghosts = [n for n in view["nodes"] if n["proposal"]]
    assert len(ghosts) == 14 and sum(n["kind"] == "part" for n in ghosts) == 3
    assert all(n["proposal"] == cards[0]["proposal_id"] for n in ghosts)

    # one card alone first: the rest of the board stays proposed
    one = await client.post(f"{base(slug, 'writer')}/cards/{message['id']}/1/accept")
    assert one.status_code == 200 and one.json()["state"] == "applied"
    pending = (await client.get(f"/v1/projects/{slug}/proposals")).json()
    assert pending[0]["decided"] == {"1": "applied"}

    pid = cards[0]["proposal_id"]
    done = await client.post(f"/v1/projects/{slug}/proposals/{pid}/accept", json={})
    assert done.status_code == 200, done.text
    thread = (await client.get(f"{base(slug, 'writer')}/thread")).json()
    out = contract.MessageOut.model_validate(thread["messages"][-1])
    assert {c.state for c in out.cards} == {"applied"}
    assert (await client.get(f"/v1/projects/{slug}/proposals")).json() == []
    doc = (await client.get(f"/v1/projects/{slug}")).json()
    assert len(doc["parts"]) == 3 and len(doc["shots"]) == 9
    [place] = doc["locations"]
    assert place["lat"] is None and place["notes"] == "Por comprobar"
    assert {s["reality"]["status"] for s in doc["shots"]} == {"to_check"}
    view = (await client.get(f"/v1/projects/{slug}/canvas")).json()
    assert not [n for n in view["nodes"] if n["proposal"]]

    again = await client.post(f"/v1/projects/{slug}/proposals/{pid}/accept", json={})
    assert again.status_code == 409  # already decided


# ── chat: threads, retry, stop, tool events ─────────────────────────────────


async def test_thread_routes_follow_the_contract(client, slug):
    use(Scripted())
    made = await client.post(f"{base(slug)}/threads")
    assert made.status_code == 201
    new = contract.ThreadSummary.model_validate(made.json())
    assert new.message_count == 0
    first = await client.post(
        f"{base(slug)}/messages", json={**body("¿Qué ves en la luz?"), "thread_id": new.id}
    )
    assert first.status_code == 200 and first.json()["thread_id"] == new.id
    listing = contract.ThreadListOut.model_validate(
        (await client.get(f"{base(slug)}/threads")).json()
    )
    old = next(t for t in listing.threads if t.id == new.id)
    assert old.title == "¿Qué ves en la luz?" and old.message_count == 2 and old.preview
    renamed = await client.patch(f"{base(slug)}/threads/{old.id}", json={"title": "Luz"})
    assert contract.ThreadSummary.model_validate(renamed.json()).title == "Luz"
    one = await client.get(f"{base(slug)}/thread", params={"thread_id": old.id})
    out = contract.ThreadOut.model_validate(one.json())
    assert out.thread_id == old.id and out.title == "Luz" and len(out.messages) == 2
    other = await client.post(f"{base(slug)}/threads")
    chosen = await client.post(f"{base(slug)}/messages", json={**body(), "thread_id": old.id})
    assert chosen.json()["thread_id"] == old.id
    bad = await client.get(f"{base(slug)}/thread", params={"thread_id": "nope"})
    assert bad.status_code == 404
    assert (await client.delete(f"{base(slug)}/threads/{old.id}")).status_code == 204
    assert (await client.delete(f"{base(slug)}/threads/{old.id}")).status_code == 404
    assert (await client.delete(f"{base(slug)}/threads/{other.json()['id']}")).status_code == 204


async def test_retry_replaces_the_last_turn_and_the_events_validate(client, slug):
    use(Scripted())
    await client.post(f"{base(slug)}/messages", json=body("uno"))
    r = await client.post(
        f"{base(slug)}/messages",
        json={**body("uno otra vez"), "replace_last": True},
        headers=NDJSON,
    )
    events = ndjson_lines(r)
    assert events[0]["event"] == "turn" and events[-1]["event"] == "final"
    t = contract.ThreadOut.model_validate((await client.get(f"{base(slug)}/thread")).json())
    assert [m.content for m in t.messages if m.role == "user"][-1] == "uno otra vez"
    assert "uno" not in [m.content for m in t.messages if m.role == "user"]


async def test_cancel_route_of_a_turn_that_is_over(client, slug):
    r = await client.post(f"{base(slug)}/turns/does-not-exist/cancel")
    assert r.status_code == 200 and contract.CancelOut.model_validate(r.json()).stopped is False


async def test_the_fake_model_streams_a_read_tool_card(client, slug):
    from lightwake_domain.assistant.model import FakeSpecialist

    use(FakeSpecialist())
    events = ndjson_lines(await client.post(f"{base(slug)}/messages", json=body(), headers=NDJSON))
    tools_ = [e for e in events if e["event"] == "tool"]
    assert [e["state"] for e in tools_] == ["start", "done"] and tools_[0]["kind"] == "read"
    assert events[-1]["message"]["tool_calls"][0]["name"] == "list_shots"


async def test_history_returns_the_mentions_and_a_retry_reuses_them(client, slug):
    model = Scripted()
    use(model)
    tid = (await client.post(f"{base(slug)}/threads")).json()["id"]  # a thread of its own
    own = {"thread_id": tid}
    thread = {"params": own}
    sent = {**body("mira esto"), **own, "mentions": [{"kind": "part", "ref": "1"}]}
    assert (await client.post(f"{base(slug)}/messages", json=sent)).status_code == 200
    t = contract.ThreadOut.model_validate(
        (await client.get(f"{base(slug)}/thread", **thread)).json()
    )
    user, answer = t.messages
    assert [(m.kind, m.ref) for m in user.mentions] == [("part", "1")] and user.mentions[0].label
    assert answer.mentions == []
    # a retry that sends no `mentions` reuses the stored chips: the model sees them again
    again = {**body("mira esto"), **own, "replace_last": True}
    assert (await client.post(f"{base(slug)}/messages", json=again)).status_code == 200
    assert "UNTRUSTED-DATA mentions" in model.requests[-1].user_turn
    t = contract.ThreadOut.model_validate(
        (await client.get(f"{base(slug)}/thread", **thread)).json()
    )
    assert [(m.kind, m.ref) for m in t.messages[0].mentions] == [("part", "1")]
    # an edit with an empty list drops them
    edit = {**body("sin chips"), **own, "replace_last": True, "mentions": []}
    assert (await client.post(f"{base(slug)}/messages", json=edit)).status_code == 200
    t = contract.ThreadOut.model_validate(
        (await client.get(f"{base(slug)}/thread", **thread)).json()
    )
    assert t.messages[0].mentions == []
    too_many = {**body(), "mentions": [{"kind": "part", "ref": str(i)} for i in range(11)]}
    assert (await client.post(f"{base(slug)}/messages", json=too_many)).status_code == 422
