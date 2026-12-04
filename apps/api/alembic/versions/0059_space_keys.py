# SPDX-License-Identifier: AGPL-3.0-or-later
"""space keys: keys a workspace owner gives another product to create projects from a brief

Revision ID: 0059
Revises: 0058
Create Date: 2026-12-04 10:00:00

Two tables, both workspace tables with RLS. `space_keys` stores a prefix, a salt and a hash (the
clear key is shown once, like `mcp_tokens`); `space_key_projects` is the ledger of what each key
created: the month's quota is counted from it and it makes a repeated request idempotent.
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

from lightwake_domain.persistence import rls

revision: str = "0059"
down_revision: str | None = "0058"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

WORKSPACE_TABLES = ["space_keys", "space_key_projects"]


def _workspace_fk(table: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        ["workspace_id"],
        ["workspaces.id"],
        name=op.f(f"fk_{table}_workspace_id_workspaces"),
        ondelete="CASCADE",
    )


def upgrade() -> None:
    op.create_table(
        "space_keys",
        sa.Column("user_id", sa.Text(), nullable=False),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("prefix", sa.String(length=16), nullable=False),
        sa.Column("salt", sa.String(length=32), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("scopes", sa.dialects.postgresql.JSONB(), nullable=False),
        sa.Column("monthly_quota", sa.Integer(), nullable=False),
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
            ["user_id"], ["user.id"], name=op.f("fk_space_keys_user_id_user"), ondelete="CASCADE"
        ),
        _workspace_fk("space_keys"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_space_keys")),
        sa.UniqueConstraint("prefix", name=op.f("uq_space_keys_prefix")),
    )
    op.create_index(op.f("ix_space_keys_user_id"), "space_keys", ["user_id"])
    op.create_index(op.f("ix_space_keys_workspace_id"), "space_keys", ["workspace_id"])

    op.create_table(
        "space_key_projects",
        sa.Column("key_id", sa.UUID(), nullable=False),
        sa.Column("external_ref", sa.String(length=120), nullable=False),
        sa.Column("project_id", sa.UUID(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("workspace_id", sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(
            ["key_id"],
            ["space_keys.id"],
            name=op.f("fk_space_key_projects_key_id_space_keys"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name=op.f("fk_space_key_projects_project_id_projects"),
            ondelete="SET NULL",
        ),
        _workspace_fk("space_key_projects"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_space_key_projects")),
        sa.UniqueConstraint("key_id", "external_ref", name=op.f("uq_space_key_projects_key_id")),
    )
    op.create_index(op.f("ix_space_key_projects_key_id"), "space_key_projects", ["key_id"])
    op.create_index(
        op.f("ix_space_key_projects_workspace_id"), "space_key_projects", ["workspace_id"]
    )

    for stmt in [*rls.enable_statements(WORKSPACE_TABLES, core=False), *rls.grant_statements()]:
        op.execute(stmt)


def downgrade() -> None:
    for stmt in rls.disable_statements(WORKSPACE_TABLES, core=False):
        op.execute(stmt)
    op.drop_table("space_key_projects")
    op.drop_table("space_keys")
