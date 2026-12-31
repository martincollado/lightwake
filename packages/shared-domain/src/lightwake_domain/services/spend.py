# SPDX-License-Identifier: AGPL-3.0-or-later
"""The spend view (E18): a month of generations, what they add up to, and the monthly cap.

Read-only apart from `set_cap`. Approving, discarding and running stay in `generations`; this
module only reports and owns the workspace setting `monthly_cap_usd` (absent = no cap, 0 blocks).

Months are UTC calendar months, like `generations.monthly_spend`. A generation that was approved
belongs to the month of its approval; one that was never approved (budgeted, discarded) belongs
to the month it was created. What counts toward the cap is the same rule as the approval check:
actual cost where known, else the estimate, of approved, running and completed generations plus
failed ones that still billed.
"""

from collections import defaultdict
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from decimal import Decimal
import re
from typing import Any
import uuid

from sqlalchemy import Numeric, case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_domain.auth import Actor
from lightwake_domain.enums import GenerationKind, GenerationStatus, Role
from lightwake_domain.errors import BudgetError, ForbiddenError, ValidationError
from lightwake_domain.persistence.models import (
    Asset,
    AssistantMessage,
    AssistantThread,
    AuditEntry,
    Generation,
    Member,
    MusicPiece,
    Project,
    SoundCue,
    VoiceBlock,
    VoiceCue,
    VoiceTake,
    Workspace,
)
from lightwake_domain.services import access, narrators
from lightwake_domain.services import settings as settings_svc
from lightwake_domain.services.common import audit
from lightwake_domain.voice_cues import cue_code

HISTORY_MONTHS = 6
_MONTH = re.compile(r"^(\d{4})-(0[1-9]|1[0-2])$")
_COUNTED = {GenerationStatus.APPROVED, GenerationStatus.RUNNING, GenerationStatus.COMPLETED}


def _counted(gen: Generation) -> bool:
    if gen.status in _COUNTED:
        return True
    return gen.status == GenerationStatus.FAILED and gen.actual_cost is not None


class SpendNotAllowedError(ForbiddenError):
    """The workspace's spend policy is `owner_only` and the actor is not the owner (ADR-038 §2)."""

    code = "spend_owner_only"


class UserCapError(BudgetError):
    """The actor reached their own daily limit under the `per_user_cap` policy (ADR-038 §2)."""

    code = "spend_user_cap"


async def effective_policy(session: AsyncSession, ws: Workspace) -> str:
    """The policy in force: the workspace's choice, else `owner_only` when more than one person is
    in it and `open` when it is a single person's (so a solo workspace behaves as it always did)."""
    chosen = settings_svc.spend_policy(ws.settings).policy
    if chosen is not None:
        return chosen
    members = (
        await session.execute(select(func.count()).where(Member.workspace_id == ws.id))
    ).scalar_one()
    return "owner_only" if members > 1 else "open"


async def policy_for(session: AsyncSession, actor: Actor) -> str:
    actor.read()
    ws = await session.get(Workspace, actor.workspace_id)
    return await effective_policy(session, ws) if ws is not None else "open"


async def may_spend(session: AsyncSession, actor: Actor) -> bool:
    """For the screens: whether approving or asking the assistant would be refused outright (a
    person under a daily limit may spend, and is told when they reach it)."""
    return access.sees_everything(actor) or await policy_for(session, actor) != "owner_only"


_VIAS = ("web", "mcp", "worker", "system")


def _who_ids(user_id: str) -> list[str]:
    """`approved_by` is `<via>:<user id>`: a person's spend is the same person on every surface."""
    return [f"{via}:{user_id}" for via in _VIAS]


def _utc_day_start(now: datetime | None) -> datetime:
    return (
        (now or datetime.now(UTC))
        .astimezone(UTC)
        .replace(hour=0, minute=0, second=0, microsecond=0)
    )


async def spent_today_by_user(
    session: AsyncSession, actor: Actor, now: datetime | None = None
) -> Decimal:
    """What this person committed today (UTC): the generations they approved (assistant calls
    included, they are recorded as generations) at actual cost where known, else the estimate."""
    spent = (
        await session.execute(
            select(
                func.coalesce(
                    func.sum(func.coalesce(Generation.actual_cost, Generation.estimated_cost)), 0
                )
            ).where(
                Generation.workspace_id == actor.workspace_id,
                Generation.cost_unit == "USD",
                Generation.approved_at >= _utc_day_start(now),
                Generation.approved_by.in_(_who_ids(actor.user_id)),
                (Generation.status.in_([s.value for s in _COUNTED]))
                | (
                    (Generation.status == GenerationStatus.FAILED)
                    & Generation.actual_cost.is_not(None)
                ),
            )
        )
    ).scalar_one()
    return Decimal(spent)


async def spent_today_by_everyone(
    session: AsyncSession, actor: Actor, now: datetime | None = None
) -> dict[str, Decimal]:
    """What each person committed today (UTC), by user id, for the owner's per-person view (E90e).
    Same rule as `spent_today_by_user`: a person is the same on every surface (`approved_by` is
    `<via>:<user id>`), at actual cost where known, else the estimate."""
    actor.admin()
    rows = (
        await session.execute(
            select(
                Generation.approved_by,
                func.coalesce(
                    func.sum(func.coalesce(Generation.actual_cost, Generation.estimated_cost)), 0
                ),
            )
            .where(
                Generation.workspace_id == actor.workspace_id,
                Generation.cost_unit == "USD",
                Generation.approved_at >= _utc_day_start(now),
                Generation.approved_by.is_not(None),
                (Generation.status.in_([s.value for s in _COUNTED]))
                | (
                    (Generation.status == GenerationStatus.FAILED)
                    & Generation.actual_cost.is_not(None)
                ),
            )
            .group_by(Generation.approved_by)
        )
    ).all()
    out: dict[str, Decimal] = defaultdict(Decimal)
    for who, total in rows:
        via, _, user_id = (who or "").partition(":")
        if via in _VIAS and user_id:
            out[user_id] += Decimal(total)
    return dict(out)


async def assistant_messages_today_by_user(
    session: AsyncSession, actor: Actor, now: datetime | None = None
) -> int:
    """The questions this person asked the assistant today (every thread, retries included)."""
    return (
        await session.execute(
            select(func.count())
            .select_from(AssistantMessage)
            .join(AssistantThread, AssistantThread.id == AssistantMessage.thread_id)
            .where(
                AssistantMessage.workspace_id == actor.workspace_id,
                AssistantMessage.role == "user",
                AssistantThread.user_id == actor.user_id,
                AssistantMessage.created_at >= _utc_day_start(now),
            )
        )
    ).scalar_one()


async def check_may_spend(
    session: AsyncSession,
    actor: Actor,
    ws: Workspace,
    estimate: Decimal,
    *,
    assistant: bool = False,
    now: datetime | None = None,
) -> None:
    """The spend rule (ADR-038 §2), asked wherever money is committed: approving a generation, a
    batch, and an assistant turn (`assistant=True`, a question that costs an unknown amount, so the
    check is that the person is still under their limit). Call it under the workspace lock so two
    yeses cannot both slip under a per-user cap. The owner is never refused here (the monthly cap
    still applies to them)."""
    if access.sees_everything(actor):
        return
    policy = await effective_policy(session, ws)
    if policy == "open":
        return
    if policy == "owner_only":
        raise SpendNotAllowedError("only the owner may commit spend in this workspace")
    rule = settings_svc.spend_policy(ws.settings)
    if rule.per_user_daily_usd is not None:
        cap = Decimal(str(rule.per_user_daily_usd))
        spent = await spent_today_by_user(session, actor, now)
        over = spent >= cap if assistant else spent + estimate > cap
        if over:
            raise UserCapError("your daily spend limit is reached", cap=str(cap), spent=str(spent))
    if assistant and rule.assistant_per_user_daily is not None:
        asked = await assistant_messages_today_by_user(session, actor, now)
        if asked >= rule.assistant_per_user_daily:
            raise UserCapError(
                "your daily assistant limit is reached", cap=rule.assistant_per_user_daily
            )


@dataclass(frozen=True)
class SpendRow:
    generation: Generation
    project_slug: str | None
    project_title: str | None
    external: bool
    #: what the generation is for, readable: filled by `list_month` (see `_describe`)
    label: dict[str, Any] | None = None
    #: the file it made (the latest one), for a thumbnail or a player
    asset: dict[str, Any] | None = None
    #: the earlier failed generation of the same shot that this one re-does
    redo_of: dict[str, Any] | None = None

    @property
    def counted(self) -> bool:
        return _counted(self.generation)

    @property
    def committed(self) -> Decimal:
        gen = self.generation
        cost = gen.actual_cost if gen.actual_cost is not None else gen.estimated_cost
        return cost if cost is not None else Decimal(0)


def _first(year: int, mon: int) -> datetime:
    return datetime(year, mon, 1, tzinfo=UTC)


def _shift(year: int, mon: int, delta: int) -> tuple[int, int]:
    index = year * 12 + (mon - 1) + delta
    return index // 12, index % 12 + 1


def parse_month(month: str | None, now: datetime | None = None) -> tuple[str, datetime, datetime]:
    """`YYYY-MM` (default: the current month) as (label, first instant, first instant after)."""
    if month is None:
        current = (now or datetime.now(UTC)).astimezone(UTC)
        year, mon = current.year, current.month
    else:
        match = _MONTH.match(month)
        if match is None:
            raise ValidationError("month must be YYYY-MM", month=month)
        year, mon = int(match.group(1)), int(match.group(2))
    ny, nm = _shift(year, mon, 1)
    return f"{year:04d}-{mon:02d}", _first(year, mon), _first(ny, nm)


def _num(value: Decimal | None) -> float | None:
    return float(value) if value is not None else None


async def _rows(
    session: AsyncSession, actor: Actor, start: datetime, end: datetime
) -> list[SpendRow]:
    when = func.coalesce(Generation.approved_at, Generation.created_at)
    found = (
        await session.execute(
            select(Generation, Project.slug, Project.title)
            .join(Project, Project.id == Generation.project_id, isouter=True)
            .where(
                Generation.workspace_id == actor.workspace_id,
                when >= start,
                when < end,
                access.generation_filter(actor),
            )
            # by creation, not approval: a row keeps its place when its status changes
            .order_by(
                Generation.created_at.desc(),
                # only a number is cast: a hand-written or foreign target must not break the list
                case(
                    (
                        func.jsonb_typeof(Generation.target["batch_index"]) == "number",
                        Generation.target["batch_index"].astext.cast(Numeric),
                    ),
                    else_=None,
                ),
                Generation.id,
            )
        )
    ).all()
    ids = [str(gen.id) for gen, _, _ in found]
    registered: set[str | None] = set()
    if ids:
        registered = set(
            (
                await session.execute(
                    select(AuditEntry.target).where(
                        AuditEntry.workspace_id == actor.workspace_id,
                        AuditEntry.action == "generation.registered",
                        AuditEntry.target.in_(ids),
                    )
                )
            ).scalars()
        )
    return [
        SpendRow(gen, slug, title or gen.deleted_project_title, str(gen.id) in registered)
        for gen, slug, title in found
    ]


async def get_cap(session: AsyncSession, actor: Actor) -> Decimal | None:
    actor.read()
    ws = await session.get(Workspace, actor.workspace_id)
    cap = (ws.settings or {}).get("monthly_cap_usd") if ws else None
    return Decimal(str(cap)) if cap is not None else None


async def set_cap(session: AsyncSession, actor: Actor, cap: Decimal | None) -> Decimal | None:
    """Owner only. `None` removes the cap; zero blocks every approval."""
    actor.admin()
    if cap is not None and (not cap.is_finite() or cap < 0 or cap > Decimal("1000000")):
        raise ValidationError("cap must be between 0 and 1000000", cap=str(cap))
    ws = (
        await session.execute(
            select(Workspace).where(Workspace.id == actor.workspace_id).with_for_update()
        )
    ).scalar_one()
    settings = dict(ws.settings or {})
    if cap is None:
        settings.pop("monthly_cap_usd", None)
    else:
        settings["monthly_cap_usd"] = float(cap)
    ws.settings = settings  # a new dict: in-place JSONB mutation is not tracked
    audit(session, actor, "spend.cap_set", str(actor.workspace_id), cap=cap)
    return cap


async def list_month(
    session: AsyncSession, actor: Actor, month: str | None = None, now: datetime | None = None
) -> list[SpendRow]:
    actor.read()
    _, start, end = parse_month(month, now)
    return await _describe(session, await _rows(session, actor, start, end))


_EXCERPT = 80


def _excerpt(text: str) -> str:
    text = " ".join(text.split())
    return text if len(text) <= _EXCERPT else text[: _EXCERPT - 1].rstrip() + "…"


def _uuid(value: Any) -> uuid.UUID | None:
    try:
        return uuid.UUID(str(value))
    except ValueError:
        return None


def _shot(gen: Generation) -> str | None:
    shot = (gen.target or {}).get("shot")
    return str(shot) if isinstance(shot, str | int) and str(shot) else None


async def _describe(session: AsyncSession, rows: list[SpendRow]) -> list[SpendRow]:
    """Adds to each row what a person reads in the list: the file it made, what it is for (a
    shot, a voice cue with its line, a sound cue, a music piece) and the failed generation of the
    same shot it re-does. Everything is read in a few IN queries. A voice or sound cue is named
    only when it belongs to the generation's own project: `target` is free JSON, so a crafted id
    never shows another project's text."""
    if not rows:
        return rows
    gens = {r.generation.id: r.generation for r in rows}

    assets: dict[uuid.UUID, Asset] = {}
    for asset in (
        await session.execute(
            select(Asset)
            .where(Asset.generation_id.in_(list(gens)))
            .order_by(Asset.created_at, Asset.id)
        )
    ).scalars():
        if asset.generation_id is not None:
            assets[asset.generation_id] = asset  # ordered by creation: the latest wins

    # voice: the take a run made says which cue (or block) it is, else the target's cue
    takes = {
        t.generation_id: t
        for t in (
            await session.execute(
                select(VoiceTake).where(
                    VoiceTake.generation_id.in_(
                        [g.id for g in gens.values() if g.kind == GenerationKind.VOICE]
                    )
                )
            )
        ).scalars()
    }
    cue_ids = {t.cue_id for t in takes.values() if t.cue_id}
    block_ids = {t.block_id for t in takes.values()}
    sfx_ids: set[uuid.UUID] = set()
    for gen in gens.values():
        ref = _uuid((gen.target or {}).get("cue_id"))
        if ref is None:
            continue
        if gen.kind == GenerationKind.VOICE:
            cue_ids.add(ref)
        elif gen.kind == GenerationKind.SFX:
            sfx_ids.add(ref)
    cues: dict[uuid.UUID, tuple[VoiceCue, VoiceBlock]] = {}
    if cue_ids:
        cues = {
            cue.id: (cue, block)
            for cue, block in (
                await session.execute(
                    select(VoiceCue, VoiceBlock)
                    .join(VoiceBlock, VoiceBlock.id == VoiceCue.block_id)
                    .where(VoiceCue.id.in_(cue_ids))
                )
            ).all()
        }
    block_ids |= {block.id for _, block in cues.values()}
    blocks: dict[uuid.UUID, VoiceBlock] = {}
    if block_ids:
        blocks = {
            b.id: b
            for b in (
                await session.execute(select(VoiceBlock).where(VoiceBlock.id.in_(block_ids)))
            ).scalars()
        }
    sound_cues: dict[uuid.UUID, SoundCue] = {}
    if sfx_ids:
        sound_cues = {
            c.id: c
            for c in (
                await session.execute(select(SoundCue).where(SoundCue.id.in_(sfx_ids)))
            ).scalars()
        }
    music_assets = [a.id for gid, a in assets.items() if gens[gid].kind == GenerationKind.MUSIC]
    pieces: dict[uuid.UUID, str] = {}
    if music_assets:
        pieces = {
            asset_id: name
            for asset_id, name in (
                await session.execute(
                    select(MusicPiece.asset_id, MusicPiece.name).where(
                        MusicPiece.asset_id.in_(music_assets)
                    )
                )
            ).all()
            if asset_id is not None
        }

    voiced = [(c, b) for c, b in cues.values()] + [(None, b) for b in blocks.values()]
    defaults: dict[uuid.UUID, uuid.UUID | None] = {}
    if voiced:
        wanted_projects = {b.project_id for _, b in voiced}
        stmt = select(Project.id, Project.default_narrator_id).where(
            Project.id.in_(wanted_projects)
        )
        defaults = {pid: nid for pid, nid in (await session.execute(stmt)).all()}

    def narrator_id_of(cue: VoiceCue | None, block: VoiceBlock) -> uuid.UUID | None:
        own = cue.narrator_id if cue else None
        return narrators.resolve(own, block.narrator_id, defaults.get(block.project_id))[0]

    linked = {nid for c, b in voiced if (nid := narrator_id_of(c, b))}
    workspace_id = next(iter(gens.values())).workspace_id
    narrator_rows = await narrators.by_ids(session, workspace_id, linked)

    def speaker_of(cue: VoiceCue | None, block: VoiceBlock) -> str | None:
        nid = narrator_id_of(cue, block)
        narrator = narrator_rows.get(nid) if nid else None
        return narrators.speaker_name(cue.speaker if cue else None, narrator, block.author)

    def voice_label(gen: Generation) -> dict[str, Any] | None:
        take = takes.get(gen.id)
        cue_id = take.cue_id if take is not None and take.cue_id else None
        cue_id = cue_id or _uuid((gen.target or {}).get("cue_id"))
        found = cues.get(cue_id) if cue_id else None
        if found is not None:
            cue, block = found
            if block.project_id != gen.project_id:
                return None
            text = (block.text or "")[cue.text_start : cue.text_end]
            return {
                "type": "voice",
                "code": cue_code(block.order, cue.order),
                "speaker": speaker_of(cue, block),
                "text": _excerpt(text) or None,
                "take": take.take_number if take is not None else None,
            }
        block = blocks.get(take.block_id) if take is not None else None
        if block is None or block.project_id != gen.project_id:
            return None
        return {
            "type": "voice",
            "code": f"V{block.order}",
            "speaker": speaker_of(None, block),
            "text": _excerpt(block.text or "") or None,
            "take": take.take_number if take is not None else None,
        }

    def label(gen: Generation) -> dict[str, Any] | None:
        if gen.kind == GenerationKind.IMAGE and (shot := _shot(gen)):
            return {"type": "shot", "code": shot}
        if gen.kind == GenerationKind.VOICE:
            return voice_label(gen)
        if gen.kind == GenerationKind.SFX:
            ref = _uuid((gen.target or {}).get("cue_id"))
            cue = sound_cues.get(ref) if ref is not None else None
            if cue is None or cue.project_id != gen.project_id:
                return None
            return {"type": "sound_cue", "name": cue.name}
        if gen.kind == GenerationKind.MUSIC:
            asset = assets.get(gen.id)
            name = pieces.get(asset.id) if asset is not None else None
            name = name or str((gen.target or {}).get("name") or "").strip() or None
            return {"type": "music", "name": name}
        return None

    # a shot that failed and is generated again: the next attempt at the same project, kind and
    # shot re-does that failure (batches re-budget only the failures). Only the next one: once a
    # shot has been tried again, later attempts re-do nothing. Discarded rows were never tried.
    attempts: dict[tuple[Any, str, str], list[Generation]] = defaultdict(list)
    for gen in sorted(gens.values(), key=lambda g: (g.created_at, str(g.id))):
        if gen.status != GenerationStatus.DISCARDED and (shot := _shot(gen)):
            attempts[(gen.project_id, gen.kind, shot)].append(gen)

    def redo_of(gen: Generation) -> dict[str, Any] | None:
        shot = _shot(gen)
        if shot is None or gen.created_at is None:
            return None
        earlier = [
            a
            for a in attempts.get((gen.project_id, gen.kind, shot), [])
            if a.created_at is not None and a.created_at < gen.created_at
        ]
        if not earlier or earlier[-1].status != GenerationStatus.FAILED:
            return None
        prev = earlier[-1]
        batch = (prev.target or {}).get("batch_id")
        return {
            "id": str(prev.id),
            "batch_id": batch if isinstance(batch, str) and batch else None,
            "created_at": prev.created_at.isoformat() if prev.created_at else None,
        }

    out = []
    for row in rows:
        gen = row.generation
        asset = assets.get(gen.id)
        out.append(
            replace(
                row,
                label=label(gen),
                asset=(
                    {
                        "id": str(asset.id),
                        "kind": asset.kind,
                        "mime": asset.mime,
                        "duration_s": _num(asset.duration_s),
                    }
                    if asset is not None
                    else None
                ),
                redo_of=redo_of(gen),
            )
        )
    return out


async def summary(
    session: AsyncSession, actor: Actor, month: str | None = None, now: datetime | None = None
) -> dict[str, Any]:
    actor.read()
    label, start, end = parse_month(month, now)
    rows = await _rows(session, actor, start, end)
    cap = await get_cap(session, actor)

    counted = [r for r in rows if r.counted]
    estimated = sum((r.generation.estimated_cost or Decimal(0) for r in counted), Decimal(0))
    actual = sum((r.generation.actual_cost or Decimal(0) for r in counted), Decimal(0))
    committed = sum((r.committed for r in counted), Decimal(0))
    pending = sum(
        (
            r.generation.estimated_cost or Decimal(0)
            for r in rows
            if r.generation.status == GenerationStatus.BUDGETED
        ),
        Decimal(0),
    )
    unrecorded = sum(
        1
        for r in counted
        if r.generation.estimated_cost is None and r.generation.actual_cost is None
    )

    by_provider: dict[str, dict[str, Any]] = defaultdict(
        lambda: {"count": 0, "estimated": Decimal(0), "actual": Decimal(0), "committed": Decimal(0)}
    )
    for r in counted:
        slot = by_provider[r.generation.provider]
        slot["count"] += 1
        slot["estimated"] += r.generation.estimated_cost or Decimal(0)
        slot["actual"] += r.generation.actual_cost or Decimal(0)
        slot["committed"] += r.committed

    year, mon = int(label[:4]), int(label[5:])
    first_year, first_mon = _shift(year, mon, -(HISTORY_MONTHS - 1))
    history_rows = (
        await session.execute(
            select(Generation).where(
                Generation.workspace_id == actor.workspace_id,
                Generation.approved_at >= _first(first_year, first_mon),
                Generation.approved_at < end,
                access.generation_filter(actor),
            )
        )
    ).scalars()
    totals: dict[str, Decimal] = defaultdict(Decimal)
    for gen in history_rows:
        if _counted(gen) and gen.approved_at is not None:
            at = gen.approved_at.astimezone(UTC)
            cost = gen.actual_cost if gen.actual_cost is not None else gen.estimated_cost
            totals[f"{at.year:04d}-{at.month:02d}"] += cost or Decimal(0)
    history = []
    for delta in range(-(HISTORY_MONTHS - 1), 1):
        y, m = _shift(year, mon, delta)
        key = f"{y:04d}-{m:02d}"
        history.append({"month": key, "committed": float(totals.get(key, Decimal(0)))})

    return {
        "month": label,
        "unit": "USD",
        "cap": _num(cap),
        "estimated_total": float(estimated),
        "actual_total": float(actual),
        "committed": float(committed),
        "pending_estimated": float(pending),
        "unrecorded_count": unrecorded,
        "remaining": _num(cap - committed) if cap is not None else None,
        "within_cap": committed <= cap if cap is not None else None,
        "by_provider": [
            {
                "provider": name,
                "count": slot["count"],
                "estimated": float(slot["estimated"]),
                "actual": float(slot["actual"]),
                "committed": float(slot["committed"]),
            }
            for name, slot in sorted(by_provider.items())
        ],
        "history": history,
        "can_edit_cap": actor.can(Role.OWNER),
    }


def row_dict(row: SpendRow, run: dict[str, Any] | None = None) -> dict[str, Any]:
    """`run` is the row's queued run (E2E-08, `generation_runs.run_states`), when it has one."""
    gen = row.generation
    return {
        "id": str(gen.id),
        "project_id": str(gen.project_id) if gen.project_id else None,
        "project_slug": row.project_slug,
        "project_title": row.project_title,
        "project_deleted": gen.deleted_project_title is not None,
        "provider": gen.provider,
        "model": gen.model,
        "kind": gen.kind,
        "target": gen.target,
        "status": gen.status,
        "external": row.external,
        "estimated_cost": _num(gen.estimated_cost),
        "actual_cost": _num(gen.actual_cost),
        "cost_unit": gen.cost_unit,
        "created_at": gen.created_at.isoformat() if gen.created_at else None,
        "approved_at": gen.approved_at.isoformat() if gen.approved_at else None,
        "error": gen.error,
        "run": run,
        "label": row.label,
        "asset": row.asset,
        "redo_of": row.redo_of,
    }


def parse_cap(value: Any) -> Decimal | None:
    """A JSON number (or numeric string) as a Decimal; None stays None."""
    if value is None:
        return None
    if isinstance(value, bool):
        raise ValidationError("cap must be a number")
    try:
        return Decimal(str(value))
    except ArithmeticError as exc:
        raise ValidationError("cap must be a number") from exc
