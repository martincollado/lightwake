# SPDX-License-Identifier: AGPL-3.0-or-later
"""The guided chain (spec §6.2): computed on every request, never stored."""

from fastapi import APIRouter

from lightwake_api.deps import CurrentActor, Db
from lightwake_domain.services.chain import Chain, get_chain

router = APIRouter(prefix="/v1", tags=["chain"])


@router.get("/projects/{ref}/chain")
async def project_chain(ref: str, actor: CurrentActor, db: Db) -> Chain:
    return await get_chain(db, actor, ref)
