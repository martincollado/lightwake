# SPDX-License-Identifier: AGPL-3.0-or-later
"""`measure_voice_take` (ADR-029): speech window, noise floor, clipping; asset bytes untouched."""

import array
import hashlib
import io
import math
import random
import shutil
import wave

import pytest
from sqlalchemy import select

from lightwake_domain import exchange
from lightwake_domain.enums import AssetKind
from lightwake_domain.persistence.models import Asset, Job, VoiceBlock, VoiceCue, VoiceTake
from lightwake_domain.services import jobs, media
from lightwake_worker.handlers import HANDLERS
from lightwake_worker.runner import process_one

pytestmark = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg is not installed")

RATE = 48000


def _wav(*, clip: bool = False, beeps: bool = False) -> bytes:
    """4 s of noise at -70 dBFS RMS, 3 s of 440 Hz at -12 dBFS peak, 2 s of the same noise."""
    rnd = random.Random(7)
    sigma = 10 ** (-70 / 20)
    amp = 10 ** (-12 / 20)

    def noise(seconds: float) -> list[float]:
        return [rnd.gauss(0, sigma) for _ in range(int(seconds * RATE))]

    tone = [amp * math.sin(2 * math.pi * 440 * i / RATE) for i in range(3 * RATE)]
    x = noise(4) + tone + noise(2)
    if beeps:  # the count-in bleeding from the speakers: 3 × 150 ms of 1 kHz at -6 dBFS
        for at in (1, 2, 3):
            for i in range(int(0.15 * RATE)):
                x[at * RATE + i] += 0.5 * math.sin(2 * math.pi * 1000 * i / RATE)
    if clip:
        x[5 * RATE] = 1.0
    pcm = array.array("i", (min(int(v * 2**31), 2**31 - 1) for v in x))
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(4)
        w.setframerate(RATE)
        w.writeframes(pcm.tobytes())
    return buf.getvalue()


async def _setup(scope, owner, example_v0, storage, data: bytes):
    async with scope(owner) as s:
        project = await exchange.import_v0(s, owner, example_v0)
        asset = await media.store_asset(
            s, owner, storage, data, kind=AssetKind.VOICE, mime="audio/wav", project=project
        )
        block = VoiceBlock(workspace_id=owner.workspace_id, project_id=project.id, order=900)
        s.add(block)
        await s.flush()
        cue = VoiceCue(
            workspace_id=owner.workspace_id, block_id=block.id, order=1, text_start=0, text_end=0
        )
        s.add(cue)
        await s.flush()
        take = VoiceTake(
            workspace_id=owner.workspace_id, block_id=block.id, cue_id=cue.id, take_number=1,
            voice="Martin", asset_id=asset.id, duration_s=9, source="recorded",
            capture={"preroll_s": 4.5},
        )  # fmt: skip
        s.add(take)
        await s.flush()
        await jobs.enqueue(s, owner, "measure_voice_take", {"take_id": str(take.id)})
        return take.id, asset.id, asset.key


async def _drain(owner_factory, app_factory, storage, make_http):
    async with make_http(lambda r: None) as http:
        while await process_one(owner_factory, app_factory, storage, http, HANDLERS):
            pass


async def _read(scope, owner, take_id):
    async with scope(owner) as s:
        take = await s.get(VoiceTake, take_id)
        return take.speech_start_s, take.speech_end_s, take.duration_s, dict(take.measurements)


@pytest.mark.parametrize("clip", [False, True])
async def test_measures_window_noise_and_clipping(
    clip, scope, owner, example_v0, owner_factory, app_factory, storage, make_http
):
    data = _wav(clip=clip)
    take_id, asset_id, key = await _setup(scope, owner, example_v0, storage, data)
    await _drain(owner_factory, app_factory, storage, make_http)
    async with scope(owner) as s:
        job = (await s.execute(select(Job).where(Job.kind == "measure_voice_take"))).scalar_one()
        assert job.status == "done", job.error
    start, end, duration, m = await _read(scope, owner, take_id)
    assert abs(float(start) - 4.0) < 0.03 and abs(float(end) - 7.0) < 0.03
    assert abs(float(duration) - (float(end) - float(start))) < 0.0011
    assert abs(m["noise_floor_dbfs"] + 70) <= 4
    assert (m["clipped_samples"] >= 1) is clip
    assert m["peak_dbfs"] == pytest.approx(0.0 if clip else -12.0, abs=0.3)
    assert m["lufs"] is not None and m["true_peak_dbfs"] is not None and m["measured_at"]
    assert m["speech_start_s"] == pytest.approx(float(start))
    # the original is never touched; a missing duration is filled (metadata only)
    assert hashlib.sha256(await storage.get(key)).hexdigest() == hashlib.sha256(data).hexdigest()
    async with scope(owner) as s:
        asset = await s.get(Asset, asset_id)
        assert asset.sha256 == hashlib.sha256(data).hexdigest()
        assert abs(float(asset.duration_s) - 9.0) < 0.01


async def test_running_twice_gives_the_same_result(
    scope, owner, example_v0, owner_factory, app_factory, storage, make_http
):
    take_id, *_ = await _setup(scope, owner, example_v0, storage, _wav())
    await _drain(owner_factory, app_factory, storage, make_http)
    first = await _read(scope, owner, take_id)
    async with scope(owner) as s:
        await jobs.enqueue(s, owner, "measure_voice_take", {"take_id": str(take_id)})
    await _drain(owner_factory, app_factory, storage, make_http)
    second = await _read(scope, owner, take_id)
    drop = lambda m: {k: v for k, v in m.items() if k != "measured_at"}  # noqa: E731
    assert first[:3] == second[:3] and drop(first[3]) == drop(second[3])


async def test_missing_take_or_asset_ends_cleanly(
    scope, owner, example_v0, owner_factory, app_factory, storage, make_http
):
    take_id, asset_id, _ = await _setup(scope, owner, example_v0, storage, _wav())
    async with scope(owner) as s:
        take = await s.get(VoiceTake, take_id)
        take.asset_id = None
        await jobs.enqueue(
            s, owner, "measure_voice_take", {"take_id": "00000000-0000-0000-0000-000000000000"}
        )
    await _drain(owner_factory, app_factory, storage, make_http)
    async with scope(owner) as s:
        rows = (await s.execute(select(Job).where(Job.kind == "measure_voice_take"))).scalars()
        statuses = [(j.status, j.result) for j in rows]
        assert all(st == "done" and "skipped" in r for st, r in statuses), statuses
        assert (await s.get(VoiceTake, take_id)).measurements is None


async def test_the_count_in_beeps_are_not_the_voice(
    scope, owner, example_v0, owner_factory, app_factory, storage, make_http
):
    """The beeps bleed into the pre-roll: the voice window starts at the voice, not at the first
    beep, and the room's floor is the quiet between them (so the trim leaves the beeps out)."""
    take_id, _, _ = await _setup(scope, owner, example_v0, storage, _wav(beeps=True))
    await _drain(owner_factory, app_factory, storage, make_http)
    start, end, _, m = await _read(scope, owner, take_id)
    assert abs(float(start) - 4.0) < 0.03 and abs(float(end) - 7.0) < 0.03
    assert abs(m["noise_floor_dbfs"] + 70) <= 4
