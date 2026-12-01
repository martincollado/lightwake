# SPDX-License-Identifier: AGPL-3.0-or-later
"""idempotency receipts for the native app

Revision ID: 0056
Revises: 0055
Create Date: 2026-12-01 12:00:00

ADR-049 §9: `/v1/mobile` creates (notes, sketches, photos) honour `Idempotency-Key` with the same
table captures use (`capture_receipts`, 0051) instead of a second store. Purely additive: two
nullable columns, `status_code` and `response`, hold the answer the app was given so a retry gets
it verbatim. The unique key (workspace, person, key) is untouched, so pods still running the
previous version keep working during a rollout or after a rollback. The table already carries
`workspace_id`, ENABLE + FORCE row level security and its policy (0051). Nothing to backfill. The
downgrade forgets the app's receipts and drops the columns.
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0056"
down_revision: str | None = "0055"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# No new table: capture_receipts keeps the RLS 0051 gave it, so this migration lists none.
WORKSPACE_TABLES: list[str] = []


def upgrade() -> None:
    op.add_column("capture_receipts", sa.Column("status_code", sa.SmallInteger(), nullable=True))
    op.add_column("capture_receipts", sa.Column("response", postgresql.JSONB(), nullable=True))


def downgrade() -> None:
    op.execute("DELETE FROM capture_receipts WHERE response IS NOT NULL")
    op.drop_column("capture_receipts", "response")
    op.drop_column("capture_receipts", "status_code")
