# SPDX-License-Identifier: AGPL-3.0-or-later
"""Narrators of the workspace (E110g): everyone reads them, editors and owners write them.
Archived, never deleted (`PATCH` with `archived`). Thin layer over `services.narrators`."""

from typing import Any
import uuid

from fastapi import APIRouter

from lightwake_api.deps import CurrentActor, Db
from lightwake_domain.schemas import NarratorIn, NarratorPatch
from lightwake_domain.services import narrators as svc

router = APIRouter(prefix="/v1/narrators", tags=["narrators"])


@router.get("")
async def list_narrators(
    actor: CurrentActor, db: Db, archived: bool = True
) -> list[dict[str, Any]]:
    return await svc.list_narrators(db, actor, include_archived=archived)


@router.post("", status_code=201)
async def create_narrator(data: NarratorIn, actor: CurrentActor, db: Db) -> dict[str, Any]:
    return await svc.create(db, actor, data)


@router.patch("/{narrator_id}")
async def update_narrator(
    narrator_id: uuid.UUID, data: NarratorPatch, actor: CurrentActor, db: Db
) -> dict[str, Any]:
    return await svc.update(db, actor, narrator_id, data)
