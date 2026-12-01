# SPDX-License-Identifier: AGPL-3.0-or-later
"""A plugin adds API routes through `Extensions.api_routers` (ADR-046): the app hands it an
`ApiContext` once, the routes work behind the API's own auth and RLS session, and Community has none.
Uses a fake plugin: the base never imports `ee/`.

Database `lightwake_test_api_extroutes` (or the TEST_* env vars).
"""

from fastapi import APIRouter, Depends
import pytest
from sqlalchemy import text

from lightwake_api.extensions import ApiContext, mount_extension_routers
from lightwake_domain.extensions import get_extensions, reset_extensions

from .conftest import database_urls, running_app

OWNER, APP = database_urls("api", "extroutes")
CALLS: list[ApiContext] = []


def build_router(ctx: ApiContext) -> APIRouter:
    """What a plugin contributes: a router built from the context it is handed."""
    CALLS.append(ctx)
    router = APIRouter()

    @router.get("/v1/fake-plugin/whoami")
    async def whoami(actor=Depends(ctx.current_actor)) -> dict:
        return {"user": actor.user_id, "role": str(actor.role)}

    @router.get("/v1/fake-plugin/rls")
    async def rls(db=Depends(ctx.db)) -> dict:
        # the session is the app role with the workspace bound: it sees exactly one workspace row
        rows = (await db.execute(text("SELECT count(*) FROM workspaces"))).scalar_one()
        return {"workspaces": rows}

    return router


@pytest.fixture(scope="module")
async def client(tmp_path_factory):
    reset_extensions()
    # registered before the app starts, as a plugin's `register` would: the lifespan mounts it
    get_extensions().api_routers.append(build_router)
    async with running_app(OWNER, APP, tmp_path_factory.mktemp("storage")) as c:
        yield c


async def test_community_adds_no_routes() -> None:
    reset_extensions()
    assert get_extensions().api_routers == []  # nobody registered: a Community instance


async def test_the_lifespan_mounts_a_plugin_router_with_the_api_dependencies(client) -> None:
    from lightwake_api.main import app

    assert len(CALLS) == 1
    mount_extension_routers(app)  # a second lifespan must not mount it again
    assert len(CALLS) == 1
    me = await client.get("/v1/fake-plugin/whoami")
    assert me.status_code == 200 and me.json()["role"] == "owner"  # DEV_AUTH_BYPASS actor
    assert (await client.get("/v1/fake-plugin/rls")).json() == {"workspaces": 1}
