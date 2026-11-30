# SPDX-License-Identifier: AGPL-3.0-or-later
"""Photo-only shot fields (ADR-007): orientation, takes 1..99 and a delivery target (+ size text).

Stored and shown on photo projects, ignored on video ones, validated in one place."""

from datetime import UTC, date, datetime

from pydantic import ValidationError as PydanticValidationError
import pytest
from sqlalchemy import select

from lightwake_domain import dossier, exchange, guide, json_canvas
from lightwake_domain.enums import DeliveryTarget, Orientation
from lightwake_domain.persistence.models import Shot
from lightwake_domain.schemas import NodeIn, ProjectIn, ShotIn
from lightwake_domain.services import canvas as canvas_svc
from lightwake_domain.services import day_plan as day_plan_svc
from lightwake_domain.services import dossier as dossier_svc
from lightwake_domain.services import projects as svc
from lightwake_domain.services import snapshots
from lightwake_domain.services import weather as weather_svc

PHOTO = {
    "orientation": "portrait",
    "takes_target": 7,
    "delivery_target": "instagram_story",
    "delivery": "9:16",
}


async def _project(s, owner, kind: str, **shot):
    p = await svc.create_project(s, owner, ProjectIn(title=f"Fotos {kind}", kind=kind))
    await svc.upsert_shots(s, owner, p.slug, [ShotIn(code="1.1", what="Muelle", **shot)])
    return p


@pytest.mark.parametrize(
    "bad",
    [
        {"orientation": "diagonal"},
        {"takes_target": 0},
        {"takes_target": 100},
        {"delivery_target": "tv"},
        {"delivery": "x" * 201},
    ],
)
def test_the_fields_are_validated(bad):
    with pytest.raises(PydanticValidationError):
        ShotIn(code="1.1", **bad)


def test_the_bounds_and_every_enum_value_are_accepted():
    for takes in (1, 99):
        assert ShotIn(takes_target=takes).takes_target == takes
    for o in Orientation:
        assert ShotIn(orientation=o.value).orientation == o
    for d in DeliveryTarget:
        assert ShotIn(delivery_target=d.value).delivery_target == d


async def test_a_photo_shot_keeps_them_and_updates_partially(scope, owner):
    async with scope(owner) as s:
        p = await _project(s, owner, "photo", **PHOTO)
        shot = (await s.execute(select(Shot).where(Shot.project_id == p.id))).scalar_one()
        assert (shot.orientation, shot.takes_target) == ("portrait", 7)
        assert (shot.delivery_target, shot.delivery) == ("instagram_story", "9:16")
        # a partial update touches only what it names; an explicit null clears
        await svc.upsert_shots(
            s, owner, p.slug, [ShotIn(code="1.1", takes_target=3, delivery_target=None)]
        )
        await s.refresh(shot)
        assert (shot.takes_target, shot.delivery_target) == (3, None)
        assert (shot.orientation, shot.delivery) == ("portrait", "9:16")
        doc = await exchange.export_project(s, owner, p.slug)
    assert {k: doc["shots"][0][k] for k in PHOTO} == {**PHOTO, "takes_target": 3} | {
        "delivery_target": None
    }


async def test_a_video_shot_ignores_them(scope, owner):
    async with scope(owner) as s:
        p = await _project(s, owner, "video", **PHOTO)
        shot = (await s.execute(select(Shot).where(Shot.project_id == p.id))).scalar_one()
        assert (shot.orientation, shot.takes_target) == (None, None)
        assert (shot.delivery_target, shot.delivery) == (None, None)
        assert shot.what == "Muelle"  # the rest of the shot is written as usual


async def test_a_snapshot_with_legacy_free_text_still_restores():
    shot = {
        "orientation": "vertical-ish",
        "takes_target": 500,
        "delivery_target": "tv",
        "what": "x",
    }
    assert snapshots._legacy_photo_fields(shot) == {
        "orientation": None,
        "takes_target": None,
        "delivery_target": None,
        "what": "x",
    }
    ok = {"orientation": "square", "takes_target": 4, "delivery_target": "web"}
    assert snapshots._legacy_photo_fields(ok) == ok


async def test_the_canvas_node_and_json_canvas_carry_them(scope, owner):
    async with scope(owner) as s:
        p = await _project(s, owner, "photo", **PHOTO)
        await canvas_svc.place_nodes(s, owner, p.slug, [NodeIn(kind="shot", ref="1.1", x=0, y=0)])
        view = await canvas_svc.view_canvas(s, owner, p.slug)
    data = next(n["data"] for n in view["nodes"] if n["kind"] == "shot")
    assert {k: data[k] for k in PHOTO} == PHOTO
    text = json_canvas.to_json_canvas(view, language="es")["nodes"][0]["text"]
    assert "portrait · x7 · instagram_story · 9:16" in text


async def test_the_photo_guide_shows_target_and_size(scope, owner):
    async with scope(owner) as s:
        p = await _project(s, owner, "photo", **PHOTO)
        doc = await exchange.export_project(s, owner, p.slug)
    first = guide.build_guide_data(doc)["shots"][0]
    assert first["extra"] == [
        ["Orientación", "Vertical"],
        ["Tomas", "7"],
        ["Entrega", "Instagram (story) · 9:16"],
    ]


async def test_the_dossier_lists_them_for_photo_and_not_for_video(scope, owner):
    async with scope(owner) as s:
        p = await _project(s, owner, "photo", **PHOTO)
        doc = await dossier_svc.collect(s, owner, p.slug)
        video = await _project(s, owner, "video")
        video_doc = await dossier_svc.collect(s, owner, video.slug)
    html = dossier.render_dossier(dossier.build_dossier_data(doc, today=date(2026, 11, 22)))
    assert "Instagram (story) · 9:16" in html and "Vertical" in html
    plain = dossier.render_dossier(dossier.build_dossier_data(video_doc, today=date(2026, 11, 22)))
    assert "Orientación" not in plain


async def test_the_day_plan_lists_them(scope, owner):
    window = {"dates": ["2026-11-25"]}
    async with scope(owner) as s:
        p = await _project(s, owner, "photo", window=window, **PHOTO)
        await _project(s, owner, "photo")  # a second photo project must not leak in
        plan = await day_plan_svc.day_plan(
            s,
            owner,
            p.slug,
            weather_svc.WeatherSource(),
            on=date(2026, 11, 25),
            now=datetime(2026, 11, 24, 9, 0, tzinfo=UTC),
        )
    assert plan["shots"][0]["photo"] == PHOTO
