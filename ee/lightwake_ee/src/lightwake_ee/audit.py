# SPDX-License-Identifier: LicenseRef-Lightwake-Commercial
"""`AuditSink` of the Enterprise edition: structlog like Community, plus JSONL file and webhook.

Configuration (environment):
- `LIGHTWAKE_AUDIT_JSONL`: path of a file; one JSON object per line is appended.
- `LIGHTWAKE_AUDIT_WEBHOOK_URL`: http(s) URL that receives each record as a JSON POST.
- `LIGHTWAKE_AUDIT_WEBHOOK_SECRET`: optional; adds `X-Lightwake-Signature: sha256=<hmac>` of the body.

`emit` is called synchronously before the transaction commits, so the file write is a short append
and the webhook goes through a bounded queue and a daemon thread: a slow or dead endpoint never
slows a request, and when the queue is full the record is dropped with a warning (the `audit_log`
rows in the database remain the source of truth). Nothing here raises into the caller.
"""

from collections.abc import Mapping
from datetime import UTC, datetime
import hashlib
import hmac
import json
from pathlib import Path
import queue
import threading
from urllib.parse import urlsplit
import urllib.request

import structlog

from lightwake_domain.extensions.community import StructlogAuditSink
from lightwake_domain.extensions.protocols import AuditRecord

ENV_JSONL = "LIGHTWAKE_AUDIT_JSONL"
ENV_WEBHOOK_URL = "LIGHTWAKE_AUDIT_WEBHOOK_URL"
ENV_WEBHOOK_SECRET = "LIGHTWAKE_AUDIT_WEBHOOK_SECRET"

_QUEUE_SIZE = 1000
_WEBHOOK_TIMEOUT = 5.0

_log = structlog.get_logger("lightwake.ee.audit")


def record_to_dict(record: AuditRecord) -> dict[str, object]:
    return {
        "workspace_id": str(record.workspace_id),
        "actor": record.actor,
        "action": record.action,
        "target": record.target,
        "detail": dict(record.detail),
        "at": (record.at or datetime.now(UTC)).isoformat(),
    }


class ExportingAuditSink:
    """Structlog output (as Community) plus the configured JSONL file and webhook."""

    def __init__(
        self,
        *,
        jsonl_path: Path | None = None,
        webhook_url: str | None = None,
        webhook_secret: str | None = None,
    ) -> None:
        if webhook_url and urlsplit(webhook_url).scheme not in {"http", "https"}:
            raise ValueError("the audit webhook URL must be http or https")
        self._structlog = StructlogAuditSink()
        self._jsonl_path = jsonl_path
        self._webhook_url = webhook_url
        self._secret = webhook_secret.encode() if webhook_secret else None
        self._file_lock = threading.Lock()
        self._queue: queue.Queue[bytes] | None = None
        if webhook_url:
            self._queue = queue.Queue(maxsize=_QUEUE_SIZE)
            threading.Thread(
                target=self._deliver, name="lightwake-audit-webhook", daemon=True
            ).start()

    @classmethod
    def from_environ(cls, environ: Mapping[str, str]) -> ExportingAuditSink:
        path = environ.get(ENV_JSONL, "").strip()
        return cls(
            jsonl_path=Path(path) if path else None,
            webhook_url=environ.get(ENV_WEBHOOK_URL, "").strip() or None,
            webhook_secret=environ.get(ENV_WEBHOOK_SECRET, "") or None,
        )

    def emit(self, record: AuditRecord) -> None:
        self._structlog.emit(record)
        if self._jsonl_path is None and self._queue is None:
            return
        line = json.dumps(record_to_dict(record), separators=(",", ":"), ensure_ascii=False)
        if self._jsonl_path is not None:
            self._write_file(line)
        if self._queue is not None:
            try:
                self._queue.put_nowait(line.encode("utf-8"))
            except queue.Full:
                _log.warning("audit webhook queue full: record not exported", action=record.action)

    def _write_file(self, line: str) -> None:
        path = self._jsonl_path
        if path is None:
            return
        try:
            with self._file_lock, path.open("a", encoding="utf-8") as handle:
                handle.write(line + "\n")
        except OSError as exc:
            _log.warning("audit JSONL write failed", error=type(exc).__name__)

    def flush(self, timeout: float = 5.0) -> None:
        """Waits until the webhook queue is delivered (tests, shutdown)."""
        pending = self._queue
        if pending is None:
            return
        done = threading.Event()

        def wait() -> None:
            pending.join()
            done.set()

        threading.Thread(target=wait, daemon=True).start()
        done.wait(timeout)

    def _deliver(self) -> None:
        assert self._queue is not None
        while True:
            body = self._queue.get()
            try:
                self._post(body)
            except Exception as exc:
                _log.warning("audit webhook delivery failed", error=type(exc).__name__)
            finally:
                self._queue.task_done()

    def _post(self, body: bytes) -> None:
        assert self._webhook_url is not None
        headers = {"Content-Type": "application/json"}
        if self._secret:
            headers["X-Lightwake-Signature"] = (
                "sha256=" + hmac.new(self._secret, body, hashlib.sha256).hexdigest()
            )
        req = urllib.request.Request(self._webhook_url, data=body, headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=_WEBHOOK_TIMEOUT):
            pass
