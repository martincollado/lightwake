# SPDX-License-Identifier: AGPL-3.0-or-later
"""project briefs

Revision ID: 0047
Revises: 0046
Create Date: 2026-11-26 10:00:00

`project_briefs`: what the client (or the author, for a self-initiated piece) asked for, in fields.
One row per project (unique `project_id`, ON DELETE CASCADE with the project). It carries
`workspace_id`, ENABLE + FORCE row level security and the standard policy.

Lists and structured values (key points, constraints, deliverables) are JSONB; the linked
references are a uuid array (ids of `references`, checked by the service and dropped on read when
the reference is gone, so there is no foreign key to keep in step). Empty text means "to be
written": nothing here is reality data. Nothing to backfill. The downgrade drops the table.
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from lightwake_domain.persistence import rls

revision: str = "0047"
down_revision: str | None = "0046"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

WORKSPACE_TABLES = ["project_briefs"]


def _ts(name: str) -> sa.Column:
    return sa.Column(
        name, sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
    )


def _fk(column: str, target: str, ondelete: str = "CASCADE") -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        [column],
        [f"{target}.id"],
        name=op.f(f"fk_project_briefs_{column}_{target}"),
        ondelete=ondelete,
    )


def upgrade() -> None:
    op.create_table(
        "project_briefs",
        sa.Column("project_id", sa.UUID(), nullable=False),
        sa.Column("client", sa.String(length=300), nullable=True),
        sa.Column("self_initiated", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("product", sa.Text(), server_default="", nullable=False),
        sa.Column("piece_type", sa.Text(), server_default="", nullable=False),
        sa.Column("due_date", sa.Date(), nullable=True),
        sa.Column("launch_date", sa.Date(), nullable=True),
        sa.Column("budget_amount", sa.Numeric(12, 2), nullable=True),
        sa.Column("budget_currency", sa.String(length=3), nullable=True),
        sa.Column("objective", sa.Text(), server_default="", nullable=False),
        sa.Column(
            "key_points",
            postgresql.JSONB(),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("audience", sa.Text(), server_default="", nullable=False),
        sa.Column("tone", sa.Text(), server_default="", nullable=False),
        sa.Column(
            "reference_ids",
            postgresql.ARRAY(sa.UUID()),
            server_default=sa.text("'{}'::uuid[]"),
            nullable=False,
        ),
        sa.Column(
            "constraints",
            postgresql.JSONB(),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "deliverables",
            postgresql.JSONB(),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("raw_text", sa.Text(), nullable=True),
        sa.Column("raw_text_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_by", sa.UUID(), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("workspace_id", sa.UUID(), nullable=False),
        _ts("created_at"),
        _ts("updated_at"),
        _fk("workspace_id", "workspaces"),
        _fk("project_id", "projects"),
        _fk("updated_by", "members", "SET NULL"),
        sa.CheckConstraint(
            "budget_amount IS NULL OR budget_amount >= 0",
            name=op.f("ck_project_briefs_budget_amount_not_negative"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_project_briefs")),
        sa.UniqueConstraint("project_id", name=op.f("uq_project_briefs_project_id")),
    )
    for col in ("workspace_id", "project_id", "updated_by"):
        op.create_index(op.f(f"ix_project_briefs_{col}"), "project_briefs", [col])

    for stmt in [*rls.enable_statements(WORKSPACE_TABLES, core=False), *rls.grant_statements()]:
        op.execute(stmt)


def downgrade() -> None:
    for stmt in rls.disable_statements(WORKSPACE_TABLES, core=False):
        op.execute(stmt)
    op.drop_table("project_briefs")
