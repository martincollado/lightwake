# SPDX-License-Identifier: AGPL-3.0-or-later
"""Space keys, for the workspace owner (F5b): the keys other products (Aerset) use to create
projects here. Only the owner creates, lists and revokes them, from a web session; the clear key
is in the creation answer only. Thin layer over `services.space_keys`."""

from typing import Annotated, Any
import uuid

from fastapi import APIRouter
from pydantic import BaseModel, Field

from lightwake_api.deps import CurrentActor, Db
from lightwake_domain.persistence.models import SpaceKey
from lightwake_domain.services import space_keys as svc

router = APIRouter(prefix="/v1/settings/space-keys", tags=["settings"])


class KeyIn(BaseModel):
    name: str
    monthly_quota: Annotated[int, Field(ge=1, le=svc.MAX_QUOTA)] = svc.DEFAULT_QUOTA


def _key(row: SpaceKey, usage: svc.Usage) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "name": row.name,
        "prefix": row.prefix,
        "scopes": list(row.scopes),
        "created_at": row.created_at.isoformat(),
        "last_used_at": row.last_used_at.isoformat() if row.last_used_at else None,
        "quota": {
            "monthly": usage.limit,
            "used": usage.used,
            "remaining": usage.remaining,
            "resets_at": usage.resets_at.isoformat(),
        },
    }


@router.get("")
async def list_keys(actor: CurrentActor, db: Db) -> list[dict[str, Any]]:
    return [_key(row, usage) for row, usage in await svc.list_keys(db, actor)]


@router.post("", status_code=201)
async def create_key(data: KeyIn, actor: CurrentActor, db: Db) -> dict[str, Any]:
    """The clear `key` is in this answer only; it cannot be read again."""
    row, key = await svc.create(db, actor, data.name, data.monthly_quota)
    usage = svc.Usage(row.monthly_quota, 0, svc.month_window()[1])
    return {**_key(row, usage), "key": key}


@router.delete("/{key_id}", status_code=204)
async def revoke_key(key_id: uuid.UUID, actor: CurrentActor, db: Db) -> None:
    await svc.revoke(db, actor, key_id)
