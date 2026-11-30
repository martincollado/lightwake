# SPDX-License-Identifier: AGPL-3.0-or-later
"""Run a heavy CPU/memory job in a short-lived child process.

glibc's malloc keeps the pages of a big job (libvips + libaom, WeasyPrint) as fragmented arenas
and never gives them back, so a worker that once rendered a large original stays at its peak for
hours. A child process that exits at the end of the job returns every page to the kernel, and its
OOM kill (the pod's cgroup picks the biggest process) takes the child, not the worker.

`run_isolated(fn, *args)` starts a fresh interpreter running THIS module (`python -m
lightwake_worker.isolation`), hands it the pickled `fn(*args)` on stdin and reads the pickled
outcome from a dedicated pipe. (`multiprocessing`'s spawn would re-import the worker's main
module in the child: 160 MB of asyncpg, SQLAlchemy and httpx the job does not need.) `fn` must be
importable by name. An exception of the child is re-raised here as the same class (an
`UnreadableImageError` stays one, so the handler still reports it instead of retrying). A child
that dies without answering (OOM kill, segfault) or outlives the timeout raises
`IsolatedJobError`, an ordinary failure: the job runner marks the job failed and retries it.
Blocking: call it from a thread. Nothing here is a security boundary: the pickle is our own.
"""

from collections.abc import Callable
import os
import pickle
import select
import subprocess
import sys
import time
import traceback
from typing import Any

DEFAULT_TIMEOUT_S = 600  # below the worker's STALE_AFTER_S (900): see Settings


class IsolatedJobError(RuntimeError):
    """The child process died or timed out: nothing is known about the job, retry it."""


class _Config:
    enabled: bool = False  # library default; the worker turns it on from its settings
    timeout_s: float = DEFAULT_TIMEOUT_S


_config = _Config()


def configure(enabled: bool, timeout_s: float = DEFAULT_TIMEOUT_S) -> None:
    _config.enabled = enabled
    _config.timeout_s = timeout_s


def enabled() -> bool:
    return _config.enabled


def _child_main(result_fd: int) -> None:
    """The child: read the job from stdin, run it, write the outcome to `result_fd`."""
    try:
        fn, args = pickle.load(sys.stdin.buffer)
        outcome: tuple[Any, ...] = ("ok", fn(*args))
    except BaseException as exc:
        outcome = ("error", exc, traceback.format_exc())
    try:
        blob = pickle.dumps(outcome)
    except Exception:  # the result or the exception would not pickle
        err = RuntimeError(f"unpicklable outcome: {outcome[1]!r}"[:500])
        blob = pickle.dumps(("error", err, ""))
    with os.fdopen(result_fd, "wb") as out:
        out.write(blob)


def run_isolated(
    fn: Callable[..., Any], *args: Any, timeout_s: float | None = None, name: str = "job"
) -> Any:
    timeout = _config.timeout_s if timeout_s is None else timeout_s
    payload = pickle.dumps((fn, args))
    deadline = time.monotonic() + timeout
    read_fd, write_fd = os.pipe()
    try:
        proc = subprocess.Popen(
            [sys.executable, "-m", __name__, str(write_fd)],
            stdin=subprocess.PIPE,
            pass_fds=[write_fd],
        )
    finally:
        os.close(write_fd)  # the child holds the only write end: its exit becomes EOF here
    chunks: list[bytes] = []
    try:
        assert proc.stdin is not None
        try:
            proc.stdin.write(payload)
            proc.stdin.close()
        except BrokenPipeError:
            pass  # the child died while starting: the EOF below reports it
        while True:
            left = deadline - time.monotonic()
            if left <= 0 or not select.select([read_fd], [], [], left)[0]:
                raise IsolatedJobError(f"{name}: child process exceeded {timeout:g}s")
            chunk = os.read(read_fd, 1 << 20)
            if not chunk:
                break
            chunks.append(chunk)
    finally:
        os.close(read_fd)
        if proc.poll() is None:
            proc.kill()
        proc.wait()
    if not chunks:
        raise IsolatedJobError(
            f"{name}: child process died without a result (exit code {proc.returncode}; "
            "-9 is the kernel's OOM kill)"
        )
    message = pickle.loads(b"".join(chunks))
    if message[0] == "ok":
        return message[1]
    _, exc, tb = message
    exc.add_note(f"raised in the isolated child process:\n{tb}")
    raise exc


if __name__ == "__main__":
    _child_main(int(sys.argv[1]))
