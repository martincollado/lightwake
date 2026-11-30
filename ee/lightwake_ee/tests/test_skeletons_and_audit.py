# SPDX-License-Identifier: LicenseRef-Lightwake-Commercial
from datetime import UTC, datetime
import hashlib
import hmac
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import threading
import uuid

import pytest

from lightwake_domain.extensions import AuditRecord
from lightwake_ee.audit import ExportingAuditSink
from lightwake_ee.saml import NotImplementedFeatureError, SamlProvider
from lightwake_ee.scim import ScimProvisioner


def _record(action: str = "member.invited") -> AuditRecord:
    return AuditRecord(
        workspace_id=uuid.uuid4(),
        actor="web:abc",
        action=action,
        target="x@example.com",
        detail={"role": "editor"},
        at=datetime(2026, 11, 29, tzinfo=UTC),
    )


def test_saml_and_scim_skeletons_raise_clearly() -> None:
    with pytest.raises(NotImplementedFeatureError, match="SAML"):
        SamlProvider().begin_login("ws")
    with pytest.raises(NotImplementedFeatureError, match="SCIM"):
        ScimProvisioner().create_user({})
    assert issubclass(NotImplementedFeatureError, NotImplementedError)


def test_jsonl_export(tmp_path: Path) -> None:
    path = tmp_path / "audit.jsonl"
    sink = ExportingAuditSink(jsonl_path=path)
    sink.emit(_record("a.one"))
    sink.emit(_record("a.two"))
    lines = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    assert [line["action"] for line in lines] == ["a.one", "a.two"]
    assert lines[0]["detail"] == {"role": "editor"}
    assert lines[0]["at"] == "2026-11-29T00:00:00+00:00"


def test_unwritable_jsonl_never_raises(tmp_path: Path) -> None:
    ExportingAuditSink(jsonl_path=tmp_path / "missing" / "audit.jsonl").emit(_record())


def test_webhook_export_is_signed() -> None:
    received: list[tuple[dict[str, str], bytes]] = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            body = self.rfile.read(int(self.headers["Content-Length"]))
            received.append((dict(self.headers), body))
            self.send_response(204)
            self.end_headers()

        def log_message(self, *args: object) -> None:
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        sink = ExportingAuditSink(
            webhook_url=f"http://127.0.0.1:{server.server_port}/hook", webhook_secret="s3cret"
        )
        sink.emit(_record())
        sink.flush()
    finally:
        server.shutdown()
    [(headers, body)] = received
    expected = "sha256=" + hmac.new(b"s3cret", body, hashlib.sha256).hexdigest()
    assert headers["X-Lightwake-Signature"] == expected
    assert json.loads(body)["action"] == "member.invited"


def test_dead_webhook_never_raises_or_blocks() -> None:
    sink = ExportingAuditSink(webhook_url="http://127.0.0.1:9/hook")
    sink.emit(_record())
    sink.flush()


def test_webhook_scheme_is_checked() -> None:
    with pytest.raises(ValueError, match="http"):
        ExportingAuditSink(webhook_url="file:///etc/passwd")
