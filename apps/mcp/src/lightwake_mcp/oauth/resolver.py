# SPDX-License-Identifier: AGPL-3.0-or-later
"""From an OAuth access token to an Actor and its effective scopes."""

import time
import uuid

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from lightwake_domain.auth import Actor
from lightwake_domain.db import owner_scope
from lightwake_domain.services import mcp_oauth
from lightwake_mcp.oauth.config import OAuthConfig
from lightwake_mcp.oauth.tokens import InvalidTokenError, verify_access_token

_TTL = 15.0  # seconds a grant lookup is trusted; also the cross-replica revocation window


class OAuthResolver:
    def __init__(self, config: OAuthConfig, owner_factory: async_sessionmaker[AsyncSession]):
        self.config = config
        self.owner_factory = owner_factory
        self._cache: dict[tuple[uuid.UUID, tuple[str, ...]], tuple[Actor, list[str], float]] = {}

    async def resolve(self, token: str) -> tuple[Actor, list[str]]:
        """Signature, expiry and audience first; then the grant must be live and the user a
        member. The scopes are the token's, capped by the user's role today."""
        claims = verify_access_token(self.config, token)
        key = (claims.grant_id, tuple(claims.scopes))
        hit = self._cache.get(key)
        if hit and hit[2] > time.monotonic():
            return hit[0], hit[1]
        async with owner_scope(self.owner_factory) as session:
            found = await mcp_oauth.actor_for_grant(session, claims.grant_id, claims.scopes)
        if found is None or found[0].user_id != claims.sub:
            raise InvalidTokenError("grant revoked or user no longer allowed")
        if len(self._cache) > 500:
            self._cache.clear()
        self._cache[key] = (found[0], found[1], time.monotonic() + _TTL)
        return found

    def evict(self, grant_id: uuid.UUID) -> None:
        """Called on revoke so this replica answers 401 at once (others within `_TTL`)."""
        for key in [k for k in self._cache if k[0] == grant_id]:
            del self._cache[key]

    def evict_all(self) -> None:
        self._cache.clear()
