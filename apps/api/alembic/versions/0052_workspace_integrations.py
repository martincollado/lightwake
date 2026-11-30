# SPDX-License-Identifier: AGPL-3.0-or-later
"""workspace integrations

Revision ID: 0052
Revises: 0051
Create Date: 2026-11-29 10:00:00

`workspace_integrations` (ADR-047): the per-workspace switch and the non-secret settings of one
integration of the registry (`lightwake_domain.integrations`). The secret stays in `provider_keys`,
so switching an integration off keeps its key stored and idle. One row per (workspace, integration);
the unique constraint makes a double switch an upsert. It carries `workspace_id`, ENABLE + FORCE row
level security and the standard policy. `provider_keys` is read by the same owner-only service, so
its own policy is untouched. Nothing to backfill: no row means "never touched" and the registry's
default decides, so every key stored before this migration keeps working. `enabled` is nullable: NULL means the
owner made no choice yet (settings may be touched before any key exists without freezing the switch). The downgrade drops the
table (the switches are lost; the keys are not).
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from lightwake_domain.persistence import rls

revision: str = "0052"
down_revision: str | None = "0051"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

WORKSPACE_TABLES = ["workspace_integrations"]


def _ts(name: str) -> sa.Column:
    return sa.Column(
        name, sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
    )


def upgrade() -> None:
    op.create_table(
        "workspace_integrations",
        sa.Column("integration_id", sa.String(length=40), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=True),
        sa.Column(
            "config",
            postgresql.JSONB(),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("workspace_id", sa.UUID(), nullable=False),
        _ts("created_at"),
        _ts("updated_at"),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name=op.f("fk_workspace_integrations_workspace_id_workspaces"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_workspace_integrations")),
        sa.UniqueConstraint(
            "workspace_id", "integration_id", name=op.f("uq_workspace_integrations_workspace_id")
        ),
    )
    op.create_index(
        op.f("ix_workspace_integrations_workspace_id"), "workspace_integrations", ["workspace_id"]
    )

    for stmt in [*rls.enable_statements(WORKSPACE_TABLES, core=False), *rls.grant_statements()]:
        op.execute(stmt)


def downgrade() -> None:
    for stmt in rls.disable_statements(WORKSPACE_TABLES, core=False):
        op.execute(stmt)
    op.drop_table("workspace_integrations")
