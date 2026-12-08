# SPDX-License-Identifier: AGPL-3.0-or-later
"""Assistant traces to Lens (ADR-040 addendum), through the team's LiteLLM gateway.

Pydantic AI already emits OpenTelemetry GenAI spans (`invoke_agent <agent>`, `chat <model>`,
`execute_tool <tool>`). This module only gives them somewhere to go: a private `TracerProvider`
(never the global one, so Sentry's or anyone else's keeps working) with a batch processor and an
OTLP/HTTP exporter that posts to `{LITELLM_BASE_URL}/v1/traces` with the gateway's virtual key as a
Bearer token. Lens reads them from there.

Rules it keeps:

- Off unless `configure` is called with a config (the API does it only when `LENS_TRACING_ENABLED`
  and `AI_BACKEND=litellm`): `capabilities()` is then an empty list and a run costs nothing extra.
- Never in the way of a turn: spans are queued and exported by a background thread; the exporter
  swallows its own failures and says so ONCE (structlog), and the hooks that tag a span cannot raise.
- Never the key in a log, a span or an exception text. Ids only (project, person, thread); never an
  email or a name. Prompts, tool results and replies go out only when `include_content` is on.
"""

from __future__ import annotations

from collections.abc import Callable, Generator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
import json
import logging
import threading
from typing import Any, Final

from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import Event, ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export import (
    BatchSpanProcessor,
    SpanExporter,
    SpanExportResult,
    SpanProcessor,
)
from opentelemetry.trace import Status, StatusCode
from pydantic_ai.capabilities import Instrumentation
from pydantic_ai.capabilities.hooks import Hooks
from pydantic_ai.models.instrumented import InstrumentationSettings
import structlog

from lightwake_domain.logsafe import redact

log = structlog.get_logger(__name__)

SERVICE_NAME: Final = "lightwake"
#: GenAI data format of Pydantic AI: 6 files tool results under role `tool`, as the semconv say
FORMAT_VERSION: Final = 6
EXPORT_TIMEOUT_S: Final = 5.0
#: a span batch that waits longer than this at shutdown is dropped, not waited for
SHUTDOWN_TIMEOUT_MS: Final = 5000
#: Lens shows long fields as they come; one tool result is not worth megabytes of trace
MAX_FIELD_CHARS: Final = 32_000


@dataclass(frozen=True)
class TracingConfig:
    """Where and how. `api_key` is the gateway's virtual key: it lives here only until `configure`
    hands it to the exporter's headers."""

    endpoint: str  # the gateway's base URL; `/v1/traces` is appended
    api_key: str = field(default="", repr=False)
    include_content: bool = True
    environment: str = ""
    version: str = ""

    def traces_url(self) -> str:
        return f"{self.endpoint.rstrip('/')}/v1/traces"


class ExportStats:
    """What the exporter did, for a smoke check from a pod (spans, not batches)."""

    def __init__(self) -> None:
        self.exported = 0
        self.failed = 0
        self.last_failure = ""

    def as_dict(self) -> dict[str, Any]:
        return {"exported": self.exported, "failed": self.failed, "last_failure": self.last_failure}


def _scrub_value(value: Any) -> Any:
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, bytes):
        return redact(value.decode("utf-8", errors="replace"))
    if isinstance(value, list | tuple):
        return tuple(_scrub_value(v) for v in value)
    return value


def _scrub_attributes(attributes: Mapping[str, Any] | None) -> dict[str, Any] | None:
    if attributes is None:
        return None
    return {k: _scrub_value(v) for k, v in attributes.items()}


def scrub_span(span: ReadableSpan) -> ReadableSpan:
    """A copy of `span` with credentials masked in its attributes, its events (the
    `exception.message` and `exception.stacktrace` that `record_exception` writes) and its status
    description, which is what Lens would otherwise show and store."""
    events = [Event(e.name, _scrub_attributes(e.attributes), e.timestamp) for e in span.events]
    status = span.status
    if status.description:
        status = Status(status.status_code, redact(status.description))
    return ReadableSpan(
        name=span.name,
        context=span.context,
        parent=span.parent,
        resource=span.resource,
        attributes=_scrub_attributes(span.attributes),
        events=events,
        links=span.links,
        kind=span.kind,
        status=status,
        start_time=span.start_time,
        end_time=span.end_time,
        instrumentation_scope=span.instrumentation_scope,
    )


class QuietExporter(SpanExporter):
    """Wraps a span exporter so that nothing it does can reach a turn or flood the log: an
    exception becomes `FAILURE`, spans are scrubbed of credentials before they leave (`scrub_span`),
    and the first failure (and the first success after it) is logged
    once. The text of the failure is the exception's class, never its message (it may carry the
    URL or headers)."""

    def __init__(self, inner: SpanExporter, stats: ExportStats | None = None) -> None:
        self._inner = inner
        self.stats = stats or ExportStats()
        self._failing = False
        self._told_ok = False

    def export(self, spans: Sequence[ReadableSpan]) -> SpanExportResult:
        try:
            result = self._inner.export([scrub_span(sp) for sp in spans])
        except Exception as exc:
            result = SpanExportResult.FAILURE
            reason = type(exc).__name__
        else:
            reason = "rejected or unreachable"
        if result is SpanExportResult.SUCCESS:
            self.stats.exported += len(spans)
            if self._failing or not self._told_ok:
                log.info("lens_export_ok", spans=len(spans), recovered=self._failing)
            self._failing = False
            self._told_ok = True
        else:
            self.stats.failed += len(spans)
            self.stats.last_failure = reason
            if not self._failing:
                log.warning("lens_export_failed", spans=len(spans), reason=reason)
            self._failing = True
        return result

    def shutdown(self) -> None:
        try:
            self._inner.shutdown()
        except Exception:  # shutting down must not raise either
            log.debug("lens_exporter_shutdown_failed")

    def force_flush(self, timeout_millis: int = 30_000) -> bool:
        try:
            return self._inner.force_flush(timeout_millis)
        except Exception:
            return False


def _is_skipped_request(span: ReadableSpan) -> bool:
    """The `chat` span of a request that was never made: `SkipModelRequest` (a hook settling the
    run with a stand-in answer) ends it as an error, though nothing failed and no model ran."""
    return span.status.status_code is StatusCode.ERROR and any(
        str(e.attributes.get("exception.type", "")).endswith("SkipModelRequest")
        for e in span.events
        if e.attributes
    )


class _DropSkipped(SpanProcessor):
    """Passes every span on to `inner` except those of requests that were skipped on purpose."""

    def __init__(self, inner: SpanProcessor) -> None:
        self._inner = inner

    def on_start(self, span: Any, parent_context: Any = None) -> None:
        self._inner.on_start(span, parent_context)

    def on_end(self, span: ReadableSpan) -> None:
        if not _is_skipped_request(span):
            self._inner.on_end(span)

    def shutdown(self) -> None:
        self._inner.shutdown()

    def force_flush(self, timeout_millis: int = 30_000) -> bool:
        return self._inner.force_flush(timeout_millis)


@dataclass
class _Runtime:
    provider: TracerProvider
    settings: InstrumentationSettings
    stats: ExportStats
    include_content: bool


_lock = threading.Lock()
_runtime: _Runtime | None = None


def _silence_exporter_logs() -> None:
    """The OTLP exporter logs every failed POST at ERROR; `QuietExporter` says it once instead."""
    for name in (
        "opentelemetry.exporter.otlp.proto.http.trace_exporter",
        "opentelemetry.sdk._shared_internal",
    ):
        logging.getLogger(name).setLevel(logging.CRITICAL)


def _resource(config: TracingConfig) -> Resource:
    attrs: dict[str, str] = {"service.name": SERVICE_NAME}
    if config.environment:
        attrs["deployment.environment"] = config.environment
        attrs["deployment.environment.name"] = config.environment
    if config.version:
        attrs["service.version"] = config.version
    return Resource.create(attrs)


def build(config: TracingConfig, processor: SpanProcessor | None = None) -> _Runtime:
    """A runtime over `processor` (tests pass a simple one over an in-memory exporter) or, by
    default, the batch processor over the OTLP exporter."""
    stats = ExportStats()
    provider = TracerProvider(resource=_resource(config))
    if processor is None:
        exporter = QuietExporter(
            OTLPSpanExporter(
                endpoint=config.traces_url(),
                headers={"Authorization": f"Bearer {config.api_key}"},
                timeout=EXPORT_TIMEOUT_S,
            ),
            stats,
        )
        processor = BatchSpanProcessor(
            exporter,
            schedule_delay_millis=2000,
            export_timeout_millis=int(EXPORT_TIMEOUT_S * 1000),
            max_queue_size=1024,
            max_export_batch_size=128,
        )
    provider.add_span_processor(_DropSkipped(processor))
    settings = InstrumentationSettings(
        tracer_provider=provider,
        include_content=config.include_content,
        include_binary_content=False,
        include_model_request_parameters=False,  # every tool definition again on each chat span
        version=FORMAT_VERSION,
    )
    return _Runtime(provider, settings, stats, config.include_content)


def configure(config: TracingConfig, processor: SpanProcessor | None = None) -> bool:
    """Turns tracing on (once per process; later calls are ignored). Returns whether it is on."""
    global _runtime
    with _lock:
        if _runtime is None:
            _silence_exporter_logs()
            _runtime = build(config, processor)
            log.info(
                "lens_tracing_on",
                endpoint=config.traces_url(),
                environment=config.environment,
                include_content=config.include_content,
            )
        return True


def enabled() -> bool:
    return _runtime is not None


def stats() -> dict[str, Any]:
    return _runtime.stats.as_dict() if _runtime is not None else {}


def flush(timeout_ms: int = SHUTDOWN_TIMEOUT_MS) -> bool:
    """Exports what is queued now (a smoke check, or just before the process exits)."""
    rt = _runtime
    if rt is None:
        return True
    try:
        return rt.provider.force_flush(timeout_ms)
    except Exception:
        return False


def shutdown() -> None:
    """Flushes and stops the exporter's thread (FastAPI lifespan). Never raises, never waits
    longer than the exporter's own timeout."""
    global _runtime
    with _lock:
        rt, _runtime = _runtime, None
    if rt is None:
        return
    try:
        rt.provider.shutdown()
    except Exception:
        log.debug("lens_shutdown_failed")


def reset_for_tests() -> None:
    global _runtime
    with _lock:
        rt, _runtime = _runtime, None
    if rt is not None:
        rt.provider.shutdown()


def _clip(text: str) -> str:
    if len(text) <= MAX_FIELD_CHARS:
        return text
    return text[:MAX_FIELD_CHARS] + f"\n[... {len(text) - MAX_FIELD_CHARS} characters omitted]"


def _messages(role: str, text: str) -> str:
    return json.dumps([{"role": role, "parts": [{"type": "text", "content": _clip(text)}]}])


def capabilities(
    attributes: Mapping[str, str] | None = None,
    *,
    ignore_output: str = "",
    on_trace: Callable[[str], None] | None = None,
) -> list[Any]:
    """The capabilities to put on an `Agent` so its run is traced: empty when tracing is off.

    `attributes` (ids only) are set on the run's root span, next to the ones Pydantic AI sets
    (`gen_ai.agent.name` is the agent's name, `gen_ai.conversation.id` the run's conversation).
    With content on, the root also carries the prompt and the reply as GenAI messages, which is
    what Lens shows for a turn. `on_trace` is told the trace id (32 hex) as soon as the run starts, so
    a turn that fails or is stopped still knows its trace. `ignore_output` is a stand-in reply that is not worth showing."""
    rt = _runtime
    if rt is None:
        return []
    tags = {k: v for k, v in (attributes or {}).items() if v}
    include = rt.include_content
    hooks: Hooks[Any] = Hooks()

    @hooks.on.before_run
    async def _tag(ctx: Any) -> None:
        try:
            span = trace.get_current_span()
            if span.is_recording():
                if on_trace is not None:
                    on_trace(format(span.get_span_context().trace_id, "032x"))
                span.set_attributes(tags)
                name = getattr(getattr(ctx, "agent", None), "name", None)
                if name:
                    span.set_attribute("gen_ai.agent.id", name)
                if include and isinstance(getattr(ctx, "prompt", None), str):
                    span.set_attribute("gen_ai.input.messages", _messages("user", ctx.prompt))
        except Exception:  # a tag must never fail a turn
            log.debug("lens_tag_failed")

    @hooks.on.after_run
    async def _reply(ctx: Any, /, *, result: Any) -> Any:
        try:
            span = trace.get_current_span()
            out = result.output
            if not isinstance(out, str):  # structured output (the brief): its JSON
                dump = getattr(out, "model_dump_json", None)
                out = dump() if dump else ""
            if (
                out == ignore_output
            ):  # the run was settled with a stand-in: show what was said before
                out = next(
                    (
                        part.content
                        for m in reversed(result.new_messages())
                        for part in getattr(m, "parts", ())
                        if getattr(part, "part_kind", "") == "text"
                        and part.content.strip()
                        and part.content != ignore_output
                    ),
                    "",
                )
            if include and span.is_recording() and out:
                span.set_attribute("gen_ai.output.messages", _messages("assistant", out))
        except Exception:
            log.debug("lens_tag_failed")
        return result

    return [Instrumentation(settings=rt.settings), hooks]


class GenerationSpan:
    """The span of one non-chat generation (image, voice, music, effect, spec research). Cost
    attributes are `lightwake.*` because the GenAI conventions have none; Lens shows them with the
    span but takes its totals from the gateway's own spend log."""

    def __init__(self, span: Any | None = None) -> None:
        self._span = span
        self.trace_id = format(span.get_span_context().trace_id, "032x") if span else ""

    def set(self, **attributes: Any) -> None:
        if self._span is None:
            return
        try:
            self._span.set_attributes({k: v for k, v in attributes.items() if v not in (None, "")})
        except Exception:  # a tag must never fail a generation
            log.debug("lens_tag_failed")


@contextmanager
def generation_span(
    *,
    provider: str,
    model: str,
    kind: str,
    generation_id: str,
    project_id: str = "",
    person_id: str = "",
    estimated_cost: Any = None,
    cost_unit: str = "USD",
) -> Generator[GenerationSpan]:
    """`generate_content <model>` as a root span (`gen_ai.operation.name=generate_content`), with
    the provider, the model and the Generation id. A no-op (an empty trace id) when tracing is off.
    Ids only; never a prompt, a key or an email. The exception that leaves the block marks the span."""
    rt = _runtime
    if rt is None:
        yield GenerationSpan()
        return
    tracer = rt.provider.get_tracer("lightwake.generations")
    with tracer.start_as_current_span(
        f"generate_content {model}",
        attributes={
            "gen_ai.operation.name": "generate_content",
            "gen_ai.provider.name": provider,
            "gen_ai.request.model": model,
            "gen_ai.agent.name": f"generate_{kind}",
            "lightwake.generation.id": generation_id,
            "lightwake.generation.kind": kind,
            **{
                k: v
                for k, v in {
                    "lightwake.project.id": project_id,
                    "lightwake.person.id": person_id,
                    "lightwake.cost.estimated": float(estimated_cost)
                    if estimated_cost is not None
                    else "",
                    "lightwake.cost.unit": cost_unit,
                }.items()
                if v != ""
            },
        },
    ) as span:
        yield GenerationSpan(span)
