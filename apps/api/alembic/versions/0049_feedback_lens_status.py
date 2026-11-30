# SPDX-License-Identifier: AGPL-3.0-or-later
"""assistant feedback: whether it reached Lens

Revision ID: 0049
Revises: 0048
Create Date: 2026-11-27 00:00:00

A person's thumbs on an answer (0048) is forwarded to Lens in the background (ADR-040 addendum). The
forward never blocks the request, so its outcome is kept on the answer: `feedback_lens_status`
(`sent`, `failed` or `skipped`; null while it is pending or when the answer has no feedback) and
`feedback_lens_at` (when the last attempt finished). Both are nullable; nothing to backfill, and the
table keeps the `workspace_id` and RLS it already has.
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "0049"
down_revision: str | None = "0048"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Only columns are added: the table keeps the RLS it got earlier.
WORKSPACE_TABLES: list[str] = []


def upgrade() -> None:
    op.add_column(
        "assistant_messages", sa.Column("feedback_lens_status", sa.String(length=12), nullable=True)
    )
    op.add_column(
        "assistant_messages",
        sa.Column("feedback_lens_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_check_constraint(
        op.f("ck_assistant_messages_feedback_lens_status"),
        "assistant_messages",
        "feedback_lens_status IS NULL OR feedback_lens_status IN ('sent', 'failed', 'skipped')",
    )


def downgrade() -> None:
    op.drop_constraint(
        op.f("ck_assistant_messages_feedback_lens_status"), "assistant_messages", type_="check"
    )
    op.drop_column("assistant_messages", "feedback_lens_at")
    op.drop_column("assistant_messages", "feedback_lens_status")
