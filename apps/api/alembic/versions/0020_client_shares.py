# SPDX-License-Identifier: AGPL-3.0-or-later
"""client share links and what the client marks on them

Revision ID: 0020
Revises: 0004
Create Date: 2026-11-22 18:00:00

Numbered 0020 so it does not collide with the revisions other lanes are adding (the chain so far is
0001 > 0003 > 0010 > 0002 > 0004): at merge, set `down_revision` to the head at that moment.
Nothing in it depends on those revisions beyond the base tables (`workspaces`, `projects`,
`shots`) and the RLS helper function from 0001.

Both tables carry `workspace_id` with ENABLE + FORCE row level security and the standard policy.
`client_shares` keeps only the public selector (`prefix`), a salt and `sha256(salt + token)`, like
`mcp_tokens`: the clear link is shown once, when it is created. The public endpoints resolve a
token with the OWNER role (no workspace is known yet) and do all the rest as `lightwake_app`.
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

from lightwake_domain.persistence import rls

revision: str = "0020"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

WORKSPACE_TABLES = ["client_shares", "client_share_feedback"]


def _ts(name: str) -> sa.Column:
    return sa.Column(
        name, sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
    )


def upgrade() -> None:
    op.create_table(
        "client_shares",
        sa.Column("project_id", sa.UUID(), nullable=False),
        sa.Column("label", sa.String(length=120), nullable=False),
        sa.Column("prefix", sa.String(length=16), nullable=False),
        sa.Column("salt", sa.String(length=32), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("created_by", sa.String(length=64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_viewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        _ts("created_at"),
        _ts("updated_at"),
        sa.Column("workspace_id", sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name=op.f("fk_client_shares_project_id_projects"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name=op.f("fk_client_shares_workspace_id_workspaces"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_client_shares")),
        sa.UniqueConstraint("prefix", name=op.f("uq_client_shares_prefix")),
    )
    op.create_index(
        op.f("ix_client_shares_project_id"), "client_shares", ["project_id"], unique=False
    )
    op.create_index(
        op.f("ix_client_shares_workspace_id"), "client_shares", ["workspace_id"], unique=False
    )
    op.create_table(
        "client_share_feedback",
        sa.Column("share_id", sa.UUID(), nullable=False),
        sa.Column("shot_id", sa.UUID(), nullable=False),
        sa.Column("favorite", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("comment", sa.String(length=500), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        _ts("created_at"),
        _ts("updated_at"),
        sa.Column("workspace_id", sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(
            ["share_id"],
            ["client_shares.id"],
            name=op.f("fk_client_share_feedback_share_id_client_shares"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["shot_id"],
            ["shots.id"],
            name=op.f("fk_client_share_feedback_shot_id_shots"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name=op.f("fk_client_share_feedback_workspace_id_workspaces"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_client_share_feedback")),
        sa.UniqueConstraint("share_id", "shot_id", name=op.f("uq_client_share_feedback_share_id")),
    )
    op.create_index(
        op.f("ix_client_share_feedback_share_id"), "client_share_feedback", ["share_id"]
    )
    op.create_index(op.f("ix_client_share_feedback_shot_id"), "client_share_feedback", ["shot_id"])
    op.create_index(
        op.f("ix_client_share_feedback_workspace_id"), "client_share_feedback", ["workspace_id"]
    )
    for stmt in [*rls.enable_statements(WORKSPACE_TABLES, core=False), *rls.grant_statements()]:
        op.execute(stmt)


def downgrade() -> None:
    for stmt in rls.disable_statements(WORKSPACE_TABLES, core=False):
        op.execute(stmt)
    op.drop_table("client_share_feedback")
    op.drop_table("client_shares")
