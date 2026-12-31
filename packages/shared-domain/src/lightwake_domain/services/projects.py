# SPDX-License-Identifier: AGPL-3.0-or-later
"""Projects and everything that hangs off them: parts, shots, places, permits, people, sound.

Writes are batched and idempotent: repeating a call never duplicates (spec §5.1).
"""

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
import uuid

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_domain import frame_styles, live
from lightwake_domain.auth import Actor
from lightwake_domain.enums import (
    PHOTO_SHOT_FIELDS,
    AssetKind,
    ChecklistKind,
    FrameStylePreset,
    LocationRole,
    ProjectKind,
    ProjectStatus,
    Role,
    Storage,
)
from lightwake_domain.errors import ConflictError, ValidationError
from lightwake_domain.persistence.models import (
    Asset,
    ChecklistItem,
    Document,
    Frame,
    Location,
    Marker,
    MixSettings,
    MixSpan,
    Part,
    Permit,
    Person,
    Project,
    Reference,
    Shot,
    ShotLocation,
    ShotPermit,
    SoundCue,
    VoiceBlock,
)
from lightwake_domain.schemas import (
    GUARD_KEYS,
    DocumentIn,
    LocationIn,
    MarkerIn,
    MixSpanIn,
    PartIn,
    PermitIn,
    PersonIn,
    ProjectIn,
    ProjectPatch,
    RealityIn,
    ShotIn,
    SoundCueIn,
    VoiceBlockIn,
)
from lightwake_domain.services import access, entitlements, narrators, studio
from lightwake_domain.services.common import (
    audit,
    get_project,
    get_shot_by_code,
    get_voice_block,
    parse_shot_code,
    record,
    shot_code,
    slugify,
    stamp_requested_on,
    summary_ids,
)
from lightwake_domain.services.concurrency import require_fresh
from lightwake_domain.services.media import require_audio_asset

# ── Projects ────────────────────────────────────────────────────────────────


async def create_project(session: AsyncSession, actor: Actor, data: ProjectIn) -> Project:
    actor.write()
    await entitlements.require_project_slot(session, actor)
    base = slugify(data.title)
    slug, n = base, 2
    while (
        await session.execute(
            select(Project.id).where(
                Project.workspace_id == actor.workspace_id, Project.slug == slug
            )
        )
    ).first():
        slug, n = f"{base}-{n}", n + 1
    fields = data.model_dump()
    fields["frame_style_preset"] = (
        data.frame_style_preset or frame_styles.initial_preset(data.frame_style)
    ).value
    project = Project(workspace_id=actor.workspace_id, slug=slug, **fields)
    session.add(project)
    await session.flush()
    session.add(MixSettings(workspace_id=actor.workspace_id, project_id=project.id))
    await access.grant_creator(session, actor, project.id)
    audit(session, actor, "project.created", slug)
    await live.emit(session, project.id, live.PROJECT, [project.id], actor)
    return project


async def update_project(
    session: AsyncSession,
    actor: Actor,
    ref: str,
    patch: ProjectPatch,
    *,
    check_dates: bool = True,
) -> Project:
    """`check_dates=False` is for a snapshot restore, which puts back what there was."""
    actor.write()
    project = await get_project(session, actor, ref, need=Role.EDITOR)
    changes = patch.model_dump(exclude_unset=True)
    if "frame_style_preset" not in changes and (changes.get("frame_style") or "").strip():
        # A client that only writes the text (the MCP, an older script) means that text to be used.
        changes["frame_style_preset"] = FrameStylePreset.CUSTOM.value
    if changes.get("frame_style_preset", "") is None:
        del changes["frame_style_preset"]  # never NULL: an explicit null keeps the current one
    if check_dates and changes.keys() & {"shoot_from", "shoot_to"}:
        start = changes.get("shoot_from", project.shoot_from)
        end = changes.get("shoot_to", project.shoot_to)
        if start and end and end < start:
            raise ValidationError(
                "shoot_to is before shoot_from",
                shoot_from=start.isoformat(),
                shoot_to=end.isoformat(),
            )
    if "status" in changes:
        await _change_status(session, actor, project, changes["status"])
    for k, v in changes.items():
        setattr(project, k, v)
    audit(session, actor, "project.updated", project.slug)
    await session.flush()  # a caller that refreshes the row (the MCP does) must not drop the edit
    await live.emit(session, project.id, live.PROJECT, [project.id], actor)
    return project


async def _change_status(
    session: AsyncSession, actor: Actor, project: Project, status: str | None
) -> None:
    """Checks a new status and remembers the one an archived project had."""
    if status not in {s.value for s in ProjectStatus}:
        raise ValidationError("unknown project status", status=status)
    archived = ProjectStatus.ARCHIVED.value
    if status == project.status or archived not in (status, project.status):
        return
    if status == archived:
        project.archived_from = project.status
        project.archived_at = datetime.now(UTC)
        audit(session, actor, "project.archived", project.slug)
        return
    await entitlements.require_project_slot(session, actor)  # reactivating takes a slot
    project.archived_from = project.archived_at = None
    audit(session, actor, "project.recovered", project.slug)


async def set_default_narrator(
    session: AsyncSession,
    actor: Actor,
    ref: str,
    narrator_id: uuid.UUID | None,
    *,
    expected_updated_at: datetime | None = None,
) -> tuple[Project, dict[str, Any] | None]:
    """Sets (or, with None, clears) who narrates the project where no block or cue says otherwise
    (ADR-058). Video only, editors and above; sending the current value changes nothing, so it
    works with an archived one too. Returns the project and its default narrator."""
    actor.write()
    project = await get_project(session, actor, ref, need=Role.EDITOR)
    if project.kind != ProjectKind.VIDEO:
        raise ValidationError("only a video project has a voice", kind=project.kind)
    await require_fresh(session, project, expected_updated_at)
    if narrator_id != project.default_narrator_id:
        if narrator_id is not None:
            await narrators.pickable(session, actor, narrator_id)
        project.default_narrator_id = narrator_id
        audit(
            session,
            actor,
            "project.narrator_set" if narrator_id else "project.narrator_cleared",
            project.slug,
            narrator=str(narrator_id) if narrator_id else None,
        )
        await session.flush()
        await session.refresh(project)
        await live.emit(session, project.id, live.PROJECT, [project.id], actor)
        await live.emit(session, project.id, live.VOICE, None, actor)
    row = None
    if project.default_narrator_id:
        rows = await narrators.by_ids(session, actor.workspace_id, {project.default_narrator_id})
        row = rows.get(project.default_narrator_id)
    return project, narrators.brief(row)


async def owns_image(session: AsyncSession, project: Project, asset: Asset) -> bool:
    """True for an image that belongs to the project itself: a frame (any version) of one of its
    shots or one of its scouting photos. A library reference is not its own."""
    if asset.kind == AssetKind.SCOUTING_PHOTO and asset.project_id == project.id:
        return True
    return (
        await session.execute(
            select(Frame.id)
            .join(Shot, Shot.id == Frame.shot_id)
            .where(Frame.asset_id == asset.id, Shot.project_id == project.id)
            .limit(1)
        )
    ).first() is not None


async def _cover_candidate(
    session: AsyncSession, actor: Actor, project: Project, asset_id: uuid.UUID
) -> Asset:
    """The stored image of this workspace the project already uses: a frame (active or not) of one
    of its shots, a reference (the library is workspace-level, so any of the workspace's) or one
    of its scouting photos. A hotlinked reference (ADR-026) has no file of ours: it cannot be one."""
    asset = await session.get(Asset, asset_id)
    if asset is None or asset.workspace_id != actor.workspace_id:
        raise ValidationError("the cover must be an image of this workspace", asset=str(asset_id))
    await access.require_row(session, actor, asset.project_id, Role.VIEWER, what="asset")
    if asset.storage != Storage.OBJECT or not (asset.mime or "").startswith("image/"):
        raise ValidationError(
            "the cover must be a stored image", asset=str(asset_id), mime=asset.mime
        )
    used = await owns_image(session, project, asset)
    if not used:
        used = (
            await session.execute(select(Reference.id).where(Reference.asset_id == asset.id))
        ).first() is not None
    if not used:
        raise ValidationError(
            "the cover must be a frame, a reference or a scouting photo of this project",
            asset=str(asset_id),
        )
    return asset


async def set_project_cover(
    session: AsyncSession, actor: Actor, project: Project, asset_id: uuid.UUID | None
) -> Project:
    """Sets (or, with None, clears) the project's cover. Editors and above."""
    actor.write()
    if project.workspace_id != actor.workspace_id:
        raise ValidationError("project not in this workspace")
    await access.require_project(session, actor, project.id, Role.EDITOR)
    if asset_id is not None:
        await _cover_candidate(session, actor, project, asset_id)
    project.cover_asset_id = asset_id
    audit(
        session,
        actor,
        "project.cover_set" if asset_id else "project.cover_cleared",
        project.slug,
        asset=asset_id,
    )
    await session.flush()
    await live.emit(session, project.id, live.PROJECT, [project.id], actor)
    return project


async def list_projects(session: AsyncSession, actor: Actor) -> list[Project]:
    actor.read()
    projects = list(
        (
            await session.execute(
                select(Project)
                .where(
                    Project.workspace_id == actor.workspace_id,
                    access.project_filter(actor, Project.id),
                )
                .order_by(Project.updated_at.desc())
            )
        ).scalars()
    )
    await attach_derived_covers(session, projects)
    return projects


async def attach_derived_covers(session: AsyncSession, projects: list[Project]) -> None:
    """Sets `derived_cover_asset_id` on each project that has no pinned cover: the active frame of
    its first shot (by part and order) that has one, skipping discarded shots. It is computed on
    read, never stored: pinning a cover (`set_project_cover`) or clearing it needs no migration, and
    a project without frames keeps none. `ProjectSummary.cover` falls back to it."""
    for project in projects:
        project.derived_cover_asset_id = None  # ty: ignore[missing-attribute]
    unpinned = [p for p in projects if p.cover_asset_id is None]
    if not unpinned:
        return
    rows = (
        await session.execute(
            select(Shot.project_id, Frame.asset_id)
            .join(Frame, Frame.shot_id == Shot.id)
            .join(Part, Part.id == Shot.part_id)
            .join(Asset, Asset.id == Frame.asset_id)
            .where(
                Shot.project_id.in_([p.id for p in unpinned]),
                Frame.active.is_(True),
                Shot.shoot_status != "discarded",
                Asset.storage == Storage.OBJECT,
                Asset.mime.like("image/%"),
            )
            .order_by(Shot.project_id, Part.order, Shot.order)
            .ext(distinct_on(Shot.project_id))
        )
    ).all()
    derived = {project_id: asset_id for project_id, asset_id in rows}
    for project in unpinned:
        project.derived_cover_asset_id = derived.get(project.id)  # ty: ignore[missing-attribute]


async def attach_list_stats(session: AsyncSession, projects: list[Project]) -> None:
    """Sets `shot_count` and `duration_s` on each project of the list, for its card ("6:00 · 34
    PLANOS"): one grouped query, computed on read and never stored (no migration)."""
    rows = (
        await session.execute(
            select(Shot.project_id, func.count(Shot.id), func.max(Shot.end_s))
            .where(Shot.project_id.in_([p.id for p in projects]))
            .group_by(Shot.project_id)
        )
    ).all()
    stats = {project_id: (count, end) for project_id, count, end in rows}
    for project in projects:
        count, end = stats.get(project.id, (0, None))
        duration = end if end is not None else project.target_duration_s
        project.shot_count = count  # ty: ignore[missing-attribute]
        project.duration_s = float(duration) if duration is not None else None  # ty: ignore[missing-attribute]


# ── Parts and shots ─────────────────────────────────────────────────────────


async def upsert_parts(
    session: AsyncSession, actor: Actor, ref: str, parts: list[PartIn]
) -> list[Part]:
    actor.write()
    project = await get_project(session, actor, ref, need=Role.EDITOR)
    out: list[Part] = []
    for item in parts:
        part = (
            await session.execute(
                select(Part).where(Part.project_id == project.id, Part.order == item.order)
            )
        ).scalar_one_or_none()
        if part is None:
            part = Part(workspace_id=actor.workspace_id, project_id=project.id, order=item.order)
            session.add(part)
        part.name, part.subtitle, part.start_s = item.name, item.subtitle, item.start_s
        part.external_key = item.external_key or part.external_key
        out.append(part)
    await session.flush()
    record(
        session,
        actor,
        "parts.upserted",
        project.slug,
        count=len(out),
        ids=summary_ids(x.id for x in out),
    )
    await live.emit(session, project.id, live.PARTS, [p.id for p in out], actor)
    return out


_SHOT_SCALARS = (
    "start_s",
    "end_s",
    "group",
    "what",
    "text",
    "spoken",
    "site",
    "camera",
    "height",
    "light",
    "sound",
    "when",
    "window",
    "why",
    "frame_prompt",
    "shoot_status",
    "essential",
    "shot_size",
    "movement",
    "rig",
    "orientation",
    "takes_target",
    "delivery_target",
    "delivery",
)


async def _find_shot(session: AsyncSession, project: Project, item: ShotIn) -> Shot | None:
    if item.external_key:
        found = (
            await session.execute(
                select(Shot).where(
                    Shot.project_id == project.id, Shot.external_key == item.external_key
                )
            )
        ).scalar_one_or_none()
        if found:
            return found
    if item.code:
        p, o = parse_shot_code(item.code)
        return (
            await session.execute(
                select(Shot)
                .join(Part, Part.id == Shot.part_id)
                .where(Shot.project_id == project.id, Part.order == p, Shot.order == o)
            )
        ).scalar_one_or_none()
    return None


async def _code(session: AsyncSession, shot: Shot) -> str:
    part = await session.get(Part, shot.part_id)
    return shot_code(part.order if part else 0, shot.order)


async def upsert_shots(
    session: AsyncSession, actor: Actor, ref: str, shots: list[ShotIn]
) -> list[Shot]:
    actor.write()
    project = await get_project(session, actor, ref, need=Role.EDITOR)
    out: list[Shot] = []
    for item in shots:
        shot = await _find_shot(session, project, item)
        created = shot is None
        if shot is not None:
            await require_fresh(
                session, shot, item.expected_updated_at, code=await _code(session, shot)
            )
        if item.code:
            p_order, s_order = parse_shot_code(item.code)
        else:
            p_order, s_order = item.part, item.order
        if shot is None:
            if p_order is None:
                raise ValidationError("a new shot needs a code or a part", key=item.external_key)
            part = (
                await session.execute(
                    select(Part).where(Part.project_id == project.id, Part.order == p_order)
                )
            ).scalar_one_or_none()
            if part is None:
                part = Part(
                    workspace_id=actor.workspace_id,
                    project_id=project.id,
                    order=p_order,
                    name=f"{p_order}",
                )
                session.add(part)
                await session.flush()
            if s_order is None:
                s_order = (
                    await session.execute(
                        select(func.coalesce(func.max(Shot.order), 0)).where(
                            Shot.part_id == part.id
                        )
                    )
                ).scalar_one() + 1
            shot = Shot(
                workspace_id=actor.workspace_id,
                project_id=project.id,
                part_id=part.id,
                order=s_order,
            )
            session.add(shot)
        fields = item.model_dump(exclude_unset=True)
        edited = False
        for k in _SHOT_SCALARS:
            # Photo-only fields (ADR-007) are ignored on a video project, like the guide ignores
            # the video-only ones on a photo project: one place for the API, MCP, proposals,
            # snapshot restore and the exchange import.
            if k in PHOTO_SHOT_FIELDS and project.kind != ProjectKind.PHOTO:
                continue
            if k in fields:
                edited = edited or getattr(shot, k) != fields[k]
                setattr(shot, k, fields[k])
        if item.external_key:
            shot.external_key = item.external_key
        if item.reality is not None:
            edited = edited or _reality_differs(shot, item.reality)
            _apply_reality(shot, item.reality)
        if "voice_block" in fields:
            block = (
                await _ensure_voice_block(session, actor, project, item.voice_block)
                if item.voice_block
                else None
            )
            edited = edited or (block.id if block else None) != shot.voice_block_id
            shot.voice_block_id = block.id if block else None
        if not created and item.locations is not None:
            edited = edited or await _linked_locations(session, shot) != item.locations
        if not created and item.permits is not None:
            edited = edited or await _linked_permits(session, shot) != set(item.permits)
        # Template examples (ADR-043): the flag is honoured on create; on an existing shot it only
        # goes down, and a real change counts as the person adopting the shot. An unchanged
        # re-send (a form that sends every field) keeps it.
        if created:
            shot.is_example = bool(item.is_example)
        elif edited or item.is_example is False:
            shot.is_example = False
        await session.flush()
        if item.locations is not None:
            await _link_locations(session, actor, project, shot, item.locations)
        if item.permits is not None:
            await _link_permits(session, actor, project, shot, item.permits)
        out.append(shot)
    audit(session, actor, "shots.upserted", project.slug, count=len(out))
    await live.emit(session, project.id, live.SHOTS, [s.id for s in out], actor)
    return out


def _reality_differs(shot: Shot, reality: RealityIn) -> bool:
    return (
        shot.reality_status != reality.status
        or shot.reality_note != reality.note
        or shot.reality_checked_on != reality.checked_on
    )


def _apply_reality(shot: Shot, reality: RealityIn) -> None:
    shot.reality_status = reality.status
    shot.reality_note = reality.note
    shot.reality_checked_on = reality.checked_on


async def set_reality(
    session: AsyncSession, actor: Actor, ref: str, code: str, reality: RealityIn
) -> Shot:
    actor.write()
    project = await get_project(session, actor, ref, need=Role.EDITOR)
    shot = await get_shot_by_code(session, project, code)
    if _reality_differs(shot, reality):
        shot.is_example = False  # checking the place is the person working on the shot
    _apply_reality(shot, reality)
    audit(session, actor, "shot.reality", f"{project.slug}/{code}", status=reality.status)
    await live.emit(session, project.id, live.SHOTS, [shot.id], actor)
    return shot


async def move_shots(session: AsyncSession, actor: Actor, ref: str, order: list[str]) -> None:
    """Reorders shots inside their parts; codes renumber, links keep (ADR-014).

    `order` lists every shot code in the new order. A code may move to another part by
    appearing after that part's shots; part boundaries are kept from the current codes.
    """
    actor.write()
    project = await get_project(session, actor, ref, need=Role.EDITOR)
    shots = [await get_shot_by_code(session, project, c) for c in order]
    if len({s.id for s in shots}) != len(shots):
        raise ConflictError("duplicate code in order")
    by_part: dict[uuid.UUID, int] = {}
    for s in shots:
        by_part[s.part_id] = by_part.get(s.part_id, 0) + 1
        s.order = by_part[s.part_id]
    await session.flush()
    record(
        session,
        actor,
        "shots.moved",
        project.slug,
        count=len(shots),
        ids=summary_ids(x.id for x in shots),
    )
    await live.emit(session, project.id, live.SHOTS, [s.id for s in shots], actor)


# ── Locations, permits, people ──────────────────────────────────────────────


async def _location_by_name(session: AsyncSession, project: Project, name: str) -> Location | None:
    return (
        await session.execute(
            select(Location).where(Location.project_id == project.id, Location.name == name)
        )
    ).scalar_one_or_none()


async def upsert_locations(
    session: AsyncSession, actor: Actor, ref: str, items: list[LocationIn]
) -> list[Location]:
    actor.write()
    project = await get_project(session, actor, ref, need=Role.EDITOR)
    out = []
    for item in items:
        loc = await _location_by_name(session, project, item.name)
        if loc is None:
            loc = Location(workspace_id=actor.workspace_id, project_id=project.id, name=item.name)
            session.add(loc)
        else:
            await require_fresh(session, loc, item.expected_updated_at)
        for k, v in item.model_dump(exclude_unset=True, exclude=GUARD_KEYS).items():
            setattr(loc, k, v)
        out.append(loc)
    await session.flush()
    record(
        session,
        actor,
        "locations.upserted",
        project.slug,
        count=len(out),
        ids=summary_ids(x.id for x in out),
    )
    await live.emit(session, project.id, live.LOCATIONS, [x.id for x in out], actor)
    return out


async def _linked_locations(session: AsyncSession, shot: Shot) -> list[str]:
    rows = await session.execute(
        select(Location.name)
        .join(ShotLocation, ShotLocation.location_id == Location.id)
        .where(ShotLocation.shot_id == shot.id)
        .order_by(ShotLocation.order)
    )
    return list(rows.scalars())


async def _linked_permits(session: AsyncSession, shot: Shot) -> set[str]:
    rows = await session.execute(
        select(Permit.entity)
        .join(ShotPermit, ShotPermit.permit_id == Permit.id)
        .where(ShotPermit.shot_id == shot.id)
    )
    return set(rows.scalars())


async def _link_locations(
    session: AsyncSession, actor: Actor, project: Project, shot: Shot, names: list[str]
) -> None:
    await session.execute(delete(ShotLocation).where(ShotLocation.shot_id == shot.id))
    for i, name in enumerate(names):
        loc = await _location_by_name(session, project, name)
        if loc is None:
            loc = Location(workspace_id=actor.workspace_id, project_id=project.id, name=name)
            session.add(loc)
            await session.flush()
        session.add(
            ShotLocation(
                workspace_id=actor.workspace_id,
                shot_id=shot.id,
                location_id=loc.id,
                role=LocationRole.PRIMARY if i == 0 else LocationRole.ALTERNATIVE,
                order=i,
            )
        )


async def _permit_by_entity(session: AsyncSession, project: Project, entity: str) -> Permit | None:
    return (
        await session.execute(
            select(Permit).where(Permit.project_id == project.id, Permit.entity == entity)
        )
    ).scalar_one_or_none()


async def upsert_permits(
    session: AsyncSession, actor: Actor, ref: str, items: list[PermitIn]
) -> list[Permit]:
    actor.write()
    project = await get_project(session, actor, ref, need=Role.EDITOR)
    out = []
    for item in items:
        permit = await _permit_by_entity(session, project, item.entity)
        if permit is None:
            permit = Permit(
                workspace_id=actor.workspace_id, project_id=project.id, entity=item.entity
            )
            session.add(permit)
        else:
            await require_fresh(session, permit, item.expected_updated_at)
        previous = permit.status
        fields = item.model_dump(exclude_unset=True, exclude=GUARD_KEYS)
        for k, v in fields.items():
            setattr(permit, k, v)
        stamp_requested_on(project, permit, previous, fields)
        out.append(permit)
    await session.flush()
    record(
        session,
        actor,
        "permits.upserted",
        project.slug,
        count=len(out),
        ids=summary_ids(x.id for x in out),
    )
    await live.emit(session, project.id, live.PERMITS, [x.id for x in out], actor)
    return out


async def _link_permits(
    session: AsyncSession, actor: Actor, project: Project, shot: Shot, entities: list[str]
) -> None:
    await session.execute(delete(ShotPermit).where(ShotPermit.shot_id == shot.id))
    for entity in entities:
        permit = await _permit_by_entity(session, project, entity)
        if permit is None:
            permit = Permit(workspace_id=actor.workspace_id, project_id=project.id, entity=entity)
            session.add(permit)
            await session.flush()
        session.add(
            ShotPermit(workspace_id=actor.workspace_id, shot_id=shot.id, permit_id=permit.id)
        )


async def add_people(
    session: AsyncSession, actor: Actor, ref: str, items: list[PersonIn]
) -> list[Person]:
    actor.write()
    project = await get_project(session, actor, ref, need=Role.EDITOR)
    out = []
    for item in items:
        data = item.model_dump(exclude={"project_level", *GUARD_KEYS})
        person = Person(
            workspace_id=actor.workspace_id,
            project_id=project.id if item.project_level else None,
            **data,
        )
        session.add(person)
        out.append(person)
    await session.flush()
    record(
        session,
        actor,
        "people.added",
        project.slug,
        count=len(out),
        ids=summary_ids(x.id for x in out),
    )
    await live.emit(session, project.id, live.PEOPLE, [x.id for x in out], actor)
    return out


async def upsert_people(
    session: AsyncSession, actor: Actor, ref: str, items: list[PersonIn]
) -> list[Person]:
    """Idempotent by name (case-insensitive) within the project, or within the workspace
    contacts when `project_level` is false. Only the fields sent are changed."""
    actor.write()
    project = await get_project(session, actor, ref, need=Role.EDITOR)
    out = []
    for item in items:
        scope = project.id if item.project_level else None
        stmt = select(Person).where(func.lower(Person.name) == item.name.lower())
        stmt = stmt.where(Person.project_id == scope if scope else Person.project_id.is_(None))
        person = (await session.execute(stmt)).scalars().first()
        if person is None:
            person = Person(workspace_id=actor.workspace_id, project_id=scope, name=item.name)
            session.add(person)
        else:
            await require_fresh(session, person, item.expected_updated_at)
        for k, v in item.model_dump(
            exclude_unset=True, exclude={"project_level", *GUARD_KEYS}
        ).items():
            setattr(person, k, v)
        out.append(person)
    await session.flush()
    record(
        session,
        actor,
        "people.upserted",
        project.slug,
        count=len(out),
        ids=summary_ids(x.id for x in out),
    )
    await live.emit(session, project.id, live.PEOPLE, [x.id for x in out], actor)
    return out


# ── Documents ───────────────────────────────────────────────────────────────


async def upsert_documents(
    session: AsyncSession, actor: Actor, ref: str, items: list[DocumentIn]
) -> list[Document]:
    actor.write()
    project = await get_project(session, actor, ref, need=Role.EDITOR)
    out = []
    for item in items:
        doc = (
            await session.execute(
                select(Document).where(
                    Document.project_id == project.id,
                    Document.kind == item.kind,
                    Document.title == item.title,
                )
            )
        ).scalar_one_or_none()
        if doc is None:
            doc = Document(workspace_id=actor.workspace_id, project_id=project.id, kind=item.kind)
            session.add(doc)
        else:
            await require_fresh(session, doc, item.expected_updated_at)
        for k, v in item.model_dump(exclude=GUARD_KEYS).items():
            setattr(doc, k, v)
        out.append(doc)
    await session.flush()
    record(
        session,
        actor,
        "documents.upserted",
        project.slug,
        count=len(out),
        ids=summary_ids(x.id for x in out),
    )
    await live.emit(session, project.id, live.DOCUMENTS, [x.id for x in out], actor)
    return out


# ── Voice and sound ─────────────────────────────────────────────────────────


async def _ensure_voice_block(
    session: AsyncSession, actor: Actor, project: Project, code: str
) -> VoiceBlock:
    order = int(code.lstrip("Vv"))
    block = (
        await session.execute(
            select(VoiceBlock).where(VoiceBlock.project_id == project.id, VoiceBlock.order == order)
        )
    ).scalar_one_or_none()
    if block is None:
        block = VoiceBlock(workspace_id=actor.workspace_id, project_id=project.id, order=order)
        session.add(block)
        await session.flush()
        await studio.cues_of(session, block)  # every block starts with one cue over its text
    return block


async def upsert_voice_blocks(
    session: AsyncSession, actor: Actor, ref: str, items: list[VoiceBlockIn]
) -> list[VoiceBlock]:
    actor.write()
    project = await get_project(session, actor, ref, need=Role.EDITOR)
    out = []
    for item in items:
        block = await _ensure_voice_block(session, actor, project, item.code)
        await require_fresh(session, block, item.expected_updated_at)
        for k, v in item.model_dump(
            exclude={"code", "narrator_id", *GUARD_KEYS}, exclude_unset=True
        ).items():
            setattr(block, k, v)
        if "narrator_id" in item.model_fields_set:
            await narrators.link_block(session, actor, block, item.narrator_id)
        out.append(block)
    await session.flush()
    for block in out:
        await studio.sync_whole_text_cue(session, block)
    record(
        session,
        actor,
        "voice_blocks.upserted",
        project.slug,
        count=len(out),
        ids=summary_ids(x.id for x in out),
    )
    await live.emit(session, project.id, live.VOICE, [x.id for x in out], actor)
    return out


async def add_cues(
    session: AsyncSession, actor: Actor, ref: str, items: list[SoundCueIn]
) -> list[SoundCue]:
    actor.write()
    project = await get_project(session, actor, ref, need=Role.EDITOR)
    out = []
    for item in items:
        if item.end_s <= item.start_s:
            raise ValidationError("cue end must be after start", name=item.name)
        anchor = None
        if item.anchor_shot:
            anchor = (await get_shot_by_code(session, project, item.anchor_shot)).id
        if item.asset_id is not None:
            await require_audio_asset(session, project, item.asset_id, {AssetKind.SFX})
        fields = item.model_dump(exclude={"anchor_shot"})
        cue = (
            (
                await session.execute(
                    select(SoundCue).where(
                        SoundCue.project_id == project.id,
                        SoundCue.kind == item.kind,
                        SoundCue.name == item.name,
                        SoundCue.start_s == item.start_s,
                    )
                )
            )
            .scalars()
            .first()
        )  # idempotent: a cue is the same cue when kind, name and start match
        if cue is None:
            cue = SoundCue(workspace_id=actor.workspace_id, project_id=project.id)
            session.add(cue)
        for k, v in fields.items():
            setattr(cue, k, v)
        cue.anchor_shot_id = anchor
        out.append(cue)
    await session.flush()
    record(
        session,
        actor,
        "cues.added",
        project.slug,
        count=len(out),
        ids=summary_ids(x.id for x in out),
    )
    await live.emit(session, project.id, live.CUES, [x.id for x in out], actor)
    return out


async def upsert_markers(
    session: AsyncSession, actor: Actor, ref: str, items: list[MarkerIn]
) -> list[Marker]:
    """Timeline markers (the guide's highlighted moments), keyed by time and name."""
    actor.write()
    project = await get_project(session, actor, ref, need=Role.EDITOR)
    out = []
    for item in items:
        marker = (
            (
                await session.execute(
                    select(Marker).where(
                        Marker.project_id == project.id,
                        Marker.time_s == item.time_s,
                        Marker.name == item.name,
                    )
                )
            )
            .scalars()
            .first()
        )
        if marker is None:
            marker = Marker(workspace_id=actor.workspace_id, project_id=project.id)
            session.add(marker)
            fields = item.model_dump()  # a new row takes every default
        else:
            fields = item.model_dump(exclude_unset=True)  # an update keeps what was not sent
        for k, v in fields.items():
            setattr(marker, k, v)
        out.append(marker)
    await session.flush()
    record(
        session,
        actor,
        "markers.upserted",
        project.slug,
        count=len(out),
        ids=summary_ids(x.id for x in out),
    )
    await live.emit(session, project.id, live.MIX, [x.id for x in out], actor)
    return out


async def upsert_mix_spans(
    session: AsyncSession, actor: Actor, ref: str, items: list[MixSpanIn]
) -> list[MixSpan]:
    """No-music, real-sound and silence stretches, keyed by kind and times."""
    actor.write()
    project = await get_project(session, actor, ref, need=Role.EDITOR)
    out = []
    for item in items:
        if item.end_s <= item.start_s:
            raise ValidationError("span end must be after start", start_s=str(item.start_s))
        span = (
            (
                await session.execute(
                    select(MixSpan).where(
                        MixSpan.project_id == project.id,
                        MixSpan.kind == item.kind,
                        MixSpan.start_s == item.start_s,
                        MixSpan.end_s == item.end_s,
                    )
                )
            )
            .scalars()
            .first()
        )
        if span is None:
            span = MixSpan(workspace_id=actor.workspace_id, project_id=project.id)
            session.add(span)
        for k, v in item.model_dump().items():
            setattr(span, k, v)
        out.append(span)
    await session.flush()
    record(
        session,
        actor,
        "mix_spans.upserted",
        project.slug,
        count=len(out),
        ids=summary_ids(x.id for x in out),
    )
    await live.emit(session, project.id, live.MIX, [x.id for x in out], actor)
    return out


async def add_checklist_items(
    session: AsyncSession, actor: Actor, ref: str | None, kind: ChecklistKind, texts: list[str]
) -> list[ChecklistItem]:
    """With ref=None the items are the workspace template (spec E20)."""
    actor.write()
    project = await get_project(session, actor, ref, need=Role.EDITOR) if ref else None
    project_id = project.id if project else None
    start = (
        await session.execute(
            select(func.coalesce(func.max(ChecklistItem.order), 0)).where(
                ChecklistItem.workspace_id == actor.workspace_id,
                ChecklistItem.project_id == project_id,
                ChecklistItem.list == kind,
            )
        )
    ).scalar_one()
    existing = {
        c.text: c
        for c in (
            await session.execute(
                select(ChecklistItem).where(
                    ChecklistItem.workspace_id == actor.workspace_id,
                    ChecklistItem.project_id == project_id,
                    ChecklistItem.list == kind,
                )
            )
        ).scalars()
    }  # idempotent: an item already on the list is returned, not added again
    out: list[ChecklistItem] = []
    added = 0
    for t in texts:
        item = existing.get(t)
        if item is None:
            added += 1
            item = ChecklistItem(
                workspace_id=actor.workspace_id,
                project_id=project_id,
                list=kind,
                text=t,
                order=start + added,
            )
            session.add(item)
            existing[t] = item
        out.append(item)
    await session.flush()
    if project is not None:
        record(session, actor, "checklist.items_added", project.slug, count=added)
        await live.emit(session, project.id, live.CHECKLIST, [x.id for x in out], actor)
    return out


async def restore_checklists(
    session: AsyncSession, actor: Actor, ref: str, lines: list[dict[str, Any]]
) -> None:
    """Adds the checklist lines of an exchange document, ticked as they were. One written before
    lines could be ticked has no `done`."""
    for kind in ChecklistKind:
        wanted = [c for c in lines if c["list"] == kind]
        if not wanted:
            continue
        done = {c["text"] for c in wanted if c.get("done")}
        for item in await add_checklist_items(
            session, actor, ref, kind, [c["text"] for c in wanted]
        ):
            item.done = item.text in done
    await session.flush()


async def voice_block_for(session: AsyncSession, actor: Actor, ref: str, code: str) -> VoiceBlock:
    project = await get_project(session, actor, ref)
    return await get_voice_block(session, project, code)


def seconds(value: Decimal | None) -> float | None:
    return float(value) if value is not None else None
