# SPDX-License-Identifier: AGPL-3.0-or-later
"""Archiving, recovering and deleting a project (docs/project-deletion.md).

Archiving takes a project off the list and frees its plan slot; recovering it puts back the status
it had. Deleting is the owner's, cannot be undone and removes the files too. Three things outlive a
deleted project:

- **what it spent**: its counted generations stay, without prompts or results, under the project's
  title (`Generation.deleted_project_title`), so the month's total, the monthly cap and the daily
  limits do not give money back. Only the owner sees them;
- **what the workspace uses elsewhere**: a file that a library reference, a narrator, a piece of
  gear or a shot of another project shows is kept, as a file of the workspace;
- **any stored object another file still points at**: objects are shared by content, so the worker
  removes one only when no file of the workspace has its key (`PURGE_JOB`).
"""

from datetime import UTC, datetime, timedelta
from typing import Any
import uuid

from sqlalchemy import ColumnElement, Select, delete, func, or_, select, union, update
from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_domain import live
from lightwake_domain.auth import Actor
from lightwake_domain.enums import AssetOrigin, GenerationStatus, ProjectStatus, Role, Storage
from lightwake_domain.errors import ProjectGeneratingError, ValidationError
from lightwake_domain.persistence.models import (
    Asset,
    AssetDerivative,
    ClientShare,
    Frame,
    GearItem,
    Generation,
    MusicPiece,
    Narrator,
    Permit,
    Person,
    Project,
    Reference,
    Shot,
    ShotTake,
    SoundCue,
    StockUse,
    VoiceBlock,
    VoiceTake,
    Workspace,
)
from lightwake_domain.schemas import ProjectPatch
from lightwake_domain.services import jobs, projects
from lightwake_domain.services.common import audit, get_project

PURGE_JOB = "purge_project_files"
#: an upload or a render that was writing when the project went has ended by then
PURGE_GRACE = timedelta(hours=1)
#: keys one purge job carries
PURGE_KEYS = 500
#: paid and not finished: the provider may be working on it, or about to
_IN_PROGRESS = (GenerationStatus.APPROVED.value, GenerationStatus.RUNNING.value)
#: what the spend list needs to group and name a row; everything else a generation carried goes
_KEPT_TARGET = ("batch_id", "batch_index", "shot")


async def archive_project(session: AsyncSession, actor: Actor, ref: str) -> Project:
    """Editors and above. Archiving an archived project changes nothing."""
    return await projects.update_project(
        session, actor, ref, ProjectPatch(status=ProjectStatus.ARCHIVED.value)
    )


async def recover_project(session: AsyncSession, actor: Actor, ref: str) -> Project:
    """Puts back the status the project had when it was archived. Takes a slot of the plan, so it
    can be refused (`project_limit`). Recovering an active project changes nothing."""
    actor.write()
    project = await get_project(session, actor, ref, need=Role.EDITOR)
    if project.status != ProjectStatus.ARCHIVED:
        return project
    before = project.archived_from or ProjectStatus.PREPARATION.value
    return await projects.update_project(session, actor, ref, ProjectPatch(status=before))


async def deletion_preview(session: AsyncSession, actor: Actor, ref: str) -> dict[str, Any]:
    """What deleting the project would take, for the confirmation. Owner only."""
    actor.admin()
    project = await get_project(session, actor, ref)

    async def count(column: Any, *where: ColumnElement[bool]) -> int:
        return (await session.execute(select(func.count(column)).where(*where))).scalar_one()

    mine = Asset.project_id == project.id
    return {
        "title": project.title,
        "shots": await count(Shot.id, Shot.project_id == project.id),
        "frames": await count(Frame.id, Frame.shot_id.in_(_shots(project.id))),
        "voice_blocks": await count(VoiceBlock.id, VoiceBlock.project_id == project.id),
        "montage_takes": await count(
            ShotTake.id, ShotTake.project_id == project.id, ShotTake.montage_pos.is_not(None)
        ),
        "permits": await count(Permit.id, Permit.project_id == project.id),
        "people": await count(Person.id, Person.project_id == project.id),
        # the renditions of a file are not files to the person who uploaded it
        "files": await count(
            Asset.id,
            mine,
            Asset.origin != AssetOrigin.DERIVED.value,
            Asset.id.not_in(_shared(project.id)),
        ),
        "share_links": await count(
            ClientShare.id,
            ClientShare.project_id == project.id,
            ClientShare.revoked_at.is_(None),
            ClientShare.expires_at > datetime.now(UTC),
        ),
        "generating": await count(
            Generation.id,
            Generation.project_id == project.id,
            Generation.status.in_(_IN_PROGRESS),
        ),
    }


async def delete_project(session: AsyncSession, actor: Actor, ref: str, confirm_title: str) -> None:
    """Owner only, for good. Refused while something already paid for is being made."""
    actor.admin()
    project = await get_project(session, actor, ref)
    if confirm_title.strip() != project.title.strip():
        raise ValidationError("confirmation title does not match")
    # The workspace first, as an approval does; then the project, FOR UPDATE: a generation being
    # added holds its key, so none can slip in between the check below and the delete.
    await session.execute(
        select(Workspace.id)
        .where(Workspace.id == actor.workspace_id)
        .with_for_update(key_share=True)
    )
    await session.execute(select(Project.id).where(Project.id == project.id).with_for_update())
    gens = (
        await session.execute(
            select(Generation.id, Generation.status)
            .where(Generation.project_id == project.id)
            .with_for_update()
        )
    ).all()
    if busy := sum(1 for _, status in gens if status in _IN_PROGRESS):
        raise ProjectGeneratingError(
            "the project has generations in progress, already paid for", generating=busy
        )
    await _keep_spend(session, project)
    await _keep_shared_files(session, project)
    keys = await _doomed_keys(session, project)
    audit(session, actor, "project.deleted", project.slug, files=len(keys))
    await live.emit(session, project.id, live.PROJECT, [project.id], actor)
    await session.delete(project)
    await session.flush()
    run_after = datetime.now(UTC) + PURGE_GRACE
    for start in range(0, len(keys), PURGE_KEYS):
        await jobs.enqueue(
            session,
            actor,
            PURGE_JOB,
            {"keys": keys[start : start + PURGE_KEYS]},
            priority=300,
            run_after=run_after,
        )


async def _keep_spend(session: AsyncSession, project: Project) -> None:
    """Counted generations leave the project with its title and without what they said; the rest
    (budgets nobody approved, discarded ones, failures that cost nothing) go with it."""
    mine = Generation.project_id == project.id
    counted = or_(
        Generation.status == GenerationStatus.COMPLETED,
        (Generation.status == GenerationStatus.FAILED) & Generation.actual_cost.is_not(None),
    )
    await session.execute(
        delete(Generation).where(mine, ~counted).execution_options(synchronize_session=False)
    )
    kept = (await session.execute(select(Generation).where(mine))).scalars().all()
    for gen in kept:
        gen.target = {k: v for k, v in (gen.target or {}).items() if k in _KEPT_TARGET}
        gen.params = {}
        gen.external_ids = {}
        gen.error = None
        gen.deleted_project_title = project.title
        gen.project_id = None
    await session.flush()


def _shots(project_id: uuid.UUID) -> Select:
    return select(Shot.id).where(Shot.project_id == project_id)


def _shared(project_id: uuid.UUID) -> Select:
    """Ids of files used outside the project: by the library, a narrator, a piece of gear or
    another project."""
    others = Shot.project_id != project_id
    used = union(
        select(Reference.asset_id),
        select(Narrator.sample_asset_id),
        select(GearItem.photo_asset_id),
        select(Project.cover_asset_id).where(Project.id != project_id),
        select(Frame.asset_id).join(Shot, Shot.id == Frame.shot_id).where(others),
        select(StockUse.asset_id).join(Shot, Shot.id == StockUse.shot_id).where(others),
        select(StockUse.lut_asset_id).join(Shot, Shot.id == StockUse.shot_id).where(others),
        select(StockUse.guide_frame_asset_id).join(Shot, Shot.id == StockUse.shot_id).where(others),
        select(ShotTake.thumbnail_asset_id).where(ShotTake.project_id != project_id),
        select(SoundCue.asset_id).where(SoundCue.project_id != project_id),
        select(MusicPiece.asset_id).where(MusicPiece.project_id != project_id),
        select(VoiceTake.asset_id)
        .join(VoiceBlock, VoiceBlock.id == VoiceTake.block_id)
        .where(VoiceBlock.project_id != project_id),
    ).subquery()
    column = used.c[0]
    return select(column).where(column.is_not(None))


async def _keep_shared_files(session: AsyncSession, project: Project) -> None:
    mine = Asset.project_id == project.id
    kept = select(Asset.id).where(mine, Asset.id.in_(_shared(project.id)))
    ids = list((await session.execute(kept)).scalars())
    if not ids:
        return
    renditions = select(AssetDerivative.asset_id).where(AssetDerivative.original_asset_id.in_(ids))
    await session.execute(
        update(Asset)
        .where(mine, or_(Asset.id.in_(ids), Asset.id.in_(renditions)))
        .values(project_id=None)
        .execution_options(synchronize_session=False)
    )


async def _doomed_keys(session: AsyncSession, project: Project) -> list[str]:
    return list(
        (
            await session.execute(
                select(Asset.key)
                .where(Asset.project_id == project.id, Asset.storage == Storage.OBJECT)
                .distinct()
                .order_by(Asset.key)
            )
        ).scalars()
    )


async def unused_key(session: AsyncSession, key: str) -> bool:
    """Whether no file of the workspace has this object any more (asked right before removing it:
    the same bytes may have been uploaded again since)."""
    found = await session.execute(select(Asset.id).where(Asset.key == key).limit(1))
    return found.first() is None
