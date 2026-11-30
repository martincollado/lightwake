# SPDX-License-Identifier: AGPL-3.0-or-later
"""Takes (rushes) and the montage (README Fase 6).

- The local runner reports takes with one still each (`upsert_report`). Re-sending the same report
  is idempotent on `(project, source_ref, in_s, out_s)` and never overwrites what the editor
  decided (rating, best, note, metaphor).
- `source_ref` (a path or a clip id as the runner calls it) is never part of a read model: the web
  and the MCP see `clip_name`. Only the conform package carries it, to the runner, for editors.
- The montage is the best takes with a `montage_pos`. Marking a take best appends it; unmarking
  removes it. The order is data (it feeds the Resolve conform), so it is not stored on the canvas.
"""

from decimal import Decimal
import hashlib
from typing import Any
import uuid

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_domain import live
from lightwake_domain.auth import Actor
from lightwake_domain.enums import AssetKind, ExportKind, Role
from lightwake_domain.errors import NotFoundError, ValidationError
from lightwake_domain.persistence.models import Asset, Export, Part, Project, Shot, ShotTake
from lightwake_domain.services import access, media
from lightwake_domain.services.common import audit, get_project, parse_shot_code, shot_code
from lightwake_domain.storage import Storage as Store

CONFORM_FORMAT = "lightwake-conform-package/1"
MAX_TAKES_PER_REPORT = 200
_UNSET: Any = object()


class RushTakeIn(BaseModel):
    """One take as the runner reports it. `still` names the uploaded file that shows it."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    source_ref: str = Field(min_length=1, max_length=2000)
    clip_name: str = Field(default="", max_length=300)
    in_s: Decimal = Field(ge=0, max_digits=9, decimal_places=3)
    out_s: Decimal = Field(gt=0, max_digits=9, decimal_places=3)
    shot: str | None = Field(default=None, max_length=16)
    still: str | None = Field(default=None, max_length=300)


class RushReport(BaseModel):
    model_config = ConfigDict(extra="forbid")
    takes: list[RushTakeIn] = Field(max_length=MAX_TAKES_PER_REPORT)


async def _codes(session: AsyncSession, project: Project) -> dict[uuid.UUID, str]:
    rows = await session.execute(
        select(Shot.id, Part.order, Shot.order)
        .join(Part, Part.id == Shot.part_id)
        .where(Shot.project_id == project.id)
    )
    return {sid: shot_code(p, o) for sid, p, o in rows.all()}


def take_out(take: ShotTake, codes: dict[uuid.UUID, str]) -> dict[str, Any]:
    """What reads get. No `source_ref`: it can be a path on someone's disk."""
    return {
        "id": str(take.id),
        "shot": codes.get(take.shot_id) if take.shot_id else None,
        "clip_name": take.clip_name,
        "in_s": float(take.in_s),
        "out_s": float(take.out_s),
        "duration_s": float(take.out_s - take.in_s),
        "rating": take.rating,
        "best": take.best,
        "note": take.note,
        "metaphor": take.metaphor,
        "thumbnail_asset_id": str(take.thumbnail_asset_id) if take.thumbnail_asset_id else None,
        "montage_pos": take.montage_pos,
    }


async def _montage_end(session: AsyncSession, project_id: uuid.UUID) -> int:
    top = (
        await session.execute(
            select(func.max(ShotTake.montage_pos)).where(ShotTake.project_id == project_id)
        )
    ).scalar_one()
    return 0 if top is None else top + 1


async def upsert_report(
    session: AsyncSession,
    actor: Actor,
    storage: Store,
    ref: str,
    report: RushReport,
    stills: dict[str, tuple[bytes, str]],
) -> dict[str, Any]:
    """Creates or refreshes the reported takes. `stills` maps a file name to (bytes, mime)."""
    actor.write()
    project = await get_project(session, actor, ref, need=Role.EDITOR)
    for name, (_, mime) in stills.items():
        if mime not in media.IMAGE_MIMES:
            raise ValidationError("a still must be a PNG, JPEG or WebP image", still=name)

    shot_ids: dict[tuple[int, int], uuid.UUID] = {}
    for sid, p, o in (
        await session.execute(
            select(Shot.id, Part.order, Shot.order)
            .join(Part, Part.id == Shot.part_id)
            .where(Shot.project_id == project.id)
        )
    ).all():
        shot_ids[(p, o)] = sid

    created = updated = 0
    unmatched: list[str] = []
    for item in report.takes:
        if item.out_s <= item.in_s:
            raise ValidationError("a take must end after it starts", clip=item.clip_name)
        shot_id = None
        if item.shot:
            try:
                shot_id = shot_ids.get(parse_shot_code(item.shot))
            except ValidationError:
                shot_id = None
            if shot_id is None and item.shot not in unmatched:
                unmatched.append(item.shot)
        take = (
            await session.execute(
                select(ShotTake).where(
                    ShotTake.project_id == project.id,
                    ShotTake.source_ref == item.source_ref,
                    ShotTake.in_s == item.in_s,
                    ShotTake.out_s == item.out_s,
                )
            )
        ).scalar_one_or_none()
        is_new = take is None
        if take is None:
            take = ShotTake(
                workspace_id=actor.workspace_id,
                project_id=project.id,
                source_ref=item.source_ref,
                in_s=item.in_s,
                out_s=item.out_s,
            )
            session.add(take)
        take.clip_name = item.clip_name
        if shot_id is not None or is_new:
            take.shot_id = shot_id
        if item.still:
            if item.still not in stills:
                raise ValidationError("the report names a still that was not uploaded")
            data, mime = stills[item.still]
            current = (
                await session.get(Asset, take.thumbnail_asset_id)
                if take.thumbnail_asset_id
                else None
            )
            # the same picture again does not mint a second asset
            if current is None or current.sha256 != hashlib.sha256(data).hexdigest():
                asset = await media.store_asset(
                    session,
                    actor,
                    storage,
                    data,
                    kind=AssetKind.RUSH_STILL,
                    mime=mime,
                    project=project,
                    original_name=item.still,
                )
                take.thumbnail_asset_id = asset.id
        await session.flush()
        created += is_new
        updated += not is_new
    audit(session, actor, "takes.reported", project.slug, created=created, updated=updated)
    await live.emit(session, project.id, live.TAKES, None, actor)
    return {"created": created, "updated": updated, "unmatched_shots": unmatched}


async def list_takes(
    session: AsyncSession,
    actor: Actor,
    ref: str,
    *,
    shot: str | None = None,
    best: bool | None = None,
) -> list[dict[str, Any]]:
    actor.read()
    project = await get_project(session, actor, ref)
    codes = await _codes(session, project)
    stmt = select(ShotTake).where(ShotTake.project_id == project.id)
    if best is not None:
        stmt = stmt.where(ShotTake.best.is_(best))
    if shot:
        wanted = [sid for sid, c in codes.items() if c == shot]
        stmt = stmt.where(ShotTake.shot_id.in_(wanted or [uuid.uuid4()]))
    stmt = stmt.order_by(
        ShotTake.montage_pos.asc().nulls_last(), ShotTake.clip_name, ShotTake.in_s, ShotTake.id
    )
    return [take_out(t, codes) for t in (await session.execute(stmt)).scalars()]


async def _get_take(session: AsyncSession, project: Project, take_id: uuid.UUID) -> ShotTake:
    take = await session.get(ShotTake, take_id)
    if take is None or take.project_id != project.id:
        raise NotFoundError("take not found", id=str(take_id))
    return take


async def update_take(
    session: AsyncSession,
    actor: Actor,
    ref: str,
    take_id: uuid.UUID,
    *,
    rating: int | None = None,
    best: bool | None = None,
    note: str | None = _UNSET,
    metaphor: str | None = _UNSET,
    shot: str | None = _UNSET,
) -> dict[str, Any]:
    """Only what is passed changes. `note`, `metaphor` and `shot` accept None to clear."""
    actor.write()
    project = await get_project(session, actor, ref, need=Role.EDITOR)
    take = await _get_take(session, project, take_id)
    if rating is not None:
        if not 0 <= rating <= 5:
            raise ValidationError("rating must be between 0 and 5", rating=rating)
        take.rating = rating
    if note is not _UNSET:
        take.note = (note or "").strip() or None
    if metaphor is not _UNSET:
        take.metaphor = (metaphor or "").strip() or None
    if shot is not _UNSET:
        if shot is None:
            take.shot_id = None
        else:
            codes = await _codes(session, project)
            found = [sid for sid, c in codes.items() if c == shot]
            if not found:
                raise NotFoundError("shot not found", code=shot)
            take.shot_id = found[0]
    if best is not None and best != take.best:
        take.best = best
        if best:
            take.montage_pos = await _montage_end(session, project.id)
        else:
            take.montage_pos = None
    await session.flush()
    audit(session, actor, "take.updated", project.slug, take=take.id)
    await live.emit(session, project.id, live.TAKES, [take.id], actor)
    return take_out(take, await _codes(session, project))


async def get_montage(session: AsyncSession, actor: Actor, ref: str) -> list[dict[str, Any]]:
    actor.read()
    project = await get_project(session, actor, ref)
    codes = await _codes(session, project)
    rows = (
        await session.execute(
            select(ShotTake)
            .where(ShotTake.project_id == project.id, ShotTake.montage_pos.is_not(None))
            .order_by(ShotTake.montage_pos)
        )
    ).scalars()
    return [take_out(t, codes) for t in rows]


async def set_montage(
    session: AsyncSession, actor: Actor, ref: str, take_ids: list[uuid.UUID]
) -> list[dict[str, Any]]:
    """The montage becomes exactly `take_ids`, in that order. Every id must be a best take of the
    project; the best takes left out stay best but leave the montage."""
    actor.write()
    project = await get_project(session, actor, ref, need=Role.EDITOR)
    if len(set(take_ids)) != len(take_ids):
        raise ValidationError("a take appears twice in the montage")
    found = {
        t.id: t
        for t in (
            await session.execute(
                select(ShotTake).where(
                    ShotTake.project_id == project.id, ShotTake.id.in_(take_ids or [uuid.uuid4()])
                )
            )
        ).scalars()
    }
    for tid in take_ids:
        take = found.get(tid)
        if take is None:
            raise NotFoundError("take not found", id=str(tid))
        if not take.best:
            raise ValidationError("only a best take can be in the montage", id=str(tid))
    listed = set(take_ids)
    for take in (
        await session.execute(
            select(ShotTake).where(
                ShotTake.project_id == project.id, ShotTake.montage_pos.is_not(None)
            )
        )
    ).scalars():
        if take.id not in listed:
            take.montage_pos = None
    for pos, tid in enumerate(take_ids):
        found[tid].montage_pos = pos
    await session.flush()
    audit(session, actor, "montage.ordered", project.slug, takes=len(take_ids))
    await live.emit(session, project.id, live.TAKES, take_ids, actor)
    return await get_montage(session, actor, ref)


# ── Conform package: the montage frozen for the runner ─────────────────────────────────────────


async def create_conform_package(session: AsyncSession, actor: Actor, ref: str) -> Export:
    """Snapshots the montage into an `Export` of kind `conform_package` (the id is the package id)."""
    actor.write()
    project = await get_project(session, actor, ref, need=Role.EDITOR)
    codes = await _codes(session, project)
    takes = (
        (
            await session.execute(
                select(ShotTake)
                .where(ShotTake.project_id == project.id, ShotTake.montage_pos.is_not(None))
                .order_by(ShotTake.montage_pos)
            )
        )
        .scalars()
        .all()
    )
    if not takes:
        raise ValidationError("the montage is empty; mark and order some best takes first")
    export = Export(
        workspace_id=actor.workspace_id,
        project_id=project.id,
        kind=ExportKind.CONFORM_PACKAGE,
        status="pending",
        params={},
    )
    session.add(export)
    await session.flush()
    export.params = {
        "manifest": {
            "format": CONFORM_FORMAT,
            "package_id": str(export.id),
            "project": project.slug,
            "project_name": project.title,
            "fps": float(project.fps),
            "items": [
                {
                    "take_id": str(t.id),
                    "shot": codes.get(t.shot_id) if t.shot_id else None,
                    "clip_name": t.clip_name,
                    "source_ref": t.source_ref,
                    "in_s": float(t.in_s),
                    "out_s": float(t.out_s),
                    "note": t.note,
                    "metaphor": t.metaphor,
                }
                for t in takes
            ],
        }
    }
    await session.flush()
    audit(
        session,
        actor,
        "conform_package.created",
        f"{project.slug}/{export.id}",
        takes=len(takes),
    )
    await live.emit(session, project.id, live.EXPORTS, [export.id], actor)
    return export


async def get_conform_manifest(
    session: AsyncSession, actor: Actor, package_id: uuid.UUID
) -> dict[str, Any]:
    actor.write()  # the manifest carries the runner's own clip references
    export = await session.get(Export, package_id)
    if (
        export is None
        or export.workspace_id != actor.workspace_id
        or export.kind != ExportKind.CONFORM_PACKAGE
    ):
        raise NotFoundError("package not found", id=str(package_id))
    await access.require_row(session, actor, export.project_id, Role.EDITOR, what="package")
    return dict(export.params["manifest"])
