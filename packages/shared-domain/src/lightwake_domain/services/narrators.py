# SPDX-License-Identifier: AGPL-3.0-or-later
"""Narrators (E110g): the people and AI voices a workspace narrates with, reusable across projects.

Everyone in the workspace reads the registry; editors and owners write it. A narrator is archived,
never deleted: blocks and cues that point at it keep it, and an archived one cannot be picked again
until it comes back. The name is unique per workspace among the live ones (case-insensitive).

Linking is by `narrator_id` on a voice block (the block's narrator) and on a cue (an override for
that take). The free-text `author` / `speaker` columns stay the name every other reader uses (the
booth's take naming, spend labels, the texts page, exports, the worker), so the rule is one:
linking writes the narrator's name there, renaming rewrites it on every linked row, and unlinking
clears it only when it still is that narrator's name (a cue then falls back to its block). Takes
already recorded keep the name they were recorded with."""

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
from lightwake_domain.persistence.models import Narrator, VoiceBlock, VoiceCue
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


async def _usage(session: AsyncSession, actor: Actor) -> dict[uuid.UUID, int]:
    """Projects each narrator is linked in, through a block or a cue."""
    links = union_all(
        select(VoiceBlock.narrator_id.label("nid"), VoiceBlock.project_id.label("pid")).where(
            VoiceBlock.workspace_id == actor.workspace_id, VoiceBlock.narrator_id.is_not(None)
        ),
        select(VoiceCue.narrator_id.label("nid"), VoiceBlock.project_id.label("pid"))
        .join(VoiceBlock, VoiceBlock.id == VoiceCue.block_id)
        .where(VoiceCue.workspace_id == actor.workspace_id, VoiceCue.narrator_id.is_not(None)),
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
        # the linked rows carry the name every other reader uses
        await session.execute(
            sql_update(VoiceBlock)
            .where(VoiceBlock.workspace_id == actor.workspace_id, VoiceBlock.narrator_id == row.id)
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
    session: AsyncSession,
    actor: Actor,
    block: VoiceBlock,
    narrator_id: uuid.UUID | None,
    *,
    clear_text: bool = False,
) -> None:
    """Sets (or clears) a block's narrator, keeping `author` in step. Cleared, the author goes
    when it still is that narrator's name, or always with `clear_text` (the picker's «none»)."""
    old = await session.get(Narrator, block.narrator_id) if block.narrator_id else None
    if narrator_id is None:
        if clear_text or (old is not None and block.author == old.name):
            block.author = None
        block.narrator_id = None
        return
    row = await pickable(session, actor, narrator_id)
    block.narrator_id = row.id
    block.author = row.name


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


async def unlink_if_renamed(
    session: AsyncSession, row: VoiceBlock | VoiceCue, text: str | None
) -> None:
    """A hand-written author/speaker that is not the linked narrator's name unlinks it: the view,
    the readers and a later rename must never disagree about who narrates."""
    if row.narrator_id is None:
        return
    n = await session.get(Narrator, row.narrator_id)
    if n is None or (text or None) != n.name:
        row.narrator_id = None
