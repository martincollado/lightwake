# SPDX-License-Identifier: AGPL-3.0-or-later
"""SCIM provisioning: per-workspace bearer tokens and the identity provider's view of each person

Revision ID: 0055
Revises: 0054
Create Date: 2026-12-01 14:00:00

Storage for the Enterprise SCIM 2.0 endpoint (issue #44, ADR-046). The code is in `ee/`; the tables
live in the base so there is a single schema.

- `scim_tokens`: bearer tokens the identity provider calls with. Only a public prefix, a salt and
  `sha256(salt + token)` are stored (like `mcp_tokens`); the token is shown once. `default_role` is
  the workspace role of people created without one (default `viewer`, which takes no editor seat).
- `scim_users`: the IdP's stable id for a person (`userName` = lower-cased email, `externalId`,
  names, `active`, `role`). Deprovisioning removes the membership but keeps this row inactive, so the
  id the IdP stored keeps resolving and reactivation puts the person back under it.

Both carry `workspace_id` (cascade with the workspace), ENABLE + FORCE row level security and the
standard policy. The token lookup happens before any workspace is known, so it runs as the owner
role (as `mcp_tokens.verify`). Nothing to backfill. The downgrade drops both tables (tokens and the
IdP's ids are lost; nobody loses membership).
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

from lightwake_domain.persistence import rls

revision: str = "0055"
down_revision: str | None = "0054"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

WORKSPACE_TABLES = ["scim_tokens", "scim_users"]


def _ts(name: str) -> sa.Column:
    return sa.Column(
        name, sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
    )


def _workspace_fk(table: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        ["workspace_id"],
        ["workspaces.id"],
        name=op.f(f"fk_{table}_workspace_id_workspaces"),
        ondelete="CASCADE",
    )


def upgrade() -> None:
    op.create_table(
        "scim_tokens",
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("prefix", sa.String(length=16), nullable=False),
        sa.Column("salt", sa.String(length=32), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("default_role", sa.String(length=16), server_default="viewer", nullable=False),
        _ts("created_at"),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("workspace_id", sa.UUID(), nullable=False),
        _workspace_fk("scim_tokens"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_scim_tokens")),
        sa.UniqueConstraint("prefix", name=op.f("uq_scim_tokens_prefix")),
    )
    op.create_index(op.f("ix_scim_tokens_workspace_id"), "scim_tokens", ["workspace_id"])

    op.create_table(
        "scim_users",
        sa.Column("user_name", sa.String(length=320), nullable=False),
        sa.Column("external_id", sa.String(length=255), nullable=True),
        sa.Column("display_name", sa.String(length=200), nullable=True),
        sa.Column("given_name", sa.String(length=100), nullable=True),
        sa.Column("family_name", sa.String(length=100), nullable=True),
        sa.Column("active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("role", sa.String(length=16), server_default="viewer", nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("workspace_id", sa.UUID(), nullable=False),
        _ts("created_at"),
        _ts("updated_at"),
        _workspace_fk("scim_users"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_scim_users")),
        sa.UniqueConstraint("workspace_id", "user_name", name=op.f("uq_scim_users_workspace_id")),
    )
    op.create_index(op.f("ix_scim_users_workspace_id"), "scim_users", ["workspace_id"])
    op.create_index(op.f("ix_scim_users_external_id"), "scim_users", ["external_id"])

    for stmt in [*rls.enable_statements(WORKSPACE_TABLES, core=False), *rls.grant_statements()]:
        op.execute(stmt)


def downgrade() -> None:
    for stmt in rls.disable_statements(WORKSPACE_TABLES, core=False):
        op.execute(stmt)
    op.drop_table("scim_users")
    op.drop_table("scim_tokens")
