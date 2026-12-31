# SPDX-License-Identifier: AGPL-3.0-or-later
"""Gear setup done directly: kits, papers, maintenance, import, deletes, the gear of a shot and the
review of proposed spec sheets (services.gear, services.gear_models).

`propose_gear` (server.py) stays: it leaves an assignment for the owner to accept. The tools here
write straight away, so they need the write scope like any other edit.
"""

from datetime import date
from typing import Any
import uuid

from pydantic_core import to_jsonable_python

from lightwake_domain import gear as rules
from lightwake_domain.schemas import (
    GearDocumentIn,
    GearFromCatalogIn,
    GearImportIn,
    GearItemPatch,
    GearKitIn,
    GearKitPatch,
    GearMaintenanceIn,
    GearModelReviewIn,
    ShotGearIn,
    ShotsGearIn,
    ShotsGearRemoveIn,
)
from lightwake_domain.services import gear as gear_svc
from lightwake_domain.services import gear_models as models_svc
from lightwake_domain.services import gear_photo as photo_svc
from lightwake_mcp.scopes import READ_ONLY, WRITES
from lightwake_mcp.tools import Ctx
from lightwake_mcp.tools._common import removed


def _iso(value: date | None) -> str | None:
    return value.isoformat() if value else None


def _document(d: Any) -> dict[str, Any]:
    return {
        "id": str(d.id),
        "kind": d.kind,
        "holder": d.holder,
        "number": d.number,
        "issuer": d.issuer,
        "valid_until": _iso(d.valid_until),
        "item_id": str(d.item_id) if d.item_id else None,
        "notes": d.notes,
        "state": rules.doc_state(d.valid_until, date.today()),
    }


def _maintenance(m: Any) -> dict[str, Any]:
    return {
        "id": str(m.id),
        "item_id": str(m.item_id),
        "kind": m.kind,
        "done_on": _iso(m.done_on),
        "firmware_version": m.firmware_version,
        "next_due_on": _iso(m.next_due_on),
        "note": m.note,
    }


def register(ctx: Ctx) -> None:
    mcp, scoped = ctx.mcp, ctx.scoped

    # ── Pieces ──────────────────────────────────────────────────────────────

    @mcp.tool(tags=WRITES)
    async def update_gear_item(item_id: uuid.UUID, patch: GearItemPatch) -> dict[str, Any]:
        """Change fields of one gear piece by id (only the fields sent). Never invent specs or
        serials. Idempotent. To create or upsert pieces use upsert_gear."""
        async with scoped() as (s, a):
            item = await gear_svc.update_item(s, a, item_id, patch)
            await s.refresh(item)
            return to_jsonable_python(gear_svc.item_out(item))

    @mcp.tool(tags=WRITES)
    async def create_gear_from_catalog(data: GearFromCatalogIn) -> list[dict[str, Any]]:
        """Create pieces from a built-in catalogue model (key from gear_catalog), with an optional
        name, serial and purchase date. `quantity` makes that many pieces. NOT idempotent: each
        call adds new pieces; use upsert_gear with an external_key to avoid duplicates."""
        async with scoped() as (s, a):
            out = []
            for item in await gear_svc.create_from_catalog(s, a, data):
                await s.refresh(item)
                out.append(gear_svc.item_out(item))
            return to_jsonable_python(out)

    @mcp.tool(tags=READ_ONLY)
    async def preview_gear_import(text: str) -> list[dict[str, Any]]:
        """Parse a pasted gear list (one piece per line) into proposed lines with category and
        name. Writes nothing; correct the lines and pass them to import_gear."""
        async with scoped() as (_, a):
            return to_jsonable_python(gear_svc.import_preview(a, text))

    @mcp.tool(tags=WRITES)
    async def import_gear(data: GearImportIn) -> list[dict[str, Any]]:
        """Create pieces from the (corrected) lines of preview_gear_import. NOT idempotent: each
        call adds the lines again."""
        async with scoped() as (s, a):
            out = []
            for item in await gear_svc.import_commit(s, a, data):
                await s.refresh(item)
                out.append(gear_svc.item_out(item))
            return to_jsonable_python(out)

    @mcp.tool(tags=WRITES)
    async def set_gear_photo_from_url(item_id: uuid.UUID, url: str) -> dict[str, Any]:
        """Set the photo of a gear piece from a link to an image (http or https). The platform
        downloads it itself (public addresses only), checks it really is a PNG, JPEG or WebP and
        keeps it as its own file; this call only queues that and returns the job. Check the
        piece afterwards (`photo_url` fills in once the job is done). Fails if the instance
        has downloads from links turned off."""
        async with scoped() as (s, a):
            job = await photo_svc.request_from_url(
                s, a, item_id, url, network_enabled=ctx.gear_photo_network_enabled
            )
            return to_jsonable_python(photo_svc.job_status(job))

    @mcp.tool(tags=WRITES)
    async def remove_gear_photo(item_id: uuid.UUID) -> dict[str, Any]:
        """Unlink the photo of a gear piece (the stored original is kept). Idempotent."""
        async with scoped() as (s, a):
            item = await gear_svc.remove_photo(s, a, item_id)
            await s.refresh(item)
            return to_jsonable_python(gear_svc.item_out(item))

    @mcp.tool(tags=WRITES)
    async def delete_gear_item(item_id: uuid.UUID) -> dict[str, Any]:
        """Delete a gear piece with its shot assignments, kit places, log and its own papers.
        Idempotent: a piece already gone answers deleted false. Irreversible."""
        async with scoped() as (s, a):
            return {"deleted": await removed(gear_svc.delete_item(s, a, item_id))}

    @mcp.tool(tags=WRITES)
    async def add_gear_maintenance(item_id: uuid.UUID, entry: GearMaintenanceIn) -> dict[str, Any]:
        """Log a service, firmware update or repair on a piece. A firmware entry moves the piece's
        firmware; next_due_on moves its next service; a repair never changes its status. Appends
        a log line each call (not idempotent)."""
        async with scoped() as (s, a):
            row = await gear_svc.add_maintenance(s, a, item_id, entry)
            await s.refresh(row)
            return _maintenance(row)

    # ── Kits ────────────────────────────────────────────────────────────────

    @mcp.tool(tags=READ_ONLY)
    async def list_gear_kits() -> list[dict[str, Any]]:
        """The workspace's kits (named sets of pieces) with their pieces."""
        async with scoped() as (s, a):
            return to_jsonable_python(await gear_svc.list_kits(s, a))

    @mcp.tool(tags=WRITES)
    async def create_gear_kit(kit: GearKitIn) -> dict[str, Any]:
        """Create a kit: name, description and the piece ids it holds. A kit name must be unique
        in the workspace: a second call with the same name is refused (conflict), not duplicated."""
        async with scoped() as (s, a):
            return to_jsonable_python(await gear_svc.create_kit(s, a, kit))

    @mcp.tool(tags=WRITES)
    async def update_gear_kit(kit_id: uuid.UUID, patch: GearKitPatch) -> dict[str, Any]:
        """Rename a kit, change its description or replace its piece ids (only what is sent).
        Idempotent."""
        async with scoped() as (s, a):
            return to_jsonable_python(await gear_svc.update_kit(s, a, kit_id, patch))

    @mcp.tool(tags=WRITES)
    async def delete_gear_kit(kit_id: uuid.UUID) -> dict[str, Any]:
        """Delete a kit. Shots keep the pieces already assigned (a kit only expands when
        assigned). Idempotent: a kit already gone answers deleted false."""
        async with scoped() as (s, a):
            return {"deleted": await removed(gear_svc.delete_kit(s, a, kit_id))}

    # ── Papers ──────────────────────────────────────────────────────────────

    @mcp.tool(tags=READ_ONLY)
    async def list_gear_documents() -> list[dict[str, Any]]:
        """The papers on file (operator registration, insurance, certificates...) with their
        validity state today."""
        async with scoped() as (s, a):
            return to_jsonable_python(await gear_svc.list_documents(s, a))

    @mcp.tool(tags=WRITES)
    async def create_gear_document(document: GearDocumentIn) -> dict[str, Any]:
        """Record a paper: kind, holder, number, issuer, valid_until and the piece it covers
        (none = the whole operation). Never invent numbers or dates. Each call adds a paper."""
        async with scoped() as (s, a):
            doc = await gear_svc.create_document(s, a, document)
            await s.refresh(doc)
            return _document(doc)

    @mcp.tool(tags=WRITES)
    async def update_gear_document(doc_id: uuid.UUID, document: GearDocumentIn) -> dict[str, Any]:
        """Replace the fields of a paper (send them all). Idempotent."""
        async with scoped() as (s, a):
            doc = await gear_svc.update_document(s, a, doc_id, document)
            await s.refresh(doc)
            return _document(doc)

    @mcp.tool(tags=WRITES)
    async def delete_gear_document(doc_id: uuid.UUID) -> dict[str, Any]:
        """Delete a paper. Idempotent: one already gone answers deleted false."""
        async with scoped() as (s, a):
            return {"deleted": await removed(gear_svc.delete_document(s, a, doc_id))}

    # ── The gear of a shot ──────────────────────────────────────────────────

    @mcp.tool(tags=READ_ONLY)
    async def shot_gear(project: str, code: str) -> list[dict[str, Any]]:
        """The pieces assigned to one shot, in order."""
        async with scoped() as (s, a):
            return to_jsonable_python(await gear_svc.shot_gear(s, a, project, code))

    @mcp.tool(tags=WRITES)
    async def set_shot_gear(project: str, code: str, gear: ShotGearIn) -> list[dict[str, Any]]:
        """REPLACE the gear of a shot with these piece ids (list order is kept). Assigns at once,
        without a proposal. Idempotent."""
        async with scoped() as (s, a):
            return to_jsonable_python(await gear_svc.set_shot_gear(s, a, project, code, gear))

    @mcp.tool(tags=WRITES)
    async def add_gear_to_shot(
        project: str, code: str, items: list[str] | None = None, kit: str | None = None
    ) -> list[dict[str, Any]]:
        """ADD to the gear of a shot: pieces by id or exact name and/or a kit by id or name. Pieces
        the shot already has are skipped, so repeating it adds nothing. Assigns at once; an unknown
        name or kit fails the whole call."""
        async with scoped() as (s, a):
            return to_jsonable_python(
                await gear_svc.add_to_shot(s, a, project, code, items or [], kit)
            )

    @mcp.tool(tags=WRITES)
    async def add_gear_to_shots(project: str, gear: ShotsGearIn) -> dict[str, Any]:
        """ADD pieces (by id) to MANY shots in one all-or-nothing call. Shots keep what they have,
        so repeating it adds nothing. Answers `added` per shot: only what this call added, which
        is what remove_gear_from_shots takes to undo it."""
        async with scoped() as (s, a):
            return await gear_svc.add_gear_to_shots(s, a, project, gear)

    @mcp.tool(tags=WRITES)
    async def remove_gear_from_shots(project: str, gear: ShotsGearRemoveIn) -> dict[str, Any]:
        """Take exactly the listed pieces off each listed shot, all or nothing. Pieces a shot does
        not have are skipped. Pass the `added` of add_gear_to_shots as `items` to undo it."""
        async with scoped() as (s, a):
            return await gear_svc.remove_gear_from_shots(s, a, project, gear)

    # ── Spec sheets ─────────────────────────────────────────────────────────

    @mcp.tool(tags=WRITES)
    async def review_gear_model(
        model_id: uuid.UUID, review: GearModelReviewIn | None = None
    ) -> dict[str, Any]:
        """Accept a PROPOSED spec sheet, with optional corrections (`fields`: null drops a field)
        and brand/model fixes. A regulatory field (weight, MTOM, class) without an official source
        is refused unless `accept_unofficial_regulatory` is true: leave it false and set it only
        when the owner explicitly said so. Review a sheet only when the owner asked you to: by default
        the owner accepts proposals in the app. Only a proposed sheet can be reviewed."""
        async with scoped() as (s, a):
            model = await models_svc.review(s, a, model_id, review or GearModelReviewIn())
            await s.refresh(model)
            return to_jsonable_python(models_svc.model_out(model))

    @mcp.tool(tags=WRITES)
    async def reject_gear_model(model_id: uuid.UUID) -> dict[str, Any]:
        """Reject a proposed spec sheet (it stays on file as rejected)."""
        async with scoped() as (s, a):
            model = await models_svc.reject(s, a, model_id)
            await s.refresh(model)
            return to_jsonable_python(models_svc.model_out(model))
