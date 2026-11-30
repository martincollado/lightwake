# SPDX-License-Identifier: AGPL-3.0-or-later
"""E15 audio maths and timeline view, on the invented example project (`fixtures/example`)."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
import uuid

import pytest
from sqlalchemy import select

from lightwake_domain import audio, exchange
from lightwake_domain.enums import Role
from lightwake_domain.errors import ForbiddenError, NotFoundError, ValidationError
from lightwake_domain.persistence.models import (
    Asset,
    ChecklistItem,
    Marker,
    MixSpan,
    MusicPiece,
    SoundCue,
    VoiceBlock,
    VoiceTake,
)
from lightwake_domain.schemas import ProjectIn
from lightwake_domain.services import audio as svc
from lightwake_domain.services import projects as projects_svc
from lightwake_domain.testing import grant_project

# ── Pure functions ────────────────────────────────────────────────────────────────────────


def test_hole_and_place_voice():
    assert audio.hole(
        [(Decimal(5), Decimal(8)), (Decimal(8), Decimal(12)), (Decimal(3), Decimal(4))]
    ) == (Decimal(3), Decimal(12))
    with pytest.raises(ValueError):
        audio.hole([])
    # hole 10..20 (10 s), voice 4 s -> 10 + 6/3
    assert audio.place_voice(Decimal(10), Decimal(20), Decimal(4), None) == Decimal(12)
    # voice longer than the hole: never before the hole start
    assert audio.place_voice(Decimal(10), Decimal(20), Decimal(14), None) == Decimal(10)
    # J-cut: enters `lead` before the hole, whatever the slack
    assert audio.place_voice(Decimal(10), Decimal(20), Decimal(4), Decimal(4)) == Decimal(6)
    assert audio.place_voice(Decimal(10), Decimal(20), Decimal(4), Decimal(0)) == Decimal(
        12
    )  # zero lead is no J-cut


def test_cosine_ramp_and_envelope():
    assert audio.cosine_ramp(5, 5, 8, 2, 3) == 1.0
    assert audio.cosine_ramp(4, 5, 8, 2, 3) == pytest.approx(0.5)
    assert audio.cosine_ramp(2.9, 5, 8, 2, 3) == 0.0
    env = audio.Envelope(
        voices=(audio.DuckVoice(10, 14, -11), audio.DuckVoice(11, 12, -16)),
        no_music=(audio.Span(30, 40),),
    )
    assert env(0) == 1.0
    assert env(12) == pytest.approx(10 ** (-16 / 20))  # the deepest duck wins
    assert env(35) == 0.0
    assert 0 < env(29) < 1  # fading out before the span


def test_cue_gain_is_capped():
    assert audio.cue_gain_db(-28, -40, 12) == 12
    assert audio.cue_gain_db(-28, -40, 6) == 6
    assert audio.cue_gain_db(-36, -30, 12) == -6


def test_ambience_tracks_alternate_when_they_overlap():
    assert audio.assign_ambience_tracks([(0, 10), (5, 15), (10, 20), (15, 25)]) == [3, 5, 3, 5]
    assert audio.assign_ambience_tracks([(0, 5), (5, 10)]) == [3, 3]


def test_subtract_spans():
    base = (Decimal(0), Decimal(60))
    assert audio.subtract_spans(base, []) == [base]
    assert audio.subtract_spans(base, [(Decimal(10), Decimal(20)), (Decimal(50), Decimal(70))]) == [
        (Decimal(0), Decimal(10)),
        (Decimal(20), Decimal(50)),
    ]
    assert audio.subtract_spans(base, [(Decimal(-5), Decimal(65))]) == []


def _ids(n: int) -> list[uuid.UUID]:
    return [uuid.uuid4() for _ in range(n)]


def test_timeline_voice_ducks_and_lanes_from_the_example_shots(example_v0):
    shots = [
        audio.ShotT(
            code=p["id"],
            start_s=Decimal(p["t"][0]),
            end_s=Decimal(p["t"][1]),
            voice_order=int(p["voz"][1:]) if p.get("voz") else None,
            sound=p.get("sonido", ""),
        )
        for p in example_v0["planos"]
    ]
    t1, t2, c1, c2, c3, s1, s2, m1 = _ids(8)
    data = audio.TimelineInput(
        shots=shots,
        blocks=[
            audio.BlockT(
                id=uuid.uuid4(),
                order=1,
                text="uno",
                takes=(
                    audio.TakeT(t1, "Narrator", Decimal("7.2"), False),
                    audio.TakeT(t2, "Narrator", Decimal("9.0"), True),
                ),
            ),
            audio.BlockT(
                id=uuid.uuid4(),
                order=2,
                lead_s=Decimal(4),
                duck_db=Decimal(-16),
                takes=(audio.TakeT(uuid.uuid4(), "Narrator", Decimal("10"), True),),
            ),
            audio.BlockT(id=uuid.uuid4(), order=3, alternative_of_order=1),
        ],
        cues=[
            audio.CueT(
                c1,
                "effect",
                "ola",
                Decimal(1),
                Decimal(3),
                Decimal(-28),
                Decimal(12),
                Decimal(1),
                Decimal(1),
            ),
            audio.CueT(
                c2,
                "ambience",
                "amb-a",
                Decimal(0),
                Decimal(60),
                Decimal(-36),
                Decimal(12),
                Decimal(1),
                Decimal(1),
                has_asset=True,
            ),
            audio.CueT(
                c3,
                "ambience",
                "amb-b",
                Decimal(30),
                Decimal(90),
                Decimal(-36),
                Decimal(6),
                Decimal(1),
                Decimal(1),
                record_real=True,
                anchor_code="1.3",
                has_asset=True,
                measured_lufs=Decimal(-50),
            ),
        ],
        segments=[
            audio.SegmentT(s1, m1, "Tema", Decimal(0), Decimal(30), Decimal(0)),
            audio.SegmentT(s2, m1, "Tema", Decimal(30), Decimal(60), Decimal(40)),
        ],
        spans=[
            audio.SpanT(uuid.uuid4(), "no_music", Decimal(20), Decimal(45), "sin"),
            audio.SpanT(uuid.uuid4(), "silence", Decimal(100), Decimal(110)),
        ],
        content_end_s=Decimal(115),
        extra_sounds=["tono de sala"],
    )
    view = audio.build_timeline(data)

    v1, v2, v3 = view["voice"]
    assert v1["hole"] == {"start_s": 12.0, "end_s": 30.0}
    assert v1["active_take_id"] == str(t2)
    # 12 + (18 - 9) / 3
    assert v1["placed"] == {"start_s": 15.0, "end_s": 24.0}
    assert v2["placed"] == {"start_s": 51.0, "end_s": 61.0}  # hole 55..80, J-cut 4 s
    assert v3["placed"] is None and v3["alternative_of"] == "V1" and v3["hole"] is None

    d1, d2 = view["ducks"]
    assert (d1["duck_db"], d1["ramp_from_s"], d1["ramp_to_s"]) == (-11.0, 12.5, 27.0)  # project dB
    assert (d2["duck_db"], d2["start_s"]) == (-16.0, 51.0)  # the block's own dB

    lanes = {c["name"]: c["lane"] for c in view["cues"]}
    assert lanes == {"amb-a": "ambience_1", "amb-b": "ambience_2", "ola": "real_sound"}
    assert [c["code"] for c in view["cues"]] == ["C1", "C2", "C3"]
    amb_b = next(c for c in view["cues"] if c["name"] == "amb-b")
    assert (amb_b["gain_db"], amb_b["gain_capped"]) == (6.0, True)
    assert next(c for c in view["cues"] if c["name"] == "ola")["gain_db"] is None  # not measured

    # music segments minus the no-music span
    assert view["music"]["segments"][1]["end_s"] == 70.0
    assert [(a["start_s"], a["end_s"]) for a in view["music"]["audible"]] == [
        (0.0, 20.0),
        (45.0, 70.0),
    ]
    assert [s["kind"] for s in view["spans"]] == ["no_music", "silence"]
    assert view["duration_s"] == 120.0  # the last shot ends at 120

    # «Sonidos que grabar»: shot sounds, record_real cues and extras, de-duplicated
    texts = {r["text"]: r for r in view["to_record"]}
    assert texts["amb-b"]["source"] == "cue" and texts["amb-b"]["refs"] == ["1.3"]
    assert texts["tono de sala"]["source"] == "extra"
    assert texts["cuero de las botas, gaviotas"]["refs"] == ["1.2"]
    assert len(view["to_record"]) == len(texts)


def test_cue_without_audio_never_moves_the_usable_lanes():
    ids = _ids(3)

    def amb(i, name, start, end, asset):
        return audio.CueT(
            i, "ambience", name, Decimal(start), Decimal(end), Decimal(-36), Decimal(12),
            Decimal(1), Decimal(1), has_asset=asset,
        )  # fmt: skip

    cues = [
        amb(ids[0], "a", 0, 20, True),
        amb(ids[1], "ghost", 5, 15, False),
        amb(ids[2], "b", 10, 30, True),
    ]
    lanes = {c["name"]: c["lane"] for c in audio.cues_view(cues)}
    # the runner skips `ghost`: a and b alone alternate A3/A5; ghost overlaps a, so it takes A5
    assert lanes == {"a": "ambience_1", "b": "ambience_2", "ghost": "ambience_2"}


# ── Service over PostgreSQL ───────────────────────────────────────────────────────────────


async def _seed(s, actor, example_v0):
    project = await exchange.import_v0(s, actor, example_v0)
    ws = actor.workspace_id
    blocks = {
        b.order: b
        for b in (
            await s.execute(select(VoiceBlock).where(VoiceBlock.project_id == project.id))
        ).scalars()
    }
    takes = {}
    for order, (voice, dur, active) in {
        1: ("Narrator", Decimal("9"), True),
        2: ("Pedro", Decimal("11"), False),
    }.items():
        take = VoiceTake(
            workspace_id=ws, block_id=blocks[order].id, voice=voice, duration_s=dur, active=active
        )
        s.add(take)
        takes[order] = take
    alt = VoiceTake(
        workspace_id=ws, block_id=blocks[1].id, voice="Pedro", duration_s=Decimal("8"), active=False
    )
    s.add(alt)
    asset = Asset(
        workspace_id=ws, project_id=project.id, kind="sfx", key="x.wav", lufs=Decimal("-40")
    )
    s.add(asset)
    await s.flush()
    s.add_all(
        [
            SoundCue(
                workspace_id=ws,
                project_id=project.id,
                kind="ambience",
                name="amb-puerto",
                asset_id=asset.id,
                start_s=Decimal(0),
                end_s=Decimal(55),
                record_real=True,
            ),
            MusicPiece(workspace_id=ws, project_id=project.id, name="Tema", active=True),
            MixSpan(
                workspace_id=ws,
                project_id=project.id,
                kind="silence",
                start_s=Decimal(100),
                end_s=Decimal(110),
            ),
            Marker(
                workspace_id=ws,
                project_id=project.id,
                time_s=Decimal(55),
                kind="part",
                name="Parte 2",
            ),
            ChecklistItem(workspace_id=ws, list="sounds", text="tono de sala", order=1),
        ]
    )
    await s.flush()
    return project, takes, alt


async def test_timeline_from_rows_and_active_take_switch(scope, owner, example_v0):
    async with scope(owner) as s:
        project, takes, alt = await _seed(s, owner, example_v0)
        view = await svc.timeline(s, owner, project.slug)
        assert view["voice"][0]["placed"] == {"start_s": 15.0, "end_s": 24.0}
        assert view["voice"][1]["placed"] is None  # V2 has no active take
        cue = view["cues"][0]
        assert (cue["gain_db"], cue["gain_capped"], cue["lane"]) == (4.0, False, "ambience_1")
        assert [m["name"] for m in view["markers"]] == ["Parte 2"]
        assert view["pieces"][0]["name"] == "Tema"
        assert view["mix"]["duck_db"] == -11.0 and view["mix_report"] is None
        texts = [r["text"] for r in view["to_record"]]
        assert "amb-puerto" in texts and "tono de sala" in texts

        await svc.set_active_take(s, owner, project.slug, "V1", alt.id)
        await svc.set_active_take(s, owner, project.slug, "V2", takes[2].id)
        view = await svc.timeline(s, owner, project.slug)
        assert view["voice"][0]["active_take_id"] == str(alt.id)
        assert sum(t["active"] for t in view["voice"][0]["takes"]) == 1
        assert view["voice"][1]["placed"] is not None
        with pytest.raises(NotFoundError):  # a take of another block
            await svc.set_active_take(s, owner, project.slug, "V1", takes[2].id)


async def test_mix_report_prefers_the_latest_real_run(scope, owner, example_v0):
    from lightwake_domain.enums import ExportKind
    from lightwake_domain.persistence.models import Export

    async with scope(owner) as s:
        project, _, _ = await _seed(s, owner, example_v0)

        async def package(report, age):
            s.add(
                Export(
                    workspace_id=owner.workspace_id,
                    project_id=project.id,
                    kind=ExportKind.RESOLVE_PACKAGE,
                    params={"manifest": {}, "report": report},
                    status="done",
                    created_at=datetime.now(UTC) - timedelta(minutes=age),
                )
            )
            await s.flush()

        await package(None, 5)  # a package nobody reported on
        await package({"dry_run": True, "voice_vs_bed": [], "measurements": {}, "warnings": []}, 4)
        view = await svc.timeline(s, owner, project.slug)
        assert view["mix_report"]["dry_run"] is True  # only a dry run exists

        real = {
            "dry_run": False,
            "measurements": {"mix:reference": -16.2},
            "voice_vs_bed": [
                {"block": "V1", "voice_lufs": -20.0, "bed_lufs": -31.0, "voice_minus_bed_db": 11.0}
            ],
            "warnings": ["cue C2 has no asset; skipped"],
        }
        await package(real, 3)
        await package({"dry_run": True, "voice_vs_bed": [], "measurements": {}, "warnings": []}, 1)
        report = (await svc.timeline(s, owner, project.slug))["mix_report"]
        assert report["dry_run"] is False  # the newer dry run does not hide the real one
        assert report["measurements"]["mix:reference"] == -16.2
        assert report["voice_vs_bed"][0]["voice_minus_bed_db"] == 11.0
        assert report["warnings"] == ["cue C2 has no asset; skipped"]


async def test_cue_edit_validates_and_audits(scope, owner, example_v0):
    async with scope(owner) as s:
        project, _, _ = await _seed(s, owner, example_v0)
        cue = (await svc.timeline(s, owner, project.slug))["cues"][0]
        cid = uuid.UUID(cue["id"])
        await svc.update_cue(
            s,
            owner,
            project.slug,
            cid,
            svc.CuePatch(target_lufs=Decimal(-30), max_gain_db=Decimal(3), fade_in_s=Decimal(2)),
        )
        cue = (await svc.timeline(s, owner, project.slug))["cues"][0]
        assert (cue["target_lufs"], cue["max_gain_db"], cue["fade_in_s"]) == (-30.0, 3.0, 2.0)
        assert (cue["gain_db"], cue["gain_capped"]) == (3.0, True)  # -30 - -40 = 10 > cap 3
        with pytest.raises(ValidationError):
            await svc.update_cue(s, owner, project.slug, cid, svc.CuePatch(fade_out_s=Decimal(60)))
        with pytest.raises(NotFoundError):
            await svc.update_cue(s, owner, project.slug, uuid.uuid4(), svc.CuePatch())
        from lightwake_domain.persistence.models import AuditEntry

        actions = (await s.execute(select(AuditEntry.action))).scalars().all()
        assert "audio.cue_updated" in actions


async def test_segments_crud(scope, owner, example_v0):
    async with scope(owner) as s:
        project, _, _ = await _seed(s, owner, example_v0)
        seg = await svc.add_segment(
            s,
            owner,
            project.slug,
            svc.SegmentIn(
                source_start_s=Decimal(10),
                source_end_s=Decimal(40),
                start_s=Decimal(5),
                fade_out_s=Decimal(3),
            ),
        )
        view = await svc.timeline(s, owner, project.slug)
        assert (view["music"]["segments"][0]["start_s"], view["music"]["segments"][0]["end_s"]) == (
            5.0,
            35.0,
        )
        await svc.update_segment(
            s, owner, project.slug, seg.id, svc.SegmentPatch(start_s=Decimal(8))
        )
        with pytest.raises(ValidationError):  # end before start in the source
            await svc.update_segment(
                s, owner, project.slug, seg.id, svc.SegmentPatch(source_end_s=Decimal(5))
            )
        with pytest.raises(ValidationError):  # fades longer than the segment
            await svc.add_segment(
                s,
                owner,
                project.slug,
                svc.SegmentIn(
                    source_start_s=Decimal(0),
                    source_end_s=Decimal(4),
                    start_s=Decimal(0),
                    fade_in_s=Decimal(5),
                ),
            )
        await svc.delete_segment(s, owner, project.slug, seg.id)
        assert (await svc.timeline(s, owner, project.slug))["music"]["segments"] == []
        with pytest.raises(NotFoundError):
            await svc.delete_segment(s, owner, project.slug, seg.id)


async def test_no_music_piece_and_roles(scope, owner, stranger, example_v0, member_of):
    viewer = await member_of(owner, Role.VIEWER, "v", projects=[])
    async with scope(owner) as s:
        project = await exchange.import_v0(s, owner, example_v0)
        with pytest.raises(ValidationError):
            await svc.add_segment(
                s,
                owner,
                project.slug,
                svc.SegmentIn(
                    source_start_s=Decimal(0), source_end_s=Decimal(4), start_s=Decimal(0)
                ),
            )
        await grant_project(s, owner, project.slug, viewer)
        assert (await svc.timeline(s, viewer, project.slug))["voice"]
        with pytest.raises(ForbiddenError):
            await svc.update_cue(s, viewer, project.slug, uuid.uuid4(), svc.CuePatch())
        with pytest.raises(ForbiddenError):
            await svc.delete_segment(s, viewer, project.slug, uuid.uuid4())
    async with scope(stranger) as s:
        with pytest.raises(NotFoundError):  # another workspace never sees it
            await svc.timeline(s, stranger, project.slug)


async def test_photo_projects_have_no_audio(scope, owner):
    from lightwake_domain.enums import ProjectKind

    async with scope(owner) as s:
        p = await projects_svc.create_project(
            s, owner, ProjectIn(title="Fotos", kind=ProjectKind.PHOTO)
        )
        with pytest.raises(ValidationError):
            await svc.timeline(s, owner, p.slug)
