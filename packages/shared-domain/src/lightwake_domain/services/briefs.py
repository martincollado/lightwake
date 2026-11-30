# SPDX-License-Identifier: AGPL-3.0-or-later
"""The project brief: what was asked for, in fields (one row per project).

Owners and editors write; viewers and clients read. A brief that was never written reads as an
empty one (`exists: false`), never as an error, so every screen can show "to be written". Nothing
here states reality: a field nobody filled stays empty.
"""

from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any
import uuid

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_domain import live
from lightwake_domain.auth import Actor
from lightwake_domain.enums import Role
from lightwake_domain.errors import ValidationError
from lightwake_domain.persistence.models import Member, ProjectBrief, Reference
from lightwake_domain.schemas import BriefIn
from lightwake_domain.services import concurrency
from lightwake_domain.services.common import audit, get_project

#: the fields that count towards "N of 11 fields written"; each is one block of the page
FIELDS: tuple[str, ...] = (
    "client",
    "product",
    "piece_type",
    "due_date",
    "budget",
    "objective",
    "key_points",
    "audience",
    "tone",
    "constraints",
    "deliverables",
)

_TEXT = ("product", "piece_type", "objective", "audience", "tone")


def _num(value: Decimal | None) -> float | int | None:
    if value is None:
        return None
    return int(value) if value == value.to_integral_value() else float(value)


def _iso(value: date | datetime | None) -> str | None:
    return value.isoformat() if value else None


def written_fields(brief: dict[str, Any]) -> list[str]:
    """The blocks that have something in them. A self-initiated piece counts as having its
    "client" answered (the answer is "no client"); a budget needs an amount."""
    c = brief["constraints"]
    filled = {
        "client": bool(brief["client"]) if not brief["self_initiated"] else True,
        "product": bool(brief["product"]),
        "piece_type": bool(brief["piece_type"]),
        "due_date": brief["due_date"] is not None or brief["launch_date"] is not None,
        "budget": brief["budget_amount"] is not None,
        "objective": bool(brief["objective"]),
        "key_points": bool(brief["key_points"]),
        "audience": bool(brief["audience"]),
        "tone": bool(brief["tone"]) or bool(brief["reference_ids"]),
        "constraints": bool(c["max_duration_s"] or c["formats"] or c["mandatory"]),
        "deliverables": bool(brief["deliverables"]),
    }
    return [f for f in FIELDS if filled[f]]


def _empty(project_id: uuid.UUID) -> dict[str, Any]:
    return {
        "id": None,
        "exists": False,
        "project_id": str(project_id),
        "client": None,
        "self_initiated": False,
        "product": "",
        "piece_type": "",
        "due_date": None,
        "launch_date": None,
        "budget_amount": None,
        "budget_currency": None,
        "objective": "",
        "key_points": [],
        "audience": "",
        "tone": "",
        "reference_ids": [],
        "constraints": {"max_duration_s": None, "formats": [], "mandatory": []},
        "deliverables": [],
        "raw_text": None,
        "raw_text_at": None,
        "updated_at": None,
        "updated_by": None,
        "updated_by_name": None,
    }


def _constraints(raw: dict[str, Any] | None) -> dict[str, Any]:
    raw = raw or {}
    return {
        "max_duration_s": raw.get("max_duration_s"),
        "formats": list(raw.get("formats") or []),
        "mandatory": list(raw.get("mandatory") or []),
    }


async def _live_references(session: AsyncSession, ids: list[uuid.UUID]) -> list[uuid.UUID]:
    """The linked references that still exist, in the order they were linked."""
    if not ids:
        return []
    found = set(
        (await session.execute(select(Reference.id).where(Reference.id.in_(ids)))).scalars()
    )
    return [i for i in ids if i in found]


async def _to_dict(session: AsyncSession, row: ProjectBrief) -> dict[str, Any]:
    name = None
    if row.updated_by is not None:
        member = await session.get(Member, row.updated_by)
        name = (member.name or member.email) if member is not None else None
    out = {
        "id": str(row.id),
        "exists": True,
        "project_id": str(row.project_id),
        "client": row.client,
        "self_initiated": row.self_initiated,
        "product": row.product,
        "piece_type": row.piece_type,
        "due_date": _iso(row.due_date),
        "launch_date": _iso(row.launch_date),
        "budget_amount": _num(row.budget_amount),
        "budget_currency": row.budget_currency,
        "objective": row.objective,
        "key_points": list(row.key_points or []),
        "audience": row.audience,
        "tone": row.tone,
        "reference_ids": [
            str(i) for i in await _live_references(session, list(row.reference_ids or []))
        ],
        "constraints": _constraints(row.constraints),
        "deliverables": [
            {
                "name": d.get("name", ""),
                "format": d.get("format", ""),
                "duration_s": d.get("duration_s"),
                "orientation": d.get("orientation"),
            }
            for d in row.deliverables or []
        ],
        "raw_text": row.raw_text,
        "raw_text_at": _iso(row.raw_text_at),
        "updated_at": row.updated_at.isoformat(),
        "updated_by": str(row.updated_by) if row.updated_by else None,
        "updated_by_name": name,
    }
    out["written"] = written_fields(out)
    out["total_fields"] = len(FIELDS)
    return out


async def get_brief(session: AsyncSession, actor: Actor, ref: str) -> dict[str, Any]:
    """The brief of a project, or an empty one when none was written."""
    project = await get_project(session, actor, ref)
    row = (
        await session.execute(select(ProjectBrief).where(ProjectBrief.project_id == project.id))
    ).scalar_one_or_none()
    if row is None:
        out = _empty(project.id)
        out["written"] = []
        out["total_fields"] = len(FIELDS)
        return out
    return await _to_dict(session, row)


def _clean_list(values: list[str]) -> list[str]:
    return [v.strip() for v in values if v and v.strip()]


async def _member_id(session: AsyncSession, actor: Actor) -> uuid.UUID | None:
    return (
        await session.execute(
            select(Member.id).where(
                Member.workspace_id == actor.workspace_id, Member.user_id == actor.user_id
            )
        )
    ).scalar_one_or_none()


async def upsert_brief(
    session: AsyncSession, actor: Actor, ref: str, data: BriefIn
) -> dict[str, Any]:
    """Writes the fields sent and leaves the rest as they were; creates the row on first use.
    Idempotent: the same call twice leaves the same brief (and the second writes no audit entry)."""
    actor.write()
    project = await get_project(session, actor, ref, need=Role.EDITOR)
    patch = data.model_dump(exclude_unset=True, mode="python")
    expected = patch.pop("expected_updated_at", None)

    row = (
        await session.execute(select(ProjectBrief).where(ProjectBrief.project_id == project.id))
    ).scalar_one_or_none()
    if row is None:
        # concurrent first writes: the unique project_id makes the second one a no-op insert
        await session.execute(
            pg_insert(ProjectBrief)
            .values(id=uuid.uuid4(), workspace_id=actor.workspace_id, project_id=project.id)
            .on_conflict_do_nothing(index_elements=["project_id"])
        )
        row = (
            await session.execute(
                select(ProjectBrief)
                .where(ProjectBrief.project_id == project.id)
                .execution_options(populate_existing=True)
            )
        ).scalar_one()
    elif expected is not None:
        await concurrency.require_fresh(session, row, expected, **{"exists": True})

    changes: dict[str, Any] = {}
    for key, value in patch.items():
        if key in _TEXT:
            value = (value or "").strip()
        elif key in ("client", "raw_text"):
            value = (value or "").strip() or None
        elif key == "budget_currency":
            value = value.upper() if value else None
        elif key == "key_points":
            value = _clean_list(value or [])
        elif key == "constraints":
            c = data.constraints
            value = (
                {"max_duration_s": None, "formats": [], "mandatory": []}
                if c is None
                else {
                    "max_duration_s": _num(c.max_duration_s),
                    "formats": _clean_list(c.formats),
                    "mandatory": _clean_list(c.mandatory),
                }
            )
        elif key == "deliverables":
            value = [
                {
                    "name": d.name.strip(),
                    "format": d.format.strip(),
                    "duration_s": _num(d.duration_s),
                    "orientation": d.orientation.value if d.orientation else None,
                }
                for d in data.deliverables or []
            ]
        elif key == "reference_ids":
            ids = list(dict.fromkeys(value or []))
            alive = await _live_references(session, ids)
            if len(alive) != len(ids):
                raise ValidationError(
                    "a linked reference does not exist in this workspace",
                    missing=[str(i) for i in ids if i not in alive],
                )
            value = ids
        changes[key] = value

    # naming a client means the piece is not self-initiated. The reverse never wipes a name:
    # a self-initiated brief simply does not show it (switching back brings it back).
    if changes.get("client"):
        changes.setdefault("self_initiated", False)
    if "budget_amount" in changes and changes["budget_amount"] is None:
        changes.setdefault("budget_currency", None)
    if changes.get("budget_amount") is not None and not (
        changes.get("budget_currency") or row.budget_currency
    ):
        raise ValidationError("a budget needs its currency", field="budget_currency")
    if changes.get("self_initiated") is None:
        changes.pop("self_initiated", None)

    changed = [k for k, v in changes.items() if getattr(row, k) != v]
    if "raw_text" in changed:
        row.raw_text_at = datetime.now(UTC) if changes["raw_text"] else None
    for k in changed:
        setattr(row, k, changes[k])
    if changed:
        row.updated_by = await _member_id(session, actor)
        audit(session, actor, "brief.updated", project.slug, fields=",".join(sorted(changed)))
        await session.flush()
        await session.refresh(row)
        await live.emit(session, project.id, live.BRIEF, [row.id], actor)
    return await _to_dict(session, row)


# ── The brief as text, for the assistant and the guide ──────────────────────

_ORIENT = {
    "es": {"landscape": "horizontal 16:9", "portrait": "vertical 9:16", "square": "cuadrado 1:1"},
    "en": {"landscape": "landscape 16:9", "portrait": "portrait 9:16", "square": "square 1:1"},
}
_LABELS = {
    "es": {
        "client": "Cliente",
        "self": "Encargo propio (sin cliente)",
        "product": "Producto o tema",
        "piece_type": "Campaña o tipo de pieza",
        "due": "Entrega",
        "launch": "Lanzamiento",
        "budget": "Presupuesto",
        "objective": "Objetivo",
        "key_points": "Puntos clave",
        "audience": "Público",
        "tone": "Tono",
        "max_duration": "Duración máxima",
        "formats": "Formatos",
        "mandatory": "Obligatorios",
        "deliverables": "Entregables",
        "head": "Brief del proyecto",
    },
    "en": {
        "client": "Client",
        "self": "Self-initiated (no client)",
        "product": "Product or topic",
        "piece_type": "Campaign or piece type",
        "due": "Delivery",
        "launch": "Launch",
        "budget": "Budget",
        "objective": "Objective",
        "key_points": "Key points",
        "audience": "Audience",
        "tone": "Tone",
        "max_duration": "Maximum duration",
        "formats": "Formats",
        "mandatory": "Mandatory",
        "deliverables": "Deliverables",
        "head": "Project brief",
    },
}


def brief_text(brief: dict[str, Any], locale: str = "es") -> str:
    """The filled fields as plain lines: what the assistant is asked to structure the project from.
    Empty fields are left out (the model must not be tempted to fill them in)."""
    lab = _LABELS.get(locale, _LABELS["en"])
    orient = _ORIENT.get(locale, _ORIENT["en"])
    lines = [lab["head"] + ":"]

    def add(key: str, value: str) -> None:
        if value:
            lines.append(f"- {lab[key]}: {value}")

    if brief["self_initiated"]:
        lines.append(f"- {lab['self']}")
    else:
        add("client", brief["client"] or "")
    add("product", brief["product"])
    add("piece_type", brief["piece_type"])
    add("due", brief["due_date"] or "")
    add("launch", brief["launch_date"] or "")
    if brief["budget_amount"] is not None:
        add("budget", f"{brief['budget_amount']} {brief['budget_currency'] or ''}".strip())
    add("objective", brief["objective"])
    add("key_points", "; ".join(brief["key_points"]))
    add("audience", brief["audience"])
    add("tone", brief["tone"])
    c = brief["constraints"]
    if c["max_duration_s"]:
        add("max_duration", f"{c['max_duration_s']} s")
    add("formats", ", ".join(c["formats"]))
    add("mandatory", "; ".join(c["mandatory"]))
    parts = []
    for d in brief["deliverables"]:
        bits = [
            d["name"],
            d["format"],
            f"{d['duration_s']} s" if d["duration_s"] else "",
            orient.get(d["orientation"] or "", ""),
        ]
        parts.append(" · ".join(b for b in bits if b))
    add("deliverables", "; ".join(p for p in parts if p))
    return "\n".join(lines) if len(lines) > 1 else ""


#: The assistant takes at most 2000 characters per message (`assistant.service.MAX_TEXT_CHARS`).
PROMPT_MAX = 1950
_ASK = {
    "es": "Propón las partes y los planos de este proyecto a partir de su brief. "
    "Solo lo que el brief dice; lo que no dice, déjalo por comprobar.\n\n",
    "en": "Propose the parts and shots of this project from its brief. Only what the brief says; "
    "leave what it does not say to be checked.\n\n",
}


async def structure_prompt(
    session: AsyncSession, actor: Actor, ref: str, locale: str = "es"
) -> dict[str, Any]:
    """The message «Proponer partes y planos desde el brief» sends to the assistant's Writer: the
    request plus the filled fields, cut at a line so it fits the message limit. The proposal that
    comes back is the normal one (cards the person accepts or discards one by one)."""
    brief = await get_brief(session, actor, ref)
    body = brief_text(brief, locale)
    if not body:
        raise ValidationError("the brief is empty: write or paste it first")
    head = _ASK.get(locale, _ASK["en"])
    lines, used = [], len(head)
    for line in body.splitlines():
        if used + len(line) + 1 > PROMPT_MAX:
            break
        lines.append(line)
        used += len(line) + 1
    return {"text": head + "\n".join(lines), "truncated": len(lines) < len(body.splitlines())}
