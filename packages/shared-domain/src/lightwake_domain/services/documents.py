# SPDX-License-Identifier: AGPL-3.0-or-later
"""One project document by id: what the notes of the texts page write.

The batch `projects.upsert_documents` (PUT, MCP, snapshot restore, import) finds a document by
(kind, title), so these writes never make two documents share that pair: a create or a rename to a
used title is a `conflict`, not a silent overwrite. `voice_direction` belongs to the studio
(`studio.set_vision`) and is not created, edited or deleted by id.
"""

from typing import Any
import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_domain import live
from lightwake_domain.auth import Actor
from lightwake_domain.enums import DocumentKind, Role
from lightwake_domain.errors import ConflictError, NotFoundError, ValidationError
from lightwake_domain.persistence.models import Document, Project
from lightwake_domain.schemas import GUARD_KEYS, DocumentCreate, DocumentPatch
from lightwake_domain.services import deletes, snapshots
from lightwake_domain.services.common import audit, get_project
from lightwake_domain.services.concurrency import require_fresh, row_json


async def _editable_project(session: AsyncSession, actor: Actor, ref: str) -> Project:
    actor.write()
    return await get_project(session, actor, ref, need=Role.EDITOR)


async def _row(session: AsyncSession, project: Project, document_id: uuid.UUID) -> Document:
    doc = (
        await session.execute(
            select(Document).where(Document.id == document_id, Document.project_id == project.id)
        )
    ).scalar_one_or_none()
    if doc is None:
        raise NotFoundError("document not found")
    return doc


def _refuse_studio_kind(kind: str) -> None:
    if kind == DocumentKind.VOICE_DIRECTION:
        raise ValidationError("the voice direction is edited in the studio", kind=kind)


async def _require_free_title(
    session: AsyncSession,
    project: Project,
    kind: str,
    title: str,
    *,
    except_id: uuid.UUID | None = None,
) -> None:
    # The project row is the lock: two creates of the same title cannot both pass.
    await session.execute(select(Project.id).where(Project.id == project.id).with_for_update())
    stmt = select(Document.id).where(
        Document.project_id == project.id, Document.kind == kind, Document.title == title
    )
    if except_id is not None:
        stmt = stmt.where(Document.id != except_id)
    if (await session.execute(stmt)).first() is not None:
        raise ConflictError("a document of this kind already has this title", title=title)


async def create_document(
    session: AsyncSession, actor: Actor, ref: str, data: DocumentCreate
) -> dict[str, Any]:
    project = await _editable_project(session, actor, ref)
    _refuse_studio_kind(data.kind)
    await _require_free_title(session, project, data.kind, data.title)
    last = (
        await session.execute(
            select(func.max(Document.order)).where(Document.project_id == project.id)
        )
    ).scalar_one()
    doc = Document(
        workspace_id=actor.workspace_id,
        project_id=project.id,
        kind=data.kind,
        title=data.title,
        body_md=data.body_md,
        order=0 if last is None else last + 1,
    )
    session.add(doc)
    await session.flush()
    await session.refresh(doc)
    audit(session, actor, "document.created", project.slug, title=doc.title)
    await live.emit(session, project.id, live.DOCUMENTS, [doc.id], actor)
    return row_json(doc)


async def update_document(
    session: AsyncSession, actor: Actor, ref: str, document_id: uuid.UUID, patch: DocumentPatch
) -> dict[str, Any]:
    project = await _editable_project(session, actor, ref)
    doc = await _row(session, project, document_id)
    _refuse_studio_kind(doc.kind)
    changes = patch.model_dump(exclude_unset=True, exclude=GUARD_KEYS)
    for field, value in changes.items():
        if value is None:
            raise ValidationError(f"{field} cannot be cleared", field=field)
    # Before the row lock of `require_fresh`: the project is always locked first.
    title = changes.get("title")
    if title is not None and title != doc.title:
        await _require_free_title(session, project, doc.kind, title, except_id=doc.id)
    await require_fresh(session, doc, patch.expected_updated_at)
    for field, value in changes.items():
        setattr(doc, field, value)
    await session.flush()
    await session.refresh(doc)
    audit(
        session, actor, "document.updated", project.slug, title=doc.title, fields=",".join(changes)
    )
    await live.emit(session, project.id, live.DOCUMENTS, [doc.id], actor)
    return row_json(doc)


async def delete_document(
    session: AsyncSession,
    actor: Actor,
    ref: str,
    document_id: uuid.UUID,
    *,
    expected_updated_at: Any = None,
    keep_auto: int = snapshots.DEFAULT_AUTO_KEEP,
) -> deletes.DeleteResult:
    """The bulk delete (automatic snapshot, canvas cascade, archived threads) for one row, refused
    when it changed since the caller read it."""
    project = await _editable_project(session, actor, ref)
    doc = await _row(session, project, document_id)
    _refuse_studio_kind(doc.kind)
    await require_fresh(session, doc, expected_updated_at)
    return await deletes.delete_documents(session, actor, ref, [str(doc.id)], keep_auto=keep_auto)
