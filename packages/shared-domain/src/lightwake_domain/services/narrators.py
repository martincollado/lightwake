# SPDX-License-Identifier: AGPL-3.0-or-later
"""Narrators (E110g): the people and AI voices a workspace narrates with, reusable across projects.

Everyone in the workspace reads the registry; editors and owners write it. A narrator is archived,
never deleted: blocks and cues that point at it keep it, and an archived one cannot be picked again
until it comes back. The name is unique per workspace among the live ones (case-insensitive).

Who narrates (ADR-058) is resolved on every read, never copied into rows: the cue's own
`narrator_id`, else the block's, else the project's `default_narrator_id`. An archived narrator
keeps resolving wherever it is linked (flagged `archived`); it only cannot be picked again.

A block's `author` is who wrote the text, not who speaks it: linking or unlinking a narrator never
writes it. Older links copied the narrator's name there, so a rename still follows the rows whose
author is exactly the old name. A cue's `speaker` is who speaks, the same thing as its narrator, so
there the two stay coupled: linking writes the name, renaming rewrites it, unlinking clears it when
it still is that name, and writing another name unlinks. The name a take or a label gets is
`speaker_name`. Takes already recorded keep the name they were recorded with."""

from datetime import UTC, datetime
from typing import Any
import uuid

from sqlalchemy import func, select, union_all
from sqlalchemy import update as sql_update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_domain.ai import voice_models
from lightwake_domain.auth import Actor
from lightwake_domain.errors import ConflictError, NotFoundError, ValidationError
from lightwake_domain.persistence.models import Narrator, Project, VoiceBlock, VoiceCue
from lightwake_domain.schemas import NarratorIn, NarratorPatch
from lightwake_domain.services.common import audit


def out(n: Narrator, projects: int = 0) -> dict[str, Any]:
    return {
        "id": str(n.id),
        "name": n.name,
        "kind": n.kind,
        "ai_voice_id": n.ai_voice_id,
        "ai_model": n.ai_model,
        "notes": n.notes,
        "sample_asset_id": str(n.sample_asset_id) if n.sample_asset_id else None,
        "archived": n.archived_at is not None,
        "archived_at": n.archived_at.isoformat() if n.archived_at else None,
        "projects": projects,
        "updated_at": n.updated_at.isoformat() if n.updated_at else None,
    }


def brief(n: Narrator | None) -> dict[str, Any] | None:
    """What a block or cue shows of its narrator."""
    if n is None:
        return None
    return {
        "id": str(n.id),
        "name": n.name,
        "kind": n.kind,
        "ai_model": n.ai_model,
        "archived": n.archived_at is not None,
    }


def resolve[T](cue: T | None, block: T | None, project: T | None) -> tuple[T | None, str | None]:
    """The narrator that applies and where it comes from: `cue`, `block` or `project`."""
    for value, source in ((cue, "cue"), (block, "block"), (project, "project")):
        if value is not None:
            return value, source
    return None, None


def speaker_name(
    cue_speaker: str | None, narrator: Narrator | None, author: str | None
) -> str | None:
    """The name a take or a label gets: the cue's speaker, else the narrator that applies, else
    the block's author (a name written by hand before anything was linked)."""
    return cue_speaker or (narrator.name if narrator else None) or author or None


async def narrator_for(
    session: AsyncSession, project: Project, block: VoiceBlock, cue: VoiceCue | None
) -> Narrator | None:
    """The narrator that applies to a cue (or, without one, to the whole block)."""
    nid, _ = resolve(
        cue.narrator_id if cue else None, block.narrator_id, project.default_narrator_id
    )
    return await session.get(Narrator, nid) if nid else None


async def _usage(session: AsyncSession, actor: Actor) -> dict[uuid.UUID, int]:
    """Projects each narrator is linked in: as their default, or through a block or a cue."""
    links = union_all(
        select(VoiceBlock.narrator_id.label("nid"), VoiceBlock.project_id.label("pid")).where(
            VoiceBlock.workspace_id == actor.workspace_id, VoiceBlock.narrator_id.is_not(None)
        ),
        select(VoiceCue.narrator_id.label("nid"), VoiceBlock.project_id.label("pid"))
        .join(VoiceBlock, VoiceBlock.id == VoiceCue.block_id)
        .where(VoiceCue.workspace_id == actor.workspace_id, VoiceCue.narrator_id.is_not(None)),
        select(Project.default_narrator_id.label("nid"), Project.id.label("pid")).where(
            Project.workspace_id == actor.workspace_id, Project.default_narrator_id.is_not(None)
        ),
    ).subquery()
    rows = await session.execute(
        select(links.c.nid, func.count(func.distinct(links.c.pid))).group_by(links.c.nid)
    )
    return {nid: n for nid, n in rows.all()}


async def list_narrators(
    session: AsyncSession, actor: Actor, *, include_archived: bool = True
) -> list[dict[str, Any]]:
    actor.read()
    q = select(Narrator).where(Narrator.workspace_id == actor.workspace_id)
    if not include_archived:
        q = q.where(Narrator.archived_at.is_(None))
    rows = list((await session.execute(q.order_by(func.lower(Narrator.name)))).scalars())
    usage = await _usage(session, actor)
    live = [n for n in rows if n.archived_at is None]
    archived = [n for n in rows if n.archived_at is not None]
    return [out(n, usage.get(n.id, 0)) for n in [*live, *archived]]


async def live_choices(session: AsyncSession, workspace_id: uuid.UUID) -> list[dict[str, Any]]:
    """The live narrators a picker offers (no role check: the caller already read the project)."""
    rows = (
        await session.execute(
            select(Narrator)
            .where(Narrator.workspace_id == workspace_id, Narrator.archived_at.is_(None))
            .order_by(func.lower(Narrator.name))
        )
    ).scalars()
    return [b for b in (brief(n) for n in rows) if b is not None]


async def by_ids(
    session: AsyncSession, workspace_id: uuid.UUID, ids: set[uuid.UUID]
) -> dict[uuid.UUID, Narrator]:
    if not ids:
        return {}
    rows = (
        await session.execute(
            select(Narrator).where(Narrator.workspace_id == workspace_id, Narrator.id.in_(ids))
        )
    ).scalars()
    return {n.id: n for n in rows}


async def _get(session: AsyncSession, actor: Actor, narrator_id: uuid.UUID | str) -> Narrator:
    try:
        nid = uuid.UUID(str(narrator_id))
    except ValueError:
        raise NotFoundError("narrator not found", narrator=str(narrator_id)) from None
    row = await session.get(Narrator, nid)
    if row is None or row.workspace_id != actor.workspace_id:
        raise NotFoundError("narrator not found", narrator=str(narrator_id))
    return row


async def pickable(session: AsyncSession, actor: Actor, narrator_id: uuid.UUID) -> Narrator:
    """A narrator a block or cue may be linked to now: of this workspace and not archived."""
    row = await _get(session, actor, narrator_id)
    if row.archived_at is not None:
        raise ValidationError(
            "this narrator is archived: bring it back in Settings to use it",
            narrator=str(narrator_id),
        )
    return row


async def _name_free(
    session: AsyncSession, actor: Actor, name: str, *, other_than: uuid.UUID | None = None
) -> None:
    found = (
        await session.execute(
            select(Narrator.id).where(
                Narrator.workspace_id == actor.workspace_id,
                Narrator.archived_at.is_(None),
                func.lower(Narrator.name) == name.lower(),
            )
        )
    ).scalar_one_or_none()
    if found is not None and found != other_than:
        raise ConflictError("a narrator with this name exists", name=name)


async def _flush_named(session: AsyncSession, name: str) -> None:
    """A concurrent narrator with the same live name loses at the unique index: a conflict,
    like the check before it, never a 500."""
    try:
        async with session.begin_nested():
            await session.flush()
    except IntegrityError:
        raise ConflictError("a narrator with this name exists", name=name) from None


def _check_voice(kind: str, ai_voice_id: str | None, ai_model: str | None = None) -> None:
    if kind == "ai" and not ai_voice_id:
        raise ValidationError("an AI narrator needs its provider voice id", field="ai_voice_id")
    if kind == "ai" and ai_model and ai_model not in voice_models.MODELS:
        raise ValidationError(
            "unknown voice model", field="ai_model", allowed=",".join(voice_models.MODELS)
        )


async def create(session: AsyncSession, actor: Actor, data: NarratorIn) -> dict[str, Any]:
    actor.write()
    _check_voice(data.kind, data.ai_voice_id, data.ai_model)
    await _name_free(session, actor, data.name)
    row = Narrator(
        workspace_id=actor.workspace_id,
        name=data.name,
        kind=data.kind,
        ai_voice_id=data.ai_voice_id if data.kind == "ai" else None,
        ai_model=data.ai_model if data.kind == "ai" else None,
        notes=data.notes or None,
    )
    session.add(row)
    await _flush_named(session, row.name)
    audit(session, actor, "narrator.created", str(row.id), name=row.name, kind=row.kind)
    return out(row)


async def update(
    session: AsyncSession, actor: Actor, narrator_id: uuid.UUID | str, patch: NarratorPatch
) -> dict[str, Any]:
    actor.write()
    row = await _get(session, actor, narrator_id)
    sent = patch.model_fields_set
    old_name = row.name
    archived = row.archived_at is not None
    if "archived" in sent and patch.archived is not None:
        archived = patch.archived
    name = patch.name if "name" in sent and patch.name else row.name
    if not archived and (name.lower() != old_name.lower() or row.archived_at is not None):
        await _name_free(session, actor, name, other_than=row.id)
    kind = patch.kind if "kind" in sent and patch.kind else row.kind
    voice = patch.ai_voice_id if "ai_voice_id" in sent else row.ai_voice_id
    _check_voice(kind, voice, patch.ai_model if "ai_model" in sent else row.ai_model)
    row.name = name
    row.kind = kind
    row.ai_voice_id = voice if kind == "ai" else None
    if "ai_model" in sent or kind != "ai":
        row.ai_model = (patch.ai_model or None) if kind == "ai" else None
    if "notes" in sent:
        row.notes = patch.notes or None
    if archived and row.archived_at is None:
        row.archived_at = datetime.now(UTC)
    elif not archived:
        row.archived_at = None
    row.updated_at = datetime.now(UTC)
    if name != old_name:
        # cues carry the speaker's name; a block's author follows only where it is the old name
        await session.execute(
            sql_update(VoiceBlock)
            .where(
                VoiceBlock.workspace_id == actor.workspace_id,
                VoiceBlock.narrator_id == row.id,
                VoiceBlock.author == old_name,
            )
            .values(author=name)
        )
        await session.execute(
            sql_update(VoiceCue)
            .where(VoiceCue.workspace_id == actor.workspace_id, VoiceCue.narrator_id == row.id)
            .values(speaker=name)
        )
    await _flush_named(session, row.name)
    audit(session, actor, "narrator.updated", str(row.id), fields=sorted(sent))
    usage = await _usage(session, actor)
    return out(row, usage.get(row.id, 0))


async def link_block(
    session: AsyncSession, actor: Actor, block: VoiceBlock, narrator_id: uuid.UUID | None
) -> None:
    """Sets (or clears) a block's own narrator; cleared, the block falls back to the project's.
    The author is left as written."""
    if narrator_id is not None:
        narrator_id = (await pickable(session, actor, narrator_id)).id
    block.narrator_id = narrator_id


async def link_cue(
    session: AsyncSession, actor: Actor, cue: VoiceCue, narrator_id: uuid.UUID | None
) -> None:
    """Sets (or clears) a cue's own narrator; cleared, the cue falls back to its block's."""
    old = await session.get(Narrator, cue.narrator_id) if cue.narrator_id else None
    if narrator_id is None:
        if old is not None and cue.speaker == old.name:
            cue.speaker = None
        cue.narrator_id = None
        return
    row = await pickable(session, actor, narrator_id)
    cue.narrator_id = row.id
    cue.speaker = row.name


async def unlink_if_renamed(session: AsyncSession, cue: VoiceCue) -> None:
    """A hand-written speaker that is not the linked narrator's name unlinks it: the view, the
    readers and a later rename must never disagree about who speaks."""
    if cue.narrator_id is None:
        return
    n = await session.get(Narrator, cue.narrator_id)
    if n is None or cue.speaker != n.name:
        cue.narrator_id = None
