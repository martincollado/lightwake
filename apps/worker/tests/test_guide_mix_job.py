# SPDX-License-Identifier: AGPL-3.0-or-later
"""generate_guide embeds the reference mix, caches it by its inputs and degrades without sound."""

import array
from decimal import Decimal
import itertools
import shutil
import subprocess
import uuid

import httpx
import pytest
from sqlalchemy import select

from lightwake_domain import exchange
from lightwake_domain.persistence.models import Asset, Job, MusicSegment
from lightwake_domain.services import audio as audio_svc
from lightwake_domain.services import jobs
from lightwake_domain.services.audio import MusicPieceIn, MusicSegmentIn, VoiceTakeIn
from lightwake_domain.services.common import get_project
from lightwake_worker.handlers import HANDLERS
from lightwake_worker.runner import process_one

pytestmark = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg is not installed")


def _tone(freq: int, seconds: float) -> bytes:
    return subprocess.run(
        [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"sine=frequency={freq}:duration={seconds}:sample_rate=48000",
            "-c:a",
            "pcm_s16le",
            "-f",
            "wav",
            "-",
        ],
        capture_output=True,
        check=True,
    ).stdout


async def _asset(s, owner, storage, project, kind, data):
    key, sha = await storage.put(owner.workspace_id, data, ".wav")
    asset = Asset(
        workspace_id=owner.workspace_id,
        project_id=project.id,
        kind=kind,
        key=key,
        sha256=sha,
        mime="audio/wav",
        bytes=len(data),
        duration_s=Decimal(2),
    )
    s.add(asset)
    await s.flush()
    return asset


async def _guide(owner_factory, app_factory, storage, make_http, scope, owner, slug):
    async with scope(owner) as s:
        await jobs.enqueue(s, owner, "generate_guide", {"project": slug})
    async with make_http(lambda r: httpx.Response(500)) as http:
        assert await process_one(owner_factory, app_factory, storage, http, HANDLERS)
    async with scope(owner) as s:
        job = (await s.execute(select(Job).order_by(Job.created_at.desc()).limit(1))).scalar_one()
        assert job.status == "done", job.error
        guide_asset = await s.get(Asset, uuid.UUID(job.result["asset_id"]))
        return (await storage.get(guide_asset.key)).decode(), job.result["mix"]


async def _mixes(scope, owner):
    async with scope(owner) as s:
        return list((await s.execute(select(Asset).where(Asset.kind == "guide_mix"))).scalars())


async def test_the_guide_embeds_the_mix_and_rebuilds_it_only_when_inputs_change(
    scope, owner, example_v0, owner_factory, app_factory, storage, make_http
):
    async with scope(owner) as s:
        slug = (await exchange.import_v0(s, owner, example_v0)).slug
        project = await get_project(s, owner, slug)
        voice = await _asset(s, owner, storage, project, "voice", _tone(1000, 2.0))
        music = await _asset(s, owner, storage, project, "music", _tone(300, 30.0))
        await audio_svc.add_voice_take(
            s, owner, slug, "V1", VoiceTakeIn(asset_id=voice.id, voice="Narrator", duration_s=2)
        )
        await audio_svc.upsert_music(
            s,
            owner,
            slug,
            [
                MusicPieceIn(
                    name="Tema",
                    asset_id=music.id,
                    segments=[
                        MusicSegmentIn(
                            source_start_s=Decimal(0), source_end_s=Decimal(20), start_s=Decimal(0)
                        )
                    ],
                )
            ],
        )

    html, status = await _guide(owner_factory, app_factory, storage, make_http, scope, owner, slug)
    assert status == "rendered"
    assert "data:audio/mp4;base64," in html and 'id="mixBtn"' in html
    assert "<script src" not in html and "<link" not in html
    mixes = await _mixes(scope, owner)
    assert len(mixes) == 1
    assert mixes[0].origin == "derived" and mixes[0].bytes < 4_000_000
    assert mixes[0].exif["guide_mix"]["bitrate_k"] == 64

    # the voice starts, in the encoded file, within one frame of where the app places it
    async with scope(owner) as s:
        placed = (await audio_svc.timeline(s, owner, slug))["voice"][0]["clips"][0]["file_start_s"]
    raw = subprocess.run(  # noqa: ASYNC221
        [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            "pipe:0",
            "-f",
            "s16le",
            "-ac",
            "1",
            "-ar",
            "8000",
            "-",
        ],
        input=await storage.get(mixes[0].key),
        capture_output=True,
        check=True,
    ).stdout
    pcm = array.array("h")
    pcm.frombytes(raw)

    # the music (300 Hz, from 0 s) is under it: find the 1 kHz burst by its zero-crossing rate
    def crossings(a: int) -> int:
        w = pcm[a : a + 400]
        return sum(1 for x, y in itertools.pairwise(w) if (x < 0) != (y < 0))

    first = next(i for i in range(0, len(pcm) - 400, 40) if crossings(i) > 90)  # 300 Hz ~ 30
    assert abs(first / 8000 - placed) <= 0.1  # 1/25 plus the 50 ms detection window

    html2, status2 = await _guide(
        owner_factory, app_factory, storage, make_http, scope, owner, slug
    )
    assert status2 == "cached" and len(await _mixes(scope, owner)) == 1
    assert html2.count("data:audio/mp4;base64,") == 1

    async with scope(owner) as s:  # a changed gain: a new mix
        seg = (await s.execute(select(MusicSegment))).scalars().one()
        seg.gain_db = Decimal(-4)
    _, status3 = await _guide(owner_factory, app_factory, storage, make_http, scope, owner, slug)
    assert status3 == "rendered" and len(await _mixes(scope, owner)) == 2
