# SPDX-License-Identifier: AGPL-3.0-or-later
"""Instagram links in the reference library, and the one-time import of the saved posts (#10).

A reference needs an asset, so an Instagram reference carries a small `text/plain` asset stored as
an external link (`storage=external`, `key=<normalised url>`, nothing in object storage), the same
shape the capture contract uses for a page without an image. If the person attaches a screenshot,
the screenshot is the reference's asset instead (a stable image for the offline guide and the
canvas). The reference itself is the usual row: `source` is the normalised URL (the idempotency
key), tags are `instagram`, `author:<handle>` and `collection:<name>`, `note` is the person's notes.
No Instagram API, no key, no scraping and no media download: nothing here touches the network.
"""

from dataclasses import dataclass, field
import uuid

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_domain.auth import Actor
from lightwake_domain.enums import AssetKind, Role, Storage
from lightwake_domain.errors import NotFoundError, ValidationError
from lightwake_domain.persistence.models import Asset, Reference
from lightwake_domain.references import instagram as ig
from lightwake_domain.references.service import _add_tags, _announce, _clean_tags, _shot_tags
from lightwake_domain.services import access, media
from lightwake_domain.services.common import audit
from lightwake_domain.storage import Storage as Store

LINK_MIME = "text/plain"
MAX_NOTES = 5000
MAX_BATCH = 200
_CHUNK = 400


@dataclass
class Entry:
    """One link to keep. `tags` are extra tags (already clean or not: they are cleaned here)."""

    url: str
    author: str | None = None
    notes: str | None = None
    tags: list[str] = field(default_factory=list)
    collections: list[str] = field(default_factory=list)


@dataclass
class Saved:
    reference: Reference
    asset: Asset
    link: ig.InstagramLink
    created: bool


@dataclass
class ImportReport:
    total: int = 0  # distinct posts in the export
    created: int = 0
    existing: int = 0  # already in the library: only tags (collections) were added
    skipped: int = 0  # entries without a usable post link
    collections: list[str] = field(default_factory=list)
    files: list[str] = field(default_factory=list)
    dry_run: bool = False
    # a few examples of what was skipped or invalid, for the screen (never the whole file)
    problems: list[str] = field(default_factory=list)


def describe(ref: Reference) -> dict[str, object] | None:
    """The Instagram view of a reference (shortcode, kind, author, collections), or None."""
    if ig.TAG not in (ref.tags or []) or not ref.source:
        return None
    try:
        link = ig.parse_url(ref.source)
    except ValidationError:
        return None
    tags = list(ref.tags or [])
    return {
        "url": link.url,
        "shortcode": link.shortcode,
        "kind": link.kind,
        "author": next(
            (t[len(ig.AUTHOR_PREFIX) :] for t in tags if t.startswith(ig.AUTHOR_PREFIX)), None
        ),
        "collections": [
            t[len(ig.COLLECTION_PREFIX) :] for t in tags if t.startswith(ig.COLLECTION_PREFIX)
        ],
    }


async def describe_many(
    session: AsyncSession, refs: list[Reference]
) -> dict[uuid.UUID, dict[str, object]]:
    """`describe` plus `has_screenshot` for the Instagram references among `refs`, by id (the
    library list uses it: a card without a picture is drawn from the link, not from an image)."""
    found = {r.id: d for r in refs if (d := describe(r)) is not None}
    if not found:
        return {}
    wanted = {r.asset_id for r in refs if r.id in found}
    mimes = dict(
        (await session.execute(select(Asset.id, Asset.mime).where(Asset.id.in_(wanted)))).all()
    )
    return {
        r.id: {**found[r.id], "has_screenshot": mimes.get(r.asset_id) != LINK_MIME}
        for r in refs
        if r.id in found
    }


async def _lock(session: AsyncSession, actor: Actor) -> None:
    """One writer at a time per workspace, so two saves of the same link cannot both insert."""
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
        {"k": f"instagram-references:{actor.workspace_id}"},
    )


async def _existing(
    session: AsyncSession, actor: Actor, links: list[ig.InstagramLink]
) -> dict[str, tuple[Reference, Asset]]:
    """Library rows already holding any spelling of these posts, by shortcode. Only what the
    person can see counts (a reference tagged for a project they cannot see is not revealed)."""
    out: dict[str, tuple[Reference, Asset]] = {}
    by_url = {u: link.shortcode for link in links for u in link.variants}
    urls = list(by_url)
    hidden = await access.hidden_project_tags(session, actor)
    for i in range(0, len(urls), _CHUNK):
        stmt = (
            select(Reference, Asset)
            .join(Asset, Asset.id == Reference.asset_id)
            .where(Reference.source.in_(urls[i : i + _CHUNK]))
            .where(access.project_filter(actor, Asset.project_id, workspace_level=True))
            .order_by(Reference.created_at)
        )
        for h in hidden:
            stmt = stmt.where(~Reference.tags.contains([h]))
        for ref, asset in (await session.execute(stmt)).all():
            out.setdefault(by_url[ref.source or ""], (ref, asset))
    return out


def _tags_for(
    link: ig.InstagramLink, author: str | None, entry: Entry, extra: list[str]
) -> list[str]:
    tags = [ig.TAG]
    if author:
        tags.append(f"{ig.AUTHOR_PREFIX}{author}")
    tags += [t for c in entry.collections if (t := ig.collection_tag(c))]
    tags += _clean_tags(entry.tags) + extra
    return list(dict.fromkeys(tags))


def _check_notes(notes: str | None) -> str | None:
    clean = (notes or "").strip() or None
    if clean and len(clean) > MAX_NOTES:
        raise ValidationError("notes too long", max_chars=MAX_NOTES)
    return clean


async def _upsert(
    session: AsyncSession, actor: Actor, entries: list[Entry], extra: list[str]
) -> tuple[list[Saved], list[tuple[str, str]]]:
    """Creates or tags one reference per distinct post. Returns the saved rows (in input order,
    repeated links collapsed) and the (url, code) of the entries that were not valid links."""
    parsed: list[tuple[Entry, ig.InstagramLink]] = []
    invalid: list[tuple[str, str]] = []
    for entry in entries:
        try:
            parsed.append((entry, ig.parse_url(entry.url)))
        except ig.InvalidInstagramUrlError as exc:
            invalid.append((entry.url[:200], exc.code))
    await _lock(session, actor)
    found = await _existing(session, actor, [link for _, link in parsed])
    saved: dict[str, Saved] = {}
    for entry, link in parsed:
        author = ig.clean_handle(entry.author) or link.author
        notes = _check_notes(entry.notes)
        tags = _tags_for(link, author, entry, extra)
        prior = saved.get(link.shortcode)
        if prior is not None:  # the same post twice in one call
            _add_tags(prior.reference, tags)
            if notes and not prior.reference.note:
                prior.reference.note = notes
            continue
        hit = found.get(link.shortcode)
        if hit is not None:
            ref, asset = hit
            _add_tags(ref, tags)
            if notes and not ref.note:
                ref.note = notes
            saved[link.shortcode] = Saved(ref, asset, link, False)
            continue
        asset = Asset(
            workspace_id=actor.workspace_id,
            kind=AssetKind.REFERENCE,
            storage=Storage.EXTERNAL,
            key=link.url,
            mime=LINK_MIME,
            origin="uploaded",
            original_name=ig.default_title(link, author)[:300],
        )
        session.add(asset)
        await session.flush()
        ref = Reference(
            workspace_id=actor.workspace_id,
            asset_id=asset.id,
            title=ig.default_title(link, author),
            source=link.url,
            tags=tags,
            note=notes,
        )
        session.add(ref)
        saved[link.shortcode] = Saved(ref, asset, link, True)
    await session.flush()
    return list(saved.values()), invalid


async def save_link(
    session: AsyncSession,
    actor: Actor,
    storage: Store | None,
    *,
    url: str,
    author: str | None = None,
    notes: str | None = None,
    title: str | None = None,
    shot: str | None = None,
    project: str | None = None,
    tags: list[str] | None = None,
    image: bytes | None = None,
    image_mime: str | None = None,
) -> Saved:
    """Keeps an Instagram post, reel or IGTV link as a reference (library; `shot`/`project` add
    the usual `shot:`/`project:` tags). Saving a link already there adds the tags and returns it
    with `created` false. A screenshot (`image`) becomes the reference's picture."""
    actor.write()
    link = ig.parse_url(url)  # fail before anything is stored
    if image is not None:
        if storage is None:
            raise ValidationError("this server has no storage configured")
        if normalize_image_mime(image_mime) is None:
            raise ValidationError("the screenshot must be a PNG, JPEG or WebP image")
    extra = await _shot_tags(session, actor, shot, project)
    rows, _ = await _upsert(session, actor, [Entry(url, author, notes, tags or [])], extra)
    out = rows[0]
    if title and title.strip() and out.created:
        out.reference.title = title.strip()[:300]
    if image is not None and storage is not None:
        await _put_image(session, actor, storage, out, image, image_mime)
    audit(
        session,
        actor,
        "reference.saved" if out.created else "reference.tagged",
        str(out.reference.id),
        provider=ig.SOURCE,
        stored="link",
    )
    await _announce(session, actor, project, out.reference)
    return Saved(out.reference, out.asset, link, out.created)


def normalize_image_mime(mime: str | None) -> str | None:
    clean = (mime or "").split(";", 1)[0].strip().lower()
    return clean if clean in media.IMAGE_MIMES else None


async def _put_image(
    session: AsyncSession,
    actor: Actor,
    storage: Store,
    saved: Saved,
    data: bytes,
    mime: str | None,
) -> None:
    clean = normalize_image_mime(mime)
    if clean is None:
        raise ValidationError("the screenshot must be a PNG, JPEG or WebP image")
    asset = await media.store_asset(
        session,
        actor,
        storage,
        data,
        kind=AssetKind.REFERENCE,
        mime=clean,
        original_name=saved.reference.title[:300] or None,
    )
    old = saved.asset
    saved.reference.asset_id = asset.id
    saved.asset = asset
    await session.flush()
    if old.storage == Storage.EXTERNAL and old.mime == LINK_MIME:
        await session.delete(old)  # the placeholder was this reference's own
        await session.flush()


async def set_screenshot(
    session: AsyncSession,
    actor: Actor,
    storage: Store,
    reference_id: uuid.UUID,
    data: bytes,
    mime: str | None,
) -> Saved:
    """Attaches a stable image to an Instagram reference already in the library (replacing a
    previous screenshot is allowed: the old file stays in storage)."""
    actor.write()
    ref = await session.get(Reference, reference_id)
    visible = {r.id for r in await media.list_references(session, actor)} if ref else set()
    if ref is None or ref.id not in visible or describe(ref) is None:
        raise NotFoundError("instagram reference not found")
    asset = await session.get(Asset, ref.asset_id)
    assert asset is not None
    await access.require_row(session, actor, asset.project_id, Role.EDITOR, what="asset")
    out = Saved(ref, asset, ig.parse_url(ref.source or ""), False)
    await _put_image(session, actor, storage, out, data, mime)
    audit(session, actor, "reference.image_attached", str(ref.id), provider=ig.SOURCE)
    return out


async def save_many(
    session: AsyncSession,
    actor: Actor,
    entries: list[Entry],
    *,
    shot: str | None = None,
    project: str | None = None,
    tags: list[str] | None = None,
) -> tuple[list[Saved], list[tuple[str, str]]]:
    """Batch, idempotent save (the MCP's). One entry per distinct post; invalid links are
    returned (url, code), never raised, so one bad link does not lose the rest."""
    actor.write()
    if len(entries) > MAX_BATCH:
        raise ValidationError("too many links in one call", max_items=MAX_BATCH)
    extra = _clean_tags(tags or []) + await _shot_tags(session, actor, shot, project)
    rows, invalid = await _upsert(session, actor, entries, extra)
    for row in rows:
        audit(
            session,
            actor,
            "reference.saved" if row.created else "reference.tagged",
            str(row.reference.id),
            provider=ig.SOURCE,
            stored="link",
        )
        await _announce(session, actor, project, row.reference)
    return rows, invalid


async def import_export(
    session: AsyncSession,
    actor: Actor,
    uploads: list[tuple[str, bytes]],
    *,
    dry_run: bool = False,
) -> ImportReport:
    """The one-time import of Instagram's `saved_posts.json` / `saved_collections.json` (loose, or
    a zip with them): one reference per saved post, its collections as `collection:<name>` tags.
    Idempotent: a post already in the library only gets the tags it lacks. `dry_run` counts
    without writing."""
    actor.write()
    parsed = ig.parse_export(ig.read_files(uploads))
    report = ImportReport(
        total=len(parsed.items),
        skipped=parsed.skipped,
        files=parsed.files,
        dry_run=dry_run,
        collections=sorted({c for it in parsed.items for c in it.collections}, key=str.lower),
    )
    if parsed.skipped:
        report.problems.append("entries_without_post_link")
    if dry_run:
        await _lock(session, actor)
        known = await _existing(session, actor, [it.link for it in parsed.items])
        report.existing = len(known)
        report.created = report.total - report.existing
        return report
    entries = [Entry(it.link.url, it.author, None, [], it.collections) for it in parsed.items]
    rows: list[Saved] = []
    for i in range(0, len(entries), 500):
        part, _ = await _upsert(session, actor, entries[i : i + 500], [])
        rows += part
    report.created = sum(1 for r in rows if r.created)
    report.existing = len(rows) - report.created
    audit(
        session,
        actor,
        "reference.imported",
        None,
        provider=ig.SOURCE,
        created=report.created,
        existing=report.existing,
        skipped=report.skipped,
    )
    return report
