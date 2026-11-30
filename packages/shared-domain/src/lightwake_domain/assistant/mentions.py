# SPDX-License-Identifier: AGPL-3.0-or-later
"""@-mentions of a chat message, resolved on the server (ADR-025, chat).

The client sends chips as `{kind, ref}`. Each is looked up through the services, inside the
project and the workspace of the actor; an unknown reference is ignored and the client's own label
is never read. What resolves becomes one compact block in the user turn (fenced as untrusted data
by the caller), bounded in size.
"""

from typing import Any, Final

from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_domain.assistant.tools import clip
from lightwake_domain.auth import Actor
from lightwake_domain.services import gear as gear_svc
from lightwake_domain.services import media as media_svc

MAX_MENTIONS: Final = 10
MAX_BLOCK_CHARS: Final = 3000


def _same(a: Any, b: str) -> bool:
    return str(a or "").strip().casefold() == b.strip().casefold()


def _find(rows: list[dict[str, Any]], ref: str, *keys: str) -> dict[str, Any] | None:
    return next((r for r in rows if any(_same(r.get(k), ref) for k in keys)), None)


def _pick(row: dict[str, Any], keys: tuple[str, ...]) -> dict[str, Any]:
    return {k: row.get(k) for k in keys if row.get(k) not in (None, "", [], {})}


_LABEL_KEYS: Final = {
    "shot": ("code",),
    "part": ("name", "order"),
    "site": ("name",),
    "permit": ("entity",),
    "voice_block": ("code",),
    "person": ("name",),
    "reference": ("title",),
    "gear": ("name",),
}
MAX_LABEL: Final = 80


def label_of(kind: str, found: dict[str, Any], fallback: str) -> str:
    """What the chip says, taken from what the server found (never from the client)."""
    for key in _LABEL_KEYS.get(kind, ()):
        if (value := found.get(key)) not in (None, ""):
            return str(value)[:MAX_LABEL]
    return fallback[:MAX_LABEL]


async def resolve_all(
    session: AsyncSession,
    actor: Actor,
    ref: str,
    doc: dict[str, Any],
    mentions: list[dict[str, str]],
) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    """The mentions that exist, in the order given: the short dicts `{kind, ...fields}` for the
    model, and the `{kind, ref, label}` chips to store with the user message (same order, same
    length, so what is stored is what the model was shown)."""
    out: list[dict[str, Any]] = []
    stored: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for m in mentions[:MAX_MENTIONS]:
        kind, key = str(m.get("kind", "")), str(m.get("ref", "")).strip()
        if not key or (kind, key.casefold()) in seen:
            continue
        seen.add((kind, key.casefold()))
        found = await _one(session, actor, ref, doc, kind, key)
        if found:
            out.append({"kind": kind, **clip(found, 160)})
            stored.append({"kind": kind, "ref": key, "label": label_of(kind, found, key)})
    while out and len(str(out)) > MAX_BLOCK_CHARS:
        out.pop()
        stored.pop()
    return out, stored


async def resolve(
    session: AsyncSession,
    actor: Actor,
    ref: str,
    doc: dict[str, Any],
    mentions: list[dict[str, str]],
) -> list[dict[str, Any]]:
    """The mentions that exist, in the order given, as short dicts `{kind, ...fields}`."""
    return (await resolve_all(session, actor, ref, doc, mentions))[0]


async def _one(
    session: AsyncSession, actor: Actor, ref: str, doc: dict[str, Any], kind: str, key: str
) -> dict[str, Any] | None:
    if kind == "shot":
        row = _find(doc["shots"], key, "code", "id")
        keys = ("code", "what", "text", "shot_size", "movement", "site", "start_s", "end_s")
        if row:
            return {
                **_pick(row, keys),
                "reality": row["reality"]["status"],
                "shoot_status": row["shoot_status"],
            }
    elif kind == "part":
        row = _find(doc["parts"], key, "order", "name", "id")
        return _pick(row, ("order", "name", "subtitle", "start_s")) if row else None
    elif kind == "site":
        row = _find(doc["locations"], key, "name", "id")
        return _pick(row, ("name", "lat", "lon", "timezone", "notes", "access")) if row else None
    elif kind == "permit":
        row = _find(doc["permits"], key, "entity", "id")  # never its contact
        return _pick(row, ("entity", "scope", "kind", "status", "notes")) if row else None
    elif kind == "voice_block":
        row = _find(doc["voice_blocks"], key, "code", "id")
        return _pick(row, ("code", "text", "author", "note")) if row else None
    elif kind == "person":
        people = await media_svc.list_people(session, actor, ref)
        p = next((p for p in people if _same(p.name, key) or str(p.id) == key), None)
        return (
            _pick(
                {
                    "name": p.name,
                    "role": p.role,
                    "image_release": p.image_release,
                    "notes": p.notes,
                },
                ("name", "role", "image_release", "notes"),
            )
            if p
            else None
        )
    elif kind == "reference":
        refs = await media_svc.list_references(session, actor)
        r = next((r for r in refs if _same(r.title, key) or str(r.id) == key), None)
        return {"title": r.title, "tags": list(r.tags or []), "note": r.note} if r else None
    elif kind == "gear":
        items = await gear_svc.list_items(session, actor)
        g = next((g for g in items if _same(g["name"], key) or g["id"] == key), None)
        return _pick(g, ("category", "name", "brand", "model", "status", "summary")) if g else None
    return None
