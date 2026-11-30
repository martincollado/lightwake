# SPDX-License-Identifier: AGPL-3.0-or-later
"""Audit regressions: ffmpeg option injection through local_path, token scoping, file names."""

import httpx
import pytest

from lightwake_local.client import RunnerClient
from lightwake_local.package import PackageManifest, _safe_filename, build_plan

from .test_package_runner import manifest_dict


def _manifest(shots):
    return manifest_dict(
        shots=shots, voice_blocks=[], cues=[], music_segments=[], spans=[], markers=[],
        stock_uses=[],
    )  # fmt: skip


def _plan_args(local_path: str) -> list[str]:
    m = _manifest([{"code": "1.1", "start_s": 0, "end_s": 6, "frame": {"local_path": local_path}}])
    plan = build_plan(PackageManifest.model_validate(m), "/tmp/wd")
    return [a for step in plan.steps for act in step.actions for a in getattr(act, "args", [])]


@pytest.mark.parametrize("evil", ["-f", "-i", "--help", "-filter_complex=x", "concat:a|b"])
def test_local_path_cannot_become_an_ffmpeg_option(evil):
    args = _plan_args(evil)
    i = args.index("-i")
    assert args[i + 1] != evil
    assert args[i + 1].startswith("/")  # absolute: never read as an option or a protocol


def test_absolute_local_paths_are_untouched():
    assert "/in/f11.png" in _plan_args("/in/f11.png")


def test_downloaded_assets_keep_their_extension():
    assert _safe_filename("foto.final.PNG") == "foto_final.PNG"
    assert _safe_filename("../../etc/pass.wd.mp3") == "pass_wd.mp3"
    assert _safe_filename("noext") == "noext"
    assert _safe_filename("") == "file"
    m = _manifest(
        [
            {
                "code": "1.1",
                "start_s": 0,
                "end_s": 6,
                "frame": {"url": "/media/a", "name": "frame one.png"},
            }
        ]
    )
    plan = build_plan(PackageManifest.model_validate(m), "/tmp/wd")
    dests = [act.dest for step in plan.steps for act in step.actions if hasattr(act, "dest")]
    assert dests and dests[0].endswith("-frame_one.png")


def _tokens_seen(base: str, url: str, tmp_path) -> list:
    seen = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req.headers.get("authorization"))
        return httpx.Response(200, content=b"x")

    with RunnerClient(base, "tok", transport=httpx.MockTransport(handler)) as c:
        c.download(url, tmp_path / "f.bin")
    return seen


@pytest.mark.parametrize(
    "url",
    [
        "https://api.test:8443/x",  # same host, other port
        "http://api.test/x",  # same host, downgraded scheme
        "https://api.test.evil.org/x",
        "//evil.org/x",
    ],
)
def test_token_only_goes_to_the_same_origin(url, tmp_path):
    assert _tokens_seen("https://api.test", url, tmp_path) == [None]


def test_token_goes_to_the_same_origin(tmp_path):
    assert _tokens_seen("https://api.test", "https://api.test:443/x", tmp_path) == ["Bearer tok"]
    assert _tokens_seen("https://api.test", "/media/x", tmp_path) == ["Bearer tok"]


def test_plain_http_is_refused_except_for_localhost():
    for ok in ("http://localhost:8100", "http://127.0.0.1:8100", "https://api.example.org"):
        RunnerClient(ok, "tok").close()
    with pytest.raises(ValueError):
        RunnerClient("http://api.example.org", "tok")
    with pytest.raises(ValueError):
        RunnerClient("ftp://api.example.org", "tok")
