# SPDX-License-Identifier: AGPL-3.0-or-later
"""assistant messages keep their @ mentions

Revision ID: 0045
Revises: 0044
Create Date: 2026-11-24 18:00:00

The chips a user attaches with `@` were only remembered by the browser, so a reload lost them and a
retry or an edit resent the question without its context. A user turn now stores the chips the
server resolved (`assistant_messages.mentions`, a list of `{kind, ref, label}`), returns them with
the thread and reuses them when the turn is retried. The column is nullable: messages made before
this migration have none, and the client falls back to no chips. `assistant_messages` already has
`workspace_id` and RLS (0002): nothing changes there.
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0045"
down_revision: str | None = "0044"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Only a column is added: the table keeps the RLS it got in 0002.
WORKSPACE_TABLES: list[str] = []


def upgrade() -> None:
    op.add_column(
        "assistant_messages",
        sa.Column("mentions", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("assistant_messages", "mentions")
