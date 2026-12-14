# SPDX-License-Identifier: AGPL-3.0-or-later
"""suspension: `user.suspended_at/_reason` and `workspaces.suspended_at/_reason`

Revision ID: 0065
Revises: 0064
Create Date: 2026-12-11 14:00:00

An operator can suspend a person or a whole workspace (and reactivate them) without deleting
anything: the data stays, access stops (ADR-054). `suspended_at` is NULL while active; the reason
is free text the operator wrote. Nothing is backfilled: everybody starts active.

Additive and nullable, so no table is rewritten and old code keeps working. `user` and
`workspaces` keep the grants (and `workspaces` the RLS) they already had; no new table. The
downgrade drops the four columns (who was suspended is forgotten, their data is untouched).
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "0065"
down_revision: str | None = "0064"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Only columns are added: no new table, no RLS change.
WORKSPACE_TABLES: list[str] = []

TABLES = ("user", "workspaces")


def upgrade() -> None:
    for table in TABLES:
        op.add_column(table, sa.Column("suspended_at", sa.DateTime(timezone=True), nullable=True))
        op.add_column(table, sa.Column("suspended_reason", sa.Text(), nullable=True))


def downgrade() -> None:
    for table in reversed(TABLES):
        op.drop_column(table, "suspended_reason")
        op.drop_column(table, "suspended_at")
