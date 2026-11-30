# SPDX-License-Identifier: AGPL-3.0-or-later
"""assistant chat: thread titles, tool calls and superseded turns

Revision ID: 0042
Revises: 0040
Create Date: 2026-11-24 12:00:00

Several chats per project and specialist need a name (`assistant_threads.title`). A turn records
the tools the model used (`assistant_messages.tool_calls`) and a retry or an edit marks the turn it
replaces as `superseded` instead of deleting it, because it carries cost. Both tables already have
`workspace_id` and RLS (0002): nothing changes there.
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0042"
down_revision: str | None = "0040"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Only columns are added: the tables keep the RLS they got in 0002.
WORKSPACE_TABLES: list[str] = []


def upgrade() -> None:
    op.add_column("assistant_threads", sa.Column("title", sa.String(length=80), nullable=True))
    op.add_column(
        "assistant_messages",
        sa.Column(
            "tool_calls",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
    )
    op.add_column(
        "assistant_messages",
        sa.Column("superseded", sa.Boolean(), server_default=sa.false(), nullable=False),
    )


def downgrade() -> None:
    op.drop_column("assistant_messages", "superseded")
    op.drop_column("assistant_messages", "tool_calls")
    op.drop_column("assistant_threads", "title")
