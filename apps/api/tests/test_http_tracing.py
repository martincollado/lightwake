# SPDX-License-Identifier: AGPL-3.0-or-later
"""HTTP server spans (http_tracing.py): off by default, one span per request, no query strings."""

from fastapi import FastAPI
from fastapi.testclient import TestClient
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
import pytest

from lightwake_api import http_tracing


def _app() -> FastAPI:
    app = FastAPI()

    @app.get("/healthz")
    async def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/v1/items/{ref}")
    async def item(ref: str) -> dict[str, str]:
        return {"ref": ref}

    return app


def test_off_without_endpoint(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OTEL_EXPORTER_OTLP_ENDPOINT", raising=False)
    assert http_tracing.instrument(_app(), "test") is False


def test_sdk_disabled_wins(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", "http://collector:4318")
    monkeypatch.setenv("OTEL_SDK_DISABLED", "true")
    assert http_tracing.instrument(_app(), "test") is False


def test_one_span_per_request_without_query_or_probes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", "http://collector:4318")
    monkeypatch.delenv("OTEL_SDK_DISABLED", raising=False)
    exporter = InMemorySpanExporter()
    app = _app()
    assert http_tracing.instrument(app, "test", exporter=exporter) is True
    client = TestClient(app)
    assert client.get("/healthz").status_code == 200
    assert client.get("/v1/items/abc?token=secret").status_code == 200
    spans = exporter.get_finished_spans()
    assert len(spans) == 1
    (span,) = spans
    assert span.name == "GET /v1/items/{ref}"
    assert span.resource.attributes["service.name"] == "lightwake-api"
    assert "secret" not in repr(dict(span.attributes))
    http_tracing.shutdown()
