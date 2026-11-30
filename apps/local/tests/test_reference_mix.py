# SPDX-License-Identifier: AGPL-3.0-or-later
"""The reference mix travels to the instance: dry run never uploads, `--execute` sends it with the
token, and a project the token's owner cannot see refuses it."""

from functools import partial
from pathlib import Path
import subprocess

import httpx
import pytest

from lightwake_domain.services import media
from lightwake_local import __main__ as cli
from lightwake_local.client import MAX_MIX_BYTES, RunnerClient
from lightwake_local.runner import Runner

from .test_package_runner import manifest_dict

MP3 = b"ID3\x04\x00\x00\x00\x00\x00\x00" + b"\x00" * 64


def _fake_ffmpeg(argv: list[str]) -> subprocess.CompletedProcess[str]:
    out = argv[-1]
    if out.endswith("reference.mp3"):
        Path(out).write_bytes(MP3)
    return subprocess.CompletedProcess([], 0, "", "  I:         -16.0 LUFS\n")


@pytest.fixture
def wired(monkeypatch, tmp_path):
    seen: list[httpx.Request] = []
    status = {"mix": 201}

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        if req.url.path.endswith("/mix"):
            return httpx.Response(status["mix"], json={"asset_id": "a1", "bytes": len(MP3)})
        if req.url.path == "/v1/runner/packages/pkg1":
            return httpx.Response(200, json=manifest_dict())
        return httpx.Response(200, json={})

    def client(_url):
        return RunnerClient(
            "http://localhost:8000", "rdj_tok", transport=httpx.MockTransport(handler)
        )

    monkeypatch.setattr(cli, "_client", client)
    monkeypatch.setattr(cli, "Runner", partial(Runner, run=_fake_ffmpeg, log=lambda _s: None))
    return seen, status, tmp_path


def _argv(tmp_path, *extra):
    return ["resolve", "9", "--package", "pkg1", "--workdir", str(tmp_path / "w"), *extra]


def test_dry_run_uploads_nothing(wired, capsys):
    seen, _, tmp_path = wired
    assert cli.main(_argv(tmp_path)) == 0
    assert not any(r.method == "PUT" for r in seen)
    assert not (tmp_path / "w" / "mix" / "reference.mp3").exists()


def test_execute_uploads_the_mix_with_the_token(wired, capsys):
    seen, _, tmp_path = wired
    assert cli.main(_argv(tmp_path, "--execute")) == 0
    puts = [r for r in seen if r.method == "PUT"]
    assert [r.url.path for r in puts] == [
        "/v1/runner/packages/pkg1/report",
        "/v1/runner/packages/pkg1/mix",
    ]
    mix = puts[1]
    assert mix.headers["authorization"] == "Bearer rdj_tok"
    assert mix.headers["content-type"].startswith("multipart/form-data")
    assert MP3 in mix.read()
    assert "reference mix uploaded" in capsys.readouterr().out


def test_no_report_means_nothing_goes_up(wired):
    seen, _, tmp_path = wired
    assert cli.main(_argv(tmp_path, "--execute", "--no-report")) == 0
    assert not any(r.method == "PUT" for r in seen)


def test_a_step_that_is_not_the_mix_does_not_upload_a_stale_file(wired):
    seen, _, tmp_path = wired
    assert cli.main(_argv(tmp_path, "--execute")) == 0
    seen.clear()
    assert (
        cli.main(
            ["resolve", "1", "--package", "pkg1", "--workdir", str(tmp_path / "w"), "--execute"]
        )
        == 0
    )
    assert not any(r.url.path.endswith("/mix") for r in seen)


def test_a_project_the_owner_cannot_see_refuses_the_mix(wired, capsys):
    _, status, tmp_path = wired
    status["mix"] = 404
    assert cli.main(_argv(tmp_path, "--execute")) == 2
    assert "reference mix was not" in capsys.readouterr().err


def test_the_client_refuses_a_mix_over_the_server_cap(tmp_path):
    big = tmp_path / "reference.mp3"
    with big.open("wb") as fh:
        fh.truncate(MAX_MIX_BYTES + 1)
    with (
        RunnerClient(
            "http://localhost:8000",
            "t",
            transport=httpx.MockTransport(lambda r: httpx.Response(200)),
        ) as c,
        pytest.raises(ValueError, match="accepts"),
    ):
        c.put_mix("pkg1", big)


def test_the_client_cap_is_the_servers_upload_cap():
    assert MAX_MIX_BYTES == media.MAX_UPLOAD
