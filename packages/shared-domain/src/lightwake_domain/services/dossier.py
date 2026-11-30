# SPDX-License-Identifier: AGPL-3.0-or-later
"""The client dossier PDF (spec §9.4): request it, and collect what goes into it.

`collect` builds the dossier document from the project export by picking named fields (an
allow-list, never a filter): internal notes, prompts, permit contacts and person contacts are not
read at all. People come from their own narrow query (name and role). References are chosen by the
editor, one by one: the library is workspace-level and "never published", so nothing from it enters
a dossier unless somebody picks it for this one.

A private project may still have a dossier, but only its owner can ask for one, and the document
says «Privado» on every page.
"""

from datetime import date, timedelta
from typing import Any
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_domain import exchange, live
from lightwake_domain.auth import Actor
from lightwake_domain.enums import ExportKind, Privacy, Role
from lightwake_domain.errors import NotFoundError, ValidationError
from lightwake_domain.persistence.models import Asset, Export, Job, Person, Reference
from lightwake_domain.services import jobs
from lightwake_domain.services.common import audit, get_project
from lightwake_domain.services.media import IMAGE_MIMES
from lightwake_domain.services.projects import owns_image

JOB_KIND = "generate_dossier"
MAX_REFERENCES = 12
MAX_DATES = 7


def default_dates(shoot_from: date | None, shoot_to: date | None) -> list[date]:
    """The shoot window (at most a week of it), or nothing when the project has no dates."""
    if shoot_from is None:
        return []
    end = shoot_to or shoot_from
    out, d = [], shoot_from
    while d <= end and len(out) < MAX_DATES:
        out.append(d)
        d += timedelta(days=1)
    return out


async def request_dossier(
    session: AsyncSession,
    actor: Actor,
    ref: str,
    *,
    references: list[uuid.UUID] | None = None,
    dates: list[date] | None = None,
) -> tuple[Export, Job]:
    """Creates the pending export and queues `generate_dossier` (payload.export_id)."""
    actor.write()
    project = await get_project(session, actor, ref, need=Role.EDITOR)
    if project.privacy == Privacy.PRIVATE:
        actor.admin()  # a private project's dossier is for its owner only
    picked = list(dict.fromkeys(references or []))
    if len(picked) > MAX_REFERENCES:
        raise ValidationError(f"at most {MAX_REFERENCES} references", limit=MAX_REFERENCES)
    if picked:
        found = set(
            (await session.execute(select(Reference.id).where(Reference.id.in_(picked)))).scalars()
        )
        missing = [str(r) for r in picked if r not in found]
        if missing:
            raise ValidationError("unknown reference", references=", ".join(missing))
    chosen = sorted(set(dates or []))[:MAX_DATES]
    params = {"references": [str(r) for r in picked], "dates": [d.isoformat() for d in chosen]}
    export = Export(
        workspace_id=actor.workspace_id,
        project_id=project.id,
        kind=ExportKind.DOSSIER_PDF,
        params=params,
        status="pending",
    )
    session.add(export)
    await session.flush()
    job = await jobs.enqueue(
        session, actor, JOB_KIND, {"project": project.slug, "export_id": str(export.id), **params}
    )
    audit(session, actor, "dossier.requested", str(export.id), project=project.slug)
    await live.emit(session, project.id, live.EXPORTS, [export.id], actor)
    return export, job


async def list_dossiers(session: AsyncSession, actor: Actor, ref: str) -> list[Export]:
    actor.read()
    project = await get_project(session, actor, ref)
    return list(
        (
            await session.execute(
                select(Export)
                .where(Export.project_id == project.id, Export.kind == ExportKind.DOSSIER_PDF)
                .order_by(Export.created_at.desc())
            )
        ).scalars()
    )


async def get_dossier_asset(
    session: AsyncSession, actor: Actor, ref: str, export_id: uuid.UUID
) -> Asset:
    """The finished PDF of one dossier of this project; NotFound for anything else."""
    project = await get_project(session, actor, ref)
    if project.privacy == Privacy.PRIVATE:
        actor.admin()
    export = (
        await session.execute(
            select(Export).where(
                Export.id == export_id,
                Export.project_id == project.id,
                Export.kind == ExportKind.DOSSIER_PDF,
            )
        )
    ).scalar_one_or_none()
    asset = await session.get(Asset, export.asset_id) if export and export.asset_id else None
    if export is None or export.status != "done" or asset is None:
        raise NotFoundError("dossier not ready")
    return asset


async def collect(
    session: AsyncSession,
    actor: Actor,
    ref: str,
    *,
    reference_ids: list[uuid.UUID] | None = None,
    dates: list[date] | None = None,
) -> dict[str, Any]:
    """The allow-listed dossier document (no bytes: the worker loads frames and images)."""
    project = await get_project(session, actor, ref)
    doc = await exchange.export_project(session, actor, ref)
    src = doc["project"]
    people = (
        await session.execute(
            select(Person.name, Person.role)
            # This project's people only: workspace-level ones belong to other jobs too.
            .where(Person.project_id == project.id)
            .order_by(Person.name)
        )
    ).all()
    references: list[dict[str, Any]] = []
    for rid in reference_ids or []:
        row = (
            await session.execute(
                select(Reference, Asset)
                .join(Asset, Asset.id == Reference.asset_id)
                .where(Reference.id == rid)
            )
        ).one_or_none()
        if row is None:
            continue
        reference, asset = row
        references.append(
            {
                "title": reference.title,
                "source": reference.source,
                # Hotlinked images are never fetched or embedded (ADR-026): title and source only.
                # Nor is what is not a picture the PDF can draw: a captured link or note (a small
                # text asset) or a HEIC original (ADR-044).
                "asset": str(asset.id)
                if asset.storage == "object" and asset.mime in IMAGE_MIMES
                else None,
            }
        )
    # The cover is used only when it is this project's own image (a frame or a scouting photo):
    # a reference comes from the library, which is "never published" unless somebody picks it.
    cover_asset: str | None = None
    if project.cover_asset_id is not None:
        cover = await session.get(Asset, project.cover_asset_id)
        if (
            cover is not None
            and cover.storage == "object"
            and await owns_image(session, project, cover)
        ):
            cover_asset = str(cover.id)
    return {
        "cover_asset": cover_asset,
        "project": {
            k: src[k]
            for k in (
                "title",
                "subtitle",
                "kind",
                "privacy",
                "target_duration_s",
                "angle",
                "contrasts",
                "language",
            )
        }
        | {"guide_theme": project.guide_theme},
        "shoot_from": project.shoot_from,
        "shoot_to": project.shoot_to,
        "dates": sorted(set(dates))
        if dates
        else default_dates(project.shoot_from, project.shoot_to),
        "parts": [
            {"order": p["order"], "name": p["name"], "subtitle": p["subtitle"]}
            for p in doc["parts"]
        ],
        "shots": [
            {
                **{
                    k: s[k]
                    for k in (
                        "code",
                        "start_s",
                        "end_s",
                        "what",
                        "text",
                        "spoken",
                        "site",
                        "camera",
                        "height",
                        "light",
                        "sound",
                        "when",
                        "locations",
                        "permits",
                        "is_example",
                        # photo-only (ADR-007); null on a video project
                        "orientation",
                        "takes_target",
                        "delivery_target",
                        "delivery",
                    )
                },
                "reality": {"status": s["reality"]["status"]},
                "frame_asset": s["frame"]["asset"] if s["frame"] else None,
            }
            for s in doc["shots"]
        ],
        "locations": [
            {k: loc[k] for k in ("name", "lat", "lon", "timezone")} for loc in doc["locations"]
        ],
        "permits": [
            {k: p[k] for k in ("entity", "scope", "kind", "status")} for p in doc["permits"]
        ],
        "people": [{"name": name, "role": role} for name, role in people],
        "references": references,
    }
