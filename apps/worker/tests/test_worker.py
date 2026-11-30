# SPDX-License-Identifier: AGPL-3.0-or-later
from datetime import UTC, datetime, timedelta
import json
import shutil
import subprocess

import httpx
import pytest
from sqlalchemy import select

from lightwake_domain import exchange
from lightwake_domain.persistence.models import Asset, Export, Frame, Generation, Job
from lightwake_domain.services import jobs
from lightwake_domain.services.common import get_project, get_shot_by_code
from lightwake_worker.handlers import HANDLERS, generation
from lightwake_worker.runner import process_one

PNG = b"\x89PNG\r\n\x1a\n" + b"fakeimage" * 10


HOSTS = {"gemini": ["cdn.example.test"]}


@pytest.fixture(autouse=True)
def _public_dns(monkeypatch):
    """Tests never touch DNS: every name resolves to a public documentation-range address."""

    async def resolve(host, port):
        return ["93.184.216.34"]

    monkeypatch.setattr(generation, "_resolve", resolve)


async def _run_all(owner_factory, app_factory, storage, http):
    n = 0
    while await process_one(
        owner_factory, app_factory, storage, http, HANDLERS, download_hosts=HOSTS
    ):
        n += 1
        assert n < 20
    return n


async def _project(scope, owner, example_v0):
    async with scope(owner) as s:
        return (await exchange.import_v0(s, owner, example_v0)).slug


async def test_generate_guide_end_to_end(
    scope, owner, example_v0, owner_factory, app_factory, storage, make_http
):
    slug = await _project(scope, owner, example_v0)
    # an active frame for shot 1.1, bytes in storage
    key, sha = await storage.put(owner.workspace_id, PNG, ".png")
    async with scope(owner) as s:
        project = await get_project(s, owner, slug)
        shot = await get_shot_by_code(s, project, "1.1")
        asset = Asset(
            workspace_id=owner.workspace_id,
            project_id=project.id,
            kind="frame",
            key=key,
            sha256=sha,
            mime="image/png",
        )
        s.add(asset)
        await s.flush()
        s.add(
            Frame(
                workspace_id=owner.workspace_id,
                shot_id=shot.id,
                version=1,
                asset_id=asset.id,
                active=True,
            )
        )
        await jobs.enqueue(s, owner, "generate_guide", {"project": slug, "dates": ["2026-11-25"]})

    async with make_http(lambda r: httpx.Response(500)) as http:
        assert await _run_all(owner_factory, app_factory, storage, http) == 1

    async with scope(owner) as s:
        job = (await s.execute(select(Job))).scalar_one()
        export = (await s.execute(select(Export))).scalar_one()
        assert job.status == "done"
        assert export.kind == "guide_html" and export.status == "done"
        guide_asset = await s.get(Asset, export.asset_id)
        assert guide_asset is not None
        assert guide_asset.kind == "guide" and guide_asset.mime == "text/html"
    html = (await storage.get(guide_asset.key)).decode()
    assert "<script src" not in html
    assert "data:image/png;base64," in html  # the frame travels inside
    assert "<audio" not in html and 'id="mixBtn"' not in html  # no audio: nothing new


async def test_the_worker_runs_as_system_on_a_project_only_an_editor_is_on(
    scope, owner, example_v0, engines, owner_factory, app_factory, storage, make_http
):
    """ADR-038: the system actor is the workspace owner for visibility, so the job an editor queued
    on THEIR project (the only row of it) runs, though the worker is on no `project_members` row."""
    from sqlalchemy import func

    from lightwake_domain.persistence.models import ProjectMember
    from lightwake_domain.testing import add_member

    editor = await add_member(engines[0], owner.workspace_id, "u-editor", "editor", projects=[])
    async with scope(editor) as s:
        slug = (await exchange.import_v0(s, editor, example_v0)).slug
    async with scope(owner) as s:
        rows = (await s.execute(select(func.count()).select_from(ProjectMember))).scalar_one()
        assert rows == 1  # the editor, nobody else (the worker never has a row)
    async with scope(editor) as s:
        await jobs.enqueue(s, editor, "generate_guide", {"project": slug, "dates": ["2026-11-25"]})
    async with make_http(lambda r: httpx.Response(500)) as http:
        assert await _run_all(owner_factory, app_factory, storage, http) == 1
    async with scope(owner) as s:
        job = (await s.execute(select(Job))).scalar_one()
        assert job.status == "done", job.error


async def test_the_guide_embeds_the_small_rendition_when_it_exists(
    scope, owner, example_v0, owner_factory, app_factory, storage, make_http
):
    """ADR-028: with an img.avif.guide rendition the guide carries it, not the original."""
    from lightwake_domain import derivatives
    from lightwake_domain.services import derivatives as derivatives_svc

    slug = await _project(scope, owner, example_v0)
    key, sha = await storage.put(owner.workspace_id, PNG, ".png")
    small_key, small_sha = await storage.put(owner.workspace_id, b"AVIFSMALL", ".avif")
    async with scope(owner) as s:
        project = await get_project(s, owner, slug)
        shot = await get_shot_by_code(s, project, "1.1")
        original = Asset(
            workspace_id=owner.workspace_id, project_id=project.id, kind="frame", key=key,
            sha256=sha, mime="image/png",
        )  # fmt: skip
        small = Asset(
            workspace_id=owner.workspace_id, project_id=project.id, kind="frame", key=small_key,
            sha256=small_sha, mime="image/avif", origin="derived",
        )  # fmt: skip
        s.add_all([original, small])
        await s.flush()
        await derivatives_svc.record(
            s, owner, original, derivatives.PROFILES_BY_NAME["img.avif.guide"], small, {}
        )
        s.add(
            Frame(
                workspace_id=owner.workspace_id, shot_id=shot.id, version=1,
                asset_id=original.id, active=True,
            )
        )  # fmt: skip
        await jobs.enqueue(s, owner, "generate_guide", {"project": slug})
    async with make_http(lambda r: httpx.Response(500)) as http:
        await _run_all(owner_factory, app_factory, storage, http)
    async with scope(owner) as s:
        export = (await s.execute(select(Export))).scalar_one()
        html = (await storage.get((await s.get(Asset, export.asset_id)).key)).decode()
    assert "data:image/avif;base64," in html and "data:image/png;base64," not in html


async def test_export_project_json(
    scope, owner, example_v0, owner_factory, app_factory, storage, make_http
):
    slug = await _project(scope, owner, example_v0)
    async with scope(owner) as s:
        await jobs.enqueue(s, owner, "export_project_json", {"project": slug})
    async with make_http(lambda r: httpx.Response(500)) as http:
        await _run_all(owner_factory, app_factory, storage, http)
    async with scope(owner) as s:
        export = (await s.execute(select(Export))).scalar_one()
        assert export.kind == "project_json" and export.status == "done"
        asset = await s.get(Asset, export.asset_id)
        assert asset is not None
    doc = json.loads(await storage.get(asset.key))
    assert doc["project"]["slug"] == slug


async def test_failed_guide_marks_the_export_failed_after_the_last_attempt(
    scope, owner, example_v0, owner_factory, app_factory, storage, make_http
):
    slug = await _project(scope, owner, example_v0)
    async with scope(owner) as s:
        project = await get_project(s, owner, slug)
        export = Export(workspace_id=owner.workspace_id, project_id=project.id, kind="guide_html")
        s.add(export)
        await s.flush()
        job = await jobs.enqueue(
            s, owner, "generate_guide", {"project": "nope", "export_id": str(export.id)}
        )
        export_id, job_id = export.id, job.id
    now = datetime.now(UTC)
    async with make_http(lambda r: httpx.Response(500)) as http:
        for i in range(jobs.MAX_ATTEMPTS):
            now += timedelta(days=1 + i)
            assert await process_one(owner_factory, app_factory, storage, http, HANDLERS, now)
    async with scope(owner) as s:
        j = await s.get(Job, job_id)
        e = await s.get(Export, export_id)
        assert j is not None and e is not None
        assert (j.status, j.attempts) == ("failed", 5)
        assert e.status == "failed" and "not found" in (e.error or "")


async def _generation(scope, owner, slug, shot_code):
    async with scope(owner) as s:
        project = await get_project(s, owner, slug)
        gen = Generation(
            workspace_id=owner.workspace_id,
            project_id=project.id,
            provider="gemini",
            kind="image",
            target={"shot": shot_code},
            params={"prompt": "a cliff at dawn"},
            status="approved",
        )
        s.add(gen)
        await s.flush()
        return gen.id


async def test_download_generation_adds_frame_versions_only_first_active(
    scope, owner, example_v0, owner_factory, app_factory, storage, make_http
):
    slug = await _project(scope, owner, example_v0)
    gen_id = await _generation(scope, owner, slug, "1.1")
    requested: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requested.append(f"{request.url.scheme}://{request.headers['host']}{request.url.path}")
        return httpx.Response(200, content=PNG, headers={"content-type": "image/png"})

    for _ in range(2):
        async with scope(owner) as s:
            await jobs.enqueue(
                s,
                owner,
                "download_generation",
                {"generation_id": str(gen_id), "url": "https://cdn.example.test/a.png"},
            )
    async with make_http(handler) as http:
        await _run_all(owner_factory, app_factory, storage, http)
    assert requested == ["https://cdn.example.test/a.png"] * 2

    async with scope(owner) as s:
        frames = list((await s.execute(select(Frame).order_by(Frame.version))).scalars())
        assert [(f.version, f.active) for f in frames] == [(1, True), (2, False)]
        assets = list((await s.execute(select(Asset))).scalars())
        assert {a.generation_id for a in assets} == {gen_id}
        assert assets[0].kind == "frame" and assets[0].mime == "image/png"
        gen = await s.get(Generation, gen_id)
        assert gen is not None and gen.status == "completed"
    assert await storage.get(assets[0].key) == PNG


async def test_download_generation_rejects_files_over_50mb(
    scope, owner, example_v0, owner_factory, app_factory, storage, make_http
):
    slug = await _project(scope, owner, example_v0)
    gen_id = await _generation(scope, owner, slug, "1.1")
    async with scope(owner) as s:
        await jobs.enqueue(
            s,
            owner,
            "download_generation",
            {"generation_id": str(gen_id), "url": "https://cdn.example.test/huge.png"},
        )
    big = httpx.Response(
        200, content=b"x" * (50 * 1024 * 1024 + 1), headers={"content-type": "image/png"}
    )
    async with make_http(lambda r: big) as http:
        await process_one(owner_factory, app_factory, storage, http, HANDLERS, download_hosts=HOSTS)
    async with scope(owner) as s:
        job = (await s.execute(select(Job))).scalar_one()
        assert job.status == "pending" and job.attempts == 1  # retried later
        assert "too large" in (job.error or "")
        assert (await s.execute(select(Asset))).first() is None


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg is not installed")
async def test_measure_audio_reads_duration_and_loudness(
    scope, owner, owner_factory, app_factory, storage, make_http, tmp_path
):
    wav = tmp_path / "tone.wav"
    subprocess.run(  # noqa: ASYNC221
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=2", str(wav)],
        check=True,
    )
    data = wav.read_bytes()
    key, sha = await storage.put(owner.workspace_id, data, ".wav")
    async with scope(owner) as s:
        asset = Asset(
            workspace_id=owner.workspace_id, kind="voice", key=key, sha256=sha, mime="audio/wav"
        )
        s.add(asset)
        await s.flush()
        asset_id = asset.id
        await jobs.enqueue(s, owner, "measure_audio", {"asset_id": str(asset_id)})
    async with make_http(lambda r: httpx.Response(500)) as http:
        await _run_all(owner_factory, app_factory, storage, http)
    async with scope(owner) as s:
        row = await s.get(Asset, asset_id)
        assert row is not None
        assert row.duration_s is not None and abs(float(row.duration_s) - 2.0) < 0.05
        assert row.lufs is not None and -30 < float(row.lufs) < -10


async def test_unknown_job_kind_fails_without_crashing_the_loop(
    scope, owner, owner_factory, app_factory, storage, make_http
):
    async with scope(owner) as s:
        await jobs.enqueue(s, owner, "does_not_exist")
    async with make_http(lambda r: httpx.Response(500)) as http:
        assert await process_one(owner_factory, app_factory, storage, http, HANDLERS)
    async with scope(owner) as s:
        job = (await s.execute(select(Job))).scalar_one()
        assert job.status == "pending" and "no handler" in (job.error or "")


async def test_download_generation_registers_music_as_a_new_inactive_piece(
    scope, owner, example_v0, owner_factory, app_factory, storage, make_http
):
    from lightwake_domain.persistence.models import MusicPiece, MusicSegment

    slug = await _project(scope, owner, example_v0)
    async with scope(owner) as s:
        project = await get_project(s, owner, slug)
        gen = Generation(
            workspace_id=owner.workspace_id,
            project_id=project.id,
            provider="gemini",
            model="lyria-002",
            kind="music",
            target={"name": "Theme"},
            params={"prompt": "strings"},
            external_ids={"duration_s": 12.5},
            status="approved",
        )
        s.add(gen)
        await s.flush()
        gen_id = gen.id
        for _ in range(2):
            await jobs.enqueue(
                s,
                owner,
                "download_generation",
                {"generation_id": str(gen_id), "url": "https://cdn.example.test/m.mp3"},
            )

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"ID3music", headers={"content-type": "audio/mpeg"})

    async with make_http(handler) as http:
        await _run_all(owner_factory, app_factory, storage, http)
    async with scope(owner) as s:
        pieces = list(
            (await s.execute(select(MusicPiece).order_by(MusicPiece.created_at))).scalars()
        )
        assert [(p.name, p.active) for p in pieces] == [("Theme", True), ("Theme (2)", False)]
        assets = list((await s.execute(select(Asset))).scalars())
        assert {a.kind for a in assets} == {"music"} and {p.asset_id for p in pieces} <= {
            a.id for a in assets
        }
        segs = list((await s.execute(select(MusicSegment))).scalars())
        assert len(segs) == 2 and all(float(x.source_end_s) == 12.5 for x in segs)
