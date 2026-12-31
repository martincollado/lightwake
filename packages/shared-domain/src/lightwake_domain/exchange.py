# SPDX-License-Identifier: AGPL-3.0-or-later
"""The whole project as one JSON document (spec §9.3), and the v0 `planos.json` importer.

`export_project` is what `view_project` returns, what snapshots store and the external copy.
`to_v0` writes the hand-made format (Spanish keys, kept for compatibility); importing it and
exporting with compat v0 gives the same content back (phase-1 acceptance criterion 1).
"""

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_domain import example_day, frame_styles, gear
from lightwake_domain.auth import Actor
from lightwake_domain.enums import FrameStylePreset, RealityStatus
from lightwake_domain.errors import ValidationError
from lightwake_domain.persistence.models import (
    Asset,
    ChecklistItem,
    Document,
    Frame,
    Location,
    Marker,
    MixSpan,
    MusicPiece,
    MusicSegment,
    Part,
    Permit,
    Project,
    Shot,
    ShotLocation,
    ShotPermit,
    SoundCue,
    VoiceBlock,
)
from lightwake_domain.schemas import (
    DocumentIn,
    LocationIn,
    PartIn,
    PermitIn,
    ProjectIn,
    ProjectPatch,
    RealityIn,
    ShotIn,
    SoundCueIn,
    VoiceBlockIn,
    cover_of,
)
from lightwake_domain.services import comment_exchange
from lightwake_domain.services import gear as gear_svc
from lightwake_domain.services import projects as svc
from lightwake_domain.services.common import get_project, shot_code, voice_code

#: 2 added `people` and `threads` (comment threads, opt-in); format 1 documents are still read
FORMAT = "lightwake/2"

V0_REALITY = {
    "seguro": RealityStatus.SAFE,
    "permiso": RealityStatus.PERMIT,
    "comprobar": RealityStatus.TO_CHECK,
    "cambiado": RealityStatus.CHANGED,
}
V0_REALITY_BACK = {v: k for k, v in V0_REALITY.items()}

# `specs` is free JSON on the piece: only the keys the pure rules read (`gear.summary` and the
# checklist) travel in the export. Serial number, aircraft registration, notes and document
# numbers never do (ADR-031): the export feeds the guide, snapshots, dossiers and the MCP.
GEAR_SPEC_KEYS = (
    "focal_min_mm",
    "focal_max_mm",
    "aperture_max",
    "filter_kind",
    "nd_stops_min",
    "nd_stops_max",
    "diameter_mm",
    "capacity_gb",
    "capacity_wh",
)


def _gear_out(item: Any) -> dict[str, Any]:
    specs = item.specs or {}
    return {
        "id": str(item.id),
        "name": item.name,
        "category": item.category,
        "brand": item.brand,
        "model": item.model,
        "status": item.status,
        "summary": gear.summary(item.category, dict(specs), item.drone_class, item.weight_g),
        "drone_class": item.drone_class,
        "weight_g": item.weight_g,
        "charge_cycles": item.charge_cycles,
        "cycle_limit": item.cycle_limit,
        "specs": {k: specs[k] for k in GEAR_SPEC_KEYS if k in specs},
    }


def _num(value: Decimal | float | int | None) -> float | int | None:
    if value is None:
        return None
    f = float(value)
    return int(f) if f.is_integer() else f


async def export_project(
    session: AsyncSession, actor: Actor, ref: str, *, include_comments: bool = False
) -> dict[str, Any]:
    """The project as one document. Comment threads (`people`, `threads`) only travel with
    `include_comments=True`: the external copy asks for them, the many internal readers (guide,
    assistant, snapshots, criteria...) do not."""
    project = await get_project(session, actor, ref)
    pid = project.id

    async def rows(model: Any, *order: Any) -> list[Any]:
        stmt = select(model).where(model.project_id == pid)
        if order:
            stmt = stmt.order_by(*order)
        return list((await session.execute(stmt)).scalars())

    parts: list[Part] = await rows(Part, Part.order)
    part_order = {p.id: p.order for p in parts}
    shots: list[Shot] = await rows(Shot)
    shots.sort(key=lambda s: (part_order[s.part_id], s.order))
    blocks: list[VoiceBlock] = await rows(VoiceBlock, VoiceBlock.order)
    block_code = {b.id: voice_code(b.order) for b in blocks}
    locations: list[Location] = await rows(Location, Location.name)
    loc_by_id = {loc.id: loc for loc in locations}
    permits: list[Permit] = await rows(Permit, Permit.entity)
    permit_by_id = {p.id: p for p in permits}
    shot_ids = [s.id for s in shots]

    links = (
        list(
            (
                await session.execute(
                    select(ShotLocation)
                    .where(ShotLocation.shot_id.in_(shot_ids))
                    .order_by(ShotLocation.order)
                )
            ).scalars()
        )
        if shot_ids
        else []
    )
    plinks = (
        list(
            (
                await session.execute(select(ShotPermit).where(ShotPermit.shot_id.in_(shot_ids)))
            ).scalars()
        )
        if shot_ids
        else []
    )
    frames = (
        list(
            (
                await session.execute(
                    select(Frame, Asset)
                    .join(Asset, Asset.id == Frame.asset_id)
                    .where(Frame.shot_id.in_(shot_ids), Frame.active.is_(True))
                )
            ).all()
        )
        if shot_ids
        else []
    )
    frame_by_shot = {f.shot_id: (f, a) for f, a in frames}
    gear_by_shot = await gear_svc.gear_by_shot_ids(session, actor.workspace_id, shot_ids)

    def shot_out(s: Shot) -> dict[str, Any]:
        f = frame_by_shot.get(s.id)
        return {
            "id": str(s.id),
            "updated_at": s.updated_at.isoformat(),
            "code": shot_code(part_order[s.part_id], s.order),
            "external_key": s.external_key,
            "start_s": _num(s.start_s),
            "end_s": _num(s.end_s),
            "group": s.group,
            "what": s.what,
            "text": s.text,
            "spoken": s.spoken,
            "voice_block": block_code.get(s.voice_block_id) if s.voice_block_id else None,
            "site": s.site,
            "camera": s.camera,
            "height": s.height,
            "light": s.light,
            "sound": s.sound,
            "when": s.when,
            "window": s.window,
            "reality": {
                "status": s.reality_status,
                "note": s.reality_note,
                "checked_on": s.reality_checked_on.isoformat() if s.reality_checked_on else None,
            },
            "why": s.why,
            "frame_prompt": s.frame_prompt,
            "shoot_status": s.shoot_status,
            "essential": s.essential,
            "shot_size": s.shot_size,
            "movement": s.movement,
            "rig": s.rig,
            "orientation": s.orientation,
            "takes_target": s.takes_target,
            "delivery_target": s.delivery_target,
            "delivery": s.delivery,
            "is_example": s.is_example,
            "locations": [loc_by_id[k.location_id].name for k in links if k.shot_id == s.id],
            "permits": [permit_by_id[p.permit_id].entity for p in plinks if p.shot_id == s.id],
            "gear": [_gear_out(g) for g in gear_by_shot.get(s.id, [])],
            "frame": {"version": f[0].version, "asset": str(f[1].id), "mime": f[1].mime}
            if f
            else None,
        }

    docs: list[Document] = await rows(Document, Document.order)
    cues: list[SoundCue] = await rows(SoundCue, SoundCue.start_s)
    spans: list[MixSpan] = await rows(MixSpan, MixSpan.start_s)
    markers: list[Marker] = await rows(Marker, Marker.time_s)
    checklist: list[ChecklistItem] = await rows(ChecklistItem, ChecklistItem.order)
    # Music of the active piece only (one is active per project). The source link and file key
    # never travel: the guide and the MCP get the title, the licence and where each cut sits.
    music: list[dict[str, Any]] = []
    active = (
        await session.execute(
            select(MusicPiece, Asset)
            .outerjoin(Asset, Asset.id == MusicPiece.asset_id)
            .where(MusicPiece.project_id == project.id, MusicPiece.active.is_(True))
        )
    ).all()
    for piece, asset in active:
        segs = (
            await session.execute(
                select(MusicSegment)
                .where(MusicSegment.piece_id == piece.id)
                .order_by(MusicSegment.start_s)
            )
        ).scalars()
        music.append(
            {
                "title": piece.name,
                "license": asset.license if asset is not None else None,
                "segments": [
                    {
                        "start_s": _num(g.start_s),
                        "end_s": _num(g.start_s + (g.source_end_s - g.source_start_s)),
                    }
                    for g in segs
                ],
            }
        )

    threads_doc: dict[str, Any] = {}
    if include_comments:
        keys: dict[tuple[str, Any], dict[str, Any]] = {
            **{("part", p.id): {"key": str(p.order), "external_key": None} for p in parts},
            **{
                ("shot", s.id): {
                    "key": shot_code(part_order[s.part_id], s.order),
                    "external_key": s.external_key,
                }
                for s in shots
            },
            **{
                ("voice_block", b.id): {"key": block_code[b.id], "external_key": None}
                for b in blocks
            },
            **{("location", x.id): {"key": x.name, "external_key": None} for x in locations},
            **{("permit", x.id): {"key": x.entity, "external_key": None} for x in permits},
        }
        keys.update({("document", d.id): {"key": d.title, "external_key": None} for d in docs})
        threads_doc = await comment_exchange.export_threads(session, actor, project, keys)

    return {
        **threads_doc,
        "format": FORMAT,
        "project": {
            "id": str(project.id),
            "slug": project.slug,
            "title": project.title,
            "subtitle": project.subtitle,
            "kind": project.kind,
            "privacy": project.privacy,
            "target_duration_s": _num(project.target_duration_s),
            "content_end_s": _num(project.content_end_s),
            "fps": project.fps,
            "frame_style": project.frame_style,
            "frame_style_preset": project.frame_style_preset,
            #: what the style adds to every frame prompt (E101), resolved from the preset
            "frame_style_prompt": frame_styles.style_text(
                project.frame_style_preset, project.frame_style
            ),
            "angle": project.angle,
            "contrasts": project.contrasts,
            "language": project.language,
            "timezone": project.timezone,
            "shoot_from": project.shoot_from.isoformat() if project.shoot_from else None,
            "shoot_to": project.shoot_to.isoformat() if project.shoot_to else None,
            "status": project.status,
            "current_stage": project.current_stage,
            "note": project.note,
            "cover_asset_id": str(project.cover_asset_id) if project.cover_asset_id else None,
            "cover": cover.model_dump(mode="json")
            if (cover := cover_of(project.cover_asset_id))
            else None,
        },
        "parts": [
            {
                "id": str(p.id),
                "order": p.order,
                "name": p.name,
                "subtitle": p.subtitle,
                "start_s": _num(p.start_s),
            }
            for p in parts
        ],
        "shots": [shot_out(s) for s in shots],
        "voice_blocks": [
            {
                "id": str(b.id),
                "updated_at": b.updated_at.isoformat(),
                "code": voice_code(b.order),
                "text": b.text,
                "author": b.author,
                "note": b.note,
                "lead_s": _num(b.lead_s),
                "duck_db": _num(b.duck_db),
            }
            for b in blocks
        ],
        "locations": [
            {
                "id": str(loc.id),
                "updated_at": loc.updated_at.isoformat(),
                "name": loc.name,
                "map_query": loc.map_query,
                "lat": _num(loc.lat),
                "lon": _num(loc.lon),
                "timezone": loc.timezone,
                "public": loc.public,
                "access": loc.access,
                "tide_station": loc.tide_station,
                "notes": loc.notes,
                # only when said; `place_id` never travels
                **({"setting": loc.setting} if loc.setting else {}),
            }
            for loc in locations
        ],
        "permits": [
            {
                "id": str(p.id),
                "updated_at": p.updated_at.isoformat(),
                "entity": p.entity,
                "scope": p.scope,
                "kind": p.kind,
                "contact": p.contact,
                "status": p.status,
                "requested_on": p.requested_on.isoformat() if p.requested_on else None,
                "on_date": p.on_date.isoformat() if p.on_date else None,
                "notes": p.notes,
            }
            for p in permits
        ],
        "documents": [
            {
                "id": str(d.id),
                "updated_at": d.updated_at.isoformat(),
                "kind": d.kind,
                "title": d.title,
                "body_md": d.body_md,
                "source": d.source,
                "order": d.order,
            }
            for d in docs
        ],
        "sound_cues": [
            {
                "kind": c.kind,
                "name": c.name,
                "start_s": _num(c.start_s),
                "end_s": _num(c.end_s),
                "target_lufs": _num(c.target_lufs),
                "record_real": c.record_real,
            }
            for c in cues
        ],
        "mix_spans": [
            {"kind": m.kind, "start_s": _num(m.start_s), "end_s": _num(m.end_s), "name": m.name}
            for m in spans
        ],
        "music": music,
        "markers": [
            {
                "time_s": _num(m.time_s),
                "kind": m.kind,
                "color": m.color,
                "name": m.name,
                "note": m.note,
                "highlighted": m.highlighted,
                "long_text": m.long_text,
            }
            for m in markers
        ],
        "checklists": [{"list": c.list, "text": c.text, "done": c.done} for c in checklist],
    }


def to_v0(doc: dict[str, Any]) -> dict[str, Any]:
    """Writes the hand-made `planos.json` shape (Spanish keys) from an export."""
    p = doc["project"]
    title = p["title"] + (f" · {p['subtitle']}" if p.get("subtitle") else "")
    loc_query = {loc["name"]: loc.get("map_query") or loc["name"] for loc in doc["locations"]}
    planos = []
    for s in doc["shots"]:
        item: dict[str, Any] = {
            "id": s["code"],
            "t": [s["start_s"], s["end_s"]],
            "lugar": s["group"],
            "sitio": s["site"],
            "que": s["what"],
            "texto": s["text"],
            "se_dice": s["spoken"],
            "camara": s["camera"],
            "altura": s["height"],
            "luz": s["light"],
            "sonido": s["sound"],
            "cuando": s["when"],
            "permiso": s["permits"][0] if s["permits"] else "",
            "prompt": s["frame_prompt"],
            "realidad": {
                "estado": V0_REALITY_BACK[RealityStatus(s["reality"]["status"])],
                "nota": s["reality"]["note"],
            },
            "mapa": loc_query[s["locations"][0]] if s["locations"] else "",
        }
        if s["voice_block"]:
            item["voz"] = s["voice_block"]
        if s["why"]:
            item["porque"] = s["why"]
        planos.append(item)
    out: dict[str, Any] = {
        "proyecto": title,
        "duracion": p["target_duration_s"],
        "nota": p["note"],
        "partes": [
            {"n": str(x["order"]), "nom": x["name"], "sub": x["subtitle"], "t": x["start_s"]}
            for x in doc["parts"]
        ],
        "planos": planos,
        "estilo_vinetas": p["frame_style"],
    }
    return out


async def import_v0(session: AsyncSession, actor: Actor, data: dict[str, Any]) -> Project:
    """Loads a hand-made `planos.json` (v0) into a new project, losing nothing."""
    actor.write()
    title, _, subtitle = str(data["proyecto"]).partition(" · ")
    project = await svc.create_project(
        session,
        actor,
        ProjectIn(
            title=title,
            subtitle=subtitle or None,
            target_duration_s=data.get("duracion"),
            note=data.get("nota"),
            frame_style=data.get("estilo_vinetas", ""),
        ),
    )
    ref = str(project.id)
    await svc.upsert_parts(
        session,
        actor,
        ref,
        [
            PartIn(order=int(x["n"]), name=x["nom"], subtitle=x.get("sub"), start_s=x.get("t"))
            for x in data.get("partes", [])
        ],
    )
    shots = []
    for pl in data.get("planos", []):
        t = pl.get("t") or [None, None]
        mapa = pl.get("mapa") or ""
        shots.append(
            ShotIn(
                code=pl["id"],
                start_s=t[0],
                end_s=t[1],
                group=pl.get("lugar"),
                site=pl.get("sitio", ""),
                what=pl.get("que", ""),
                text=pl.get("texto"),
                spoken=bool(pl.get("se_dice", False)),
                camera=pl.get("camara", ""),
                height=pl.get("altura", ""),
                light=pl.get("luz", ""),
                sound=pl.get("sonido", ""),
                when=pl.get("cuando", ""),
                frame_prompt=pl.get("prompt", ""),
                why=pl.get("porque"),
                voice_block=pl.get("voz"),
                reality=RealityIn(
                    status=V0_REALITY[pl["realidad"]["estado"]],
                    note=pl["realidad"].get("nota"),
                )
                if pl.get("realidad")
                else None,
                locations=[mapa] if mapa else [],
                permits=[pl["permiso"]] if pl.get("permiso") else [],
            )
        )
    await svc.upsert_shots(session, actor, ref, shots)
    # map_query keeps the original search string so compat v0 writes it back unchanged
    for loc in (
        await session.execute(select(Location).where(Location.project_id == project.id))
    ).scalars():
        loc.map_query = loc.map_query or loc.name
    await svc.update_project(session, actor, ref, ProjectPatch(status="preparation"))
    return project


async def apply_shoot_day(
    session: AsyncSession,
    actor: Actor,
    slug: str,
    overlay: dict[str, Any],
    *,
    now: datetime | None = None,
) -> example_day.ShootDay:
    """Turns the imported example into a shoot day (`fixtures/example/rodaje.json`): the date is
    today plus the overlay's offset in the project's zone, so it is always ahead. Sets the shoot
    range, the places' coordinates and zones, each shot's light window and its essential flag.
    Times are not stored: the day plan proposes them from the light and the coordinates."""
    day = example_day.build(overlay, now or datetime.now(UTC))
    await svc.update_project(session, actor, slug, day.project)
    await svc.upsert_locations(session, actor, slug, day.locations)
    await svc.upsert_shots(session, actor, slug, day.shots)
    return day


async def import_project(session: AsyncSession, actor: Actor, doc: dict[str, Any]) -> Project:
    """Loads a `lightwake/1` or `lightwake/2` document into a NEW project (like `import_v0`),
    including its comment threads when it has them (`comment_exchange.import_threads`: people map
    by email, unmatched authors stay display names, threads whose row is missing arrive archived).
    Imports sheets, sound cues, mix spans, markers and checklists; gear links, frames, music and
    the canvas are not imported. A document without `threads` (every format 1 one) adds none."""
    actor.write()
    if doc.get("format") not in comment_exchange.FORMATS:
        raise ValidationError("unknown exchange format", format=str(doc.get("format")))
    p = doc["project"]
    keep = {
        "title", "subtitle", "kind", "privacy", "target_duration_s", "content_end_s", "fps",
        "frame_style", "frame_style_preset", "angle", "contrasts", "language", "timezone", "shoot_from", "shoot_to",
        "note",
    }  # fmt: skip
    fields = {k: v for k, v in p.items() if k in keep and v is not None}
    if fields.get("frame_style_preset") not in set(FrameStylePreset):
        fields.pop("frame_style_preset", None)  # unknown (a newer instance): the text decides
    project = await svc.create_project(session, actor, ProjectIn(**fields))
    ref = str(project.id)

    def bare(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return [{k: v for k, v in i.items() if k not in ("id", "updated_at")} for i in items]

    await svc.upsert_parts(session, actor, ref, [PartIn(**x) for x in bare(doc.get("parts", []))])
    await svc.upsert_voice_blocks(
        session, actor, ref, [VoiceBlockIn(**x) for x in bare(doc.get("voice_blocks", []))]
    )
    await svc.upsert_locations(
        session, actor, ref, [LocationIn(**x) for x in bare(doc.get("locations", []))]
    )
    # `requested_on` always sent: a document without it must not get today's date stamped
    await svc.upsert_permits(
        session,
        actor,
        ref,
        [
            PermitIn.model_validate({"requested_on": None, **x})
            for x in bare(doc.get("permits", []))
        ],
    )
    await svc.upsert_documents(
        session, actor, ref, [DocumentIn(**x) for x in bare(doc.get("documents", []))]
    )
    shots = []
    for s in bare(doc.get("shots", [])):
        data = {k: v for k, v in s.items() if k not in {"frame", "reality", "gear"}}
        # a shot without `reality` is a to-check one (the templates leave it out)
        shots.append(ShotIn(**data, reality=RealityIn(**s.get("reality", {}))))
    await svc.upsert_shots(session, actor, ref, shots)
    if doc.get("sound_cues"):
        await svc.add_cues(session, actor, ref, [SoundCueIn(**c) for c in doc["sound_cues"]])
    await svc.restore_checklists(session, actor, ref, doc.get("checklists", []))
    for m in doc.get("mix_spans", []):
        session.add(MixSpan(workspace_id=actor.workspace_id, project_id=project.id, **m))
    for m in doc.get("markers", []):
        session.add(Marker(workspace_id=actor.workspace_id, project_id=project.id, **m))
    await session.flush()
    await comment_exchange.import_threads(session, actor, ref, doc)
    return project
