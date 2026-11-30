# SPDX-License-Identifier: AGPL-3.0-or-later
"""assistant traces: trace id and feedback on messages, trace id on generations

Revision ID: 0048
Revises: 0047
Create Date: 2026-11-26 23:00:00

Assistant turns are traced to Lens (ADR-040 addendum). The OpenTelemetry trace id of a turn is kept
on its answer (`assistant_messages.trace_id`) and on the spend row it produced
(`generations.trace_id`), so the platform can link to the trace and attach feedback to it. A
person's thumbs up/down on an answer (`feedback_score`: 1 up, 0 down; `feedback_comment`) lives on
the answer itself: a thread belongs to one person, so one answer has at most one feedback.

All columns are nullable (messages and generations made before this have none). The tables keep the
`workspace_id` and RLS they already have: nothing changes there. Nothing to backfill.
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "0048"
down_revision: str | None = "0047"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Only columns are added: the tables keep the RLS they got earlier.
WORKSPACE_TABLES: list[str] = []


def upgrade() -> None:
    op.add_column("assistant_messages", sa.Column("trace_id", sa.String(length=32), nullable=True))
    op.add_column(
        "assistant_messages", sa.Column("feedback_score", sa.SmallInteger(), nullable=True)
    )
    op.add_column("assistant_messages", sa.Column("feedback_comment", sa.Text(), nullable=True))
    op.add_column(
        "assistant_messages",
        sa.Column("feedback_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_check_constraint(
        op.f("ck_assistant_messages_feedback_score"),
        "assistant_messages",
        "feedback_score IS NULL OR feedback_score IN (0, 1)",
    )
    op.add_column("generations", sa.Column("trace_id", sa.String(length=32), nullable=True))


def downgrade() -> None:
    op.drop_column("generations", "trace_id")
    op.drop_constraint(
        op.f("ck_assistant_messages_feedback_score"), "assistant_messages", type_="check"
    )
    op.drop_column("assistant_messages", "feedback_at")
    op.drop_column("assistant_messages", "feedback_comment")
    op.drop_column("assistant_messages", "feedback_score")
    op.drop_column("assistant_messages", "trace_id")
