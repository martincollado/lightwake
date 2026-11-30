# SPDX-License-Identifier: AGPL-3.0-or-later
"""Gear (ADR-031) inside the export, snapshots, proposals, the guide and the day plan."""

from datetime import UTC, date, datetime
import json

from pydantic import ValidationError as SchemaError
import pytest
from sqlalchemy import func, select

from lightwake_domain import exchange, guide, messages
from lightwake_domain.assistant import messages as assistant_messages
from lightwake_domain.assistant.service import _card_params, _card_title_key
from lightwake_domain.errors import NotFoundError, ValidationError
from lightwake_domain.persistence.models import CanvasNode, GearItem
from lightwake_domain.schemas import (
    ChangeIn,
    GearDocumentIn,
    GearItemIn,
    GearKitIn,
    ProposalIn,
    ShotGearIn,
)
from lightwake_domain.services import day_plan as day_plan_svc
from lightwake_domain.services import gear as svc
from lightwake_domain.services import proposals, snapshots
from lightwake_domain.services import weather as weather_svc

SERIAL = "SN-TOP-SECRET-0042"
REGISTRATION = "ESP-REG-777-PRIVATE"
NOTE = "private note about the lens"


async def _setup(s, owner, example_v0):
    slug = (await exchange.import_v0(s, owner, example_v0)).slug
    lens = await svc.create_item(
        s,
        owner,
        GearItemIn(
            category="lens",
            name="Zoom 24-70",
            serial_number=SERIAL,
            notes=NOTE,
            specs={"focal_min_mm": 24, "focal_max_mm": 70, "aperture_max": 2.8, "secret": "x"},
        ),
    )
    bat = await svc.create_item(
        s, owner, GearItemIn(category="battery", name="Bat <b>1</b>", charge_cycles=12)
    )
    d = await svc.create_item(
        s,
        owner,
        GearItemIn(
            category="drone",
            name="Mini",
            weight_g=249,
            drone_class="C0",
            serial_number=SERIAL,
            aircraft_registration=REGISTRATION,
        ),
    )
    await svc.set_shot_gear(s, owner, slug, "1.1", ShotGearIn(item_ids=[lens.id, bat.id, d.id]))
    return slug, lens, bat, d


async def test_export_carries_gear_without_serials_and_the_v0_roundtrip_holds(
    scope, owner, example_v0
):
    async with scope(owner) as s:
        slug, lens, *_ = await _setup(s, owner, example_v0)
        doc = await exchange.export_project(s, owner, slug)
    first = doc["shots"][0]["gear"]
    assert [g["name"] for g in first] == ["Zoom 24-70", "Bat <b>1</b>", "Mini"]
    assert first[0]["summary"] == "24–70 mm f/2.8" and first[0]["specs"].get("secret") is None
    assert all(g["status"] == "ready" for g in first) and doc["shots"][1]["gear"] == []
    dumped = json.dumps(doc)
    for forbidden in (SERIAL, REGISTRATION, NOTE, "serial_number", "aircraft_registration"):
        assert forbidden not in dumped
    assert exchange.to_v0(doc) == example_v0  # the legacy planos.json never carries gear


async def test_snapshot_restore_relinks_gear_and_drops_ids_that_are_gone(scope, owner, example_v0):
    async with scope(owner) as s:
        slug, lens, bat, d = await _setup(s, owner, example_v0)
        snap = await snapshots.take(s, owner, slug, "with gear")
        await svc.set_shot_gear(s, owner, slug, "1.1", ShotGearIn())
        await snapshots.restore(s, owner, slug, snap.id)
        names = [g["name"] for g in await svc.shot_gear(s, owner, slug, "1.1")]
        assert names == ["Zoom 24-70", "Bat <b>1</b>", "Mini"]
        await svc.delete_item(s, owner, bat.id)
        await snapshots.restore(s, owner, slug, snap.id)
        names = [g["name"] for g in await svc.shot_gear(s, owner, slug, "1.1")]
        assert names == ["Zoom 24-70", "Mini"]  # the deleted piece is silently dropped


async def test_assign_gear_is_a_proposal_with_no_ghost_node(scope, owner, example_v0):
    async with scope(owner) as s:
        slug, lens, bat, d = await _setup(s, owner, example_v0)
        await svc.create_kit(s, owner, GearKitIn(name="Interview", item_ids=[lens.id]))
        extra = await svc.create_item(s, owner, GearItemIn(category="tripod", name="Tripod"))
        change = ChangeIn(
            op="assign_gear", data={"code": "1.2", "items": ["tripod", "Mini"], "kit": "interview"}
        )
        prop = await proposals.propose(s, owner, slug, ProposalIn(request="gear", changes=[change]))
        ghosts = (
            await s.execute(
                select(func.count())
                .select_from(CanvasNode)
                .where(CanvasNode.proposal_id == prop.id)
            )
        ).scalar_one()
        assert ghosts == 0 and await svc.shot_gear(s, owner, slug, "1.2") == []  # nothing written
        title = _card_title_key(change)
        text = assistant_messages.text(title, "es", **_card_params(change))
        assert text == "Equipo para 1.2: tripod, Mini, «interview»"
        assert assistant_messages.text(title, "en", **_card_params(change)).startswith(
            "Gear for 1.2"
        )
        await proposals.accept(s, owner, slug, prop.id)
        names = [g["name"] for g in await svc.shot_gear(s, owner, slug, "1.2")]
        assert names == ["Tripod", "Mini", "Zoom 24-70"]
        assert extra.id  # the tripod resolved by its name, case-insensitively


async def test_assign_gear_validation_and_unknown_names(scope, owner, example_v0):
    async with scope(owner) as s:
        slug, *_ = await _setup(s, owner, example_v0)
        for data in ({"code": "1.1"}, {"code": "1.1", "items": [], "kit": None}):
            with pytest.raises(ValidationError):
                await proposals.propose(
                    s,
                    owner,
                    slug,
                    ProposalIn(request="x", changes=[ChangeIn(op="assign_gear", data=data)]),
                )
        with pytest.raises(SchemaError):  # same schema errors as the other operations
            await proposals.propose(
                s,
                owner,
                slug,
                ProposalIn(
                    request="x",
                    changes=[
                        ChangeIn(op="assign_gear", data={"code": "1.1", "items": ["a"], "extra": 1})
                    ],
                ),
            )
        bad = await proposals.propose(
            s,
            owner,
            slug,
            ProposalIn(
                request="x",
                changes=[
                    ChangeIn(op="assign_gear", data={"code": "1.2", "items": ["No such piece"]})
                ],
            ),
        )
        with pytest.raises(NotFoundError):
            await proposals.accept(s, owner, slug, bad.id)


async def test_guide_appends_generated_lines_with_stable_keys_and_hides_private_fields(
    scope, owner, example_v0
):
    async with scope(owner) as s:
        slug, lens, bat, d = await _setup(s, owner, example_v0)
        doc = await exchange.export_project(s, owner, slug)
    data = guide.build_guide_data(doc, checklists={"before_leaving": ["Baterías", "Baterías"]})
    assert data["before"][:2] == ["Baterías", "Baterías"]
    assert data["before_keys"][0] != data["before_keys"][1]
    generated = data["before"][2:]
    assert "Cargar Bat <b>1</b> (12 ciclos)" in generated
    assert "Mirar el mapa de zonas geográficas del dron" in generated
    assert len(data["before"]) == len(data["before_keys"]) == len(set(data["before_keys"]))
    assert f"g:charge.{bat.id}" in data["before_keys"] and "g:drone_zones" in data["before_keys"]
    card = next(c for c in data["shots"] if c["code"] == "1.1")
    assert card["gear"][0] == {"name": "Zoom 24-70", "summary": "24–70 mm f/2.8"}
    assert next(c for c in data["shots"] if c["code"] == "1.2")["gear"] == []
    html = guide.render_guide(data)
    for forbidden in (SERIAL, REGISTRATION, NOTE):
        assert forbidden not in html
    assert messages.ES["guide.gear"] in html
    # English guide: the generated lines come from the English catalogue
    doc["project"]["language"] = "en"
    assert "Charge Bat <b>1</b> (12 cycles)" in guide.build_guide_data(doc)["before"]


async def test_guide_skips_gear_of_shots_already_shot(scope, owner, example_v0):
    async with scope(owner) as s:
        slug, *_ = await _setup(s, owner, example_v0)
        doc = await exchange.export_project(s, owner, slug)
    doc["shots"][0]["shoot_status"] = "shot"
    data = guide.build_guide_data(doc)
    assert data["before"] == []  # nothing pending uses gear; the card still lists it
    assert next(c for c in data["shots"] if c["code"] == "1.1")["gear"]


async def test_day_plan_adds_gear_conflicts_and_the_checklist(scope, owner, example_v0):
    now = datetime(2026, 11, 22, 9, 0, tzinfo=UTC)
    async with scope(owner) as s:
        slug, lens, bat, d = await _setup(s, owner, example_v0)
        plan = await day_plan_svc.day_plan(
            s, owner, slug, weather_svc.WeatherSource(), on=date(2026, 11, 25), now=now
        )
        kinds = {c["kind"] for c in plan["conflicts"]}
        assert {"drone_registration_missing", "drone_permit_unlinked"} <= kinds
        assert plan["gear_checklist"]["shots"] == ["1.1"]
        keys = [x["key"] for x in plan["gear_checklist"]["lines"]]
        assert f"charge.{bat.id}" in keys and "drone_zones" in keys
        shot = next(x for x in plan["shots"] if x["code"] == "1.1")
        assert shot["gear"][0]["name"] == "Zoom 24-70"
        assert SERIAL not in json.dumps(plan, default=str)
        await svc.create_document(
            s, owner, GearDocumentIn(kind="operator_registration", valid_until=date(2026, 12, 31))
        )
        again = await day_plan_svc.day_plan(
            s, owner, slug, weather_svc.WeatherSource(), on=date(2026, 11, 25), now=now
        )
        assert "drone_registration_missing" not in {c["kind"] for c in again["conflicts"]}
        # shots without gear leave the plan exactly as before: no gear conflicts, empty checklist
        assert all(c["kind"] in kinds | {"drone_permit_unlinked"} for c in again["conflicts"])
        assert (await s.execute(select(func.count()).select_from(GearItem))).scalar_one() == 3
