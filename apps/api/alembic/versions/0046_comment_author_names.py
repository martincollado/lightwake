# SPDX-License-Identifier: AGPL-3.0-or-later
"""comment authors who are not members keep their display name

Revision ID: 0046
Revises: 0045
Create Date: 2026-11-25 10:00:00

Importing an exported project brings its comment threads (ADR-038 v2). An author, creator or
resolver is linked to the member with the same email; when nobody here has it, the person is kept
as a plain display name and is NEVER given an account or access. Three nullable columns hold that
name (`comments.author_name`, `comment_threads.created_by_name` and `resolved_by_name`). The
member link always wins over the name. Nothing to backfill; the tables keep the RLS from 0044.
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "0046"
down_revision: str | None = "0045"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

WORKSPACE_TABLES: list[str] = []


def upgrade() -> None:
    op.add_column("comments", sa.Column("author_name", sa.String(length=200), nullable=True))
    op.add_column(
        "comment_threads", sa.Column("created_by_name", sa.String(length=200), nullable=True)
    )
    op.add_column(
        "comment_threads", sa.Column("resolved_by_name", sa.String(length=200), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("comment_threads", "resolved_by_name")
    op.drop_column("comment_threads", "created_by_name")
    op.drop_column("comments", "author_name")
