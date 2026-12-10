# SPDX-License-Identifier: AGPL-3.0-or-later
"""E15 audio over the API, on its own database (`lightwake_test_api_audio`).

The shared `client` fixture builds the schema in `conftest.OWNER/APP`; a module fixture points
those at this file's database first, so it never drops tables other test modules are using.
"""

from decimal import Decimal
import json
from pathlib import Path

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from lightwake_domain.persistence.models import (
    Asset,
    Marker,
    MixSpan,
    MusicPiece,
    Project,
    SoundCue,
    VoiceBlock,
    VoiceTake,
)

from . import conftest

DB = "audio"  # lightwake_test_api_audio, see lightwake_domain.testing
EXAMPLE = json.loads(
    (Path(__file__).resolve().parents[3] / "fixtures/example/planos.json").read_text("utf-8")
)


@pytest.fixture(scope="module")
def _audio_db():
    owner, app = conftest.OWNER, conftest.APP
    # TEST_* env vars win (CI and isolated runs), like every other module.
    conftest.OWNER, conftest.APP = conftest.database_urls("api", DB)
    yield
    conftest.OWNER, conftest.APP = owner, app


@pytest.fixture(scope="module")
async def client(_audio_db, client):
    return client


@pytest.fixture(scope="module")
async def editor(_audio_db, make_member):
    return await make_member("editor")


@pytest.fixture(scope="module")
async def viewer(_audio_db, make_member):
    return await make_member("viewer")


@pytest.fixture(scope="module")
async def seeded(client):
    """The example project with takes, a cue, a music piece, a silence and a marker."""
    r = await client.post("/v1/import/v0", json=EXAMPLE)
    assert r.status_code == 201, r.text
    slug = r.json()["slug"]
    engine = create_async_engine(conftest.OWNER)
    async with AsyncSession(engine) as s, s.begin():
        project = (await s.execute(select(Project).where(Project.slug == slug))).scalar_one()
        ws, pid = project.workspace_id, project.id
        blocks = {
            b.order: b
            for b in (
                await s.execute(select(VoiceBlock).where(VoiceBlock.project_id == pid))
            ).scalars()
        }
        take_a = VoiceTake(
            workspace_id=ws,
            block_id=blocks[1].id,
            voice="Narrator",
            duration_s=Decimal(9),
            active=True,
        )
        take_b = VoiceTake(
            workspace_id=ws,
            block_id=blocks[1].id,
            voice="Pedro",
            duration_s=Decimal(8),
            active=False,
        )
        asset = Asset(workspace_id=ws, project_id=pid, kind="sfx", key="a.wav", lufs=Decimal(-40))
        s.add_all([take_a, take_b, asset])
        await s.flush()
        cue = SoundCue(
            workspace_id=ws,
            project_id=pid,
            kind="ambience",
            name="amb-puerto",
            asset_id=asset.id,
            start_s=Decimal(0),
            end_s=Decimal(55),
        )
        s.add_all(
            [
                cue,
                MusicPiece(workspace_id=ws, project_id=pid, name="Tema", active=True),
                MixSpan(
                    workspace_id=ws,
                    project_id=pid,
                    kind="silence",
                    start_s=Decimal(100),
                    end_s=Decimal(110),
                ),
                Marker(
                    workspace_id=ws, project_id=pid, time_s=Decimal(55), kind="part", name="Parte 2"
                ),
            ]
        )
        await s.flush()
        ids = {"slug": slug, "take_b": str(take_b.id), "cue": str(cue.id)}
        ids["project"] = str(pid)
    await engine.dispose()
    return ids


async def test_get_timeline(client, seeded):
    r = await client.get(f"/v1/projects/{seeded['slug']}/audio")
    assert r.status_code == 200, r.text
    view = r.json()
    assert view["lanes"] == ["voice", "real_sound", "ambience_1", "music", "ambience_2"]
    assert [s["code"] for s in view["shots"]] == ["1.1", "1.2", "1.3", "2.1", "2.2"]
    assert view["voice"][0]["placed"] == {"start_s": 15.0, "end_s": 24.0}
    assert view["cues"][0]["gain_db"] == 4.0
    assert [m["name"] for m in view["markers"]] == ["Parte 2"]
    assert view["spans"][0]["kind"] == "silence"
    assert view["mix_report"] is None


async def test_active_take_cue_and_segment_edits(client, seeded, editor, viewer):
    base = f"/v1/projects/{seeded['slug']}/audio"
    r = await client.put(
        f"{base}/blocks/V1/active-take", json={"take_id": seeded["take_b"]}, headers=editor
    )
    assert r.status_code == 200, r.text
    v1 = r.json()["voice"][0]
    assert v1["active_take_id"] == seeded["take_b"]
    # 12 + (18 - 8) / 3
    assert v1["placed"]["start_s"] == pytest.approx(15.333, abs=1e-3)

    r = await client.patch(
        f"{base}/cues/{seeded['cue']}",
        json={"target_lufs": -30, "max_gain_db": 3, "fade_in_s": 2, "fade_out_s": 4},
        headers=editor,
    )
    cue = r.json()["cues"][0]
    assert (cue["target_lufs"], cue["fade_in_s"], cue["fade_out_s"]) == (-30.0, 2.0, 4.0)
    assert (cue["gain_db"], cue["gain_capped"]) == (3.0, True)
    bad = await client.patch(f"{base}/cues/{seeded['cue']}", json={"fade_in_s": 99}, headers=editor)
    assert bad.status_code == 422 and bad.headers["content-type"].startswith(
        "application/problem+json"
    )

    r = await client.post(
        f"{base}/segments",
        json={"source_start_s": 10, "source_end_s": 40, "start_s": 5, "fade_in_s": 2},
        headers=editor,
    )
    assert r.status_code == 201, r.text
    seg = r.json()["music"]["segments"][0]
    assert seg["end_s"] == 35.0
    r = await client.patch(f"{base}/segments/{seg['id']}", json={"gain_db": -3}, headers=editor)
    assert r.json()["music"]["segments"][0]["gain_db"] == -3.0
    r = await client.delete(f"{base}/segments/{seg['id']}", headers=editor)
    assert r.status_code == 200 and r.json()["music"]["segments"] == []

    # audited
    engine = create_async_engine(conftest.OWNER)
    async with engine.begin() as conn:
        actions = {row[0] for row in await conn.execute(text("SELECT action FROM audit_log"))}
    await engine.dispose()
    assert {
        "audio.take_activated",
        "audio.cue_updated",
        "audio.segment_added",
        "audio.segment_updated",
        "audio.segment_deleted",
    } <= actions

    # a viewer reads but cannot edit
    assert (await client.get(base, headers=viewer)).status_code == 200
    r = await client.patch(f"{base}/cues/{seeded['cue']}", json={"note": "x"}, headers=viewer)
    assert r.status_code == 403
    r = await client.delete(f"{base}/segments/{seg['id']}", headers=viewer)
    assert r.status_code == 403


async def test_unknown_ids_and_photo_projects(client, seeded):
    base = f"/v1/projects/{seeded['slug']}/audio"
    zero = "00000000-0000-0000-0000-000000000000"
    assert (await client.patch(f"{base}/cues/{zero}", json={"note": "x"})).status_code == 404
    assert (await client.delete(f"{base}/segments/{zero}")).status_code == 404
    assert (
        await client.put(f"{base}/blocks/V1/active-take", json={"take_id": zero})
    ).status_code == 404
    photo = (await client.post("/v1/projects", json={"title": "Fotos", "kind": "photo"})).json()
    r = await client.get(f"/v1/projects/{photo['slug']}/audio")
    assert r.status_code == 422
    assert (await client.get("/v1/projects/nope/audio")).status_code == 404


async def test_uploaded_audio_becomes_takes_music_and_cues(client):
    slug = (await client.post("/v1/import/v0", json=EXAMPLE)).json()["slug"]
    base = f"/v1/projects/{slug}/audio"

    async def upload(kind: str, name: str, mime: str = "audio/mpeg") -> str:
        r = await client.post(
            f"/v1/projects/{slug}/assets",
            files={"file": (name, b"ID3" + name.encode() * 8, mime)},
            data={"kind": kind},
        )
        assert r.status_code == 201, r.text
        return r.json()["id"]

    first = await client.post(
        f"{base}/blocks/V1/takes",
        json={"asset_id": await upload("voice", "v1.mp3"), "voice": "Narrator", "duration_s": 9},
    )
    assert first.status_code == 201, first.text
    alt = await client.post(
        f"{base}/blocks/V1/takes",
        json={"asset_id": await upload("voice", "v1b.mp3"), "voice": "Pedro", "duration_s": 8},
    )
    takes = alt.json()["voice"][0]["takes"]
    assert [t["voice"] for t in takes if t["active"]] == ["Narrator"] and len(takes) == 2

    music = await client.put(
        f"{base}/music",
        json=[{"name": "Arreglo", "asset_id": await upload("music", "m.wav", "audio/wav")}],
    )
    assert music.status_code == 200, music.text
    assert music.json()["pieces"][0]["name"] == "Arreglo"

    cue = await client.post(
        f"/v1/projects/{slug}/cues",
        json=[
            {
                "kind": "effect",
                "name": "agua",
                "start_s": 2,
                "end_s": 5,
                "anchor_shot": "1.1",
                "asset_id": await upload("sfx", "agua.mp3"),
            }
        ],
    )
    assert cue.status_code == 201, cue.text
    view = (await client.get(base)).json()
    assert any(c["name"] == "agua" and c["has_asset"] for c in view["cues"])

    wrong = await client.post(
        f"{base}/blocks/V2/takes",
        json={"asset_id": await upload("sfx", "x.mp3"), "voice": "X", "duration_s": 1},
    )
    assert wrong.status_code == 422


async def test_listen_serves_the_normalised_rendition(client):
    """ADR-028: ?listen=aac answers the listening rendition; without it, the original."""
    import uuid

    from sqlalchemy import update

    from lightwake_domain.persistence.models import AssetDerivative

    slug = (await client.post("/v1/import/v0", json=EXAMPLE)).json()["slug"]

    async def upload(name: str, mime: str) -> str:
        r = await client.post(
            f"/v1/projects/{slug}/assets",
            files={"file": (name, b"\x00\x00\x00\x18ftypM4A " + name.encode() * 8, mime)},
            data={"kind": "voice"},
        )
        assert r.status_code == 201, r.text
        return r.json()["id"]

    original = await upload("take.wav", "audio/wav")
    rendition = await upload("take.m4a", "audio/mp4")
    engine = create_async_engine(conftest.OWNER)
    async with AsyncSession(engine) as s, s.begin():
        ws = (await s.get(Asset, uuid.UUID(original))).workspace_id
        await s.execute(
            update(Asset).where(Asset.id == uuid.UUID(rendition)).values(origin="derived")
        )
        s.add(
            AssetDerivative(
                workspace_id=ws,
                original_asset_id=uuid.UUID(original),
                profile="aud.voice.aac",
                profile_version=1,
                asset_id=uuid.UUID(rendition),
                metrics={"lufs_out": -16.1},
            )
        )
    await engine.dispose()
    heard = await client.get(f"/v1/assets/{original}?listen=aac")
    assert heard.status_code == 200 and heard.headers["content-type"] == "audio/mp4"
    plain = await client.get(f"/v1/assets/{original}")
    assert plain.headers["content-type"] == "audio/wav"
    missing = await client.get(f"/v1/assets/{original}?listen=opus")
    assert missing.headers["content-type"] == "audio/wav"  # no opus yet: the original
    assert (await client.get(f"/v1/assets/{original}?listen=mp3")).status_code == 422


async def test_timeline_shots_carry_the_active_frame_for_the_monitor(client, seeded):
    slug = seeded["slug"]
    up = await client.post(
        f"/v1/projects/{slug}/assets",
        files={"file": ("f.png", b"\x89PNG\r\n\x1a\n" + b"7" * 16, "image/png")},
        data={"kind": "frame"},
    )
    assert up.status_code == 201, up.text
    asset = up.json()["id"]
    r = await client.post(f"/v1/projects/{slug}/shots/1.1/frames", json={"asset_id": asset})
    assert r.status_code in (200, 201), r.text
    shots = (await client.get(f"/v1/projects/{slug}/audio")).json()["shots"]
    by_code = {s["code"]: s for s in shots}
    assert by_code["1.1"]["frame_asset_id"] == asset
    assert by_code["1.2"]["frame_asset_id"] is None
    assert all("place" in s for s in shots)
