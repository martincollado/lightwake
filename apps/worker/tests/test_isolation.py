# SPDX-License-Identifier: AGPL-3.0-or-later
"""Heavy renders in a short-lived child process: results, errors, crashes, timeouts, settings."""

import os
import threading
import time

import pytest

from lightwake_domain import derivatives
from lightwake_worker import isolation, media_image
from lightwake_worker.settings import Settings


@pytest.fixture(autouse=True)
def _restore():
    yield
    isolation.configure(False)
    media_image.configure(vips_concurrency=2)


def test_a_job_runs_in_another_process_and_returns_its_result():
    # stdlib callables: the spawned child cannot import the test modules
    assert isolation.run_isolated(pow, 2, 10) == 1024
    assert isolation.run_isolated(os.getpid) != os.getpid()


def test_the_childs_exception_arrives_as_the_same_class_with_its_traceback():
    with pytest.raises(ValueError, match="nope") as caught:
        isolation.run_isolated(int, "nope")
    assert "Traceback" in "".join(getattr(caught.value, "__notes__", []))


def test_a_child_that_dies_is_a_retryable_failure_not_a_crash_of_the_worker():
    with pytest.raises(isolation.IsolatedJobError, match="137"):
        isolation.run_isolated(os._exit, 137)


def test_a_child_over_the_timeout_is_killed():
    started = time.monotonic()
    with pytest.raises(isolation.IsolatedJobError, match="exceeded"):
        isolation.run_isolated(time.sleep, 60, timeout_s=0.5)
    assert time.monotonic() - started < 30


def test_unreadable_image_still_arrives_as_unreadable_through_the_child():
    isolation.configure(True, 120)
    with pytest.raises(media_image.UnreadableImageError):
        media_image.render_isolated(
            b"\x89PNG\r\n\x1a\nnot really", [derivatives.PROFILES_BY_NAME["img.avif.w320"]]
        )


def test_isolated_renditions_equal_the_in_process_ones():
    import pyvips

    img = pyvips.Image.xyz(500, 300)
    data = (
        (img[0] * 255 / 500).cast("uchar").bandjoin([img[1] * 255 / 300, img[0]]).pngsave_buffer()
    )
    wanted = [derivatives.PROFILES_BY_NAME[n] for n in ("img.webp.w320", "img.avif.w320")]
    direct = media_image.render(data, wanted)
    isolation.configure(True, 120)
    child = media_image.render_isolated(data, wanted)
    assert [(p.name, e, w, h) for p, e, w, h, _ in child] == [
        (p.name, e, w, h) for p, e, w, h, _ in direct
    ]


def test_isolation_is_off_unless_configured_and_the_setting_turns_it_off(monkeypatch):
    assert isolation.enabled() is False
    calls = []
    monkeypatch.setattr(media_image, "render", lambda d, w: calls.append("direct") or [])
    monkeypatch.setattr(isolation, "run_isolated", lambda *a, **k: calls.append("child") or [])
    media_image.render_isolated(b"", [])
    isolation.configure(True)
    media_image.render_isolated(b"", [])
    assert calls == ["direct", "child"]


def test_memory_settings_have_prudent_defaults_and_read_the_environment(monkeypatch):
    for var in ("ISOLATE_RENDERS", "ISOLATED_JOB_TIMEOUT_S", "VIPS_CONCURRENCY"):
        monkeypatch.delenv(var, raising=False)
    s = Settings(_env_file=None)
    assert (s.isolate_renders, s.isolated_job_timeout_s, s.vips_concurrency) == (True, 600, 2)
    monkeypatch.setenv("ISOLATE_RENDERS", "false")
    monkeypatch.setenv("VIPS_CONCURRENCY", "1")
    monkeypatch.setenv("ISOLATED_JOB_TIMEOUT_S", "60")
    s = Settings(_env_file=None)
    assert (s.isolate_renders, s.isolated_job_timeout_s, s.vips_concurrency) == (False, 60, 1)
    monkeypatch.setenv("VIPS_CONCURRENCY", "0")
    with pytest.raises(ValueError):
        Settings(_env_file=None)
    monkeypatch.setenv("VIPS_CONCURRENCY", "2")
    monkeypatch.setenv("ISOLATED_JOB_TIMEOUT_S", "900")  # as long as STALE_AFTER_S: refused
    with pytest.raises(ValueError, match="STALE_AFTER_S"):
        Settings(_env_file=None)


def test_a_slow_paid_call_is_not_taken_for_a_dead_worker(monkeypatch):
    for var in ("ISOLATED_JOB_TIMEOUT_S", "STALE_AFTER_S"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("ISOLATED_JOB_TIMEOUT_S", "60")
    monkeypatch.setenv("STALE_AFTER_S", "400")  # below twice the longest provider call (300 s)
    with pytest.raises(ValueError, match="STALE_AFTER_S must be at least 600"):
        Settings(_env_file=None)


def test_payloads_larger_than_a_pipe_go_both_ways():
    big = bytes(8_000_000)
    assert isolation.run_isolated(len, big) == 8_000_000
    assert len(isolation.run_isolated(bytes, 8_000_000)) == 8_000_000


def test_an_unpicklable_result_is_a_clear_error():
    with pytest.raises(RuntimeError, match="unpicklable"):
        isolation.run_isolated(threading.Lock)
