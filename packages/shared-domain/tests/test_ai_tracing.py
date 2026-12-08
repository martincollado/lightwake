# SPDX-License-Identifier: AGPL-3.0-or-later
"""Lens tracing (ADR-040 addendum): span shape, ids only, off by default, failures never reach a turn.
Models are Pydantic AI's FunctionModel: no paid call ever happens."""

import json
from typing import Any

from opentelemetry.sdk.trace.export import (
    SimpleSpanProcessor,
    SpanExporter,
    SpanExportResult,
)
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.usage import RequestUsage
import pytest

from lightwake_domain.ai import tracing
from lightwake_domain.ai.agents import ModelChoice, RunMeta, run_agent
from lightwake_domain.ai.vocabulary import TOOLS

EMAIL = "someone@example.com"
READ = {
    "name": "read_things",
    "description": "reads",
    "input_schema": {"type": "object", "properties": {}},
}


@pytest.fixture(autouse=True)
def _clean():
    tracing.reset_for_tests()
    yield
    tracing.reset_for_tests()


def config(**kw: Any) -> tracing.TracingConfig:
    return tracing.TracingConfig(
        endpoint="http://gateway.invalid:4000", api_key="sk-secret", environment="stg", **kw
    )


def scripted() -> ModelChoice:
    async def brain(messages: list[Any], info: AgentInfo) -> ModelResponse:
        usage = RequestUsage(input_tokens=11, output_tokens=7)
        if len(messages) == 1:
            return ModelResponse(
                parts=[ToolCallPart(tool_name="read_things", args={}, tool_call_id="c1")],
                usage=usage,
            )
        return ModelResponse(parts=[TextPart(content="all good")], usage=usage)

    return ModelChoice(FunctionModel(function=brain, model_name="fm-1"), "gemini", "fm-1", "x")


async def turn(meta: RunMeta) -> None:
    async def read(args: dict[str, Any]) -> str:
        return '{"shots": 3}'

    await run_agent(
        scripted(),
        system="be brief",
        turns=[{"role": "user", "content": "how many shots?"}],
        proposals=TOOLS[:1],
        meta=meta,
        on_usage=lambda i, o, c: None,
        reads=[(READ, read)],
    )


def memory() -> InMemorySpanExporter:
    mem = InMemorySpanExporter()
    tracing.configure(config(), SimpleSpanProcessor(mem))
    return mem


async def test_one_trace_per_turn_with_model_and_tool_spans():
    mem = memory()
    meta = RunMeta("proj-1", "director", "person-1", "thread-9")
    await turn(meta)
    spans = mem.get_finished_spans()
    names = [s.name for s in spans]
    assert "invoke_agent director" in names
    assert any(n.startswith("chat ") for n in names)
    assert "execute_tool read_things" in names
    assert len({s.context.trace_id for s in spans}) == 1
    root = next(s for s in spans if s.name == "invoke_agent director")
    a = root.attributes
    assert a["gen_ai.operation.name"] == "invoke_agent"
    assert a["gen_ai.agent.name"] == "director"
    assert a["gen_ai.agent.id"] == "director"
    assert a["gen_ai.conversation.id"] == "thread-9"
    assert a["lightwake.project.id"] == "proj-1"
    assert a["lightwake.person.id"] == "person-1"
    assert root.parent is None
    assert json.loads(a["gen_ai.input.messages"])[0]["parts"][0]["content"] == "how many shots?"
    assert json.loads(a["gen_ai.output.messages"])[0]["parts"][0]["content"] == "all good"
    chats = [s for s in spans if s.name.startswith("chat ")]
    assert sum(s.attributes["gen_ai.usage.input_tokens"] for s in chats) == 22
    assert all(s.attributes["gen_ai.request.model"] == "fm-1" for s in chats)
    tool = next(s for s in spans if s.name == "execute_tool read_things")
    assert tool.attributes["gen_ai.tool.name"] == "read_things"
    assert tool.attributes["gen_ai.tool.call.id"] == "c1"
    assert "shots" in tool.attributes["gen_ai.tool.call.result"]
    assert tool.parent.span_id == root.context.span_id
    res = root.resource.attributes
    assert res["service.name"] == "lightwake" and res["deployment.environment"] == "stg"


async def test_no_email_or_key_in_any_span():
    mem = memory()
    await turn(RunMeta("proj-1", "writer", "person-1", "t"))
    blob = json.dumps(
        [dict(s.attributes) | dict(s.resource.attributes) for s in mem.get_finished_spans()],
        default=str,
    )
    assert EMAIL not in blob and "sk-secret" not in blob


async def test_content_off_drops_prompts_and_results():
    mem = InMemorySpanExporter()
    tracing.configure(config(include_content=False), SimpleSpanProcessor(mem))
    await turn(RunMeta("proj-1", "director", "person-1", "t"))
    spans = mem.get_finished_spans()
    blob = json.dumps([dict(s.attributes) for s in spans], default=str)
    assert "how many shots?" not in blob and "all good" not in blob and '"shots": 3' not in blob
    root = next(s for s in spans if s.name == "invoke_agent director")
    assert "gen_ai.input.messages" not in root.attributes
    assert root.attributes["gen_ai.conversation.id"] == "t"


async def test_off_by_default_emits_nothing_and_adds_no_capabilities():
    assert not tracing.enabled()
    assert tracing.capabilities({"a": "b"}) == []
    await turn(RunMeta("proj-1", "director", "person-1", "t"))  # runs untraced, no error
    assert tracing.stats() == {}


class Broken(SpanExporter):
    def export(self, spans):
        raise RuntimeError("gateway exploded: Bearer sk-secret")


async def test_exporter_failure_never_fails_a_turn_and_is_logged_once(capsys):
    quiet = tracing.QuietExporter(Broken())
    tracing.configure(config(), SimpleSpanProcessor(quiet))
    await turn(RunMeta("proj-1", "director", "person-1", "t"))
    await turn(RunMeta("proj-1", "director", "person-1", "t"))
    assert quiet.stats.failed > 0 and quiet.stats.exported == 0
    assert quiet.stats.last_failure == "RuntimeError"  # the class, never the message
    assert "sk-secret" not in json.dumps(quiet.stats.as_dict())


def test_failure_logged_once_then_recovery(monkeypatch):
    seen: list[str] = []
    monkeypatch.setattr(tracing.log, "warning", lambda event, **kw: seen.append(event))
    monkeypatch.setattr(tracing.log, "info", lambda event, **kw: seen.append(event))
    results = iter([False, False, True])

    class Flaky(SpanExporter):
        def export(self, spans):
            return SpanExportResult.SUCCESS if next(results) else SpanExportResult.FAILURE

    q = tracing.QuietExporter(Flaky())
    for _ in range(3):
        q.export([])
    assert seen.count("lens_export_failed") == 1
    assert seen.count("lens_export_ok") == 1  # the recovery


def test_traces_url():
    assert config().traces_url() == "http://gateway.invalid:4000/v1/traces"
    assert tracing.TracingConfig("http://g:4000/").traces_url() == "http://g:4000/v1/traces"


async def test_canvas_bar_is_one_clean_trace_named_canvas():
    """One forced request: the run settles by itself, so no limit error turns the root red and no
    `chat` span of a request that was never made is exported."""
    from lightwake_domain.ai.agents import AgentAssistant
    from lightwake_domain.ai.assistant import AssistantInput

    mem = memory()

    async def brain(messages: list[Any], info: AgentInfo) -> ModelResponse:
        return ModelResponse(
            parts=[
                TextPart(content="two shots"),
                ToolCallPart(
                    tool_name="create_location",
                    args={"name": "Faro", "why": "x"},
                    tool_call_id="p1",
                ),
            ],
            usage=RequestUsage(input_tokens=5, output_tokens=3),
        )

    choice = ModelChoice(FunctionModel(function=brain, model_name="fm-1"), "gemini", "fm-1", "x")
    prop = await AgentAssistant(choice).propose(AssistantInput(request="add a place", doc={}))
    assert prop.changes
    spans = mem.get_finished_spans()
    root = next(s for s in spans if s.name == "invoke_agent canvas")
    assert root.status.status_code.name != "ERROR"
    assert [s for s in spans if s.name.startswith("chat ")].__len__() == 1
    assert not any(s.status.status_code.name == "ERROR" for s in spans)
    assert root.attributes["gen_ai.agent.name"] == "canvas"
    reply = json.loads(root.attributes["gen_ai.output.messages"])
    assert reply[0]["parts"][0]["content"] == "two shots"


async def test_brief_organizer_is_traced_with_its_structured_output():
    from pydantic_ai.models.test import TestModel

    from lightwake_domain.assistant.brief import Tally, run_structured

    mem = memory()
    choice = ModelChoice(TestModel(custom_output_args={"client": "Acme"}), "gemini", "tm", "x")
    draft, _ = await run_structured(
        choice,
        system="s",
        user="Cliente: Acme",
        meta=RunMeta("proj-1", "brief", "person-1"),
        tally=Tally(),
    )
    assert draft.client == "Acme"
    root = next(s for s in mem.get_finished_spans() if s.name == "invoke_agent brief")
    assert root.attributes["gen_ai.agent.name"] == "brief"
    assert root.attributes["lightwake.person.id"] == "person-1"
    assert "Acme" in root.attributes["gen_ai.output.messages"]
    assert root.status.status_code.name != "ERROR"


def test_a_generation_span_carries_provider_model_and_ids_and_gives_its_trace_id():
    exporter = InMemorySpanExporter()
    tracing.configure(config(), SimpleSpanProcessor(exporter))
    with tracing.generation_span(
        provider="gemini",
        model="gemini-3.1-flash-image",
        kind="image",
        generation_id="gen-1",
        project_id="p1",
        person_id="u1",
        estimated_cost=0.04,
    ) as span:
        span.set(**{"lightwake.cost.actual": 0.039})
    (done,) = exporter.get_finished_spans()
    a = done.attributes
    assert done.name == "generate_content gemini-3.1-flash-image"
    assert (
        a["gen_ai.operation.name"] == "generate_content" and a["gen_ai.provider.name"] == "gemini"
    )
    assert a["lightwake.generation.id"] == "gen-1" and a["lightwake.cost.estimated"] == 0.04
    assert a["lightwake.cost.actual"] == 0.039
    assert span.trace_id == format(done.context.trace_id, "032x") and len(span.trace_id) == 32


def test_a_generation_span_is_a_no_op_with_tracing_off_and_marks_failures():
    with tracing.generation_span(provider="x", model="m", kind="image", generation_id="g") as off:
        off.set(anything=1)
    assert off.trace_id == ""
    exporter = InMemorySpanExporter()
    tracing.configure(config(), SimpleSpanProcessor(exporter))
    with (
        pytest.raises(RuntimeError),
        tracing.generation_span(provider="x", model="m", kind="image", generation_id="g"),
    ):
        raise RuntimeError("boom")
    assert exporter.get_finished_spans()[0].status.status_code.name == "ERROR"


def test_spans_are_scrubbed_of_credentials_before_they_leave():
    """`record_exception` writes `exception.message` and `exception.stacktrace`; the status
    description and the attributes can carry a key too. None of it may reach Lens."""
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.trace import Status, StatusCode

    key = "sk-ant-api03-ZQ7K2WX9PL4MN8RT5VB1cd34"
    inner = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(tracing.QuietExporter(inner)))
    with provider.get_tracer("t").start_as_current_span("chat m") as span:
        span.set_attribute("url", f"https://h.test/v1?apikey={key}")
        span.set_attribute("lines", [f"Bearer {'z' * 24}", "plain"])
        span.set_attribute("tokens", 12)
        try:
            raise RuntimeError(f"upstream refused {key}")
        except RuntimeError as exc:
            span.record_exception(exc)
            span.set_status(Status(StatusCode.ERROR, f"RuntimeError: refused {key}"))
    (out,) = inner.get_finished_spans()
    dump = out.to_json()
    assert key not in dump and key[:8] not in dump and "z" * 24 not in dump
    event = next(e for e in out.events if e.name == "exception")
    assert event.attributes["exception.message"] == "upstream refused sk-ant-…cd34"
    assert key not in event.attributes["exception.stacktrace"]
    assert out.status.status_code is StatusCode.ERROR
    assert out.status.description == "RuntimeError: refused sk-ant-…cd34"
    assert out.attributes["tokens"] == 12 and out.attributes["lines"][1] == "plain"
    assert out.name == "chat m" and out.context.trace_id  # nothing else changed
    # the copy goes through the real OTLP encoder (the exporter's path), key-free
    from opentelemetry.exporter.otlp.proto.common.trace_encoder import encode_spans

    wire = encode_spans([tracing.scrub_span(sp) for sp in inner.get_finished_spans()])
    assert key.encode() not in wire.SerializeToString()
    assert b"upstream refused sk-ant-" in wire.SerializeToString()
