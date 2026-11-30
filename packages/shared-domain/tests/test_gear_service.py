# SPDX-License-Identifier: AGPL-3.0-or-later
"""Gear catalogue service (ADR-031): pieces, kits, shot gear, papers, isolation and roles."""

from datetime import date
import uuid

import pytest
from sqlalchemy import func, select

from lightwake_domain import exchange
from lightwake_domain.auth import Actor
from lightwake_domain.enums import Role
from lightwake_domain.errors import ConflictError, ForbiddenError, NotFoundError, ValidationError
from lightwake_domain.persistence.models import (
    Asset,
    GearDocument,
    GearItem,
    GearKit,
    GearKitItem,
    GearMaintenance,
    ShotGear,
)
from lightwake_domain.schemas import (
    GearDocumentIn,
    GearFromCatalogIn,
    GearImportIn,
    GearImportLineIn,
    GearItemIn,
    GearItemPatch,
    GearKitIn,
    GearKitPatch,
    GearMaintenanceIn,
    ShotGearIn,
)
from lightwake_domain.services import gear as svc
from lightwake_domain.services import gear_photo as photo_svc
from lightwake_domain.testing import grant_project

SERIAL = "SN-TOP-SECRET-0042"
REGISTRATION = "ESP-REG-777-PRIVATE"


def _as(actor: Actor, role: Role) -> Actor:
    return Actor(workspace_id=actor.workspace_id, user_id=f"u-{role}", role=role)


def lens(name: str = "Zoom 24-70", **kw) -> GearItemIn:
    return GearItemIn(
        category="lens",
        name=name,
        specs={"focal_min_mm": 24, "focal_max_mm": 70, "aperture_max": 2.8},
        **kw,
    )


def drone(name: str = "Mini", **kw) -> GearItemIn:
    kw.setdefault("weight_g", 249)
    kw.setdefault("drone_class", "C0")
    return GearItemIn(category="drone", name=name, **kw)


async def _project(s, owner, example_v0) -> str:
    return (await exchange.import_v0(s, owner, example_v0)).slug


async def _gear_asset(s, actor: Actor) -> uuid.UUID:
    asset = Asset(workspace_id=actor.workspace_id, kind="gear_photo", key="k", mime="image/jpeg")
    s.add(asset)
    await s.flush()
    return asset.id


async def _count(s, model) -> int:
    return (await s.execute(select(func.count()).select_from(model))).scalar_one()


# ── pieces ──────────────────────────────────────────────────────────────────


async def test_create_list_update_and_the_public_subset(scope, owner):
    async with scope(owner) as s:
        item = await svc.create_item(
            s, owner, lens(serial_number=SERIAL, notes="private", external_key="k1")
        )
        out = svc.item_out(item)
        assert out["summary"] == "24–70 mm f/2.8" and out["serial_number"] == SERIAL
        public = svc.item_out(item, private=False)
        for key in ("serial_number", "aircraft_registration", "notes", "external_key"):
            assert key not in public
        assert public["name"] == "Zoom 24-70" and public["photo_url"] is None
        with pytest.raises(ConflictError):
            await svc.create_item(s, owner, lens("otro", external_key="k1"))
        await svc.update_item(s, owner, item.id, GearItemPatch(status="in_repair", notes=None))
        with pytest.raises(ValidationError):
            await svc.update_item(s, owner, item.id, GearItemPatch(name=None))
        rows = await svc.list_items(s, owner, status="in_repair", q="24-70")
        assert [r["id"] for r in rows] == [str(item.id)] and rows[0]["notes"] is None
        assert await svc.list_items(s, owner, category="drone") == []


async def test_catalogue_quantity_import_and_idempotent_upsert(scope, owner):
    async with scope(owner) as s:
        made = await svc.create_from_catalog(
            s, owner, GearFromCatalogIn(catalog_key="dji-mini-4-pro", quantity=2)
        )
        assert [m.name.endswith("#2") for m in made] == [False, True]
        assert made[0].catalog_key == "dji-mini-4-pro" and made[0].weight_g
        with pytest.raises(ValidationError):
            await svc.create_from_catalog(
                s,
                owner,
                GearFromCatalogIn(catalog_key="dji-mini-4-pro", quantity=2, serial_number="x"),
            )
        with pytest.raises(NotFoundError):
            await svc.create_from_catalog(s, owner, GearFromCatalogIn(catalog_key="nope"))
        preview = svc.import_preview(owner, "2x batería Mini 4 Pro\nSony A7 IV SN 1234567")
        assert [p["quantity"] for p in preview][:1] == [2]
        got = await svc.import_commit(
            s,
            owner,
            GearImportIn(lines=[GearImportLineIn(category="accessory", name="Correa", quantity=2)]),
        )
        assert [g.name for g in got] == ["Correa", "Correa #2"]
        one = await svc.upsert_items(s, owner, [lens(external_key="ext")])
        two = await svc.upsert_items(s, owner, [lens("Renamed", external_key="ext")])
        assert one[0].id == two[0].id and two[0].name == "Renamed"
        a = await svc.upsert_items(s, owner, [drone("D", serial_number="S1")])
        b = await svc.upsert_items(s, owner, [drone("D2", serial_number="S1")])
        assert a[0].id == b[0].id
        assert svc.catalog_search(owner, "mini 4", "drone")


async def test_maintenance_moves_firmware_and_service_but_not_the_status(scope, owner):
    async with scope(owner) as s:
        item = await svc.create_item(s, owner, drone(status="needs_attention"))
        await svc.add_maintenance(
            s,
            owner,
            item.id,
            GearMaintenanceIn(kind="firmware", done_on=date(2026, 11, 1), firmware_version="1.2"),
        )
        await svc.add_maintenance(
            s,
            owner,
            item.id,
            GearMaintenanceIn(
                kind="repair", done_on=date(2026, 11, 2), next_due_on=date(2027, 1, 5)
            ),
        )
        assert item.firmware_version == "1.2" and item.firmware_checked_on == date(2026, 11, 1)
        assert item.next_service_on == date(2027, 1, 5) and item.status == "needs_attention"
        detail = await svc.get_item(s, owner, item.id, today=date(2026, 11, 3))
        assert [m["kind"] for m in detail["maintenance"]] == ["repair", "firmware"]


async def test_delete_item_takes_its_own_papers_with_it(scope, owner, example_v0):
    async with scope(owner) as s:
        slug = await _project(s, owner, example_v0)
        d = await svc.create_item(s, owner, drone())
        cam = await svc.create_item(s, owner, GearItemIn(category="camera", name="Cam"))
        await svc.create_document(
            s, owner, GearDocumentIn(kind="insurance", item_id=d.id, valid_until=date(2027, 1, 1))
        )
        await svc.create_document(s, owner, GearDocumentIn(kind="operator_registration"))
        await svc.create_kit(s, owner, GearKitIn(name="K", item_ids=[d.id, cam.id]))
        await svc.set_shot_gear(s, owner, slug, "1.1", ShotGearIn(item_ids=[d.id, cam.id]))
        await svc.delete_item(s, owner, d.id)
        docs = await svc.list_documents(s, owner)
        assert [x["kind"] for x in docs] == [
            "operator_registration"
        ]  # not turned into a general one
        assert [i["name"] for i in await svc.shot_gear(s, owner, slug, "1.1")] == ["Cam"]
        assert [i["name"] for i in (await svc.list_kits(s, owner))[0]["items"]] == ["Cam"]


# ── kits and shot gear ──────────────────────────────────────────────────────


async def test_kits_expand_into_shots_without_being_stored_there(scope, owner, example_v0):
    async with scope(owner) as s:
        slug = await _project(s, owner, example_v0)
        a = await svc.create_item(s, owner, lens("A"))
        b = await svc.create_item(s, owner, lens("B"))
        c = await svc.create_item(s, owner, lens("C"))
        kit = await svc.create_kit(s, owner, GearKitIn(name="Interview", item_ids=[a.id, b.id]))
        with pytest.raises(ConflictError):
            await svc.create_kit(s, owner, GearKitIn(name="Interview"))
        await svc.set_shot_gear(s, owner, slug, "1.1", ShotGearIn(item_ids=[c.id, a.id]))
        got = await svc.add_kit_to_shot(s, owner, slug, "1.1", uuid.UUID(kit["id"]))
        assert [i["name"] for i in got] == ["C", "A", "B"]  # appended, not repeated
        await svc.update_kit(s, owner, kit["id"], GearKitPatch(item_ids=[c.id]))
        assert [i["name"] for i in await svc.shot_gear(s, owner, slug, "1.1")] == ["C", "A", "B"]
        added = await svc.add_to_shot(s, owner, slug, "1.2", ["a", str(b.id)], "interview")
        assert [i["name"] for i in added] == ["A", "B", "C"]
        with pytest.raises(NotFoundError):
            await svc.add_to_shot(s, owner, slug, "1.2", ["Does not exist"], None)
        with pytest.raises(ValidationError):
            await svc.add_to_shot(s, owner, slug, "1.2", [], None)
        await svc.create_item(s, owner, lens("A"))  # now two pieces are called A
        with pytest.raises(ValidationError):
            await svc.add_to_shot(s, owner, slug, "1.3", ["A"], None)
        await svc.delete_kit(s, owner, kit["id"])
        assert len(await svc.shot_gear(s, owner, slug, "1.1")) == 3


async def test_alerts_and_unavailable_pieces_with_pending_shots(scope, owner, example_v0):
    async with scope(owner) as s:
        slug = await _project(s, owner, example_v0)
        cam = await svc.create_item(s, owner, GearItemIn(category="camera", name="Cam"))
        await svc.set_shot_gear(s, owner, slug, "1.1", ShotGearIn(item_ids=[cam.id]))
        await svc.update_item(s, owner, cam.id, GearItemPatch(status="in_repair"))
        kinds = {a["kind"] for a in await svc.alerts(s, owner, date(2026, 11, 25))}
        assert "unavailable_assigned" in kinds and "firmware_unknown" in kinds
        detail = await svc.get_item(s, owner, cam.id, today=date(2026, 11, 25))
        assert detail["shots"][0]["code"] == "1.1" and detail["alerts"]


async def test_checklist_follows_the_dates_of_the_shots(scope, owner, example_v0):
    async with scope(owner) as s:
        slug = await _project(s, owner, example_v0)
        bat = await svc.create_item(
            s, owner, GearItemIn(category="battery", name="Bat", charge_cycles=37)
        )
        d = await svc.create_item(s, owner, drone())
        await svc.set_shot_gear(s, owner, slug, "1.1", ShotGearIn(item_ids=[bat.id]))
        await svc.set_shot_gear(s, owner, slug, "1.2", ShotGearIn(item_ids=[d.id, bat.id]))
        from lightwake_domain.schemas import ShotIn
        from lightwake_domain.services import projects as projects_svc

        await projects_svc.upsert_shots(
            s, owner, slug, [ShotIn(code="1.2", window={"dates": ["2026-11-26"]})]
        )
        everything = await svc.checklist(s, owner, slug, None)
        assert {"1.1", "1.2"} <= set(everything["shots"]) and everything["date"] is None
        on_25 = await svc.checklist(s, owner, slug, date(2026, 11, 25))
        assert "1.2" not in on_25["shots"] and "1.1" in on_25["shots"]
        keys = [x["key"] for x in everything["lines"]]
        assert f"charge.{bat.id}" in keys and "drone_zones" in keys
        assert len(keys) == len(set(keys))
        assert all("serial_number" not in i for i in everything["items"])


async def test_drone_check_names_the_regime_and_the_papers(scope, owner, example_v0):
    async with scope(owner) as s:
        slug = await _project(s, owner, example_v0)
        d = await svc.create_item(s, owner, drone(serial_number=SERIAL))
        await svc.set_shot_gear(s, owner, slug, "1.1", ShotGearIn(item_ids=[d.id]))
        out = await svc.drone_check(s, owner, slug, "1.1", date(2026, 11, 25))
        assert out["drones"][0]["profile"]["summary_key"] == "a1_light"
        kinds = {c["kind"] for c in out["conflicts"]}
        assert {"drone_registration_missing", "drone_permit_unlinked"} <= kinds
        assert SERIAL not in repr(out)
        await svc.create_document(
            s, owner, GearDocumentIn(kind="operator_registration", valid_until=date(2026, 12, 31))
        )
        out = await svc.drone_check(s, owner, slug, "1.1", date(2026, 11, 25))
        assert "drone_registration_missing" not in {c["kind"] for c in out["conflicts"]}
        assert out["documents"][0]["state"] == "valid"
        late = await svc.drone_check(s, owner, slug, "1.1", date(2027, 2, 1))
        assert "drone_registration_expired" in {c["kind"] for c in late["conflicts"]}


# ── isolation: ids from another workspace are never trusted ─────────────────


async def test_ids_from_another_workspace_are_refused_and_nothing_is_written(
    scope, owner, stranger, example_v0
):
    async with scope(stranger) as t:
        theirs = await svc.create_item(t, stranger, lens("Theirs"))
        their_kit = await svc.create_kit(
            t, stranger, GearKitIn(name="Theirs", item_ids=[theirs.id])
        )
        their_asset = await _gear_asset(t, stranger)
    async with scope(owner) as s:
        slug = await _project(s, owner, example_v0)
        mine = await svc.create_item(s, owner, lens("Mine"))
        before = {
            m: await _count(s, m)
            for m in (GearKit, GearKitItem, ShotGear, GearDocument, GearMaintenance)
        }
        attempts = [
            svc.create_kit(s, owner, GearKitIn(name="K", item_ids=[theirs.id])),
            svc.update_kit(s, owner, their_kit["id"], GearKitPatch(name="x")),
            svc.set_shot_gear(s, owner, slug, "1.1", ShotGearIn(item_ids=[mine.id, theirs.id])),
            svc.add_to_shot(s, owner, slug, "1.1", [str(theirs.id)], None),
            svc.add_kit_to_shot(s, owner, slug, "1.1", uuid.UUID(their_kit["id"])),
            svc.create_document(s, owner, GearDocumentIn(kind="insurance", item_id=theirs.id)),
            svc.add_maintenance(
                s, owner, theirs.id, GearMaintenanceIn(kind="check", done_on=date(2026, 1, 1))
            ),
            svc.set_photo(s, owner, mine.id, their_asset),
            svc.update_item(s, owner, mine.id, GearItemPatch(photo_asset_id=their_asset)),
            svc.get_item(s, owner, theirs.id),
            svc.update_item(s, owner, theirs.id, GearItemPatch(name="hijack")),
            svc.delete_item(s, owner, theirs.id),
        ]
        for coro in attempts:
            with pytest.raises(NotFoundError):
                await coro
        assert {m: await _count(s, m) for m in before} == before
        assert await svc.shot_gear(s, owner, slug, "1.1") == []
        assert mine.photo_asset_id is None
    async with scope(stranger) as t:
        assert (await t.get(GearItem, theirs.id)).name == "Theirs"


async def test_a_photo_must_be_a_gear_photo_of_this_workspace(scope, owner):
    async with scope(owner) as s:
        item = await svc.create_item(s, owner, lens())
        other = Asset(workspace_id=owner.workspace_id, kind="frame", key="f", mime="image/png")
        s.add(other)
        await s.flush()
        with pytest.raises(ValidationError):
            await svc.set_photo(s, owner, item.id, other.id)
        ok = await svc.set_photo(s, owner, item.id, await _gear_asset(s, owner))
        assert svc.item_out(ok)["photo_url"] == f"/v1/assets/{ok.photo_asset_id}"


async def test_remove_photo_unlinks_only_and_is_idempotent(scope, owner):
    async with scope(owner) as s:
        item = await svc.create_item(s, owner, lens())
        asset_id = await _gear_asset(s, owner)
        out = svc.item_out(await svc.set_photo(s, owner, item.id, asset_id))
        assert out["photo_thumb_url"] == f"/v1/assets/{asset_id}?w=320"
        assert out["photo_medium_url"] == f"/v1/assets/{asset_id}?w=640"
        gone = svc.item_out(await svc.remove_photo(s, owner, item.id))
        assert gone["photo_asset_id"] is None and gone["photo_thumb_url"] is None
        assert gone["photo_medium_url"] is None
        assert (await s.get(Asset, asset_id)) is not None  # the original's row stays
        await svc.remove_photo(s, owner, item.id)  # again: nothing to do, no error


async def test_a_viewer_cannot_remove_a_photo(scope, owner):
    viewer = _as(owner, Role.VIEWER)
    async with scope(owner) as s:
        item = await svc.create_item(s, owner, lens())
        await svc.set_photo(s, owner, item.id, await _gear_asset(s, owner))
        item_id = item.id
    async with scope(viewer) as s:
        with pytest.raises(ForbiddenError):
            await svc.remove_photo(s, viewer, item_id)


def test_photo_link_shape_is_checked_before_anything_is_queued():
    ok = photo_svc.clean_url(" https://cdn.example.test/a/b.jpg?x=1#frag ")
    assert ok == "https://cdn.example.test/a/b.jpg?x=1"
    for bad in ("", "ftp://x.test/a.jpg", "javascript:alert(1)", "https://u:p@x.test/a.jpg",
                "https:///a.jpg", "x" * 2100):  # fmt: skip
        with pytest.raises(ValidationError):
            photo_svc.clean_url(bad)
    assert photo_svc.source_name("https://cdn.example.test/a/b.jpg?token=secret") == (
        "https://cdn.example.test/a/b.jpg"
    )


# ── roles ───────────────────────────────────────────────────────────────────


def _calls(s, who: Actor, slug: str, item_id: uuid.UUID, kit_id: uuid.UUID, doc_id: uuid.UUID):
    code = "1.1"
    return {
        "read": [
            svc.list_items(s, who),
            svc.get_item(s, who, item_id),
            svc.list_kits(s, who),
            svc.list_documents(s, who),
            svc.alerts(s, who, date(2026, 11, 25)),
            svc.shot_gear(s, who, slug, code),
            svc.checklist(s, who, slug, None),
            svc.drone_check(s, who, slug, code, None),
        ],
        "write": [
            svc.create_item(s, who, lens("w")),
            svc.create_from_catalog(s, who, GearFromCatalogIn(catalog_key="dji-mini-4-pro")),
            svc.update_item(s, who, item_id, GearItemPatch(status="lost")),
            svc.delete_item(s, who, item_id),
            svc.upsert_items(s, who, [lens("u")]),
            svc.import_commit(
                s, who, GearImportIn(lines=[GearImportLineIn(category="accessory", name="x")])
            ),
            svc.set_photo(s, who, item_id, uuid.uuid4()),
            svc.create_kit(s, who, GearKitIn(name="n")),
            svc.update_kit(s, who, kit_id, GearKitPatch(name="m")),
            svc.delete_kit(s, who, kit_id),
            svc.add_maintenance(
                s, who, item_id, GearMaintenanceIn(kind="check", done_on=date(2026, 1, 1))
            ),
            svc.create_document(s, who, GearDocumentIn(kind="other")),
            svc.update_document(s, who, doc_id, GearDocumentIn(kind="other")),
            svc.delete_document(s, who, doc_id),
            svc.set_shot_gear(s, who, slug, code, ShotGearIn()),
            svc.add_kit_to_shot(s, who, slug, code, kit_id),
            svc.add_to_shot(s, who, slug, code, [str(item_id)], None),
        ],
    }


async def test_client_is_refused_everywhere_and_viewer_only_reads(
    scope, owner, example_v0, member_of
):
    viewer = await member_of(owner, Role.VIEWER, "u-viewer", projects=[])
    async with scope(owner) as s:
        slug = await _project(s, owner, example_v0)
        await grant_project(s, owner, slug, viewer)
        item = await svc.create_item(s, owner, lens())
        kit = await svc.create_kit(s, owner, GearKitIn(name="K", item_ids=[item.id]))
        doc = await svc.create_document(s, owner, GearDocumentIn(kind="other"))
        counts = {m: await _count(s, m) for m in (GearItem, GearKit, GearDocument, ShotGear)}
        client = _as(owner, Role.CLIENT)
        every = _calls(s, client, slug, item.id, uuid.UUID(kit["id"]), doc.id)
        for coro in every["read"] + every["write"]:
            with pytest.raises(ForbiddenError):
                await coro
        for sync_call in (
            lambda: svc.import_preview(client, "x"),
            lambda: svc.catalog_search(client, "x"),
        ):
            with pytest.raises(ForbiddenError):
                sync_call()
        as_viewer = _calls(s, viewer, slug, item.id, uuid.UUID(kit["id"]), doc.id)
        for coro in as_viewer["read"]:
            await coro
        assert svc.import_preview(viewer, "2x algo") and svc.catalog_search(viewer, "mini")
        for coro in as_viewer["write"]:
            with pytest.raises(ForbiddenError):
                await coro
        assert {m: await _count(s, m) for m in counts} == counts


async def test_computed_profile_pending_shots_and_kit_checklist(scope, owner, example_v0):
    async with scope(owner) as s:
        slug = await _project(s, owner, example_v0)
        d = await svc.create_item(s, owner, drone("Drone one"))
        cam = await svc.create_item(s, owner, GearItemIn(category="camera", name="Cam"))
        spare = await svc.create_item(s, owner, GearItemIn(category="camera", name="Spare"))
        await svc.set_shot_gear(s, owner, slug, "1.1", ShotGearIn(item_ids=[d.id, cam.id]))
        await svc.set_shot_gear(s, owner, slug, "1.2", ShotGearIn(item_ids=[cam.id]))
        rows = {r["name"]: r for r in await svc.list_items(s, owner)}
        assert rows["Drone one"]["profile"]["summary_key"] == "a1_light"
        assert rows["Drone one"]["profile"]["subcategories"] == ["A1"] or rows["Drone one"][
            "profile"
        ]["subcategories"] == ("A1",)
        assert rows["Cam"]["profile"] is None
        assert (rows["Drone one"]["pending_shots"], rows["Cam"]["pending_shots"]) == (1, 2)
        assert rows["Spare"]["pending_shots"] == 0
        detail = await svc.get_item(s, owner, cam.id, today=date(2026, 11, 25))
        assert detail["pending_shots"] == 2 and detail["profile"] is None
        # an unknown weight has no regime
        bare = await svc.create_item(
            s, owner, GearItemIn(category="drone", name="Bare", weight_g=None)
        )
        assert (await svc.get_item(s, owner, bare.id))["profile"] is None

        kit = await svc.create_kit(
            s, owner, GearKitIn(name="Day kit", item_ids=[d.id, cam.id, spare.id])
        )
        keys = [line["key"] for line in kit["checklist"]]
        assert "drone_zones" in keys and any(k.endswith(str(cam.id)) for k in keys)
        assert set(kit["checklist"][0]) == {"key", "text_key", "params", "item_ids"}
        assert kit["used_in_shots"] == 2  # 1.1 and 1.2, each counted once
        empty = await svc.create_kit(s, owner, GearKitIn(name="Empty", item_ids=[spare.id]))
        assert empty["used_in_shots"] == 0
        [listed] = [k for k in await svc.list_kits(s, owner) if k["name"] == "Day kit"]
        assert listed["used_in_shots"] == 2
        # the public (kit) item stays free of private fields
        for item in kit["items"]:
            assert "serial_number" not in item and "notes" not in item
        updated = await svc.update_kit(s, owner, kit["id"], GearKitPatch(item_ids=[spare.id]))
        assert updated["used_in_shots"] == 0
