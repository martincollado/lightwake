# SPDX-License-Identifier: AGPL-3.0-or-later
"""Internal: may a sign-in with this email create a login? And the sign-in mail, rendered. Asked by the web app's Better Auth hook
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
from lightwake_domain import mail_templates
from lightwake_domain.db import owner_scope
from lightwake_domain.ratelimit import SHARED_KEY
from lightwake_domain.services.workspaces import may_create_user

router = APIRouter(prefix="/internal", tags=["internal"], include_in_schema=False)


#: what the web may ask for; Better Auth's magic link lives minutes, never hours
MAX_LINK_MINUTES = 60


class AdmissionIn(BaseModel):
    email: str = Field(max_length=320)


@router.post("/auth/admission")
async def admission(data: AdmissionIn, request: Request) -> dict[str, bool]:
    ratelimit.hit("admission", SHARED_KEY)
    state = request.app.state
    async with owner_scope(state.owner_factory) as session:
        allowed = await may_create_user(session, data.email, state.settings.owner_email)
    return {"allowed": allowed}


class MagicLinkIn(BaseModel):
    url: str = Field(min_length=1, max_length=2000, pattern=r"^https?://")
    locale: str = Field(default="", max_length=35)
    minutes: int = Field(ge=1, le=MAX_LINK_MINUTES)
    #: the address the link was asked for: the mail names it («entrar … con ana@…»)
    email: str = Field(default="", max_length=320)


@router.post("/mail/magic-link")
async def magic_link_mail(data: MagicLinkIn, request: Request) -> dict[str, str]:
    """The sign-in mail, rendered with the shared template in the reader's language. Only renders:
    the web app keeps sending it (its own guards decide who gets one), so this endpoint can mail
    nobody, and nothing here is stored or logged (the URL carries a login token)."""
    ratelimit.hit("mail_render", SHARED_KEY)
    rendered = mail_templates.render_magic_link(
        lang=mail_templates.pick_language(data.locale),
        url=data.url,
        minutes=data.minutes,
        email=data.email,
        origin=request.app.state.settings.web_origin.rstrip("/"),
    )
    return {"subject": rendered.subject, "text": rendered.text, "html": rendered.html}
