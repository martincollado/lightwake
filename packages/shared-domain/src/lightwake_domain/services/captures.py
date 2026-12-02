# SPDX-License-Identifier: AGPL-3.0-or-later
"""The capture contract (ADR-044): «send this to my references, or to a project or a shot».

One service behind `POST /v1/captures`, used by the browser clipper and the mobile share sheet.
It stores into the existing reference library (`references` + `assets`), never into new media
tables:

- an image becomes an asset of kind `reference` (the original, intact; the worker makes the
  renditions, ADR-028; HEIC included, converted there and never here);
- a page without an image (or a plain note) becomes a small `text/plain` asset with the link and
  the text, so every reference has an asset and nothing fetches a URL on the server (no SSRF);
- where it lands is a TAG, like the rest of the library: `inbox` (unfiled), `project:<slug>`,
  `shot:<code>`; the asset itself stays workspace-level, as for «save a search result».

Licence and author are never guessed: the response says they need review.
"""

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
import hashlib
import json
import re
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_domain import live
from lightwake_domain.auth import Actor
from lightwake_domain.enums import AssetKind, Role
from lightwake_domain.errors import (
    ConflictError,
    ForbiddenError,
    GoneError,
    NotFoundError,
    TooLargeError,
    ValidationError,
)
from lightwake_domain.persistence.models import (
    Asset,
    CaptureReceipt,
    Member,
    Part,
    Project,
    Reference,
    Shot,
)
from lightwake_domain.services import access, idempotency, media
from lightwake_domain.services.common import audit, get_project
from lightwake_domain.storage import Storage as Store

# Images only (a clip is a link): a phone photo is a few MB, HEIC included.
MAX_IMAGE_BYTES = 25 * 1024 * 1024
MAX_URL = 2000
MAX_TITLE = 300
MAX_SELECTION = 5000
MAX_NOTE = 5000
MAX_TEXT = 20000
MAX_TAGS = 20
MAX_TAG = 60
MAX_TARGETS = 200
CLIENTS = ("extension", "mobile", "other")
#: How long the person who made a capture may still undo it (the clipper's «Deshacer»). Later,
#: the reference is removed from the library like any other.
UNDO_WINDOW = timedelta(minutes=30)
#: A reference's note keeps growing when the same page is captured again with a new quote or note;
#: past this it is left as it is.
MAX_REFERENCE_NOTE = 20000

_TRACKING = re.compile(r"^(utm_.*|fbclid|gclid|dclid|msclkid|mc_eid|igshid|_hsenc|_hsmi)$", re.I)
# Tags that mean something to the library: a client cannot forge them.
_RESERVED = ("project:", "shot:", "via:")
_HEIC_BRANDS = (b"heic", b"heix", b"hevc", b"hevx", b"heim", b"heis", b"mif1", b"msf1")
_INBOX = "inbox"


@dataclass
class Location:
    lat: float
    lon: float
    heading_deg: float | None = None
    accuracy_m: float | None = None


@dataclass
class CaptureIn:
    client: str = "other"
    url: str | None = None
    title: str = ""
    selection: str = ""
    note: str = ""
    text: str = ""
    tags: list[str] = field(default_factory=list)
    image: bytes | None = None
    image_name: str | None = None
    project_id: uuid.UUID | None = None
    shot_id: uuid.UUID | None = None
    on_target_missing: str = "fail"  # or "inbox": a queued capture whose target is gone is kept
    captured_at: datetime | None = None
    location: Location | None = None
    idempotency_key: str | None = None


@dataclass
class CaptureOut:
    reference: Reference
    asset: Asset
    outcome: str  # created | existing | replayed
    destination: dict
    rerouted: bool = False


def normalize_url(raw: str) -> str:
    """http(s) only, no credentials; lower-case host, no fragment, no tracking parameters. The
    same page clipped twice (or from the phone and the browser) is then the same reference."""
    raw = raw.strip()
    if not raw or len(raw) > MAX_URL:
        raise ValidationError("invalid url")
    parts = urlsplit(raw)
    if parts.scheme.lower() not in ("http", "https") or not parts.hostname:
        raise ValidationError("only http and https links can be captured")
    if parts.username or parts.password:
        raise ValidationError("a link with credentials cannot be captured")
    try:
        port = parts.port
    except ValueError as exc:
        raise ValidationError("invalid url") from exc
    scheme = parts.scheme.lower()
    host = parts.hostname.lower()
    if ":" in host:
        host = f"[{host}]"
    if port and not ((port == 80 and scheme == "http") or (port == 443 and scheme == "https")):
        host = f"{host}:{port}"
    query = urlencode([(k, v) for k, v in parse_qsl(parts.query) if not _TRACKING.match(k)])
    return urlunsplit((scheme, host, parts.path or "/", query, ""))


def sniff_image(data: bytes) -> str:
    """The real type from the first bytes: the declared content type of a phone upload is often
    `application/octet-stream`, and a browser one can lie."""
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data[4:8] == b"ftyp" and data[8:12] in _HEIC_BRANDS:
        return "image/heif" if data[8:12] in (b"mif1", b"msf1") else "image/heic"
    raise ValidationError("image type not allowed: send JPEG, PNG, WebP or HEIC")


def _clean_tags(tags: list[str]) -> list[str]:
    out: list[str] = []
    for raw in tags:
        tag = " ".join(raw.split()).lower()
        if not tag:
            continue
        if len(tag) > MAX_TAG or tag == _INBOX or tag.startswith(_RESERVED):
            raise ValidationError("invalid tag", tag=raw[:MAX_TAG])
        if tag not in out:
            out.append(tag)
    if len(out) > MAX_TAGS:
        raise ValidationError("too many tags", max=MAX_TAGS)
    return out


def _check_where(c: CaptureIn) -> dict | None:
    now = datetime.now(UTC)
    if c.captured_at is not None and (
        c.captured_at.tzinfo is None or c.captured_at > now + timedelta(days=1)
    ):
        raise ValidationError("captured_at needs a time zone and cannot be in the future")
    loc = c.location
    if loc is None:
        return None
    if not (-90 <= loc.lat <= 90 and -180 <= loc.lon <= 180):
        raise ValidationError("latitude or longitude out of range")
    if loc.heading_deg is not None and not 0 <= loc.heading_deg < 360:
        raise ValidationError("heading must be in [0, 360)")
    if loc.accuracy_m is not None and loc.accuracy_m < 0:
        raise ValidationError("accuracy cannot be negative")
    return {
        "lat": round(loc.lat, 6),
        "lon": round(loc.lon, 6),
        "heading_deg": loc.heading_deg,
        "accuracy_m": loc.accuracy_m,
    }


def request_hash(c: CaptureIn, url: str | None, sha: str | None) -> str:
    """Of what the person sent, not of what we derived: a retry has to hash the same."""
    body = {
        "client": c.client,
        "url": url,
        "title": c.title,
        "selection": c.selection,
        "note": c.note,
        "text": c.text,
        "tags": sorted(c.tags),
        "image": sha,
        "project": str(c.project_id) if c.project_id else None,
        "shot": str(c.shot_id) if c.shot_id else None,
        "missing": c.on_target_missing,
        "at": c.captured_at.isoformat() if c.captured_at else None,
        "where": None
        if c.location is None
        else [c.location.lat, c.location.lon, c.location.heading_deg, c.location.accuracy_m],
    }
    return hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()


@dataclass
class _Target:
    project: Project | None = None
    shot: Shot | None = None
    code: str | None = None


async def _resolve_target(
    session: AsyncSession, actor: Actor, project_id: uuid.UUID | None, shot_id: uuid.UUID | None
) -> _Target:
    """By id (a capture queued offline can arrive after the shots were reordered, ids do not
    move). A project the person does not see does not exist (ADR-038); a viewer is refused."""
    if project_id is None and shot_id is None:
        return _Target()
    shot: Shot | None = None
    code: str | None = None
    if shot_id is not None:
        row = (
            await session.execute(
                select(Shot, Part.order)
                .join(Part, Part.id == Shot.part_id)
                .where(Shot.id == shot_id, Shot.workspace_id == actor.workspace_id)
            )
        ).one_or_none()
        if row is None:
            raise NotFoundError("shot not found", shot=str(shot_id))
        shot, part_order = row
        code = f"{part_order}.{shot.order}"
        if project_id is not None and project_id != shot.project_id:
            raise ValidationError("the shot is not in that project")
        project_id = shot.project_id
    assert project_id is not None
    project = await get_project(session, actor, project_id, need=Role.EDITOR)
    return _Target(project, shot, code)


def _destination(target: _Target) -> dict:
    kind = "shot" if target.shot else "project" if target.project else "inbox"
    return {
        "kind": kind,
        "project_id": str(target.project.id) if target.project else None,
        "shot_id": str(target.shot.id) if target.shot else None,
    }


async def _find_existing(
    session: AsyncSession, actor: Actor, *, source: str | None, sha: str | None
) -> tuple[Reference, Asset] | None:
    """A reference the person already has for this link, these bytes, or these bytes from this link.
    Only ones they can see
    (ADR-038): a hit on a reference tagged for a project they cannot see would reveal it."""
    stmt = (
        select(Reference, Asset)
        .join(Asset, Asset.id == Reference.asset_id)
        # EDITOR: a hit is retagged, and only an editor may change a reference
        .where(access.project_filter(actor, Asset.project_id, Role.EDITOR, workspace_level=True))
    )
    for hidden in await access.hidden_project_tags(session, actor):
        stmt = stmt.where(~Reference.tags.contains([hidden]))
    if sha is None and source is None:
        return None
    if sha is not None:
        stmt = stmt.where(Asset.sha256 == sha, Asset.kind == AssetKind.REFERENCE)
    if source is not None:
        # with an image too, both must match: a site's generic preview image is the same bytes
        # on every page, and two pages are two references
        stmt = stmt.where(Reference.source == source)
    row = (await session.execute(stmt.order_by(Reference.created_at).limit(1))).first()
    return None if row is None else (row[0], row[1])


def _tags_for(c: CaptureIn, target: _Target, *, new: bool) -> list[str]:
    tags: list[str] = []
    if target.shot is not None and target.project is not None:
        tags += [f"shot:{target.code}", f"project:{target.project.slug}"]
    elif target.project is not None:
        tags.append(f"project:{target.project.slug}")
    elif new:
        tags.append(_INBOX)
    if new:
        tags += [f"via:{c.client}", *_clean_tags(c.tags)]
    return tags


def _note(c: CaptureIn) -> str | None:
    parts = [c.note.strip()] if c.note.strip() else []
    if c.selection.strip():
        parts.append("\n".join(f"> {line}" for line in c.selection.strip().splitlines()))
    text = "\n\n".join(parts)
    return text[: MAX_NOTE + MAX_SELECTION] or None


def _text_asset_body(c: CaptureIn, url: str | None) -> bytes:
    lines = [c.title.strip(), url or "", "", c.selection.strip() or c.text.strip()]
    return "\n".join(lines).strip().encode()


async def capture(session: AsyncSession, actor: Actor, storage: Store, c: CaptureIn) -> CaptureOut:
    actor.write()  # editors and the owner; a viewer or a client cannot send things in
    if c.client not in CLIENTS:
        raise ValidationError("unknown client", client=c.client)
    if c.on_target_missing not in ("fail", "inbox"):
        raise ValidationError("on_target_missing is fail or inbox")
    key = idempotency.check_key(c.idempotency_key)
    url = normalize_url(c.url) if c.url else None
    if len(c.title) > MAX_TITLE or len(c.selection) > MAX_SELECTION or len(c.note) > MAX_NOTE:
        raise ValidationError("title, selection or note too long")
    if len(c.text) > MAX_TEXT:
        raise ValidationError("text too long", max=MAX_TEXT)
    if c.image is None and url is None and not c.text.strip():
        raise ValidationError("nothing to capture: send a url, an image or a text")
    where = _check_where(c)
    mime: str | None = None
    sha: str | None = None
    if c.image is not None:
        if not c.image:
            raise ValidationError("empty file")
        if len(c.image) > MAX_IMAGE_BYTES:
            raise TooLargeError("image too large", max_bytes=MAX_IMAGE_BYTES)
        mime = sniff_image(c.image)
        sha = hashlib.sha256(c.image).hexdigest()
    _clean_tags(c.tags)  # fail before anything is reserved

    digest = request_hash(c, url, sha)
    if key is not None:
        held = await idempotency.claim(session, actor, key, digest)
        if held is not None:
            if held.request_hash != digest:
                raise ConflictError("this idempotency key was used with another payload")
            ref = await session.get(Reference, held.reference_id) if held.reference_id else None
            if ref is None:
                raise GoneError("the reference this capture made was deleted")
            asset = await session.get(Asset, ref.asset_id)
            assert asset is not None
            return CaptureOut(ref, asset, "replayed", held.destination or {"kind": "inbox"})

    rerouted = False
    try:
        target = await _resolve_target(session, actor, c.project_id, c.shot_id)
    except NotFoundError, ForbiddenError:
        if c.on_target_missing != "inbox":
            raise
        target, rerouted = _Target(), True

    # dedupe: the same image bytes, the same link, the same note
    probe_sha = sha
    probe_source = url
    if c.image is None and url is None:
        probe_sha = hashlib.sha256(_text_asset_body(c, None)).hexdigest()
    found = await _find_existing(session, actor, source=probe_source, sha=probe_sha)
    if found is not None:
        ref, asset = found
        extra = [t for t in _tags_for(c, target, new=False) if t not in (ref.tags or [])]
        if extra:
            ref.tags = [*(ref.tags or []), *extra]
        # a new quote or note on a page that was already saved is added, never dropped
        added = _note(c) if url is not None or c.image is not None else None
        if added and added not in (ref.note or ""):
            joined = f"{ref.note}\n\n{added}" if ref.note else added
            if len(joined) <= MAX_REFERENCE_NOTE:
                ref.note = joined
        await session.flush()
        outcome = "existing"
    else:
        if c.image is not None:
            asset = await media.store_asset(
                session,
                actor,
                storage,
                c.image,
                kind=AssetKind.REFERENCE,
                mime=mime or "",
                original_name=(c.image_name or "")[:300] or None,
            )
        else:
            asset = await media.store_asset(
                session,
                actor,
                storage,
                _text_asset_body(c, url),
                kind=AssetKind.REFERENCE,
                mime="text/plain",
                original_name="link.txt" if url else "note.txt",
            )
        asset.exif = {
            "capture": {
                "client": c.client,
                "captured_at": c.captured_at.isoformat() if c.captured_at else None,
                "location": where,
            }
        }
        title = c.title.strip() or (urlsplit(url).hostname if url else "") or c.text.strip()[:80]
        ref = await media.add_reference(
            session,
            actor,
            asset.id,
            title=(title or "Capture")[:MAX_TITLE],
            source=url,
            tags=_tags_for(c, target, new=True),
            # a note: the text IS the note (the asset only holds a copy); else the person's words
            note=c.text.strip() if url is None and c.image is None else _note(c),
        )
        outcome = "created"
    destination = _destination(target)

    if key is not None:
        receipt = await idempotency.receipt(session, actor, key)
        receipt.reference_id, receipt.outcome, receipt.destination = ref.id, outcome, destination
    # In a project the entry is the one «save a search result» leaves (the project's feed knows
    # it); in the inbox there is no project to tell, so it is only provenance.
    attached = target.project is not None
    action = "reference.attached" if attached else "reference.captured"
    where_ = f"{target.project.slug}/{ref.id}" if target.project is not None else str(ref.id)
    audit(session, actor, action, where_, client=c.client, outcome=outcome)
    if target.project is not None:
        await live.emit(session, target.project.id, live.REFERENCES, [ref.id], actor)
    await session.flush()
    return CaptureOut(ref, asset, outcome, destination, rerouted)


async def undo(session: AsyncSession, actor: Actor, reference_id: uuid.UUID) -> None:
    """Takes back a capture right after making it (the clipper's «Deshacer»): only a reference this
    very person CREATED with a capture (a receipt of theirs says so, so a capture token cannot
    remove anything else from the library), and only within `UNDO_WINDOW`. A capture that found
    an existing reference cannot be undone this way: that reference was there before."""
    actor.write()
    receipt = (
        await session.execute(
            select(CaptureReceipt)
            .where(
                CaptureReceipt.workspace_id == actor.workspace_id,
                CaptureReceipt.user_id == actor.user_id,
                CaptureReceipt.reference_id == reference_id,
                CaptureReceipt.outcome == "created",
            )
            .order_by(CaptureReceipt.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if receipt is None:
        raise NotFoundError("no capture of yours made this reference")
    if receipt.created_at < datetime.now(UTC) - UNDO_WINDOW:
        raise ConflictError("too late to undo this capture: remove it from the library")
    await media.remove_reference(session, actor, reference_id)


async def whoami(session: AsyncSession, actor: Actor) -> dict:
    """The name the clipper shows (its initials in the account button). Nothing else about the
    person: the capture token carries only its subject."""
    member = (
        await session.execute(select(Member).where(Member.user_id == actor.user_id))
    ).scalar_one_or_none()
    return {"name": (member.name or None) if member else None}


# ── Targets for the pickers ─────────────────────────────────────────────────


async def targets(session: AsyncSession, actor: Actor, project: uuid.UUID | None = None) -> dict:
    """Where this person may send a capture: the projects they are an editor of (the effective
    role, ADR-038; a viewer or a client gets none), and with `project` its shots, by id."""
    actor.write()
    if project is not None:
        found = await get_project(session, actor, project, need=Role.EDITOR)
        rows = (
            await session.execute(
                select(Part, Shot)
                .join(Shot, Shot.part_id == Part.id)
                .where(Part.project_id == found.id)
                .order_by(Part.order, Shot.order)
            )
        ).all()
        return {
            "inbox": True,
            "projects": [_project_out(found)],
            "shots": [
                {
                    "id": str(s.id),
                    "code": f"{p.order}.{s.order}",
                    "part": p.name,
                    "label": (s.what or "")[:120],
                }
                for p, s in rows
            ],
        }
    projects = (
        (
            await session.execute(
                select(Project)
                .where(
                    Project.workspace_id == actor.workspace_id,
                    access.project_filter(actor, Project.id, Role.EDITOR),
                )
                .order_by(Project.updated_at.desc())
                .limit(MAX_TARGETS)
            )
        )
        .scalars()
        .all()
    )
    return {"inbox": True, "projects": [_project_out(p) for p in projects], "shots": []}


def _project_out(p: Project) -> dict:
    return {"id": str(p.id), "slug": p.slug, "title": p.title, "kind": p.kind}
