# SPDX-License-Identifier: AGPL-3.0-or-later
"""asset derivatives: web and guide renditions made by the worker (ADR-028)

Revision ID: 0031
Revises: 0030
Create Date: 2026-11-23 10:00:00

One table, `asset_derivatives`, with `workspace_id` and ENABLE + FORCE row level security with the
standard policy. A derivative is its own asset (origin `derived`, a plain string column, so no
type change); this row records which original, profile and profile version produced it and the
measured quality. Unique `(original_asset_id, profile, profile_version)` makes the job idempotent.
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from lightwake_domain.persistence import rls

revision: str = "0031"
down_revision: str | None = "0030"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

WORKSPACE_TABLES = ["asset_derivatives"]


def _ts(name: str) -> sa.Column:
    return sa.Column(
        name, sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
    )


def upgrade() -> None:
    op.create_table(
        "asset_derivatives",
        sa.Column("original_asset_id", sa.UUID(), nullable=False),
        sa.Column("profile", sa.String(length=40), nullable=False),
        sa.Column("profile_version", sa.Integer(), nullable=False),
        sa.Column("asset_id", sa.UUID(), nullable=False),
        sa.Column("metrics", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        _ts("created_at"),
        _ts("updated_at"),
        sa.Column("workspace_id", sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(
            ["original_asset_id"],
            ["assets.id"],
            name=op.f("fk_asset_derivatives_original_asset_id_assets"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["asset_id"],
            ["assets.id"],
            name=op.f("fk_asset_derivatives_asset_id_assets"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name=op.f("fk_asset_derivatives_workspace_id_workspaces"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_asset_derivatives")),
        sa.UniqueConstraint(
            "original_asset_id",
            "profile",
            "profile_version",
            name=op.f("uq_asset_derivatives_original_asset_id"),
        ),
    )
    for col in ("original_asset_id", "asset_id", "workspace_id"):
        op.create_index(op.f(f"ix_asset_derivatives_{col}"), "asset_derivatives", [col])
    for stmt in [*rls.enable_statements(WORKSPACE_TABLES, core=False), *rls.grant_statements()]:
        op.execute(stmt)


def downgrade() -> None:
    for stmt in rls.disable_statements(WORKSPACE_TABLES, core=False):
        op.execute(stmt)
    op.drop_table("asset_derivatives")
