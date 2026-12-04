# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a space key reaches (F5b): check the connection, and create a project from a brief.

Two routes, nothing more; `tests/test_space_keys.py` walks the router and fails if another route
starts accepting a key. A thin layer over `services.space_keys`.
"""

import json
from typing import Any

from fastapi import APIRouter, HTTPException, Request, Response

from lightwake_api.space_key_auth import KeyAuth, KeyDb
from lightwake_domain import space_brief
from lightwake_domain.services import space_keys as svc

router = APIRouter(prefix="/v1/external", tags=["external"])

MAX_BODY = 64 * 1024

#: The routes a space key reaches, as (method, route template). The test asserts the router has
#: exactly these depending on the key.
KEY_ROUTES: frozenset[tuple[str, str]] = frozenset(
    {("GET", "/v1/external/whoami"), ("POST", "/v1/external/projects")}
)


def _usage(u: svc.Usage) -> dict[str, Any]:
    return {
        "monthly": u.limit,
        "used": u.used,
        "remaining": u.remaining,
        "resets_at": u.resets_at.isoformat(),
    }


@router.get("/whoami")
async def whoami(auth: KeyAuth, db: KeyDb) -> dict[str, Any]:
    """The «test connection» call: which space the key opens and what is left of its quota. Spends
    nothing and writes nothing."""
    return {
        "workspace": await svc.workspace_name(db, auth),
        "scopes": list(auth.scopes),
        "prefix": auth.prefix,
        "quota": _usage(await svc.usage(db, auth)),
    }


@router.post("/projects", status_code=201)
async def create_project(
    request: Request, response: Response, auth: KeyAuth, db: KeyDb
) -> dict[str, Any]:
    """A project (and its place, as advice «por comprobar») from a brief. Send `external_ref`
    (the shoot's id on your side) so a retry answers with the same project: 200 and
    `created: false` instead of a second one."""
    body = await request.body()
    if len(body) > MAX_BODY:
        raise HTTPException(status_code=413, detail="brief too large")
    try:
        raw = json.loads(body)
    except ValueError:
        raw = None
    brief = space_brief.parse(raw)
    if brief is None:
        raise HTTPException(
            status_code=422, detail="not a brief: source 'aerset', a title and a sane external_ref"
        )
    made = await svc.create_project_from_brief(db, auth, brief)
    if not made.created:
        response.status_code = 200
    return {
        "created": made.created,
        "project": {"id": str(made.project.id), "slug": made.project.slug},
        "path": f"/p/{made.project.slug}",
        "quota": _usage(made.usage),
    }
