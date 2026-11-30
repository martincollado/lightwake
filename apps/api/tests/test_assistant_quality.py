# SPDX-License-Identifier: AGPL-3.0-or-later
"""Rating, details and the quality card of the assistant, over ASGI against a real PostgreSQL.

Who sees what: the Lens page and the trace id are the workspace owner's; the figures and the model,
tokens and cost are everyone's. A rating is idempotent and can be taken back."""

# ruff: noqa: F811  (the fixtures imported from test_assistant are used by name)
from datetime import UTC, datetime, timedelta
import uuid

from pydantic import SecretStr
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from lightwake_api import assistant_contract as contract
from lightwake_api.main import app
from lightwake_api.providers import app_settings, get_transport
from lightwake_domain.ai.transport import HttpRequest, HttpResponse
from lightwake_domain.assistant.model import ModelReply
from lightwake_domain.testing import database_urls
from tests.test_assistant import (  # noqa: F401  (fixtures and helpers shared with that module)
    Scripted,
    _no_network,
    _reset,
    base,
    body,
    example_v0,
    held_forwards,
    slug,
    use,
)

OWNER, _ = database_urls("api")
TRACE = "f2c580121a8d8424faad6405901b23c2"
LENS = "https://llm.example.org"


async def sql(statement: str, **params):
    engine = create_async_engine(OWNER)
    async with engine.begin() as conn:
        result = await conn.execute(text(statement), params)
        rows = result.all() if result.returns_rows else []
    await engine.dispose()
    return rows


async def open_spending() -> None:
    """Members may use the assistant (the default policy with several people is owner only)."""
    await sql(
        "UPDATE workspaces SET settings = CAST(:s AS jsonb)",
        s='{"spend_policy": {"policy": "open"}}',
    )


async def answer(client, slug, headers=None) -> str:
    use(Scripted(ModelReply(text="Hay avisos.", model="m-1", input_tokens=5, output_tokens=7)))
    r = await client.post(f"{base(slug)}/messages", json=body(), headers=headers)
    assert r.status_code == 200, r.text
    return contract.MessageOut.model_validate(r.json()).id


@pytest.fixture
def with_lens():
    settings = app.state.settings.model_copy(update={"lens_ui_url": LENS})
    app.dependency_overrides[app_settings] = lambda: settings
    yield
    app.dependency_overrides.pop(app_settings, None)


async def stored_feedback(message_id: str):
    rows = await sql(
        "SELECT feedback_score, feedback_comment FROM assistant_messages WHERE id = CAST(:i AS uuid)",
        i=message_id,
    )
    return tuple(rows[0])


async def test_a_rating_is_idempotent_and_can_be_taken_back(client, slug):
    mid = await answer(client, slug)
    url = f"/v1/assistant/messages/{mid}/feedback"
    assert await stored_feedback(mid) == (None, None)
    first = await client.post(url, json={"score": 1})
    again = await client.post(url, json={"score": 1})
    assert first.status_code == again.status_code == 200
    assert again.json()["feedback"] == {"score": 1, "comment": None}
    assert await stored_feedback(mid) == (1, None)  # THIS answer, in the database
    # changing the mind replaces it (down, with a note) instead of adding a second one
    down = await client.post(url, json={"score": 0, "comment": "  falta la marea  "})
    assert down.json()["feedback"] == {"score": 0, "comment": "falta la marea"}
    assert await stored_feedback(mid) == (0, "falta la marea")
    thread = (await client.get(f"{base(slug)}/thread")).json()["messages"]
    assert next(m for m in thread if m["id"] == mid)["feedback"] == {
        "score": 0,
        "comment": "falta la marea",
    }
    gone = await client.delete(url)
    assert gone.status_code == 200 and gone.json()["feedback"] is None
    assert await stored_feedback(mid) == (None, None)  # cleared in the database
    assert (await client.delete(url)).status_code == 200  # taking it back twice is the same
    thread = (await client.get(f"{base(slug)}/thread")).json()["messages"]
    assert next(m for m in thread if m["id"] == mid)["feedback"] is None


async def test_nobody_can_rate_or_clear_another_persons_answer(client, slug, make_member):
    mid = await answer(client, slug)
    other = await make_member("editor")
    for call in (
        client.post(f"/v1/assistant/messages/{mid}/feedback", json={"score": 1}, headers=other),
        client.delete(f"/v1/assistant/messages/{mid}/feedback", headers=other),
    ):
        assert (await call).status_code == 404


async def test_trace_and_lens_link_are_the_owners_but_details_are_everyones(
    client, slug, make_member, with_lens
):
    mid = await answer(client, slug)
    await sql(
        "UPDATE assistant_messages SET trace_id = :t WHERE id = CAST(:i AS uuid)", t=TRACE, i=mid
    )
    mine = next(
        m for m in (await client.get(f"{base(slug)}/thread")).json()["messages"] if m["id"] == mid
    )
    assert mine["trace_id"] == TRACE and mine["lens_url"] == f"{LENS}/lens/ui/?trace={TRACE}"
    assert (mine["model"], mine["tokens"]) == ("m-1", 12)

    await open_spending()
    editor = await make_member("editor")
    theirs = await answer(client, slug, headers=editor)
    await sql(
        "UPDATE assistant_messages SET trace_id = :t WHERE id = CAST(:i AS uuid)", t=TRACE, i=theirs
    )
    rated = await client.post(
        f"/v1/assistant/messages/{theirs}/feedback", json={"score": 1}, headers=editor
    )
    view = rated.json()
    assert view["trace_id"] is None and view["lens_url"] is None  # not theirs to see
    assert (view["model"], view["tokens"]) == ("m-1", 12)  # but the details are everyone's
    listed = (await client.get(f"{base(slug)}/thread", headers=editor)).json()["messages"]
    one = next(m for m in listed if m["id"] == theirs)
    assert one["trace_id"] is None and one["lens_url"] is None and one["model"] == "m-1"


async def test_a_members_thumbs_still_reaches_lens_with_the_trace(
    client, slug, make_member, monkeypatch, held_forwards
):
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
        await open_spending()
        editor = await make_member("editor")
        mid = await answer(client, slug, headers=editor)
        await sql(
            "UPDATE assistant_messages SET trace_id = :t WHERE id = CAST(:i AS uuid)",
            t=TRACE,
            i=mid,
        )
        ok = await client.post(
            f"/v1/assistant/messages/{mid}/feedback", json={"score": 0}, headers=editor
        )
        assert ok.status_code == 200 and ok.json()["trace_id"] is None
        assert await held_forwards.run() == ["sent"]
        assert sent and sent[0].json_body["trace_id"] == TRACE and sent[0].json_body["score"] == 0
    finally:
        app.dependency_overrides.pop(app_settings, None)


async def test_the_quality_card_counts_the_window_for_everyone(
    client, slug, make_member, with_lens
):
    await answer(client, slug)  # makes the thread
    ws, thread = (
        await sql("SELECT workspace_id, id FROM assistant_threads ORDER BY created_at DESC LIMIT 1")
    )[0]
    await sql("DELETE FROM assistant_messages")  # a known window: only the rows below
    now = datetime.now(UTC)

    async def row(
        *,
        age_days: float,
        score=None,
        status="ok",
        held=False,
        superseded=False,
        role="assistant",
        workspace=ws,
    ):
        await sql(
            """INSERT INTO assistant_messages
               (id, workspace_id, thread_id, role, content, cards, tool_calls, status, held, superseded,
                feedback_score, created_at)
               VALUES (CAST(:i AS uuid), CAST(:w AS uuid), :t, :r, 'x', '[]', '[]', :s, :h, :u, :f, :c)""",
            i=str(uuid.uuid4()), w=str(workspace), t=thread, r=role, s=status, h=held, u=superseded,
            f=score, c=now - timedelta(days=age_days),
        )  # fmt: skip

    await row(age_days=0.1, score=1)
    await row(age_days=3, score=1)
    await row(age_days=6.9, score=0)
    await row(age_days=2)  # unrated but usable
    await row(age_days=7.1, score=1)  # just outside the window
    await row(age_days=1, score=1, held=True)
    await row(age_days=1, score=1, superseded=True)
    await row(age_days=1, score=1, status="stopped")  # a stopped answer is rated like any
    await row(age_days=1, score=1, status="error")
    await row(age_days=1, score=1, role="user")

    owner = (await client.get("/v1/assistant/quality")).json()
    contract.QualityOut.model_validate(owner)
    assert (owner["days"], owner["answers"], owner["up"], owner["down"]) == (7, 5, 3, 1)
    assert owner["lens"] == {"url": f"{LENS}/lens/ui/"}
    assert owner["instructions"] == {"source": "lightwake", "specialists": []}

    viewer = await make_member("viewer")
    theirs = (await client.get("/v1/assistant/quality", headers=viewer)).json()
    contract.QualityOut.model_validate(theirs)
    assert (theirs["answers"], theirs["up"], theirs["down"]) == (5, 3, 1)  # the same figures
    assert theirs["lens"] is None and theirs["instructions"] is None  # but not the owner's rows


async def test_traces_and_managed_instructions_come_from_the_instance(client, slug):
    settings = app.state.settings.model_copy(
        update={"ai_backend": "litellm", "litellm_managed_prompts": True,
                "litellm_api_key": SecretStr("sk-test"), "litellm_base_url": "http://gw.invalid:4000",
                "vertex_project": "p", "lens_tracing_enabled": True}
    )  # fmt: skip
    app.dependency_overrides[app_settings] = lambda: settings
    try:
        out = (await client.get("/v1/assistant/quality")).json()
    finally:
        app.dependency_overrides.pop(app_settings, None)
    assert out["traces"] is True
    assert out["instructions"]["source"] == "litellm"
    assert out["instructions"]["specialists"] == [
        "writer", "director", "location_scout", "art_director", "sound_editor", "first_ad",
    ]  # fmt: skip
    assert (await client.get("/v1/assistant/quality")).json()["traces"] is False


async def test_guardrail_answers_reach_the_client_as_their_own_codes(client, slug):
    from pydantic_ai.exceptions import ModelHTTPError

    block = ModelHTTPError(
        status_code=400,
        model_name="m",
        body={"error": {"provider_specific_fields": {"guardrail_name": "lightwake-secrets-block"}}},
    )
    use(Scripted(exc=block))
    refused = await client.post(f"{base(slug)}/messages", json=body("clave AKIAIOSFODNN7EXAMPLE"))
    problem = refused.json()
    assert refused.status_code == 502 and problem["code"] == "guardrail_blocked"
    assert problem["context"] == {"reason": "secrets"}  # coarse; never which key
    assert "AKIA" not in refused.text and "aws" not in refused.text.lower()

    down = ModelHTTPError(
        status_code=503, model_name="m", body={"error": {"message": "guardrail failed to run"}}
    )
    use(Scripted(exc=down))
    unchecked = await client.post(f"{base(slug)}/messages", json=body())
    assert unchecked.status_code == 502 and unchecked.json()["code"] == "guardrail_error"

    # the refused message is not part of what the next question sends to the model
    model = Scripted()
    use(model)
    ok = await client.post(f"{base(slug)}/messages", json=body("¿y ahora?"))
    assert ok.status_code == 200
    assert all("AKIA" not in str(h) for h in model.requests[0].history)


async def test_lens_is_told_the_last_rating_and_never_an_obsolete_one(
    client, slug, monkeypatch, held_forwards
):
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
        mid = await answer(client, slug)
        await sql(
            "UPDATE assistant_messages SET trace_id = :t WHERE id = CAST(:i AS uuid)",
            t=TRACE,
            i=mid,
        )
        url = f"/v1/assistant/messages/{mid}/feedback"
        # up, then down with a note, before the first forward had its turn (they are held)
        await client.post(url, json={"score": 1})
        await client.post(url, json={"score": 0, "comment": "falta la marea"})
        assert await held_forwards.run() == ["superseded", "sent"]
        # the last word is the one Lens has (and only it), and the stored outcome is that rating's
        assert [(r.json_body["score"], r.json_body.get("comment")) for r in sent] == [
            (0, "falta la marea")
        ]
        rows = await sql(
            "SELECT feedback_lens_status FROM assistant_messages WHERE id = CAST(:i AS uuid)",
            i=mid,
        )
        assert rows[0][0] == "sent"
        assert await stored_feedback(mid) == (0, "falta la marea")

        # a rating taken back before its turn is not sent at all
        sent.clear()
        await client.post(url, json={"score": 1})
        await client.delete(url)
        assert await held_forwards.run() == ["superseded"]
        assert sent == []
        assert await stored_feedback(mid) == (None, None)

        # ... whereas one taken back AFTER its turn was already sent: taking it back tells Lens
        # nothing (documented in `clear_message_feedback`), so what it got stays
        await client.post(url, json={"score": 1})
        assert await held_forwards.run() == ["sent"]
        await client.delete(url)
        assert [r.json_body["score"] for r in sent] == [10]  # Lens scale: up = 10
    finally:
        app.dependency_overrides.pop(app_settings, None)
        app.dependency_overrides.pop(get_transport, None)


async def test_the_real_spawn_runs_the_forward_beside_the_request():
    """`spawn` (which the other tests hold back) starts the task and forgets it once it ends."""
    import asyncio

    from lightwake_domain.assistant import feedback as feedback_mod

    ended = asyncio.Event()

    async def forward() -> str:
        return "sent"

    before = set(feedback_mod._running)
    feedback_mod.spawn(forward())
    (task,) = feedback_mod._running - before
    task.add_done_callback(lambda _t: ended.set())
    await asyncio.wait_for(ended.wait(), timeout=5)
    assert await task == "sent"
    await asyncio.sleep(0)  # the discard callback was registered first: it has run
    assert task not in feedback_mod._running
