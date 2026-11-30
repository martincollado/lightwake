# SPDX-License-Identifier: AGPL-3.0-or-later
"""per-user MCP tokens

Revision ID: 0010
Revises: 0001
Create Date: 2026-11-22 12:00:00

Numbered 0010 so it does not collide with 0002 (assistant), 0003 (mcp_oauth) and the weather
migration written by other lanes: at merge, set `down_revision` to the previous head.
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

from lightwake_domain.persistence import rls

revision: str = "0010"
down_revision: str | None = "0003"

# The workspace tables this revision creates (RLS is enabled for exactly these).
WORKSPACE_TABLES = ["mcp_tokens"]
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "mcp_tokens",
        sa.Column("user_id", sa.Text(), nullable=False),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("prefix", sa.String(length=16), nullable=False),
        sa.Column("salt", sa.String(length=32), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("workspace_id", sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id"], ["user.id"], name=op.f("fk_mcp_tokens_user_id_user"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name=op.f("fk_mcp_tokens_workspace_id_workspaces"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_mcp_tokens")),
        sa.UniqueConstraint("prefix", name=op.f("uq_mcp_tokens_prefix")),
    )
    op.create_index(op.f("ix_mcp_tokens_user_id"), "mcp_tokens", ["user_id"], unique=False)
    op.create_index(
        op.f("ix_mcp_tokens_workspace_id"), "mcp_tokens", ["workspace_id"], unique=False
    )
    for stmt in [*rls.enable_statements(WORKSPACE_TABLES), *rls.grant_statements()]:
        op.execute(stmt)


def downgrade() -> None:
    op.execute('DROP POLICY IF EXISTS workspace_isolation ON "mcp_tokens"')
    op.drop_index(op.f("ix_mcp_tokens_workspace_id"), table_name="mcp_tokens")
    op.drop_index(op.f("ix_mcp_tokens_user_id"), table_name="mcp_tokens")
    op.drop_table("mcp_tokens")
