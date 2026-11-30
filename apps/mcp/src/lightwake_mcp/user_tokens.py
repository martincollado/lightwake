# SPDX-License-Identifier: AGPL-3.0-or-later
"""Per-user MCP tokens (`rdj_...`) as a way in, next to the instance `MCP_API_KEY`.

Never cached: a revoked token must stop working on the next call. The actor is the token's user
with their current role, `via="mcp"`.
"""

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from lightwake_domain.auth import Actor
from lightwake_domain.db import owner_scope
from lightwake_domain.services import mcp_tokens


def is_user_token(token: str) -> bool:
    return mcp_tokens.looks_like_token(token)


async def actor_for_user_token(
    owner_factory: async_sessionmaker[AsyncSession], token: str
) -> Actor | None:
    async with owner_scope(owner_factory) as session:
        return await mcp_tokens.verify(session, token)
