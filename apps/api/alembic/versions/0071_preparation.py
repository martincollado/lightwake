# SPDX-License-Identifier: AGPL-3.0-or-later
"""preparation: ticked checklist lines and the day a permit was asked for

Revision ID: 0071
Revises: 0070
Create Date: 2026-12-31 18:00:00

The «Preparation» screen ticks checklist lines (`checklist_items.done`) and shows since when a
permit is waiting (`permits.requested_on`).

Additive: nothing is backfilled. `done` has a server default because the previous image keeps
inserting rows without it while the new one rolls out. `requested_on` is nullable: a permit that
was already asked for has no known date, and none is invented. No new table: both keep their RLS.
The downgrade drops the columns (ticks and dates are lost).
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "0071"
down_revision: str | None = "0070"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# No new table, no RLS change.
WORKSPACE_TABLES: list[str] = []


def upgrade() -> None:
    # do not queue behind a long transaction (and make everyone queue behind us); a timeout fails
    # the migration job, which retries
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.add_column(
        "checklist_items",
        sa.Column("done", sa.Boolean(), server_default=sa.false(), nullable=False),
    )
    op.add_column("permits", sa.Column("requested_on", sa.Date(), nullable=True))


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.drop_column("permits", "requested_on")
    op.drop_column("checklist_items", "done")
