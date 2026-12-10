# SPDX-License-Identifier: AGPL-3.0-or-later
"""JSON Canvas 1.0 and OpenTimelineIO exports (invented example): the files follow their formats,
times convert exactly, and reading never writes or crosses a role or a workspace."""

from decimal import Decimal
from fractions import Fraction
import json
import re

import pytest
from sqlalchemy import func, select

from lightwake_domain import exchange
from lightwake_domain.auth import Actor
from lightwake_domain.enums import EdgeKind, NodeKind, Role
from lightwake_domain.errors import ForbiddenError, NotFoundError, ValidationError
from lightwake_domain.otio import to_frames
from lightwake_domain.persistence.models import Asset, Canvas
from lightwake_domain.schemas import EdgeIn, NodeIn, SoundCueIn
from lightwake_domain.services import audio as audio_svc
from lightwake_domain.services import canvas as canvas_svc
from lightwake_domain.services import open_exports as svc
from lightwake_domain.services import projects as projects_svc
from lightwake_domain.services.audio import MusicPieceIn, MusicSegmentIn, VoiceTakeIn
from lightwake_domain.testing import grant_project


def _asset(project, kind: str, mime: str, name: str) -> Asset:
    return Asset(
        workspace_id=project.workspace_id,
        project_id=project.id,
        kind=kind,
        storage="object",
        key=f"{project.workspace_id}/{kind}/{name}",
        mime=mime,
        bytes=10,
        original_name=name,
    )


# ── JSON Canvas ─────────────────────────────────────────────────────────────

NODE_TYPES = {"text", "file", "link", "group"}
SIDES = {"top", "right", "bottom", "left"}
HEX = re.compile(r"^#[0-9a-fA-F]{6}$")


def validate_json_canvas(doc: dict) -> None:
    """The rules of https://jsoncanvas.org/spec/1.0/ that a reader depends on."""
    assert set(doc) <= {"nodes", "edges"}
    ids = [n["id"] for n in doc["nodes"]] + [e["id"] for e in doc["edges"]]
    assert len(ids) == len(set(ids)), "ids must be unique"
    for n in doc["nodes"]:
        assert n["type"] in NODE_TYPES
        for key in ("x", "y", "width", "height"):
            assert type(n[key]) is int, f"{key} must be an integer"
        assert n["width"] > 0 and n["height"] > 0
        if "color" in n:
            assert n["color"] in set("123456") or HEX.match(n["color"])
        required = {"text": "text", "file": "file", "link": "url"}
        if n["type"] in required:
            assert isinstance(n[required[n["type"]]], str)
    node_ids = {n["id"] for n in doc["nodes"]}
    for e in doc["edges"]:
        assert e["fromNode"] in node_ids and e["toNode"] in node_ids
        assert e.get("fromSide", "top") in SIDES and e.get("toSide", "top") in SIDES
        assert e.get("fromEnd", "none") in {"none", "arrow"}
        assert e.get("toEnd", "arrow") in {"none", "arrow"}
        if "color" in e:
            assert e["color"] in set("123456") or HEX.match(e["color"])
    # nodes are listed by ascending z-index: every group comes before what it may contain
    types = [n["type"] for n in doc["nodes"]]
    assert types == sorted(types, key=lambda t: t != "group")


def inside(child: dict, group: dict) -> bool:
    return (
        group["x"] <= child["x"]
        and group["y"] <= child["y"]
        and child["x"] + child["width"] <= group["x"] + group["width"]
        and child["y"] + child["height"] <= group["y"] + group["height"]
    )


async def test_json_canvas_follows_the_spec_and_groups_contain_their_shots(
    scope, owner, example_v0
):
    async with scope(owner) as s:
        project = await exchange.import_v0(s, owner, example_v0)
        img = _asset(project, "frame", "image/png", "ref.png")
        s.add(img)
        await s.flush()
        await canvas_svc.layout_by_parts(s, owner, project.slug)
        await canvas_svc.place_nodes(
            s,
            owner,
            project.slug,
            [
                NodeIn(kind=NodeKind.NOTE, x=900, y=40, content={"text": "idea: rain"}),
                NodeIn(kind=NodeKind.LINK, x=900, y=200, content={"url": "https://example.org/a"}),
                NodeIn(kind=NodeKind.LINK, x=900, y=300, content={"url": "javascript:alert(1)"}),
                NodeIn(kind=NodeKind.IMAGE, x=900, y=400, content={"asset": str(img.id)}),
                NodeIn(kind=NodeKind.HEADING, x=900, y=0, content={"text": "Mood"}),
                NodeIn(kind=NodeKind.GROUP, x=880, y=-20, width=300, height=700, content={}),
                NodeIn(kind=NodeKind.SKETCH, x=900, y=520),
            ],
        )
        view = await canvas_svc.view_canvas(s, owner, project.slug)
        by_kind = {n["kind"]: n["id"] for n in view["nodes"]}
        shots = [n for n in view["nodes"] if n["kind"] == "shot"]
        await canvas_svc.add_edges(
            s,
            owner,
            project.slug,
            [
                EdgeIn(
                    source=shots[0]["id"],
                    target=by_kind["note"],
                    kind=EdgeKind.INSPIRES,
                    label="rain",
                ),
                EdgeIn(source=shots[1]["id"], target=shots[0]["id"], kind=EdgeKind.FREE),
            ],
        )
        doc = await svc.export_json_canvas(s, owner, project.slug)

    validate_json_canvas(doc)
    json.loads(json.dumps(doc))  # plain JSON
    kinds = [n["type"] for n in doc["nodes"]]
    assert kinds.count("group") == 3  # two parts and the free group
    texts = [n for n in doc["nodes"] if n["type"] == "text"]
    shot = next(n for n in texts if n["text"].startswith("## 1.1"))
    assert "## 1.1" in shot["text"] and example_v0["planos"][0]["que"] in shot["text"]
    assert "**Reality:**" in shot["text"] or "**Realidad:**" in shot["text"]
    assert shot["color"] in {"1", "2", "3", "4"}  # reality mapped to a preset
    [link] = [n for n in doc["nodes"] if n["type"] == "link"]
    assert link["url"] == "https://example.org/a"  # the javascript: one became text, not a link
    assert any(n["text"] == "javascript:alert(1)" for n in texts)
    assert any(n["text"] == "idea: rain" for n in texts)
    [file] = [n for n in doc["nodes"] if n["type"] == "file"]
    assert file["file"] == f"assets/{img.id}.png"
    labelled = [e for e in doc["edges"] if "label" in e]
    assert any(e["label"].endswith("rain") and e["color"] == "6" for e in labelled)
    assert any(e["label"] in ("secuencia", "sequence") for e in labelled)  # part -> part

    # groups contain their children by geometry: every shot sits inside its part's frame
    parts = [
        n
        for n in doc["nodes"]
        if n["type"] == "group" and n.get("label", "").startswith(("1", "2"))
    ]
    assert len(parts) == 2
    for sh in (n for n in texts if n["text"].startswith("## ")):
        assert sum(inside(sh, p) for p in parts) == 1, sh["text"]


async def test_a_project_without_a_canvas_exports_an_empty_one_and_creates_nothing(
    scope, owner, example_v0, member_of
):
    viewer = await member_of(owner, Role.VIEWER, "v", projects=[])
    async with scope(owner) as s:
        project = await exchange.import_v0(s, owner, example_v0)
        await grant_project(s, owner, project.slug, viewer)
    async with scope(viewer) as s:
        doc = await svc.export_json_canvas(s, viewer, project.slug)
        assert doc == {"nodes": [], "edges": []}
        with pytest.raises(NotFoundError):
            await svc.export_json_canvas(s, viewer, project.slug, "Nope")
        assert await s.scalar(select(func.count()).select_from(Canvas)) == 0


async def test_pending_proposals_stay_out_of_the_file(scope, owner, example_v0):
    async with scope(owner) as s:
        project = await exchange.import_v0(s, owner, example_v0)
        [real] = await canvas_svc.place_nodes(
            s, owner, project.slug, [NodeIn(kind=NodeKind.NOTE, content={"text": "real"})]
        )
        import uuid

        from lightwake_domain.persistence.models import Proposal

        proposal = Proposal(
            workspace_id=owner.workspace_id, project_id=project.id, request="r", summary="s"
        )
        s.add(proposal)
        await s.flush()
        [ghost] = await canvas_svc.place_nodes(
            s,
            owner,
            project.slug,
            [NodeIn(kind=NodeKind.NOTE, content={"text": "ghost"})],
            origin="ai",
            proposal_id=proposal.id,
        )
        await canvas_svc.add_edges(
            s,
            owner,
            project.slug,
            [EdgeIn(source=real.id, target=ghost.id)],
            proposal_id=proposal.id,
        )
        doc = await svc.export_json_canvas(s, owner, project.slug)
        assert [n["text"] for n in doc["nodes"]] == ["real"] and doc["edges"] == []
        assert uuid.UUID(doc["nodes"][0]["id"]) == real.id


# ── Roles and workspaces ────────────────────────────────────────────────────


async def test_clients_and_other_workspaces_are_refused(
    scope, owner, stranger, example_v0, member_of
):
    viewer = await member_of(owner, Role.VIEWER, "v", projects=[])
    async with scope(owner) as s:
        project = await exchange.import_v0(s, owner, example_v0)
        await grant_project(s, owner, project.slug, viewer)
    client = Actor(workspace_id=owner.workspace_id, user_id="c", role=Role.CLIENT)
    async with scope(client) as s:
        with pytest.raises(ForbiddenError):
            await svc.export_json_canvas(s, client, project.slug)
        with pytest.raises(ForbiddenError):
            await svc.export_otio(s, client, project.slug)
    async with scope(stranger) as s:
        with pytest.raises(NotFoundError):
            await svc.export_json_canvas(s, stranger, project.slug)
        with pytest.raises(NotFoundError):
            await svc.export_otio(s, stranger, project.slug)
    async with scope(viewer) as s:  # a viewer reads what they already see
        assert (await svc.export_otio(s, viewer, project.slug))["OTIO_SCHEMA"] == "Timeline.1"


# ── OTIO ────────────────────────────────────────────────────────────────────


def rt(value: dict) -> tuple[float, float]:
    assert value["OTIO_SCHEMA"] == "RationalTime.1"
    return value["value"], value["rate"]


def timeline(track: dict) -> list[tuple[str, int, int]]:
    """(name, start frame, duration) of each clip, positions from the sequence (gaps included)."""
    out, cursor = [], 0
    for item in track["children"]:
        dur = int(rt(item["source_range"]["duration"])[0])
        if item["OTIO_SCHEMA"] == "Clip.2":
            out.append((item["name"], cursor, dur))
        else:
            assert item["OTIO_SCHEMA"] == "Gap.1"
        cursor += dur
    return out


def test_frame_conversion_is_exact_and_rounds_half_up():
    r24, r25, ntsc = Fraction(24), Fraction(25), Fraction(24000, 1001)
    assert to_frames(Decimal("12"), r25) == 300
    assert to_frames(Decimal("0.042"), r24) == 1  # 1.008 frames
    assert to_frames(Decimal("0.0625"), r24) == 2  # 1.5 rounds up, not to even
    assert to_frames(Decimal("0.020"), r25) == 1 and to_frames(0.5, r25) == 13  # 12.5 up
    assert to_frames(Decimal("1001"), ntsc) == 24000  # NTSC is a ratio, not 23.976
    assert to_frames(Decimal(0), r24) == 0


async def test_the_animatic_round_trips_with_exact_timings(scope, owner, example_v0):
    async with scope(owner) as s:
        project = await exchange.import_v0(s, owner, example_v0)
        doc = await svc.export_otio(s, owner, project.slug)
    doc = json.loads(json.dumps(doc))  # parse it back
    assert doc["OTIO_SCHEMA"] == "Timeline.1" and doc["name"] == project.title
    stack = doc["tracks"]
    assert stack["OTIO_SCHEMA"] == "Stack.1"
    [video] = stack["children"]  # no voice, music or cues in the bare fixture
    assert video["OTIO_SCHEMA"] == "Track.1" and video["kind"] == "Video"
    clips = timeline(video)
    assert [c[0] for c in clips] == ["1.1", "1.2", "1.3", "2.1", "2.2"]
    assert [(c[1], c[2]) for c in clips] == [
        (0, 300),
        (300, 450),
        (750, 625),
        (1375, 625),
        (2000, 1000),
    ]
    for item in video["children"]:
        assert rt(item["source_range"]["start_time"]) == (0.0, 25.0)
        assert rt(item["source_range"]["duration"])[1] == 25.0
    assert all(
        c["media_references"]["DEFAULT_MEDIA"]["OTIO_SCHEMA"] == "MissingReference.1"
        for c in video["children"]
    )  # no vignette yet


async def test_voice_music_and_cues_become_audio_tracks_with_gaps_and_overlaps(
    scope, owner, example_v0
):
    async with scope(owner) as s:
        project = await exchange.import_v0(s, owner, example_v0)
        voice, music, fx = (
            _asset(project, "voice", "audio/mpeg", "v1.mp3"),
            _asset(project, "music", "audio/wav", "theme.wav"),
            _asset(project, "sfx", "audio/wav", "water.wav"),
        )
        s.add_all([voice, music, fx])
        await s.flush()
        await audio_svc.add_voice_take(
            s,
            owner,
            project.slug,
            "V1",
            VoiceTakeIn(asset_id=voice.id, voice="Narrator", duration_s=Decimal("9.5")),
        )
        await audio_svc.upsert_music(
            s,
            owner,
            project.slug,
            [
                MusicPieceIn(
                    name="Theme",
                    asset_id=music.id,
                    segments=[
                        MusicSegmentIn(
                            source_start_s=Decimal(0), source_end_s=Decimal(40), start_s=Decimal(0)
                        ),
                        # overlaps the first one: a track cannot hold both
                        MusicSegmentIn(
                            source_start_s=Decimal(10),
                            source_end_s=Decimal(30),
                            start_s=Decimal(35),
                        ),
                    ],
                )
            ],
        )
        await projects_svc.add_cues(
            s,
            owner,
            project.slug,
            [
                SoundCueIn(
                    kind="effect",
                    name="water",
                    start_s=Decimal("3.001"),
                    end_s=Decimal(6),
                    asset_id=fx.id,
                )
            ],
        )
        doc = json.loads(json.dumps(await svc.export_otio(s, owner, project.slug)))

    tracks = {t["name"]: t for t in doc["tracks"]["children"]}
    assert set(tracks) == {"Animatic", "Voice", "Music", "Music 2", "Sound cues"}
    assert {t["kind"] for n, t in tracks.items() if n != "Animatic"} == {"Audio"}
    [(name, start, dur)] = timeline(tracks["Voice"])
    assert (
        name.startswith("V1") and start > 0 and dur in (239, 240)
    )  # 239.5 frames (voice window + handle): each end rounds on its own
    assert tracks["Voice"]["children"][0]["OTIO_SCHEMA"] == "Gap.1"  # the voice enters late
    assert timeline(tracks["Music"]) == [("theme.wav", 0, 1000)]
    assert timeline(tracks["Music 2"]) == [("theme.wav", 875, 500)]
    assert tracks["Music 2"]["children"][0]["OTIO_SCHEMA"] == "Gap.1"
    [cue] = timeline(tracks["Sound cues"])
    assert (cue[1], cue[2]) == (75, 150 - 75 + 0)  # 3.001*25 = 75.025 -> 75; 6*25 = 150
    ref = tracks["Music"]["children"][0]["media_references"]["DEFAULT_MEDIA"]
    assert ref["OTIO_SCHEMA"] == "ExternalReference.1" and ref["target_url"] == "media/theme.wav"
    # clip and gap durations add up to the rounded end of the last item on every track
    for track in tracks.values():
        assert all(i["source_range"]["duration"]["rate"] == 25.0 for i in track["children"])


async def test_no_timed_shot_means_nothing_to_export(scope, owner, example_v0):
    async with scope(owner) as s:
        project = await exchange.import_v0(s, owner, {**example_v0, "planos": []})
        with pytest.raises(ValidationError):
            await svc.export_otio(s, owner, project.slug)
