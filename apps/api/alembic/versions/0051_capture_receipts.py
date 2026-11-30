# SPDX-License-Identifier: AGPL-3.0-or-later
"""capture receipts

Revision ID: 0051
Revises: 0050
Create Date: 2026-11-28 10:00:00

`capture_receipts` (ADR-044): one row per (workspace, person, idempotency key) of a capture made by
the clipper or the mobile share sheet, with the hash of the payload and the reference it produced,
so a retry of a queued capture returns the first answer. The unique constraint serialises two
concurrent retries. `reference_id` is ON DELETE SET NULL (a retry then learns the reference is
gone). It carries `workspace_id`, ENABLE + FORCE row level security and the standard policy.
Nothing to backfill. The downgrade drops the table.

It sits on top of 0050 (`shots.is_example`, project templates): merge that one first.
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from lightwake_domain.persistence import rls

revision: str = "0051"
down_revision: str | None = "0050"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

WORKSPACE_TABLES = ["capture_receipts"]


def _ts(name: str) -> sa.Column:
    return sa.Column(
        name, sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
    )


def upgrade() -> None:
    op.create_table(
        "capture_receipts",
        sa.Column("user_id", sa.String(length=64), nullable=False),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("request_hash", sa.String(length=64), nullable=False),
        sa.Column("reference_id", sa.UUID(), nullable=True),
        sa.Column("outcome", sa.String(length=12), nullable=True),
        sa.Column("destination", postgresql.JSONB(), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("workspace_id", sa.UUID(), nullable=False),
        _ts("created_at"),
        _ts("updated_at"),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name=op.f("fk_capture_receipts_workspace_id_workspaces"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["reference_id"],
            ["references.id"],
            name=op.f("fk_capture_receipts_reference_id_references"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_capture_receipts")),
        sa.UniqueConstraint(
            "workspace_id",
            "user_id",
            "idempotency_key",
            name=op.f("uq_capture_receipts_workspace_id"),
        ),
    )
    for col in ("workspace_id", "reference_id"):
        op.create_index(op.f(f"ix_capture_receipts_{col}"), "capture_receipts", [col])

    for stmt in [*rls.enable_statements(WORKSPACE_TABLES, core=False), *rls.grant_statements()]:
        op.execute(stmt)


def downgrade() -> None:
    for stmt in rls.disable_statements(WORKSPACE_TABLES, core=False):
        op.execute(stmt)
    op.drop_table("capture_receipts")
