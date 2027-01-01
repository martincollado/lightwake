# SPDX-License-Identifier: AGPL-3.0-or-later
"""HTTP server spans of the API over OTLP, for an operator's own collector. Off by default.

On only when `OTEL_EXPORTER_OTLP_ENDPOINT` is set (standard OpenTelemetry variable, e.g.
`http://alloy.monitoring:4318`); `OTEL_SDK_DISABLED=true` turns it off again. One span per request
(method, route, status, duration), joined to the caller's trace when a gateway sends `traceparent`.

Rules it keeps:

- Its own `TracerProvider`, never the global one, exactly like the Lens tracing in
  `lightwake_domain.ai.tracing`: the assistant's GenAI spans keep going only to Lens, and these
  never carry prompts, bodies, headers or cookies. Query strings are blanked by `_strip_query`
  (the instrumentation records them by default, and a query can carry a token).
- Sampling is the collector's job (tail sampling: errors and slow requests kept, a share of the
  rest), so every request is exported; health checks and the live WebSocket are never instrumented.
- Never in the way of a request: batch export on a background thread with a bounded queue; an
  exporter failure is the SDK's own log line, not an error of the request.
"""

from __future__ import annotations

import contextlib
import os
from typing import Final

from fastapi import FastAPI
from opentelemetry.sdk.trace.export import SpanExporter

#: never a span: probes, and the live WebSocket (one "request" that lasts the whole session)
EXCLUDED_URLS: Final = r"/healthz$,/v1/projects/[^/]+/live$"

_provider = None


def enabled() -> bool:
    return (
        bool(os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT"))
        and os.environ.get("OTEL_SDK_DISABLED", "").lower() != "true"
    )


def _strip_query(span: object, scope: dict) -> None:
    """Server request hook: the URL attributes keep the path, never the query string."""
    if span is None or not span.is_recording():  # type: ignore[attr-defined]
        return
    attrs = getattr(span, "attributes", None) or {}
    path = scope.get("path", "")
    if "http.target" in attrs:
        span.set_attribute("http.target", path)  # type: ignore[attr-defined]
    if "url.query" in attrs:
        span.set_attribute("url.query", "")  # type: ignore[attr-defined]
    for key in ("http.url", "url.full"):
        if key in attrs:
            span.set_attribute(key, str(attrs[key]).split("?", 1)[0])  # type: ignore[attr-defined]


def instrument(app: FastAPI, version: str, exporter: SpanExporter | None = None) -> bool:
    """Instrument `app` if the environment asks for it. Returns whether it did.

    `exporter` replaces the OTLP one (tests); it is then exported synchronously."""
    global _provider
    if not enabled():
        return False
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor, SimpleSpanProcessor

    resource = Resource.create(
        {
            "service.name": os.environ.get("OTEL_SERVICE_NAME", "lightwake-api"),
            "service.version": version,
        }
    )
    _provider = TracerProvider(resource=resource)
    # endpoint, headers and timeout come from the standard OTEL_EXPORTER_OTLP_* variables
    if exporter is None:
        _provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(), max_queue_size=512))
    else:
        _provider.add_span_processor(SimpleSpanProcessor(exporter))
    FastAPIInstrumentor.instrument_app(
        app,
        tracer_provider=_provider,
        excluded_urls=EXCLUDED_URLS,
        exclude_spans=["receive", "send"],
        server_request_hook=_strip_query,
    )
    return True


def shutdown() -> None:
    """Flush what is queued (bounded by the SDK's export timeout). Never raises."""
    if _provider is None:
        return
    # shutting down must not fail the process
    with contextlib.suppress(Exception):
        _provider.shutdown()
