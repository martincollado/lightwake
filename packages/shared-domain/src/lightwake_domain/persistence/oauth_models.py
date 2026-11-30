# SPDX-License-Identifier: AGPL-3.0-or-later
"""OAuth 2.1 authorization-server state for the MCP connector (ADR-006).

Isolation, table by table:

- `mcp_oauth_clients` is INSTANCE-level (no `workspace_id`, no RLS). Dynamic client registration
  (RFC 7591) is anonymous and happens before any user or workspace exists, and a row holds nothing
  but a display name and redirect URIs. It is the same class of table as Better Auth's `user`.
- `mcp_oauth_grants`, `mcp_oauth_codes` and `mcp_oauth_refresh_tokens` are workspace data: a grant
  binds a user of ONE workspace to a client, so they carry `workspace_id` and RLS like every other
  workspace table. They are read at the token endpoint, where no workspace is known yet, so that
  path runs as the owner role (the same exception as sign-in resolution).
- Codes and refresh tokens are stored as SHA-256 hashes (they are 256-bit random values, so a fast
  hash is enough). The clear value is shown once.
"""

from datetime import datetime
import uuid

from sqlalchemy import DateTime, ForeignKey, String, Text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from lightwake_domain.persistence.base import Base, IdMixin, TimestampMixin, WorkspaceMixin


class McpOAuthClient(IdMixin, TimestampMixin, Base):
    """A registered public client. Its `client_id` on the wire is `str(id)`."""

    __tablename__ = "mcp_oauth_clients"
    client_name: Mapped[str] = mapped_column(String(100))
    redirect_uris: Mapped[list] = mapped_column(JSONB)


class McpOAuthGrant(IdMixin, TimestampMixin, WorkspaceMixin, Base):
    """What a user consented to for one client. Revoking it kills every token derived from it."""

    __tablename__ = "mcp_oauth_grants"
    client_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("mcp_oauth_clients.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[str] = mapped_column(
        Text, ForeignKey("user.id", ondelete="CASCADE"), index=True
    )
    scope: Mapped[str] = mapped_column(String(200))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class McpOAuthCode(IdMixin, TimestampMixin, WorkspaceMixin, Base):
    """A single-use authorization code bound to a PKCE challenge and a redirect URI."""

    __tablename__ = "mcp_oauth_codes"
    code_hash: Mapped[str] = mapped_column(String(64), unique=True)
    client_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("mcp_oauth_clients.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[str] = mapped_column(Text, ForeignKey("user.id", ondelete="CASCADE"))
    scope: Mapped[str] = mapped_column(String(200))
    redirect_uri: Mapped[str] = mapped_column(Text)
    code_challenge: Mapped[str] = mapped_column(String(128))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Set when the code is exchanged, so a replayed code can revoke what it produced.
    grant_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("mcp_oauth_grants.id", ondelete="CASCADE")
    )


class McpOAuthRefreshToken(IdMixin, TimestampMixin, WorkspaceMixin, Base):
    """Rotating refresh token. Presenting a used one again revokes the whole grant."""

    __tablename__ = "mcp_oauth_refresh_tokens"
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    grant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("mcp_oauth_grants.id", ondelete="CASCADE"), index=True
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
