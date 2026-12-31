# SPDX-License-Identifier: AGPL-3.0-or-later
"""Project snapshots (ADR-015): the whole export, labelled. Restoring never overwrites blindly:
it first snapshots the current state, then rebuilds the project content from the snapshot.
"""

from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any
import uuid

from sqlalchemy import Table, delete, insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_domain import exchange, frame_styles, live
from lightwake_domain.auth import Actor
from lightwake_domain.enums import (
    TAKES_MAX,
    TAKES_MIN,
    DeliveryTarget,
    Orientation,
    Role,
)
from lightwake_domain.errors import NotFoundError, ValidationError
from lightwake_domain.persistence.models import (
    Asset,
    Canvas,
    CanvasEdge,
    CanvasNode,
    ChecklistItem,
    ClientShare,
    ClientShareFeedback,
    Comment,
    CommentThread,
    Document,
    Frame,
    GearItem,
    Generation,
    Location,
    Marker,
    Member,
    MixSpan,
    Part,
    Permit,
    Person,
    Place,
    Proposal,
    Shot,
    ShotGear,
    ShotLocation,
    ShotPermit,
    ShotPerson,
    ShotTake,
    Snapshot,
    SoundCue,
    StockUse,
    VoiceBlock,
    VoiceCue,
)
from lightwake_domain.schemas import (
    DocumentIn,
    LocationIn,
    PartIn,
    PermitIn,
    ProjectPatch,
    RealityIn,
    ShotIn,
    SoundCueIn,
    VoiceBlockIn,
)
from lightwake_domain.services import comments as comments_svc
from lightwake_domain.services import gear as gear_svc
from lightwake_domain.services import narrators
from lightwake_domain.services import projects as svc
from lightwake_domain.services.common import audit, get_project, quiet_audit

# Snapshot data format. 1 (no marker): the export document plus `voice_cues`; restoring it
# rebuilds the content by natural keys and gives every row a NEW id. 2: adds `rows`, a verbatim
# dump of every project-owned row (ids included), and restoring it reconciles by id (ADR-015).
SNAPSHOT_FORMAT = 2
AUTO_PREFIX = "auto:"
DEFAULT_AUTO_KEEP = 20


def _legacy_photo_fields(shot: dict[str, Any]) -> dict[str, Any]:
    """A snapshot from before the photo fields were validated may hold free text; what no longer
    fits the enums or 1..99 is dropped (the value was never usable), the rest is kept."""
    out = dict(shot)
    if out.get("orientation") not in {None, *(o.value for o in Orientation)}:
        out["orientation"] = None
    if out.get("delivery_target") not in {None, *(d.value for d in DeliveryTarget)}:
        out["delivery_target"] = None
    takes = out.get("takes_target")
    if takes is not None and not (isinstance(takes, int) and TAKES_MIN <= takes <= TAKES_MAX):
        out["takes_target"] = None
    return out


async def _export_block_narrators(session: AsyncSession, project_id: uuid.UUID) -> dict[str, str]:
    """Each block's narrator by code; outside the exchange document, which never carries it."""
    rows = (
        await session.execute(
            select(VoiceBlock.order, VoiceBlock.narrator_id).where(
                VoiceBlock.project_id == project_id, VoiceBlock.narrator_id.is_not(None)
            )
        )
    ).all()
    return {f"V{order}": str(nid) for order, nid in rows}


async def _restore_block_narrators(
    session: AsyncSession, actor: Actor, project_id: uuid.UUID, links: dict[str, str]
) -> None:
    """Puts each block's narrator back, archived or not; one deleted since just stays unlinked.
    The author came back with the block, as it was written."""
    if not links:
        return
    known = await narrators.by_ids(
        session, actor.workspace_id, {uuid.UUID(v) for v in links.values()}
    )
    for block in (
        await session.execute(select(VoiceBlock).where(VoiceBlock.project_id == project_id))
    ).scalars():
        nid = links.get(f"V{block.order}")
        if nid and uuid.UUID(nid) in known:
            block.narrator_id = uuid.UUID(nid)
    await session.flush()


async def _restore_default_narrator(
    session: AsyncSession, actor: Actor, project: Any, doc: dict[str, Any]
) -> None:
    """Puts the project's narrator back; a snapshot from before it existed leaves the current
    one. A narrator gone since just leaves the project without."""
    if "default_narrator_id" not in doc:
        return
    wanted = _uuid(doc["default_narrator_id"])
    known = await narrators.by_ids(session, actor.workspace_id, {wanted} if wanted else set())
    project.default_narrator_id = wanted if wanted in known else None
    await session.flush()


async def _export_cues(session: AsyncSession, project_id: uuid.UUID) -> list[dict[str, Any]]:
    """How each voice block was cut into cues (ADR-029). Takes of the cues are not part of a
    snapshot, as before: the audio files stay where they are."""
    out: list[dict[str, Any]] = []
    rows = (
        await session.execute(
            select(VoiceBlock, VoiceCue)
            .join(VoiceCue, VoiceCue.block_id == VoiceBlock.id)
            .where(VoiceBlock.project_id == project_id)
            .order_by(VoiceBlock.order, VoiceCue.order)
        )
    ).all()
    for block, cue in rows:
        out.append(
            {
                "block": f"V{block.order}",
                "order": cue.order,
                "text_start": cue.text_start,
                "text_end": cue.text_end,
                "tc_in_s": float(cue.tc_in_s) if cue.tc_in_s is not None else None,
                "tc_out_s": float(cue.tc_out_s) if cue.tc_out_s is not None else None,
                "speaker": cue.speaker,
                "narrator_id": str(cue.narrator_id) if cue.narrator_id else None,
                "direction": cue.direction,
                "marks": cue.marks,
                "retake_request": cue.retake_request,
            }
        )
    return out


async def take(
    session: AsyncSession,
    actor: Actor,
    ref: str,
    label: str,
    created_by: str = "web",
    *,
    keep_auto: int = DEFAULT_AUTO_KEEP,
) -> Snapshot:
    """Stores the project. A label starting with `auto:` marks an automatic snapshot (a delete
    took it): after creating one, the oldest automatic ones beyond `keep_auto` are pruned in the
    same transaction. Manual snapshots (any other label) are never pruned."""
    actor.write()
    project = await get_project(session, actor, ref, need=Role.EDITOR)
    data = await exchange.export_project(session, actor, str(project.id))
    data["voice_cues"] = await _export_cues(session, project.id)
    data["block_narrators"] = await _export_block_narrators(session, project.id)
    default = project.default_narrator_id
    data["default_narrator_id"] = str(default) if default else None
    data["snapshot_format"] = SNAPSHOT_FORMAT
    data["rows"] = await _dump_rows(session, project.id)
    snap = Snapshot(
        workspace_id=actor.workspace_id,
        project_id=project.id,
        label=label,
        data=data,
        created_by=created_by,
        # explicit, because `now()` is the transaction start: two snapshots of one transaction
        # would tie and the pruning order would be arbitrary
        created_at=datetime.now(UTC),
    )
    session.add(snap)
    audit(session, actor, "snapshot.taken", project.slug, label=label)
    await session.flush()
    if label.startswith(AUTO_PREFIX):
        pruned = await prune_auto(session, project.id, snap.id, keep_auto)
        if pruned:
            audit(session, actor, "snapshot.pruned", project.slug, count=pruned)
    await live.emit(session, project.id, live.SNAPSHOTS, [snap.id], actor)
    return snap


async def prune_auto(
    session: AsyncSession, project_id: uuid.UUID, newest: uuid.UUID, keep: int
) -> int:
    """Keeps the newest `keep` (at least 1) automatic snapshots of the project, `newest` being
    one of them, and deletes the rest. Returns how many went. Only labels that start with `auto:`
    are candidates: manual snapshots, those taken before a restore, a guide-progress import or an
    applied proposal are never touched."""
    keep = max(1, keep)
    surplus = (
        select(Snapshot.id)
        .where(
            Snapshot.project_id == project_id,
            Snapshot.label.startswith(AUTO_PREFIX),
            Snapshot.id != newest,
        )
        .order_by(Snapshot.created_at.desc(), Snapshot.id)
        .offset(keep - 1)
    )
    ids = list((await session.execute(surplus)).scalars())
    if ids:
        await session.execute(delete(Snapshot).where(Snapshot.id.in_(ids)))
    return len(ids)


async def list_snapshots(session: AsyncSession, actor: Actor, ref: str) -> list[Snapshot]:
    project = await get_project(session, actor, ref)
    return list(
        (
            await session.execute(
                select(Snapshot)
                .where(Snapshot.project_id == project.id)
                .order_by(Snapshot.created_at.desc())
            )
        ).scalars()
    )


def _without_ids(doc: dict[str, Any]) -> dict[str, Any]:
    """The export gained row ids after format 1; the `*In` schemas forbid unknown keys."""
    out = dict(doc)
    for key in ("parts", "shots", "voice_blocks", "locations", "permits", "documents"):
        out[key] = [
            {k: v for k, v in item.items() if k not in ("id", "updated_at")}
            for item in doc.get(key, [])
        ]
    return out


async def load_document(
    session: AsyncSession,
    actor: Actor,
    ref: str,
    doc: dict[str, Any],
    report: RestoreReport | None = None,
) -> RestoreReport:
    """Replaces the project content with a snapshot document (see `_load_document`). The batch
    writes it replays leave no entries of their own: `snapshot.restored` is the one entry."""
    with quiet_audit():
        return await _load_document(session, actor, ref, doc, report)


async def _load_document(
    session: AsyncSession,
    actor: Actor,
    ref: str,
    doc: dict[str, Any],
    report: RestoreReport | None = None,
) -> RestoreReport:
    """Replaces the project content with a snapshot document.

    Format 2 (`rows`): reconciled by id, so rows come back with their ORIGINAL ids and everything
    that points at them reattaches (see `_restore_rows`). Format 1: the old rebuild by natural
    keys, where every row gets a new id and whatever hung from the replaced rows (frames, stock
    uses, client feedback, person links, canvas nodes) is lost with them.
    """
    actor.write()
    project = await get_project(session, actor, ref, need=Role.EDITOR)
    pid = project.id
    report = report if report is not None else RestoreReport()
    version = int(doc.get("snapshot_format") or 1)
    if version > SNAPSHOT_FORMAT:
        raise ValidationError("snapshot made by a newer version", format=version)
    await _restore_default_narrator(session, actor, project, doc)
    if version >= 2 and isinstance(doc.get("rows"), dict):
        await _restore_rows(session, actor, project, doc, report)
        # rows come back verbatim, bypassing the services: tell the viewers to load everything again
        await live.emit(session, pid, live.SNAPSHOTS, None, actor)
        return report
    # Format 1 (no `snapshot_format`): rebuild by natural keys; every row gets a new id.
    doc = _without_ids(doc)
    for model in (Part, VoiceBlock, Location, Permit, Document, SoundCue, MixSpan, Marker):
        await session.execute(delete(model).where(model.project_id == pid))
    await session.execute(delete(ChecklistItem).where(ChecklistItem.project_id == pid))
    await session.flush()
    p = doc["project"]
    await svc.update_project(
        session,
        actor,
        str(pid),
        ProjectPatch(
            title=p["title"],
            subtitle=p.get("subtitle"),
            frame_style=p.get("frame_style"),
            # a snapshot from before E101 has no preset: the one its text implies
            frame_style_preset=p.get("frame_style_preset")
            or frame_styles.initial_preset(p.get("frame_style")),
            angle=p.get("angle"),
            contrasts=p.get("contrasts") or [],
            note=p.get("note"),
            shoot_from=p.get("shoot_from"),
            shoot_to=p.get("shoot_to"),
        ),
        check_dates=False,
    )
    await _restore_cover(session, project, p)
    await svc.upsert_parts(session, actor, str(pid), [PartIn(**x) for x in doc["parts"]])
    await svc.upsert_voice_blocks(
        session, actor, str(pid), [VoiceBlockIn(**b) for b in doc["voice_blocks"]]
    )
    await _restore_cues(session, actor, pid, doc.get("voice_cues") or [])
    await _restore_block_narrators(session, actor, pid, doc.get("block_narrators") or {})
    await svc.upsert_locations(
        session, actor, str(pid), [LocationIn(**x) for x in doc["locations"]]
    )
    await svc.upsert_permits(
        session,
        actor,
        str(pid),
        [PermitIn.model_validate({"requested_on": None, **x}) for x in doc["permits"]],
    )
    await svc.upsert_documents(
        session, actor, str(pid), [DocumentIn(**d) for d in doc["documents"]]
    )
    shots = []
    for s in doc["shots"]:
        data = {k: v for k, v in s.items() if k not in {"frame", "reality", "gear"}}
        data = _legacy_photo_fields(data)
        shots.append(ShotIn(**data, reality=RealityIn(**s["reality"])))
    await svc.upsert_shots(session, actor, str(pid), shots)
    await gear_svc.relink_from_export(session, actor, str(pid), doc["shots"])
    if doc.get("sound_cues"):
        await svc.add_cues(session, actor, str(pid), [SoundCueIn(**c) for c in doc["sound_cues"]])
    await svc.restore_checklists(session, actor, str(pid), doc.get("checklists", []))
    for m in doc.get("mix_spans", []):
        session.add(MixSpan(workspace_id=actor.workspace_id, project_id=pid, **m))
    for m in doc.get("markers", []):
        session.add(Marker(workspace_id=actor.workspace_id, project_id=pid, **m))
    await session.flush()
    return report


async def _restore_cues(
    session: AsyncSession, actor: Actor, project_id: uuid.UUID, items: list[dict[str, Any]]
) -> None:
    """Re-applies the cuts of a snapshot over the whole-text cues the rebuilt blocks start with."""
    by_block: dict[str, list[dict[str, Any]]] = {}
    for item in items:
        by_block.setdefault(item["block"], []).append(item)
    if not by_block:
        return
    blocks = {
        f"V{b.order}": b
        for b in (
            await session.execute(select(VoiceBlock).where(VoiceBlock.project_id == project_id))
        ).scalars()
    }
    wanted = {uuid.UUID(c["narrator_id"]) for c in items if c.get("narrator_id")}
    known = await narrators.by_ids(session, actor.workspace_id, wanted)  # a gone one just unlinks
    for code, cues in by_block.items():
        block = blocks.get(code)
        if block is None:
            continue
        await session.execute(delete(VoiceCue).where(VoiceCue.block_id == block.id))
        await session.flush()
        for c in sorted(cues, key=lambda c: c["order"]):
            session.add(
                VoiceCue(
                    workspace_id=actor.workspace_id,
                    block_id=block.id,
                    order=c["order"],
                    text_start=c["text_start"],
                    text_end=c["text_end"],
                    tc_in_s=c.get("tc_in_s"),
                    tc_out_s=c.get("tc_out_s"),
                    speaker=c.get("speaker"),
                    narrator_id=uuid.UUID(c["narrator_id"])
                    if c.get("narrator_id") and uuid.UUID(c["narrator_id"]) in known
                    else None,
                    direction=c.get("direction"),
                    marks=c.get("marks"),
                    retake_request=c.get("retake_request"),
                )
            )
    await session.flush()


async def _restore_cover(session: AsyncSession, project: Any, p: dict[str, Any]) -> None:
    """Puts the snapshot's cover back by its original asset id. A snapshot taken before covers
    existed has no key and leaves the cover alone; an asset deleted since clears it."""
    if "cover_asset_id" not in p:
        return
    wanted = _uuid(p["cover_asset_id"])
    project.cover_asset_id = wanted if wanted and await session.get(Asset, wanted) else None
    await session.flush()


@dataclass
class RestoreReport:
    """What a restore could not bring back. Files are never copied, so a version whose asset row
    was deleted since cannot return: it is skipped here instead of failing the whole restore."""

    skipped: Counter[str] = field(default_factory=Counter)
    missing_assets: set[uuid.UUID] = field(default_factory=set)
    reactivated_frames: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "skipped": {k: v for k, v in sorted(self.skipped.items()) if v},
            "missing_assets": sorted(str(a) for a in self.missing_assets),
            "reactivated_frames": self.reactivated_frames,
        }


@dataclass
class RestoreResult:
    before: Snapshot
    report: RestoreReport


async def restore(
    session: AsyncSession, actor: Actor, ref: str, snapshot_id: uuid.UUID
) -> RestoreResult:
    """Snapshots the present ("before restoring …"), then loads the chosen snapshot. Owner only."""
    actor.admin()
    project = await get_project(session, actor, ref)
    snap = await session.get(Snapshot, snapshot_id)
    if snap is None or snap.project_id != project.id:
        raise NotFoundError("snapshot not found")
    label, slug = snap.label, project.slug
    before = await take(session, actor, ref, f"before restoring «{label}»", created_by=actor.via)
    report = RestoreReport()
    await load_document(session, actor, ref, snap.data, report)
    # threads follow their rows: one whose row is gone is archived, one whose row is back is open
    await comments_svc.reconcile_archive(session, project.id)
    audit(session, actor, "snapshot.restored", slug, label=label)
    return RestoreResult(before=before, report=report)


# ── Format 2: verbatim rows ─────────────────────────────────────────────────
# `rows` holds every project-owned row exactly as stored (all columns but `workspace_id`), keyed by
# table name. Three kinds, because they are not restored the same way:
#   OWNED     reconciled by id: rows missing from the snapshot are deleted, the rest updated or
#             re-created with their ORIGINAL id (so takes, cues and canvas nodes reattach);
#   LEAVES    children of shots (frames, stock uses, link tables): replaced as a whole;
#   ADDITIVE  client feedback and canvas nodes/edges are only re-created when missing, and take
#             links are only filled when the take has none: newer data is never overwritten.
# Assets are referenced by id only; their files never travel.

_OWNED: tuple[Any, ...] = (
    Part,
    VoiceBlock,
    VoiceCue,
    Location,
    Permit,
    Document,
    Person,
    Shot,
    SoundCue,
    MixSpan,
    Marker,
    ChecklistItem,
)
_LEAVES: tuple[Any, ...] = (ShotLocation, ShotPermit, ShotPerson, ShotGear, Frame, StockUse)
# What a restore replaces in the identity map: Core statements bypass it.
_TOUCHED = (
    *_OWNED,
    *_LEAVES,
    ClientShareFeedback,
    CanvasNode,
    CanvasEdge,
    ShotTake,
    CommentThread,
    Comment,
)


def _table(model: Any) -> Table:
    return model.__table__


def _to_json(value: Any) -> Any:
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, datetime | date):
        return value.isoformat()
    if isinstance(value, list):
        return [_to_json(v) for v in value]
    return value


def _from_json(column: Any, value: Any) -> Any:
    if value is None:
        return None
    try:
        kind = column.type.python_type
    except NotImplementedError:
        return value
    if kind is uuid.UUID:
        return uuid.UUID(value)
    if kind is Decimal:
        return Decimal(value)
    if kind is datetime:
        return datetime.fromisoformat(value)
    if kind is date:
        return date.fromisoformat(value)
    return value


async def _dump(session: AsyncSession, model: Any, *where: Any) -> list[dict[str, Any]]:
    table = _table(model)
    out = []
    for row in (await session.execute(select(table).where(*where))).mappings():
        out.append({k: _to_json(v) for k, v in row.items() if k != "workspace_id"})
    return out


async def _dump_rows(
    session: AsyncSession, project_id: uuid.UUID
) -> dict[str, list[dict[str, Any]]]:
    shots = select(Shot.id).where(Shot.project_id == project_id)
    blocks = select(VoiceBlock.id).where(VoiceBlock.project_id == project_id)
    canvases = select(Canvas.id).where(Canvas.project_id == project_id)
    rows: dict[str, list[dict[str, Any]]] = {}
    for model in _OWNED:
        if model is VoiceCue:
            where = (VoiceCue.block_id.in_(blocks),)
        else:
            where = (model.project_id == project_id,)
        rows[_table(model).name] = await _dump(session, model, *where)
    for model in _LEAVES:
        rows[_table(model).name] = await _dump(session, model, model.shot_id.in_(shots))
    rows[_table(ClientShareFeedback).name] = await _dump(
        session, ClientShareFeedback, ClientShareFeedback.shot_id.in_(shots)
    )
    rows[_table(CanvasNode).name] = await _dump(
        session, CanvasNode, CanvasNode.canvas_id.in_(canvases)
    )
    rows[_table(CanvasEdge).name] = await _dump(
        session, CanvasEdge, CanvasEdge.canvas_id.in_(canvases)
    )
    links = await session.execute(
        select(ShotTake.id, ShotTake.shot_id).where(
            ShotTake.project_id == project_id, ShotTake.shot_id.is_not(None)
        )
    )
    threads = select(CommentThread.id).where(CommentThread.project_id == project_id)
    rows[_table(CommentThread).name] = await _dump(
        session, CommentThread, CommentThread.project_id == project_id
    )
    rows[_table(Comment).name] = await _dump(session, Comment, Comment.thread_id.in_(threads))
    rows["take_links"] = [{"id": str(i), "shot_id": str(s)} for i, s in links]
    return rows


async def _ids(session: AsyncSession, model: Any, *where: Any) -> set[uuid.UUID]:
    return set((await session.execute(select(_table(model).c.id).where(*where))).scalars())


async def _existing(
    session: AsyncSession, model: Any, wanted: Iterable[uuid.UUID]
) -> set[uuid.UUID]:
    wanted = set(wanted)
    if not wanted:
        return set()
    return await _ids(session, model, _table(model).c.id.in_(wanted))


def _uuid(value: Any) -> uuid.UUID | None:
    return uuid.UUID(value) if value else None


async def _restore_rows(
    session: AsyncSession,
    actor: Actor,
    project: Any,
    doc: dict[str, Any],
    report: RestoreReport,
) -> None:
    pid = project.id
    rows: dict[str, list[dict[str, Any]]] = doc["rows"]
    ws = actor.workspace_id

    def of(model: Any) -> list[dict[str, Any]]:
        return rows.get(_table(model).name, [])

    def ids_of(model: Any) -> set[uuid.UUID]:
        return {uuid.UUID(r["id"]) for r in of(model)}

    p = doc["project"]
    await svc.update_project(
        session,
        actor,
        str(pid),
        ProjectPatch(
            title=p["title"],
            subtitle=p.get("subtitle"),
            frame_style=p.get("frame_style"),
            # a snapshot from before E101 has no preset: the one its text implies
            frame_style_preset=p.get("frame_style_preset")
            or frame_styles.initial_preset(p.get("frame_style")),
            angle=p.get("angle"),
            contrasts=p.get("contrasts") or [],
            note=p.get("note"),
            shoot_from=p.get("shoot_from"),
            shoot_to=p.get("shoot_to"),
        ),
        check_dates=False,
    )
    await _restore_cover(session, project, p)

    # Which rows the world still has: assets, generations, people and gear can be gone by now.
    def refs(column: str, *tables: str) -> set[uuid.UUID]:
        return {uuid.UUID(r[column]) for t in tables for r in rows.get(t, []) if r.get(column)}

    assets = await _existing(
        session,
        Asset,
        refs("asset_id", "frames")
        | refs("asset_id", "stock_uses")
        | refs("lut_asset_id", "stock_uses")
        | refs("guide_frame_asset_id", "stock_uses")
        | refs("asset_id", "sound_cues"),
    )
    generations = await _existing(session, Generation, refs("generation_id", "frames"))

    shot_subq = select(Shot.id).where(Shot.project_id == pid)
    for model in _LEAVES:
        await session.execute(delete(model).where(model.shot_id.in_(shot_subq)))

    # Rows the snapshot does not know go (children cascade). Shots first, parts last (below).
    block_ids = select(VoiceBlock.id).where(VoiceBlock.project_id == pid)
    scopes: dict[Any, Any] = {
        Part: Part.project_id == pid,
        Shot: Shot.project_id == pid,
        VoiceCue: VoiceCue.block_id.in_(block_ids),
        VoiceBlock: VoiceBlock.project_id == pid,
        Location: Location.project_id == pid,
        Permit: Permit.project_id == pid,
        Document: Document.project_id == pid,
        Person: Person.project_id == pid,
        SoundCue: SoundCue.project_id == pid,
        MixSpan: MixSpan.project_id == pid,
        Marker: Marker.project_id == pid,
        ChecklistItem: ChecklistItem.project_id == pid,
    }
    for model, scope in scopes.items():
        if model is Part:
            continue  # parts go last, once their surviving shots have moved out
        gone = (await _ids(session, model, scope)) - ids_of(model)
        if gone:
            await session.execute(delete(model).where(_table(model).c.id.in_(gone)))

    async def upsert(
        model: Any,
        keep: Callable[[dict[str, Any]], bool] | None = None,
        **fixed: Any,
    ) -> None:
        table = _table(model)
        have = await _ids(session, model, scopes[model])
        for raw in of(model):
            values = {
                name: _from_json(table.c[name], raw[name])
                for name in raw
                if name in table.c and name not in ("id", "workspace_id")
            }
            values.update(fixed)
            if keep is not None and not keep(values):
                continue
            row_id = uuid.UUID(raw["id"])
            if row_id in have:
                await session.execute(update(table).where(table.c.id == row_id).values(**values))
            else:
                await session.execute(insert(table).values(id=row_id, workspace_id=ws, **values))

    project_fixed = {"project_id": pid}
    await upsert(Part, **project_fixed)
    await upsert(VoiceBlock, **project_fixed)
    await upsert(VoiceCue)
    # a location may point at a member's place that was deleted since: that link does not return
    places = await _existing(
        session, Place, [uuid.UUID(r["place_id"]) for r in of(Location) if r.get("place_id")]
    )

    def location_keep(values: dict[str, Any]) -> bool:
        if "place_id" in values and values["place_id"] not in places:
            values["place_id"] = None
        return True

    await upsert(Location, location_keep, **project_fixed)
    # a snapshot taken before these columns existed: nothing was ticked and no date was known
    for raw in of(Permit):
        raw.setdefault("requested_on", None)
    for raw in of(ChecklistItem):
        raw.setdefault("done", False)
    await upsert(Permit, **project_fixed)
    await upsert(Document, **project_fixed)
    await upsert(Person, **project_fixed)

    blocks = ids_of(VoiceBlock)

    def shot_keep(values: dict[str, Any]) -> bool:
        if values.get("voice_block_id") not in blocks:
            values["voice_block_id"] = None
        return True

    await upsert(Shot, shot_keep, **project_fixed)

    shots = ids_of(Shot)

    def cue_keep(values: dict[str, Any]) -> bool:
        if values.get("asset_id") is not None and values["asset_id"] not in assets:
            report.missing_assets.add(values["asset_id"])
            values["asset_id"] = None
            report.skipped["sound_cue_audio"] += 1
        if values.get("anchor_shot_id") not in shots:
            values["anchor_shot_id"] = None
        return True

    await upsert(SoundCue, cue_keep, **project_fixed)
    await upsert(MixSpan, **project_fixed)
    await upsert(Marker, **project_fixed)
    await upsert(ChecklistItem, **project_fixed)

    # Parts last: a shot that moved to another part has already left the one that goes.
    keep_parts = ids_of(Part)
    gone_parts = (await _ids(session, Part, Part.project_id == pid)) - keep_parts
    if gone_parts:
        await session.execute(delete(Part).where(Part.id.in_(gone_parts)))

    # Leaves (links first, they need both ends).
    locations, permits = ids_of(Location), ids_of(Permit)
    persons = await _existing(session, Person, refs("person_id", "shot_persons"))
    gear = await _existing(session, GearItem, refs("item_id", "shot_gear"))

    def frame_ok(values: dict[str, Any]) -> bool:
        if values["asset_id"] not in assets:
            report.missing_assets.add(values["asset_id"])
            return False
        if values.get("generation_id") not in generations:
            values["generation_id"] = None
        return True

    def stock_ok(values: dict[str, Any]) -> bool:
        if values["asset_id"] not in assets:
            report.missing_assets.add(values["asset_id"])
            return False
        for key in ("lut_asset_id", "guide_frame_asset_id"):
            if values.get(key) is not None and values[key] not in assets:
                values[key] = None
        return True

    async def leaf(model: Any, ok: Callable[[dict[str, Any]], bool], name: str) -> None:
        table = _table(model)
        for raw in of(model):
            values = {
                name_: _from_json(table.c[name_], raw[name_])
                for name_ in raw
                if name_ in table.c and name_ != "workspace_id"
            }
            if values["shot_id"] not in shots or not ok(values):
                report.skipped[name] += 1
                continue
            await session.execute(insert(table).values(workspace_id=ws, **values))

    await leaf(ShotLocation, lambda v: v["location_id"] in locations, "shot_locations")
    await leaf(ShotPermit, lambda v: v["permit_id"] in permits, "shot_permits")
    await leaf(ShotPerson, lambda v: v["person_id"] in persons, "shot_persons")
    await leaf(ShotGear, lambda v: v["item_id"] in gear, "shot_gear")

    await leaf(Frame, frame_ok, "frames")
    await leaf(StockUse, stock_ok, "stock_uses")
    await _reactivate_frames(session, shots, report)
    await _restore_additive(session, actor, pid, rows, shots, report)
    await session.flush()
    # Core statements bypass the identity map: drop what it may still hold of these tables.
    for obj in list(session.identity_map.values()):
        if isinstance(obj, _TOUCHED):
            session.expunge(obj)


async def _reactivate_frames(
    session: AsyncSession, shots: set[uuid.UUID], report: RestoreReport
) -> None:
    """A shot whose active version could not come back (its asset is gone) would be left with no
    active frame: the newest version that did return becomes the active one."""
    if not shots:
        return
    active = set(
        (
            await session.execute(
                select(Frame.shot_id).where(Frame.shot_id.in_(shots), Frame.active.is_(True))
            )
        ).scalars()
    )
    newest: dict[uuid.UUID, uuid.UUID] = {}
    for fid, shot_id in (
        await session.execute(
            select(Frame.id, Frame.shot_id)
            .where(Frame.shot_id.in_(shots - active))
            .order_by(Frame.version)
        )
    ).all():
        newest[shot_id] = fid  # ascending versions: the last one wins
    for fid in newest.values():
        await session.execute(update(Frame).where(Frame.id == fid).values(active=True))
        report.reactivated_frames += 1


async def _restore_additive(
    session: AsyncSession,
    actor: Actor,
    pid: uuid.UUID,
    rows: dict[str, list[dict[str, Any]]],
    shots: set[uuid.UUID],
    report: RestoreReport,
) -> None:
    ws = actor.workspace_id

    def values_of(model: Any, raw: dict[str, Any]) -> dict[str, Any]:
        table = _table(model)
        return {
            n: _from_json(table.c[n], v)
            for n, v in raw.items()
            if n in table.c and n != "workspace_id"
        }

    # Client feedback: back when the shot and the share exist and the pair is still free.
    fb_table = _table(ClientShareFeedback)
    have_pairs = (
        {
            (s, sh)
            for s, sh in (
                await session.execute(
                    select(ClientShareFeedback.share_id, ClientShareFeedback.shot_id).where(
                        ClientShareFeedback.shot_id.in_(shots)
                    )
                )
            ).all()
        }
        if shots
        else set()
    )
    have_ids = await _existing(
        session, ClientShareFeedback, (uuid.UUID(r["id"]) for r in rows.get(fb_table.name, []))
    )
    shares = await _existing(
        session, ClientShare, (uuid.UUID(r["share_id"]) for r in rows.get(fb_table.name, []))
    )
    for raw in rows.get(fb_table.name, []):
        v = values_of(ClientShareFeedback, raw)
        if v["id"] in have_ids or (v["share_id"], v["shot_id"]) in have_pairs:
            continue
        if v["shot_id"] not in shots or v["share_id"] not in shares:
            report.skipped["client_feedback"] += 1
            continue
        await session.execute(insert(fb_table).values(workspace_id=ws, **v))

    # Canvas: nodes and edges that went with a deleted row (typed FKs and parents cascade).
    canvases = await _ids(session, Canvas, Canvas.project_id == pid)
    node_rows = [values_of(CanvasNode, r) for r in rows.get(_table(CanvasNode).name, [])]
    have_nodes = await _ids(session, CanvasNode, CanvasNode.canvas_id.in_(canvases))
    typed = {
        "shot_id": shots,
        "part_id": await _ids(session, Part, Part.project_id == pid),
        "location_id": await _ids(session, Location, Location.project_id == pid),
        "voice_block_id": await _ids(session, VoiceBlock, VoiceBlock.project_id == pid),
        "document_id": await _ids(session, Document, Document.project_id == pid),
        "permit_id": await _ids(session, Permit, Permit.project_id == pid),
    }
    proposals = await _existing(
        session,
        Proposal,
        [v["proposal_id"] for v in node_rows if v.get("proposal_id")]
        + [
            uuid.UUID(r["proposal_id"])
            for r in rows.get(_table(CanvasEdge).name, [])
            if r.get("proposal_id")
        ],
    )
    pending = {v["id"]: v for v in node_rows if v["id"] not in have_nodes}
    node_table = _table(CanvasNode)
    placed = set(have_nodes)
    while pending:
        progressed = False
        for node_id, v in list(pending.items()):
            parent = v.get("parent_id")
            if parent is not None and parent not in placed:
                if parent in pending:
                    continue  # its parent is still to come
                v["parent_id"] = None
            if v["canvas_id"] not in canvases or any(
                v.get(col) is not None and v[col] not in ids for col, ids in typed.items()
            ):
                report.skipped["canvas_nodes"] += 1
            else:
                if v.get("proposal_id") not in proposals:
                    v["proposal_id"] = None
                await session.execute(insert(node_table).values(workspace_id=ws, **v))
                placed.add(node_id)
            del pending[node_id]
            progressed = True
        if not progressed:  # a parent cycle in a hand-edited snapshot: drop the parents
            for v in pending.values():
                v["parent_id"] = None
    edge_table = _table(CanvasEdge)
    have_edges = await _ids(session, CanvasEdge, CanvasEdge.canvas_id.in_(canvases))
    for raw in rows.get(edge_table.name, []):
        v = values_of(CanvasEdge, raw)
        if v["id"] in have_edges:
            continue
        if (
            v["source_id"] not in placed
            or v["target_id"] not in placed
            or v["canvas_id"] not in canvases
        ):
            report.skipped["canvas_edges"] += 1
            continue
        if v.get("proposal_id") not in proposals:
            v["proposal_id"] = None
        await session.execute(insert(edge_table).values(workspace_id=ws, **v))

    # Comment threads and their comments are never deleted by a restore (newer talk is kept):
    # only the ones that went missing come back, by their original id. An author who is no longer
    # a member is left empty; `reconcile_archive` (run by `restore`) settles archived or not.
    members = set(
        (await session.execute(select(Member.id).where(Member.workspace_id == ws))).scalars()
    )
    th_table, co_table = _table(CommentThread), _table(Comment)
    have_threads = await _ids(session, CommentThread, CommentThread.project_id == pid)
    for raw in rows.get(th_table.name, []):
        v = values_of(CommentThread, raw)
        if v["id"] in have_threads:
            continue
        v["project_id"] = pid
        for col in ("created_by", "resolved_by"):
            if v.get(col) not in members:
                v[col] = None
        await session.execute(insert(th_table).values(workspace_id=ws, **v))
        have_threads.add(v["id"])
    have_comments = await _existing(
        session, Comment, (uuid.UUID(r["id"]) for r in rows.get(co_table.name, []))
    )
    for raw in rows.get(co_table.name, []):
        v = values_of(Comment, raw)
        if v["id"] in have_comments or v["thread_id"] not in have_threads:
            continue
        if v.get("author") not in members:
            v["author"] = None
        v["mentions"] = [uuid.UUID(str(m)) for m in (raw.get("mentions") or [])]
        await session.execute(insert(co_table).values(workspace_id=ws, **v))

    # Takes outlive their shot detached; a take with no shot gets its link back.
    for raw in rows.get("take_links", []):
        shot_id = uuid.UUID(raw["shot_id"])
        if shot_id not in shots:
            continue
        await session.execute(
            update(ShotTake)
            .where(
                ShotTake.id == uuid.UUID(raw["id"]),
                ShotTake.project_id == pid,
                ShotTake.shot_id.is_(None),
            )
            .values(shot_id=shot_id)
        )
