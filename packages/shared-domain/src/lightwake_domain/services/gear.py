# SPDX-License-Identifier: AGPL-3.0-or-later
"""Gear catalogue service (ADR-031): pieces, kits, the gear of each shot, maintenance, papers.

The rules live in `lightwake_domain.gear` (pure); this module reads rows, builds facts and calls
them. Nothing computed is stored. Every id a client supplies (piece, kit, photo asset, document
piece) is looked up through the RLS-scoped session within the actor's workspace BEFORE anything is
inserted: foreign keys are not subject to row-level security, so the lookup is the guard.

This module may import only the PURE `lightwake_domain.day_plan` (services/day_plan imports this
one). Role.CLIENT is refused everywhere: reads need viewer, writes need editor.
"""

from collections.abc import Iterable, Sequence
from dataclasses import asdict
from datetime import UTC, date, datetime
from typing import Any
import uuid
from zoneinfo import ZoneInfo

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_domain import day_plan as plan_rules
from lightwake_domain import gear as rules
from lightwake_domain import gear_catalog, live
from lightwake_domain.auth import Actor
from lightwake_domain.enums import AssetKind, GearCategory, Role
from lightwake_domain.errors import ConflictError, NotFoundError, ValidationError
from lightwake_domain.persistence.models import (
    Asset,
    GearDocument,
    GearItem,
    GearKit,
    GearKitItem,
    GearMaintenance,
    Part,
    Permit,
    Project,
    Shot,
    ShotGear,
    ShotPermit,
)
from lightwake_domain.schemas import (
    SHOT_GEAR_MAX,
    GearDocumentIn,
    GearFromCatalogIn,
    GearImportIn,
    GearItemIn,
    GearItemPatch,
    GearKitIn,
    GearKitPatch,
    GearMaintenanceIn,
    ShotGearIn,
    ShotsGearIn,
    ShotsGearRemoveIn,
)
from lightwake_domain.services import access, gear_models
from lightwake_domain.services.common import (
    audit,
    get_project,
    get_shot_by_code,
    shot_code,
    shots_by_code,
)

_CATEGORY_ORDER = {c.value: n for n, c in enumerate(GearCategory)}
_PRIVATE_KEYS = ("serial_number", "aircraft_registration", "notes", "external_key")
_NOT_NULL = frozenset({"category", "name", "status", "specs"})
_COLUMNS = (
    "category",
    "name",
    "brand",
    "model",
    "serial_number",
    "status",
    "purchased_on",
    "notes",
    "specs",
    "drone_class",
    "weight_g",
    "aircraft_registration",
    "charge_cycles",
    "cycle_limit",
    "firmware_version",
    "firmware_checked_on",
    "next_service_on",
)


# ── Output shapes ───────────────────────────────────────────────────────────


def _iso(value: date | datetime | None) -> str | None:
    return value.isoformat() if value else None


def item_facts(item: GearItem, latest_firmware: str | None = None) -> rules.ItemFacts:
    return rules.ItemFacts(
        id=str(item.id),
        category=item.category,
        name=item.name,
        status=item.status,
        drone_class=item.drone_class,
        weight_g=item.weight_g,
        charge_cycles=item.charge_cycles,
        cycle_limit=item.cycle_limit,
        firmware_checked_on=item.firmware_checked_on,
        next_service_on=item.next_service_on,
        specs=dict(item.specs or {}),
        firmware_version=item.firmware_version,
        latest_firmware=latest_firmware,
    )


PHOTO_THUMB_WIDTH = 320
PHOTO_MEDIUM_WIDTH = 640


def photo_url(asset_id: uuid.UUID | None, width: int) -> str | None:
    return f"/v1/assets/{asset_id}?w={width}" if asset_id else None


def item_out(
    item: GearItem, *, private: bool = True, pending_shots: int | None = None
) -> dict[str, Any]:
    """Every column plus `summary` and `photo_url`. `private=False` leaves out what must never
    travel beyond the owner's screens: serial, aircraft registration, notes, external key."""
    out: dict[str, Any] = {
        "id": str(item.id),
        "category": item.category,
        "name": item.name,
        "brand": item.brand,
        "model": item.model,
        "catalog_key": item.catalog_key,
        "serial_number": item.serial_number,
        "status": item.status,
        "purchased_on": _iso(item.purchased_on),
        "notes": item.notes,
        "specs": dict(item.specs or {}),
        "photo_asset_id": str(item.photo_asset_id) if item.photo_asset_id else None,
        "photo_url": f"/v1/assets/{item.photo_asset_id}" if item.photo_asset_id else None,
        # sized renditions (ADR-028): the asset route picks AVIF/WebP at the width asked, and falls
        # back to the original until the worker has made them
        "photo_thumb_url": photo_url(item.photo_asset_id, PHOTO_THUMB_WIDTH),
        "photo_medium_url": photo_url(item.photo_asset_id, PHOTO_MEDIUM_WIDTH),
        "drone_class": item.drone_class,
        "weight_g": item.weight_g,
        "aircraft_registration": item.aircraft_registration,
        "charge_cycles": item.charge_cycles,
        "cycle_limit": item.cycle_limit,
        "firmware_version": item.firmware_version,
        "firmware_checked_on": _iso(item.firmware_checked_on),
        "next_service_on": _iso(item.next_service_on),
        "external_key": item.external_key,
        "summary": rules.summary(
            item.category, dict(item.specs or {}), item.drone_class, item.weight_g
        ),
        "created_at": _iso(item.created_at),
        "updated_at": _iso(item.updated_at),
    }
    # computed on read, never stored: the regime a drone's weight and class fall into
    profile = (
        rules.open_category(item.weight_g, item.drone_class) if item.category == "drone" else None
    )
    out["profile"] = asdict(profile) if profile else None
    if pending_shots is not None:
        out["pending_shots"] = pending_shots
    if not private:
        for k in _PRIVATE_KEYS:
            out.pop(k, None)
    return out


def _sorted(items: Iterable[GearItem]) -> list[GearItem]:
    return sorted(
        items,
        key=lambda i: (_CATEGORY_ORDER.get(i.category, 99), i.name.casefold(), str(i.id)),
    )


def _document_out(doc: GearDocument, today: date) -> dict[str, Any]:
    return {
        "id": str(doc.id),
        "kind": doc.kind,
        "holder": doc.holder,
        "number": doc.number,
        "issuer": doc.issuer,
        "valid_until": _iso(doc.valid_until),
        "item_id": str(doc.item_id) if doc.item_id else None,
        "notes": doc.notes,
        "state": rules.doc_state(doc.valid_until, today),
    }


def _document_facts(doc: GearDocument) -> rules.DocumentFacts:
    return rules.DocumentFacts(
        id=str(doc.id),
        kind=doc.kind,
        valid_until=doc.valid_until,
        item_id=str(doc.item_id) if doc.item_id else None,
    )


def _today() -> date:
    return datetime.now(UTC).date()


# ── Scoped lookups (the guard for every client-supplied id) ─────────────────


async def _item(session: AsyncSession, actor: Actor, item_id: uuid.UUID | str) -> GearItem:
    try:
        iid = item_id if isinstance(item_id, uuid.UUID) else uuid.UUID(str(item_id))
    except ValueError as exc:
        raise NotFoundError("gear item not found", item=str(item_id)) from exc
    item = (
        await session.execute(
            select(GearItem).where(GearItem.id == iid, GearItem.workspace_id == actor.workspace_id)
        )
    ).scalar_one_or_none()
    if item is None:
        raise NotFoundError("gear item not found", item=str(item_id))
    return item


async def _items(
    session: AsyncSession, actor: Actor, ids: Sequence[uuid.UUID | str]
) -> list[GearItem]:
    """The pieces, in the order given and without repeats; any id outside the workspace fails."""
    out: list[GearItem] = []
    seen: set[str] = set()
    for raw in ids:
        key = str(raw)
        if key in seen:
            continue
        seen.add(key)
        out.append(await _item(session, actor, raw))
    return out


async def _kit(session: AsyncSession, actor: Actor, ref: uuid.UUID | str) -> GearKit:
    stmt = select(GearKit).where(GearKit.workspace_id == actor.workspace_id)
    try:
        stmt = stmt.where(GearKit.id == (ref if isinstance(ref, uuid.UUID) else uuid.UUID(ref)))
    except ValueError:
        stmt = stmt.where(func.lower(GearKit.name) == str(ref).strip().lower())
    kit = (await session.execute(stmt)).scalar_one_or_none()
    if kit is None:
        raise NotFoundError("gear kit not found", kit=str(ref))
    return kit


async def _asset(session: AsyncSession, actor: Actor, asset_id: uuid.UUID) -> Asset:
    asset = (
        await session.execute(
            select(Asset).where(Asset.id == asset_id, Asset.workspace_id == actor.workspace_id)
        )
    ).scalar_one_or_none()
    if asset is None:
        raise NotFoundError("asset not found", asset=str(asset_id))
    if asset.kind != AssetKind.GEAR_PHOTO:
        raise ValidationError("the photo of a piece must be a gear_photo asset", kind=asset.kind)
    return asset


async def _document(session: AsyncSession, actor: Actor, doc_id: uuid.UUID) -> GearDocument:
    doc = (
        await session.execute(
            select(GearDocument).where(
                GearDocument.id == doc_id, GearDocument.workspace_id == actor.workspace_id
            )
        )
    ).scalar_one_or_none()
    if doc is None:
        raise NotFoundError("gear document not found", document=str(doc_id))
    return doc


async def _pending_counts(session: AsyncSession, actor: Actor) -> dict[str, int]:
    """{item id: pending shots that have it}: one grouped query for the whole workspace."""
    return {
        str(item_id): n
        for item_id, n in (
            await session.execute(
                select(ShotGear.item_id, func.count())
                .join(Shot, Shot.id == ShotGear.shot_id)
                .where(
                    ShotGear.workspace_id == actor.workspace_id,
                    Shot.shoot_status == "pending",
                    access.project_filter(actor, Shot.project_id),
                )
                .group_by(ShotGear.item_id)
            )
        ).all()
    }


async def _all_items(session: AsyncSession, actor: Actor) -> list[GearItem]:
    return list(
        (
            await session.execute(
                select(GearItem).where(GearItem.workspace_id == actor.workspace_id)
            )
        ).scalars()
    )


async def _all_documents(session: AsyncSession, actor: Actor) -> list[GearDocument]:
    return list(
        (
            await session.execute(
                select(GearDocument).where(GearDocument.workspace_id == actor.workspace_id)
            )
        ).scalars()
    )


# ── Pieces ──────────────────────────────────────────────────────────────────


async def list_items(
    session: AsyncSession,
    actor: Actor,
    *,
    category: str | None = None,
    status: str | None = None,
    q: str | None = None,
) -> list[dict[str, Any]]:
    actor.read()
    stmt = select(GearItem).where(GearItem.workspace_id == actor.workspace_id)
    if category:
        stmt = stmt.where(GearItem.category == str(category))
    if status:
        stmt = stmt.where(GearItem.status == str(status))
    rows = _sorted((await session.execute(stmt)).scalars())
    if q and q.strip():
        words = q.casefold().split()
        rows = [
            i
            for i in rows
            if all(
                w
                in " ".join(x for x in (i.name, i.brand, i.model, i.serial_number) if x).casefold()
                for w in words
            )
        ]
    pending = await _pending_counts(session, actor)
    return [item_out(i, pending_shots=pending.get(str(i.id), 0)) for i in rows]


async def get_item(
    session: AsyncSession, actor: Actor, item_id: uuid.UUID | str, *, today: date | None = None
) -> dict[str, Any]:
    """The piece with its kits, the shots it is assigned to, its log, its papers and its alerts."""
    actor.read()
    item = await _item(session, actor, item_id)
    today = today or _today()
    kits = (
        await session.execute(
            select(GearKit.id, GearKit.name)
            .join(GearKitItem, GearKitItem.kit_id == GearKit.id)
            .where(GearKitItem.item_id == item.id, GearKit.workspace_id == actor.workspace_id)
            .order_by(GearKit.name)
        )
    ).all()
    shot_rows = (
        await session.execute(
            select(Project.slug, Project.title, Part.order, Shot.order, Shot.shoot_status)
            .select_from(ShotGear)
            .join(Shot, Shot.id == ShotGear.shot_id)
            .join(Part, Part.id == Shot.part_id)
            .join(Project, Project.id == Shot.project_id)
            .where(
                ShotGear.item_id == item.id,
                Project.workspace_id == actor.workspace_id,
                access.project_filter(actor, Project.id),
            )
            .order_by(Project.title, Part.order, Shot.order)
        )
    ).all()
    maintenance = (
        await session.execute(
            select(GearMaintenance)
            .where(
                GearMaintenance.item_id == item.id,
                GearMaintenance.workspace_id == actor.workspace_id,
            )
            .order_by(GearMaintenance.done_on.desc(), GearMaintenance.created_at.desc())
        )
    ).scalars()
    docs = (
        await session.execute(
            select(GearDocument)
            .where(GearDocument.item_id == item.id, GearDocument.workspace_id == actor.workspace_id)
            .order_by(GearDocument.kind)
        )
    ).scalars()
    own_alerts = [a for a in await alerts(session, actor, today) if a["item_id"] == str(item.id)]
    pending = await _pending_counts(session, actor)
    return {
        **item_out(item, pending_shots=pending.get(str(item.id), 0)),
        "kits": [{"id": str(k), "name": n} for k, n in kits],
        "shots": [
            {
                "project_slug": slug,
                "project_title": title,
                "code": shot_code(po, so),
                "shoot_status": status,
            }
            for slug, title, po, so, status in shot_rows
        ],
        "maintenance": [
            {
                "id": str(m.id),
                "kind": m.kind,
                "done_on": _iso(m.done_on),
                "firmware_version": m.firmware_version,
                "next_due_on": _iso(m.next_due_on),
                "note": m.note,
            }
            for m in maintenance
        ],
        "documents": [_document_out(d, today) for d in docs],
        "alerts": own_alerts,
    }


def _values(data: GearItemIn | GearItemPatch, *, only_set: bool) -> dict[str, Any]:
    fields = data.model_dump(exclude_unset=only_set)
    out = {k: fields[k] for k in _COLUMNS if k in fields}
    for k in ("category", "status", "drone_class"):
        if out.get(k) is not None:
            out[k] = str(out[k])
    return out


async def _check_external_key(
    session: AsyncSession, actor: Actor, key: str, *, other_than: uuid.UUID | None = None
) -> GearItem | None:
    found = (
        await session.execute(
            select(GearItem).where(
                GearItem.workspace_id == actor.workspace_id, GearItem.external_key == key
            )
        )
    ).scalar_one_or_none()
    if found is not None and found.id != other_than:
        return found
    return None


async def create_item(session: AsyncSession, actor: Actor, data: GearItemIn) -> GearItem:
    actor.write()
    if data.external_key and await _check_external_key(session, actor, data.external_key):
        raise ConflictError("a piece with this external key exists", key=data.external_key)
    item = GearItem(
        workspace_id=actor.workspace_id,
        catalog_key=data.catalog_key,
        external_key=data.external_key,
        **_values(data, only_set=False),
    )
    session.add(item)
    await session.flush()
    audit(session, actor, "gear.created", str(item.id), name=item.name)
    return item


def _numbered(base: str, n: int) -> str:
    return base if n == 1 else f"{base} #{n}"


async def create_from_catalog(
    session: AsyncSession, actor: Actor, data: GearFromCatalogIn
) -> list[GearItem]:
    actor.write()
    if data.quantity > 1 and data.serial_number:
        raise ValidationError("one serial number cannot belong to several pieces")
    instance = await gear_models.accepted_by_key(session, actor, data.catalog_key)
    if instance is not None:
        base = gear_models.item_in_from_model(instance).model_copy(
            update={
                "name": data.name or f"{instance.brand} {instance.model}".strip(),
                "serial_number": data.serial_number,
                "purchased_on": data.purchased_on,
            }
        )
    else:
        model = gear_catalog.by_key(data.catalog_key)
        if model is None:
            raise NotFoundError("unknown catalogue model", key=data.catalog_key)
        base = gear_catalog.as_item_in(
            model, name=data.name, serial_number=data.serial_number, purchased_on=data.purchased_on
        )
    out = []
    for n in range(1, data.quantity + 1):
        out.append(
            await create_item(
                session, actor, base.model_copy(update={"name": _numbered(base.name, n)})
            )
        )
    return out


async def update_item(
    session: AsyncSession, actor: Actor, item_id: uuid.UUID | str, patch: GearItemPatch
) -> GearItem:
    actor.write()
    item = await _item(session, actor, item_id)
    values = _values(patch, only_set=True)
    for k, v in values.items():
        if v is None and k in _NOT_NULL:
            raise ValidationError(f"{k} cannot be empty", field=k)
        setattr(item, k, v)
    if "photo_asset_id" in patch.model_fields_set:
        item.photo_asset_id = (
            (await _asset(session, actor, patch.photo_asset_id)).id
            if patch.photo_asset_id
            else None
        )
    await session.flush()
    await session.refresh(item)  # updated_at is set by the database
    audit(
        session,
        actor,
        "gear.updated",
        str(item.id),
        fields=",".join(sorted(patch.model_fields_set)),
    )
    return item


async def delete_item(session: AsyncSession, actor: Actor, item_id: uuid.UUID | str) -> None:
    """Removes the piece with its shot assignments, kit places, log and its own papers.

    A paper that covers only this piece goes with it: left behind, ON DELETE SET NULL would turn
    it into one that covers the whole operation, which it never was.
    """
    actor.write()
    item = await _item(session, actor, item_id)
    await session.execute(
        delete(GearDocument).where(
            GearDocument.item_id == item.id, GearDocument.workspace_id == actor.workspace_id
        )
    )
    await session.delete(item)
    audit(session, actor, "gear.deleted", str(item.id), name=item.name)
    await session.flush()


async def upsert_items(
    session: AsyncSession, actor: Actor, items: list[GearItemIn]
) -> list[GearItem]:
    """Idempotent: by `external_key`, else by (category, serial_number) when a serial is set,
    else a new piece. A found piece takes only the fields the caller sent."""
    actor.write()
    out: list[GearItem] = []
    for data in items:
        found: GearItem | None = None
        if data.external_key:
            found = await _check_external_key(session, actor, data.external_key)
        if found is None and data.serial_number:
            found = (
                (
                    await session.execute(
                        select(GearItem).where(
                            GearItem.workspace_id == actor.workspace_id,
                            GearItem.category == str(data.category),
                            GearItem.serial_number == data.serial_number,
                        )
                    )
                )
                .scalars()
                .first()
            )
        if found is None:
            out.append(await create_item(session, actor, data))
            continue
        for k, v in _values(data, only_set=True).items():
            if v is None and k in _NOT_NULL:
                continue
            setattr(found, k, v)
        if data.external_key and not found.external_key:
            found.external_key = data.external_key
        if data.catalog_key and not found.catalog_key:
            found.catalog_key = data.catalog_key
        await session.flush()
        await session.refresh(found)
        audit(session, actor, "gear.upserted", str(found.id), name=found.name)
        out.append(found)
    return out


def import_preview(actor: Actor, text: str) -> list[dict[str, Any]]:
    actor.read()
    return [asdict(line) for line in rules.parse_paste(text)]


async def import_commit(session: AsyncSession, actor: Actor, data: GearImportIn) -> list[GearItem]:
    actor.write()
    out: list[GearItem] = []
    for line in data.lines:
        if line.quantity > 1 and line.serial_number:
            raise ValidationError(
                "one serial number cannot belong to several pieces", line=line.raw
            )
        model = gear_catalog.by_key(line.catalog_key) if line.catalog_key else None
        if line.catalog_key and model is None:
            raise NotFoundError("unknown catalogue model", key=line.catalog_key)
        extra: dict[str, Any] = {}
        if model is not None:
            extra = {
                "specs": dict(model.specs),
                "weight_g": model.weight_g,
                "drone_class": model.drone_class,
            }
        for n in range(1, line.quantity + 1):
            out.append(
                await create_item(
                    session,
                    actor,
                    GearItemIn(
                        category=line.category,
                        name=_numbered(line.name, n),
                        brand=line.brand,
                        model=line.model,
                        catalog_key=line.catalog_key,
                        serial_number=line.serial_number,
                        **extra,
                    ),
                )
            )
    return out


def catalog_search(actor: Actor, q: str = "", category: str | None = None) -> list[dict[str, Any]]:
    actor.read()
    return [
        {
            "key": m.key,
            "brand": m.brand,
            "model": m.model,
            "name": m.name,
            "category": m.category,
            "specs": dict(m.specs),
            "weight_g": m.weight_g,
            "drone_class": m.drone_class,
            "source_url": m.source_url,
            "summary": rules.summary(m.category, dict(m.specs), m.drone_class, m.weight_g),
        }
        for m in gear_catalog.search(q, category)
    ]


async def set_photo(
    session: AsyncSession, actor: Actor, item_id: uuid.UUID | str, asset_id: uuid.UUID
) -> GearItem:
    actor.write()
    item = await _item(session, actor, item_id)
    previous = item.photo_asset_id
    item.photo_asset_id = (await _asset(session, actor, asset_id)).id
    await session.flush()
    await session.refresh(item)
    audit(
        session,
        actor,
        "gear.photo_set",
        str(item.id),
        previous_asset=str(previous) if previous else None,
    )
    return item


async def remove_photo(session: AsyncSession, actor: Actor, item_id: uuid.UUID | str) -> GearItem:
    """Unlinks the photo and nothing else: the `assets` row and the stored original stay (ADR-028,
    ADR-036 §4: files are never deleted with a row), so an undo is a `set_photo` of the old id,
    which the audit entry carries. Idempotent."""
    actor.write()
    item = await _item(session, actor, item_id)
    previous = item.photo_asset_id
    if previous is not None:
        item.photo_asset_id = None
        await session.flush()
        await session.refresh(item)
        audit(session, actor, "gear.photo_removed", str(item.id), asset=str(previous))
    return item


# ── Kits ────────────────────────────────────────────────────────────────────


async def _kit_out(session: AsyncSession, actor: Actor, kit: GearKit) -> dict[str, Any]:
    rows = (
        await session.execute(
            select(GearItem)
            .join(GearKitItem, GearKitItem.item_id == GearItem.id)
            .where(GearKitItem.kit_id == kit.id, GearItem.workspace_id == actor.workspace_id)
            .order_by(GearKitItem.order)
        )
    ).scalars()
    items = list(rows)
    used = (
        await session.execute(
            select(func.count(func.distinct(ShotGear.shot_id)))
            .join(Shot, Shot.id == ShotGear.shot_id)
            .where(
                ShotGear.workspace_id == actor.workspace_id,
                Shot.shoot_status == "pending",
                access.project_filter(actor, Shot.project_id),
                ShotGear.item_id.in_([i.id for i in items]),
            )
        )
    ).scalar_one()
    return {
        "id": str(kit.id),
        "name": kit.name,
        "description": kit.description,
        "items": [item_out(i, private=False) for i in items],
        # computed on read: what packing this kit asks for, and the pending shots that use any of it
        "checklist": [asdict(line) for line in rules.checklist([item_facts(i) for i in items])],
        "used_in_shots": used,
    }


async def _set_kit_items(
    session: AsyncSession, actor: Actor, kit: GearKit, ids: Sequence[uuid.UUID]
) -> None:
    items = await _items(session, actor, ids)  # validated before anything is written
    await session.execute(delete(GearKitItem).where(GearKitItem.kit_id == kit.id))
    for n, item in enumerate(items):
        session.add(
            GearKitItem(workspace_id=actor.workspace_id, kit_id=kit.id, item_id=item.id, order=n)
        )
    await session.flush()


async def _kit_name_free(
    session: AsyncSession, actor: Actor, name: str, *, other_than: uuid.UUID | None = None
) -> None:
    found = (
        await session.execute(
            select(GearKit.id).where(
                GearKit.workspace_id == actor.workspace_id, GearKit.name == name
            )
        )
    ).scalar_one_or_none()
    if found is not None and found != other_than:
        raise ConflictError("a kit with this name exists", name=name)


async def list_kits(session: AsyncSession, actor: Actor) -> list[dict[str, Any]]:
    actor.read()
    kits = (
        await session.execute(
            select(GearKit).where(GearKit.workspace_id == actor.workspace_id).order_by(GearKit.name)
        )
    ).scalars()
    return [await _kit_out(session, actor, k) for k in kits]


async def create_kit(session: AsyncSession, actor: Actor, data: GearKitIn) -> dict[str, Any]:
    actor.write()
    await _items(session, actor, data.item_ids)
    await _kit_name_free(session, actor, data.name)
    kit = GearKit(workspace_id=actor.workspace_id, name=data.name, description=data.description)
    session.add(kit)
    await session.flush()
    await _set_kit_items(session, actor, kit, data.item_ids)
    audit(session, actor, "gear.kit_created", str(kit.id), name=kit.name)
    return await _kit_out(session, actor, kit)


async def update_kit(
    session: AsyncSession, actor: Actor, kit_id: uuid.UUID | str, patch: GearKitPatch
) -> dict[str, Any]:
    actor.write()
    kit = await _kit(session, actor, kit_id)
    if patch.item_ids is not None:
        await _items(session, actor, patch.item_ids)
    if patch.name is not None:
        await _kit_name_free(session, actor, patch.name, other_than=kit.id)
        kit.name = patch.name
    if "description" in patch.model_fields_set:
        kit.description = patch.description
    if patch.item_ids is not None:
        await _set_kit_items(session, actor, kit, patch.item_ids)
    await session.flush()
    audit(session, actor, "gear.kit_updated", str(kit.id))
    return await _kit_out(session, actor, kit)


async def delete_kit(session: AsyncSession, actor: Actor, kit_id: uuid.UUID | str) -> None:
    """Shots keep their pieces: a kit only expands when assigned."""
    actor.write()
    kit = await _kit(session, actor, kit_id)
    await session.delete(kit)
    audit(session, actor, "gear.kit_deleted", str(kit.id), name=kit.name)
    await session.flush()


# ── Maintenance and papers ──────────────────────────────────────────────────


async def add_maintenance(
    session: AsyncSession, actor: Actor, item_id: uuid.UUID | str, data: GearMaintenanceIn
) -> GearMaintenance:
    """A firmware entry moves the piece's firmware (and its checked date); `next_due_on` moves
    the next service. A repair entry never touches the status: the owner decides when it is back."""
    actor.write()
    item = await _item(session, actor, item_id)
    entry = GearMaintenance(
        workspace_id=actor.workspace_id,
        item_id=item.id,
        kind=str(data.kind),
        done_on=data.done_on,
        firmware_version=data.firmware_version,
        next_due_on=data.next_due_on,
        note=data.note,
    )
    session.add(entry)
    if str(data.kind) == "firmware":
        if data.firmware_version:
            item.firmware_version = data.firmware_version
        item.firmware_checked_on = data.done_on
    if data.next_due_on is not None:
        item.next_service_on = data.next_due_on
    await session.flush()
    audit(session, actor, "gear.maintenance", str(item.id), kind=str(data.kind))
    return entry


async def list_documents(
    session: AsyncSession, actor: Actor, *, today: date | None = None
) -> list[dict[str, Any]]:
    actor.read()
    today = today or _today()
    docs = (
        await session.execute(
            select(GearDocument)
            .where(GearDocument.workspace_id == actor.workspace_id)
            .order_by(GearDocument.kind, GearDocument.valid_until.nulls_last())
        )
    ).scalars()
    return [_document_out(d, today) for d in docs]


async def create_document(
    session: AsyncSession, actor: Actor, data: GearDocumentIn
) -> GearDocument:
    actor.write()
    if data.item_id is not None:
        await _item(session, actor, data.item_id)
    doc = GearDocument(
        workspace_id=actor.workspace_id,
        kind=str(data.kind),
        holder=data.holder,
        number=data.number,
        issuer=data.issuer,
        valid_until=data.valid_until,
        item_id=data.item_id,
        notes=data.notes,
    )
    session.add(doc)
    await session.flush()
    audit(session, actor, "gear.document_created", str(doc.id), kind=str(data.kind))
    return doc


async def update_document(
    session: AsyncSession, actor: Actor, doc_id: uuid.UUID, data: GearDocumentIn
) -> GearDocument:
    actor.write()
    doc = await _document(session, actor, doc_id)
    if data.item_id is not None:
        await _item(session, actor, data.item_id)
    doc.kind = str(data.kind)
    doc.holder = data.holder
    doc.number = data.number
    doc.issuer = data.issuer
    doc.valid_until = data.valid_until
    doc.item_id = data.item_id
    doc.notes = data.notes
    await session.flush()
    audit(session, actor, "gear.document_updated", str(doc.id))
    return doc


async def delete_document(session: AsyncSession, actor: Actor, doc_id: uuid.UUID) -> None:
    actor.write()
    doc = await _document(session, actor, doc_id)
    await session.delete(doc)
    audit(session, actor, "gear.document_deleted", str(doc.id))
    await session.flush()


def _latest_firmware(item: GearItem, index: dict[str, str]) -> str | None:
    """The catalogue's current firmware for the model of a piece: linked by its `model:<id>` key,
    else by brand + model."""
    if item.catalog_key and item.catalog_key in index:
        return index[item.catalog_key]
    if item.brand and item.model:
        return index.get(f"{item.brand.casefold()}|{item.model.casefold()}")
    return None


async def alerts(session: AsyncSession, actor: Actor, today: date) -> list[dict[str, Any]]:
    """Maintenance, firmware, cycle, paper and availability alerts of the whole workspace."""
    actor.read()
    items = await _all_items(session, actor)
    docs = await _all_documents(session, actor)
    pending = await _pending_counts(session, actor)
    latest = await gear_models.latest_firmware_index(session, actor)
    found = rules.alerts(
        [item_facts(i, _latest_firmware(i, latest)) for i in items],
        [_document_facts(d) for d in docs],
        today,
        assigned_pending=pending,
    )
    return [asdict(a) for a in found]


# ── The gear of a shot ──────────────────────────────────────────────────────


async def gear_by_shot_ids(
    session: AsyncSession, workspace_id: uuid.UUID, shot_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, list[GearItem]]:
    """Pieces per shot, in the order they were assigned. Shots without gear are absent."""
    out: dict[uuid.UUID, list[GearItem]] = {}
    if not shot_ids:
        return out
    rows = (
        await session.execute(
            select(ShotGear.shot_id, GearItem)
            .join(GearItem, GearItem.id == ShotGear.item_id)
            .where(ShotGear.shot_id.in_(list(shot_ids)), GearItem.workspace_id == workspace_id)
            .order_by(ShotGear.shot_id, ShotGear.order)
        )
    ).all()
    for shot_id, item in rows:
        out.setdefault(shot_id, []).append(item)
    return out


async def _shot(
    session: AsyncSession,
    actor: Actor,
    ref: str | uuid.UUID,
    code: str,
    need: Role = Role.VIEWER,
) -> tuple[Project, Shot]:
    project = await get_project(session, actor, ref, need)
    return project, await get_shot_by_code(session, project, code)


async def _shot_items(session: AsyncSession, actor: Actor, shot: Shot) -> list[GearItem]:
    return (await gear_by_shot_ids(session, actor.workspace_id, [shot.id])).get(shot.id, [])


async def _out_for_shot(session: AsyncSession, actor: Actor, shot: Shot) -> list[dict[str, Any]]:
    return [item_out(i, private=False) for i in await _shot_items(session, actor, shot)]


async def shot_gear(
    session: AsyncSession, actor: Actor, ref: str | uuid.UUID, code: str
) -> list[dict[str, Any]]:
    actor.read()
    _, shot = await _shot(session, actor, ref, code)
    return await _out_for_shot(session, actor, shot)


async def _replace(
    session: AsyncSession, actor: Actor, shot: Shot, items: Sequence[GearItem]
) -> None:
    await session.execute(delete(ShotGear).where(ShotGear.shot_id == shot.id))
    for n, item in enumerate(items):
        session.add(
            ShotGear(workspace_id=actor.workspace_id, shot_id=shot.id, item_id=item.id, order=n)
        )
    await session.flush()


async def set_shot_gear(
    session: AsyncSession, actor: Actor, ref: str | uuid.UUID, code: str, data: ShotGearIn
) -> list[dict[str, Any]]:
    """Replaces the gear of the shot; the order of the list is the order kept."""
    actor.write()
    project, shot = await _shot(session, actor, ref, code, Role.EDITOR)
    items = await _items(session, actor, data.item_ids)
    await _replace(session, actor, shot, items)
    audit(session, actor, "shot.gear_set", f"{project.slug}/{code}", count=len(items))
    await live.emit(session, project.id, live.GEAR, [shot.id], actor)
    return await _out_for_shot(session, actor, shot)


async def _append(session: AsyncSession, actor: Actor, shot: Shot, new: Sequence[GearItem]) -> None:
    have = {i.id for i in await _shot_items(session, actor, shot)}
    start = (
        await session.execute(
            select(func.coalesce(func.max(ShotGear.order), -1)).where(ShotGear.shot_id == shot.id)
        )
    ).scalar_one() + 1
    for item in new:
        if item.id in have:
            continue
        have.add(item.id)
        session.add(
            ShotGear(workspace_id=actor.workspace_id, shot_id=shot.id, item_id=item.id, order=start)
        )
        start += 1
    await session.flush()


async def _kit_items(session: AsyncSession, actor: Actor, kit: GearKit) -> list[GearItem]:
    return list(
        (
            await session.execute(
                select(GearItem)
                .join(GearKitItem, GearKitItem.item_id == GearItem.id)
                .where(GearKitItem.kit_id == kit.id, GearItem.workspace_id == actor.workspace_id)
                .order_by(GearKitItem.order)
            )
        ).scalars()
    )


async def add_kit_to_shot(
    session: AsyncSession, actor: Actor, ref: str | uuid.UUID, code: str, kit_id: uuid.UUID | str
) -> list[dict[str, Any]]:
    """Appends the kit's pieces the shot does not have yet. The kit itself is not stored."""
    actor.write()
    project, shot = await _shot(session, actor, ref, code, Role.EDITOR)
    kit = await _kit(session, actor, kit_id)
    await _append(session, actor, shot, await _kit_items(session, actor, kit))
    audit(session, actor, "shot.gear_kit", f"{project.slug}/{code}", kit=kit.name)
    await live.emit(session, project.id, live.GEAR, [shot.id], actor)
    return await _out_for_shot(session, actor, shot)


async def _by_id_or_name(session: AsyncSession, actor: Actor, ref: str) -> GearItem:
    try:
        return await _item(session, actor, uuid.UUID(ref))
    except ValueError:
        pass
    found = list(
        (
            await session.execute(
                select(GearItem).where(
                    GearItem.workspace_id == actor.workspace_id,
                    func.lower(GearItem.name) == ref.strip().lower(),
                )
            )
        ).scalars()
    )
    if not found:
        raise NotFoundError("gear item not found", item=ref)
    if len(found) > 1:
        raise ValidationError("several pieces have this name: use the id", item=ref)
    return found[0]


async def add_to_shot(
    session: AsyncSession,
    actor: Actor,
    ref: str | uuid.UUID,
    code: str,
    items: list[str],
    kit: str | None,
) -> list[dict[str, Any]]:
    """Adds pieces (by id or exact name, case-insensitive) and/or a kit (by id or name) to a shot.
    Used by the `assign_gear` proposal on accept: an unknown or ambiguous name fails the change."""
    actor.write()
    project, shot = await _shot(session, actor, ref, code, Role.EDITOR)
    if not items and not kit:
        raise ValidationError("give at least one piece or a kit")
    resolved = [await _by_id_or_name(session, actor, r) for r in items]
    if kit:
        resolved += await _kit_items(session, actor, await _kit(session, actor, kit))
    await _append(session, actor, shot, resolved)
    audit(session, actor, "shot.gear_added", f"{project.slug}/{code}", count=len(resolved))
    await live.emit(session, project.id, live.GEAR, [shot.id], actor)
    return await _out_for_shot(session, actor, shot)


async def _locked_project(session: AsyncSession, actor: Actor, ref: str) -> Project:
    """The project for a bulk gear write (editor or above), one such write at a time: a retry
    that overlaps the first call must not add the same link twice."""
    actor.write()
    project = await get_project(session, actor, ref, need=Role.EDITOR)
    await session.execute(
        select(Project.id).where(Project.id == project.id).with_for_update(key_share=True)
    )
    return project


async def _bulk_changed(
    session: AsyncSession, actor: Actor, project: Project, changed: dict[uuid.UUID, str]
) -> None:
    """One live event for the whole call, once the rows are written."""
    await session.flush()
    await live.emit(session, project.id, live.GEAR, list(changed), actor)


async def add_gear_to_shots(
    session: AsyncSession, actor: Actor, ref: str, data: ShotsGearIn
) -> dict[str, Any]:
    """Appends pieces to many shots, all or nothing (project editor or above). A shot keeps the
    pieces it has, so repeating the call adds nothing. `added` names what was really added, per
    shot: `remove_gear_from_shots(items=added)` undoes exactly that."""
    project = await _locked_project(session, actor, ref)
    shots = await shots_by_code(session, project, data.codes)
    items = await _items(session, actor, data.item_ids)
    have = await gear_by_shot_ids(session, actor.workspace_id, list(shots))
    last: dict[uuid.UUID, int] = dict(
        (
            await session.execute(
                select(ShotGear.shot_id, func.max(ShotGear.order))
                .where(ShotGear.shot_id.in_(list(shots)))
                .group_by(ShotGear.shot_id)
            )
        ).all()
    )
    changed: dict[uuid.UUID, str] = {}
    added: list[dict[str, Any]] = []
    for shot_id, code in shots.items():
        mine = {item.id for item in have.get(shot_id, [])}
        new = [item.id for item in items if item.id not in mine]
        if not new:
            continue
        if len(mine) + len(new) > SHOT_GEAR_MAX:
            raise ValidationError("a shot holds too many pieces", code=code, max=SHOT_GEAR_MAX)
        for order, item_id in enumerate(new, start=last.get(shot_id, -1) + 1):
            session.add(
                ShotGear(
                    workspace_id=actor.workspace_id,
                    shot_id=shot_id,
                    item_id=item_id,
                    order=order,
                )
            )
        changed[shot_id] = code
        added.append({"code": code, "item_ids": [str(i) for i in new]})
    pieces = sum(len(x["item_ids"]) for x in added)
    if changed:  # nothing changed, nothing said
        codes = ", ".join(changed.values())
        audit(session, actor, "shots.gear_added", project.slug, shot=codes, count=pieces)
        await _bulk_changed(session, actor, project, changed)
    return {"added": added}


async def remove_gear_from_shots(
    session: AsyncSession, actor: Actor, ref: str, data: ShotsGearRemoveIn
) -> dict[str, Any]:
    """Takes exactly the named pieces off each shot, all or nothing (project editor or above).
    A piece a shot no longer has is skipped, so repeating the call removes nothing."""
    project = await _locked_project(session, actor, ref)
    shots = await shots_by_code(session, project, [item.code for item in data.items])
    changed: dict[uuid.UUID, str] = {}
    removed: list[dict[str, Any]] = []
    for (shot_id, code), item in zip(shots.items(), data.items, strict=True):
        gone = (
            await session.execute(
                delete(ShotGear)
                .where(ShotGear.shot_id == shot_id, ShotGear.item_id.in_(item.item_ids))
                .returning(ShotGear.item_id)
            )
        ).scalars()
        ids = [str(i) for i in gone]
        if ids:
            changed[shot_id] = code
            removed.append({"code": code, "item_ids": ids})
    pieces = sum(len(x["item_ids"]) for x in removed)
    if changed:  # nothing changed, nothing said
        codes = ", ".join(changed.values())
        audit(session, actor, "shots.gear_removed", project.slug, shot=codes, count=pieces)
        await _bulk_changed(session, actor, project, changed)
    return {"removed": removed}


async def relink_from_export(
    session: AsyncSession, actor: Actor, ref: str | uuid.UUID, shots: Sequence[dict[str, Any]]
) -> None:
    """Snapshot restore: re-links the gear of each exported shot by piece id. Ids that no longer
    exist in the workspace are dropped silently; the rest keep their order."""
    actor.write()
    project = await get_project(session, actor, ref, need=Role.EDITOR)
    for entry in shots:
        wanted = [g.get("id") for g in entry.get("gear") or [] if g.get("id")]
        if not wanted:
            continue
        shot = await get_shot_by_code(session, project, entry["code"])
        existing: list[GearItem] = []
        for raw in dict.fromkeys(wanted):
            try:
                existing.append(await _item(session, actor, raw))
            except NotFoundError:
                continue
        await _replace(session, actor, shot, existing)


# ── Checklist and drone check ───────────────────────────────────────────────


def checklist_payload(
    items: Sequence[GearItem], codes: Sequence[str], on: date | None
) -> dict[str, Any]:
    """{date, shots, items, lines}: the one shape of the project checklist and the day plan's."""
    lines = rules.checklist([item_facts(i) for i in items])
    return {
        "date": _iso(on),
        "shots": list(codes),
        "items": [item_out(i, private=False) for i in items],
        "lines": [{**asdict(line), "item_ids": list(line.item_ids)} for line in lines],
    }


def unique_items(items: Iterable[GearItem]) -> list[GearItem]:
    return list({i.id: i for i in items}.values())


async def checklist(
    session: AsyncSession, actor: Actor, ref: str | uuid.UUID, on: date | None
) -> dict[str, Any]:
    """The «before leaving» lines for the pending shots of a date (same membership as the day
    plan), or for every pending shot of the project when no date is given."""
    actor.read()
    project = await get_project(session, actor, ref)
    rows = (
        await session.execute(
            select(Shot, Part.order)
            .join(Part, Part.id == Shot.part_id)
            .where(Shot.project_id == project.id, Shot.shoot_status == "pending")
            .order_by(Part.order, Shot.order)
        )
    ).all()
    picked = [
        (s, po) for s, po in rows if on is None or plan_rules.scope_on(s.window, on) is not None
    ]
    gear = await gear_by_shot_ids(session, actor.workspace_id, [s.id for s, _ in picked])
    items = unique_items(i for s, _ in picked for i in gear.get(s.id, []))
    return checklist_payload(items, [shot_code(po, s.order) for s, po in picked], on)


async def has_drone_permit(session: AsyncSession, shot_id: uuid.UUID) -> bool:
    return (
        await session.execute(
            select(func.count())
            .select_from(ShotPermit)
            .join(Permit, Permit.id == ShotPermit.permit_id)
            .where(ShotPermit.shot_id == shot_id, Permit.kind == "drone")
        )
    ).scalar_one() > 0


async def drone_check(
    session: AsyncSession, actor: Actor, ref: str | uuid.UUID, code: str, on: date | None
) -> dict[str, Any]:
    """The regime of each drone of the shot, the conflicts at the shoot date and the papers that
    count. Names a regime and never grants permission; zones and the operation stay to check."""
    actor.read()
    project, shot = await _shot(session, actor, ref, code)
    day = on or datetime.now(ZoneInfo(project.timezone)).date()
    items = await _shot_items(session, actor, shot)
    docs = await _all_documents(session, actor)
    drones = [i for i in items if i.category == "drone"]
    drone_ids = {str(i.id) for i in drones}
    facts = rules.ShotGearFacts(
        code, tuple(item_facts(i) for i in items), await has_drone_permit(session, shot.id)
    )
    conflicts = rules.gear_conflicts([facts], [_document_facts(d) for d in docs], day)
    relevant = [
        _document_out(d, day)
        for d in sorted(docs, key=lambda d: (d.kind, str(d.id)))
        if drones and (d.item_id is None or str(d.item_id) in drone_ids)
    ]
    out_drones = []
    for d in drones:
        f = item_facts(d)
        profile = rules.open_category(f.weight_g, f.drone_class, has_camera=f.has_camera)
        out_drones.append(
            {"item": item_out(d, private=False), "profile": asdict(profile) if profile else None}
        )
    return {
        "date": day.isoformat(),
        "drones": out_drones,
        "conflicts": [asdict(c) for c in conflicts],
        "documents": relevant,
    }


async def documents_facts(session: AsyncSession, actor: Actor) -> list[rules.DocumentFacts]:
    """For the day plan: every paper of the workspace as facts."""
    actor.read()
    return [_document_facts(d) for d in await _all_documents(session, actor)]
