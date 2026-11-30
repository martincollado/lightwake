# SPDX-License-Identifier: AGPL-3.0-or-later
"""The reference library, the visual reference search and the private cinematography notes
(services.media, references, cine_notes).

The search and the saves use the same domain service as the web app (ADR-026): remote providers
(Wikimedia, Pexels, Unsplash) work when the instance has `REFERENCES_NETWORK_ENABLED`
on; Pexels and Unsplash also need the workspace's own key. With the switch off they answer
`offline` and nothing leaves the instance. The workspace's own library (`provider: library`)
always searches.
"""

from typing import Annotated, Any
import uuid

from fastmcp.exceptions import ToolError
from pydantic import BaseModel, Field
from pydantic_core import to_jsonable_python

from lightwake_domain import references as references_svc
from lightwake_domain.references import instagram_service as ig_svc
from lightwake_domain.references import licences
from lightwake_domain.services import cine_notes as notes_svc
from lightwake_domain.services import media as media_svc
from lightwake_mcp.scopes import READ_ONLY, WRITES
from lightwake_mcp.tools import Ctx
from lightwake_mcp.tools._common import removed

LIBRARY = "library"


class InstagramItem(BaseModel):
    url: Annotated[str, Field(max_length=2000)]
    author: Annotated[str | None, Field(max_length=100)] = None
    notes: Annotated[str | None, Field(max_length=ig_svc.MAX_NOTES)] = None
    collections: Annotated[list[Annotated[str, Field(max_length=200)]], Field(max_length=20)] = []


def _reference(r: Any) -> dict[str, Any]:
    return {
        "id": str(r.id),
        "asset": str(r.asset_id),
        "title": r.title,
        "source": r.source,
        "tags": r.tags,
        "note": r.note,
        "instagram": ig_svc.describe(r),
    }


def _result(r: Any) -> dict[str, Any]:
    return {
        "provider": r.provider,
        "id": r.id,
        "title": r.title,
        "width": r.width,
        "height": r.height,
        "thumb_url": r.thumb_url,
        "preview_url": r.preview_url,
        "author": r.author,
        "author_url": r.author_url,
        "license": {"code": r.license.code, "name": r.license.name, "url": r.license.url},
        # The web warns on these (non-commercial, no derivatives); references are never published.
        "restricted": r.license.code in licences.RESTRICTED,
        "color": r.color,
        "source_url": r.source_url,
        "attribution": r.attribution,
        "store_policy": r.store_policy,
        "asset_id": str(r.asset_id) if r.asset_id else None,
        "tags": r.tags,
    }


def register(ctx: Ctx) -> None:
    mcp, scoped = ctx.mcp, ctx.scoped

    @mcp.tool(tags=READ_ONLY)
    async def list_references(tag: str | None = None) -> list[dict[str, Any]]:
        """The workspace's visual reference library, newest first; `tag` narrows it (a tag such as
        'shot:1.1' or 'project:<slug>' shows what was linked to a shot or project)."""
        async with scoped() as (s, a):
            rows = await media_svc.list_references(s, a, tag)
            ig = await ig_svc.describe_many(s, rows)
            return [{**_reference(r), "instagram": ig.get(r.id)} for r in rows]

    @mcp.tool(tags=WRITES)
    async def add_reference(
        asset_id: uuid.UUID,
        title: str = "",
        source: str | None = None,
        tags: list[str] | None = None,
        note: str | None = None,
    ) -> dict[str, Any]:
        """Add an already-registered asset (see register_asset) to the reference library, with
        title, source URL, tags and a note (credit and licence go in the note). Each call adds a
        new reference (not idempotent); link or tag an existing one with tag_reference. To keep a
        result found by search_references use save_reference_result instead (it downloads the
        image and records licence and attribution)."""
        async with scoped() as (s, a):
            return _reference(
                await media_svc.add_reference(
                    s, a, asset_id, title=title, source=source, tags=tags, note=note
                )
            )

    @mcp.tool(tags=WRITES)
    async def tag_reference(
        reference_id: uuid.UUID,
        tags: list[str] | None = None,
        shot: str | None = None,
        project: str | None = None,
    ) -> dict[str, Any]:
        """Tag a library reference and/or link it to a shot: `shot` ('1.1') adds the tag
        'shot:1.1' and, with `project`, 'project:<slug>' (the shot must exist). Tags are added,
        never removed, and repeating a call adds nothing."""
        async with scoped() as (s, a):
            if ctx.storage is None:
                raise ToolError("storage_unavailable: this server has no storage configured")
            out = await references_svc.save_result(
                s,
                a,
                ctx.storage,
                ctx.transport,
                provider=LIBRARY,
                result_id=str(reference_id),
                shot=shot,
                project=project,
                tags=tags,
            )
            return {"reference": _reference(out.reference), "stored": out.stored}

    @mcp.tool(tags=WRITES)
    async def reference_providers() -> list[dict[str, Any]]:
        """The reference search providers and their status: `library` (the workspace's own
        references, always ok), `wikimedia` (no key), `pexels` and `unsplash`
        (need the workspace's key, set in the web app's settings). Status is `ok`, `needs_key`
        (no key stored for that provider), `offline` (the instance has the reference network
        switched off: nothing remote can be searched or saved) or `blocked` (the provider's
        anti-bot wall rejected this server in the last ~10 minutes, as some providers do from some
        datacenters: try another provider). Check it before searching a remote provider."""
        async with scoped() as (s, a):
            rows = await references_svc.providers_status(
                s, a, network_enabled=ctx.references_network_enabled
            )
            return [
                {"provider": r.provider, "needs_key": r.needs_key, "status": r.status} for r in rows
            ]

    @mcp.tool(tags=WRITES)
    async def search_references(
        q: Annotated[str, Field(max_length=200)] = "",
        provider: str = LIBRARY,
        page: Annotated[int, Field(ge=1, le=50)] = 1,
        orientation: str | None = None,
        color: str | None = None,
    ) -> dict[str, Any]:
        """Search visual references (shots, light, places, palettes). `provider` is `library`
        (default: the workspace's own references, by title, note and tag), `wikimedia`,
        `pexels` or `unsplash` (see reference_providers for which work here; a
        remote search needs a non-empty `q`). Remote providers answer status `offline` when the
        instance has the network switched off, status `blocked` (empty items, not an error) when
        the provider's anti-bot wall rejects this server (use another provider; saving from it
        fails with `provider_blocked`), and fail with `validation_error` when a keyed
        provider has no stored key; a provider 429 comes back as `rate_limited` (do not retry
        at once). `orientation` (landscape, portrait, square) and `color` narrow the remote
        search where the provider supports them (`ignored_filters` lists what it ignored).
        Each item carries its licence (`license.code`, `restricted` true for non-commercial or
        no-derivatives licences: references are never published, but tell the user), author and
        `attribution`. Nothing is saved: to keep a result call save_reference_result with its
        `provider` and `id`. `page` is 1-based; `has_more` says whether another page exists."""
        async with scoped() as (s, a):
            result = await references_svc.search(
                s,
                a,
                ctx.transport,
                provider=provider,
                q=q,
                page=page,
                orientation=orientation,
                color=color,
                secrets_key=ctx.secrets_key,
                network_enabled=ctx.references_network_enabled,
                user_agent=ctx.references_user_agent,
            )
            return {
                "provider": result.provider,
                "status": result.status,
                "page": result.page,
                "has_more": result.has_more,
                "total": result.total,
                "ignored_filters": result.ignored_filters,
                "items": [_result(i) for i in result.items],
            }

    @mcp.tool(tags=WRITES)
    async def save_reference_result(
        provider: str,
        id: str,
        shot: str | None = None,
        project: str | None = None,
        tags: list[str] | None = None,
    ) -> dict[str, Any]:
        """Save a search result (the `provider` and `id` of an item from search_references) to
        the workspace's reference library, exactly as the web app's Save does: the image is
        downloaded and stored with its licence (Wikimedia, Pexels) or kept as a link
        to the provider (Unsplash, `stored` 'link'); the title, source page and attribution are
        kept, and the provider name is added as a tag. `shot` ('1.1') also tags it
        'shot:1.1' and, with `project`, 'project:<slug>' (the shot must exist). Saving a result
        already in the library adds the tags and returns it with `created` false (`stored`
        'existing'), so repeating the call is safe. The result is re-fetched from the provider by
        id: never pass a URL. Needs the remote provider to be `ok` (see reference_providers); a blocked one fails with
        `provider_blocked`.
        For `library` provider this only tags an existing reference (same as tag_reference)."""
        async with scoped() as (s, a):
            if ctx.storage is None:
                raise ToolError("storage_unavailable: this server has no storage configured")
            out = await references_svc.save_result(
                s,
                a,
                ctx.storage,
                ctx.transport,
                provider=provider,
                result_id=id,
                shot=shot,
                project=project,
                tags=tags,
                secrets_key=ctx.secrets_key,
                network_enabled=ctx.references_network_enabled,
                user_agent=ctx.references_user_agent,
            )
            return {
                "reference": _reference(out.reference),
                "asset": str(out.asset.id),
                "license": out.asset.license,
                "stored": out.stored,
                "created": out.created,
            }

    @mcp.tool(tags=WRITES)
    async def save_instagram_references(
        items: Annotated[list[InstagramItem], Field(max_length=ig_svc.MAX_BATCH)],
        shot: str | None = None,
        project: str | None = None,
        tags: list[str] | None = None,
    ) -> dict[str, Any]:
        """Keep Instagram posts, reels or IGTV videos as references: a batch, idempotent by the
        normalised link (a post already in the library only gets the new tags and notes, nothing is
        duplicated). Each item is `{url, author?, notes?, collections?}`; `author` is the handle
        (also read from `instagram.com/<handle>/p/...`), `collections` become `collection:<name>`
        tags. `shot` ('1.1') and `project` add the usual `shot:`/`project:` tags to all of them.
        The link is only stored: nothing is fetched from Instagram and no media is copied. An
        invalid link comes back in `invalid` (with its code) and does not stop the others."""
        async with scoped() as (s, a):
            entries = [
                ig_svc.Entry(url=i.url, author=i.author, notes=i.notes, collections=i.collections)
                for i in items
            ]
            rows, invalid = await ig_svc.save_many(
                s, a, entries, shot=shot, project=project, tags=tags
            )
            return {
                "references": [{**_reference(r.reference), "created": r.created} for r in rows],
                "created": sum(1 for r in rows if r.created),
                "existing": sum(1 for r in rows if not r.created),
                "invalid": [{"url": u, "code": c} for u, c in invalid],
            }

    @mcp.tool(tags=WRITES)
    async def import_instagram_export(
        saved_posts_json: str | None = None,
        saved_collections_json: str | None = None,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        """One-time import of the person's Instagram saved posts from the JSON files of «Download
        your information»: pass the text of `saved_posts.json` and/or `saved_collections.json`
        (the contents, not paths; zips go through the web upload). One reference per saved post,
        each collection a `collection:<name>` tag. Idempotent: repeating it adds nothing twice.
        `dry_run` only counts what would be created."""
        uploads: list[tuple[str, bytes]] = []
        if saved_posts_json:
            uploads.append(("saved_posts.json", saved_posts_json.encode()))
        if saved_collections_json:
            uploads.append(("saved_collections.json", saved_collections_json.encode()))
        if not uploads:
            raise ToolError("validation_error: send saved_posts_json and/or saved_collections_json")
        async with scoped() as (s, a):
            r = await ig_svc.import_export(s, a, uploads, dry_run=dry_run)
            return {
                "total": r.total,
                "created": r.created,
                "existing": r.existing,
                "skipped": r.skipped,
                "collections": r.collections,
                "dry_run": r.dry_run,
            }

    # ── Private cinematography notes: only their author sees them ──────────

    @mcp.tool(tags=READ_ONLY)
    async def list_cine_notes() -> list[dict[str, Any]]:
        """YOUR private cinematography notes (director's notes, camera settings, lessons). Only
        their author reads them: the shared instance key belongs to no one and sees none."""
        async with scoped() as (s, a):
            return to_jsonable_python(await notes_svc.list_notes(s, a))

    @mcp.tool(tags=READ_ONLY)
    async def get_cine_note(note_id: uuid.UUID) -> dict[str, Any]:
        """One of your private notes, with its body."""
        async with scoped() as (s, a):
            return to_jsonable_python(await notes_svc.get_note(s, a, note_id))

    @mcp.tool(tags=WRITES)
    async def create_cine_note(
        title: Annotated[str, Field(min_length=1, max_length=notes_svc.MAX_TITLE)],
        body: Annotated[str, Field(min_length=1, max_length=notes_svc.MAX_BODY)],
        language: Annotated[str, Field(pattern="^(es|en)$")] = "es",
        topics: Annotated[list[str] | None, Field(max_length=notes_svc.MAX_TOPICS)] = None,
    ) -> dict[str, Any]:
        """Save a private note (searchable with cine_search for you only; it is indexed by the
        worker). Each call adds a note (not idempotent): to change one use update_cine_note."""
        async with scoped() as (s, a):
            return to_jsonable_python(
                await notes_svc.create_note(
                    s, a, notes_svc.NoteIn(title, body, language, topics or [])
                )
            )

    @mcp.tool(tags=WRITES)
    async def update_cine_note(
        note_id: uuid.UUID,
        title: Annotated[str, Field(min_length=1, max_length=notes_svc.MAX_TITLE)],
        body: Annotated[str, Field(min_length=1, max_length=notes_svc.MAX_BODY)],
        language: Annotated[str, Field(pattern="^(es|en)$")] = "es",
        topics: Annotated[list[str] | None, Field(max_length=notes_svc.MAX_TOPICS)] = None,
    ) -> dict[str, Any]:
        """Replace one of your private notes (send title and body whole). Idempotent."""
        async with scoped() as (s, a):
            return to_jsonable_python(
                await notes_svc.update_note(
                    s, a, note_id, notes_svc.NoteIn(title, body, language, topics or [])
                )
            )

    @mcp.tool(tags=WRITES)
    async def delete_cine_note(note_id: uuid.UUID) -> dict[str, Any]:
        """Delete one of your private notes. Idempotent: one already gone answers deleted false."""
        async with scoped() as (s, a):
            return {"deleted": await removed(notes_svc.delete_note(s, a, note_id))}
