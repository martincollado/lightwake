# SPDX-License-Identifier: AGPL-3.0-or-later
"""E18 · Spend: a month of generations, totals against the monthly cap, and the cap itself.

Approving, discarding and running stay on the project routes in `ai.py`; this is the read side
plus the owner-only cap. Month is `YYYY-MM` (default: the current one).
"""

from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel
from sqlalchemy import select

from lightwake_api.deps import CurrentActor, Db
from lightwake_api.providers import AppSettings
from lightwake_domain.persistence.models import Member
from lightwake_domain.services import access, generation_runs, spend

router = APIRouter(prefix="/v1", tags=["spend"])


class CapIn(BaseModel):
    """`monthly_cap_usd` null removes the cap; 0 blocks every approval."""

    monthly_cap_usd: float | str | None


@router.get("/spend/summary")
async def spend_summary(
    actor: CurrentActor, db: Db, settings: AppSettings, month: str | None = None
) -> dict[str, Any]:
    return {
        **await spend.summary(db, actor, month),
        "network_enabled": settings.ai_network_enabled,
    }


@router.get("/spend/generations")
async def spend_generations(
    actor: CurrentActor, db: Db, month: str | None = None
) -> list[dict[str, Any]]:
    rows = await spend.list_month(db, actor, month)
    runs = await generation_runs.run_states(db, actor, [r.generation for r in rows])
    return [
        spend.row_dict(
            row, runs[row.generation.id].as_dict() if row.generation.id in runs else None
        )
        for row in rows
    ]


@router.get("/spend/today")
async def spend_today(actor: CurrentActor, db: Db) -> dict[str, Any]:
    """What each person has committed today (UTC) for the per-person view: the owner sees
    everyone, anyone else only their own row (their own "tope de hoy"). Rows carry the member id
    (what `/v1/members` lists) next to the user id."""
    actor.read()
    if access.sees_everything(actor):
        spent = await spend.spent_today_by_everyone(db, actor)
    else:
        spent = {actor.user_id: await spend.spent_today_by_user(db, actor)}
    members = {
        user_id: str(member_id)
        for user_id, member_id in (await db.execute(select(Member.user_id, Member.id))).all()
    }
    return {
        "people": [
            {"member_id": members.get(user), "user_id": user, "spent": float(total)}
            for user, total in spent.items()
        ]
    }


@router.put("/settings/monthly-cap")
async def put_monthly_cap(data: CapIn, actor: CurrentActor, db: Db) -> dict[str, Any]:
    cap = await spend.set_cap(db, actor, spend.parse_cap(data.monthly_cap_usd))
    return {"monthly_cap_usd": float(cap) if cap is not None else None}
