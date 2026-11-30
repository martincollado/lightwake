# SPDX-License-Identifier: AGPL-3.0-or-later
"""Internal: may a sign-in with this email create a login? Asked by the web app's Better Auth hook
(`user.create.before`) before it writes a `user` row, so strangers leave nothing behind.

Deliberately OUTSIDE `/v1`: the public routes (the HTTPRoute of the overlays and deploy/Caddyfile)
forward only `/api/v1/*` and `/api/healthz` to the API, so only the web app reaches this, over the
internal network (the API's NetworkPolicy admits the gateway and the web pods only). An answer
says whether an address could join, so it must never be public. tests/test_deploy_config.py
checks the routes.
"""

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from lightwake_api import ratelimit
from lightwake_domain.db import owner_scope
from lightwake_domain.ratelimit import SHARED_KEY
from lightwake_domain.services.workspaces import may_create_user

router = APIRouter(prefix="/internal", tags=["internal"], include_in_schema=False)


class AdmissionIn(BaseModel):
    email: str = Field(max_length=320)


@router.post("/auth/admission")
async def admission(data: AdmissionIn, request: Request) -> dict[str, bool]:
    ratelimit.hit("admission", SHARED_KEY)
    state = request.app.state
    async with owner_scope(state.owner_factory) as session:
        allowed = await may_create_user(session, data.email, state.settings.owner_email)
    return {"allowed": allowed}
