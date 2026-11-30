# SPDX-License-Identifier: AGPL-3.0-or-later
"""Text search over one project (README §5.2 «buscar»): plain ILIKE, no index needed.

Shots (what, text, sound, light), locations, people, documents, voice blocks, plus the
workspace's reference library (title, source, note, tags). Hits are typed and carry the code
or name Claude addresses the row by. Nothing is stored; the rows are read as the actor.
`pg_trgm` is deliberately not used: it would need `CREATE EXTENSION` in a migration, and a
single project is small enough for a sequential scan.
"""

from typing import Any
import uuid

from sqlalchemy import String, cast, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_domain.auth import Actor
from lightwake_domain.errors import ValidationError
from lightwake_domain.persistence.models import (
    Document,
    Location,
    Part,
    Person,
    Reference,
    Shot,
    VoiceBlock,
)
from lightwake_domain.services.common import get_project, shot_code, voice_code

MAX_PER_TYPE = 20
MIN_QUERY = 2
SNIPPET = 80
TYPES = ("shot", "location", "person", "document", "voice_block", "reference")


def _snippet(text: str, needle: str) -> str:
    at = text.lower().find(needle.lower())
    if at < 0:
        return text[:SNIPPET]
    start = max(0, at - SNIPPET // 2)
    end = min(len(text), at + len(needle) + SNIPPET // 2)
    body = text[start:end].replace("\n", " ")
    return ("…" if start else "") + body + ("…" if end < len(text) else "")


def _first(fields: dict[str, str | None], needle: str) -> tuple[str, str]:
    """The first field that contains the text, and a snippet of it."""
    for name, value in fields.items():
        if value and needle.lower() in value.lower():
            return name, _snippet(value, needle)
    return "", ""


def _any(columns: list[Any], text: str) -> Any:
    return or_(*(c.icontains(text, autoescape=True) for c in columns))


async def search_project(
    session: AsyncSession,
    actor: Actor,
    ref: str | uuid.UUID,
    text: str,
    *,
    types: list[str] | None = None,
    limit: int = MAX_PER_TYPE,
) -> dict[str, Any]:
    """Hits in one list, each `{type, id, code, title, field, snippet, scope}`.
    `limit` caps the hits PER TYPE. Reference hits are workspace-level (`scope: workspace`)."""
    text = text.strip()
    if len(text) < MIN_QUERY:
        raise ValidationError("search text is too short", min=MIN_QUERY)
    wanted = set(types or TYPES)
    unknown = wanted - set(TYPES)
    if unknown:
        raise ValidationError("unknown search type", unknown=sorted(unknown), allowed=list(TYPES))
    limit = max(1, min(limit, MAX_PER_TYPE))
    project = await get_project(session, actor, ref)
    ws, pid = actor.workspace_id, project.id
    hits: list[dict[str, Any]] = []

    def hit(
        kind: str,
        row_id: uuid.UUID,
        code: str | None,
        title: str,
        fields: dict[str, str | None],
        scope: str = "project",
    ) -> None:
        field, snippet = _first(fields, text)
        hits.append(
            {
                "type": kind,
                "id": str(row_id),
                "code": code,
                "title": title,
                "field": field,
                "snippet": snippet,
                "scope": scope,
            }
        )

    if "shot" in wanted:
        cols = [Shot.what, Shot.text, Shot.sound, Shot.light]
        rows = (
            await session.execute(
                select(Shot, Part.order)
                .join(Part, Part.id == Shot.part_id)
                .where(Shot.workspace_id == ws, Shot.project_id == pid, _any(cols, text))
                .order_by(Part.order, Shot.order)
                .limit(limit)
            )
        ).all()
        for s, part_order in rows:
            hit(
                "shot",
                s.id,
                shot_code(part_order, s.order),
                s.what[:80],
                {"what": s.what, "text": s.text, "sound": s.sound, "light": s.light},
            )
    if "location" in wanted:
        cols = [Location.name, Location.map_query, Location.access, Location.notes]
        for loc in (
            await session.execute(
                select(Location)
                .where(Location.workspace_id == ws, Location.project_id == pid, _any(cols, text))
                .order_by(Location.name)
                .limit(limit)
            )
        ).scalars():
            hit(
                "location",
                loc.id,
                None,
                loc.name,
                {
                    "name": loc.name,
                    "map_query": loc.map_query,
                    "access": loc.access,
                    "notes": loc.notes,
                },
            )
    if "person" in wanted:
        cols = [Person.name, Person.notes]
        for p in (
            await session.execute(
                select(Person)
                .where(
                    Person.workspace_id == ws,
                    or_(Person.project_id == pid, Person.project_id.is_(None)),
                    _any(cols, text),
                )
                .order_by(Person.name)
                .limit(limit)
            )
        ).scalars():
            hit(
                "person",
                p.id,
                None,
                p.name,
                {"name": p.name, "notes": p.notes},
                "project" if p.project_id else "workspace",
            )
    if "document" in wanted:
        cols = [Document.title, Document.body_md]
        for d in (
            await session.execute(
                select(Document)
                .where(Document.workspace_id == ws, Document.project_id == pid, _any(cols, text))
                .order_by(Document.order, Document.title)
                .limit(limit)
            )
        ).scalars():
            hit("document", d.id, d.kind, d.title, {"title": d.title, "body_md": d.body_md})
    if "voice_block" in wanted:
        cols = [VoiceBlock.text, VoiceBlock.note]
        for b in (
            await session.execute(
                select(VoiceBlock)
                .where(
                    VoiceBlock.workspace_id == ws,
                    VoiceBlock.project_id == pid,
                    _any(cols, text),
                )
                .order_by(VoiceBlock.order)
                .limit(limit)
            )
        ).scalars():
            hit(
                "voice_block",
                b.id,
                voice_code(b.order),
                b.text[:80],
                {"text": b.text, "note": b.note},
            )
    if "reference" in wanted:
        cols = [Reference.title, Reference.source, Reference.note, cast(Reference.tags, String)]
        for r in (
            await session.execute(
                select(Reference)
                .where(Reference.workspace_id == ws, _any(cols, text))
                .order_by(Reference.created_at.desc())
                .limit(limit)
            )
        ).scalars():
            hit(
                "reference",
                r.id,
                None,
                r.title,
                {
                    "title": r.title,
                    "source": r.source,
                    "note": r.note,
                    "tags": " ".join(r.tags or []),
                },
                "workspace",
            )
    return {"query": text, "count": len(hits), "hits": hits}
