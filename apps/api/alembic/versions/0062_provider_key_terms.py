# SPDX-License-Identifier: AGPL-3.0-or-later
"""provider key terms

Revision ID: 0062
Revises: 0061
Create Date: 2026-12-05 12:00:00

Whoever stores a provider key accepts a liability notice about the spend it can cause, and the
acceptance is recorded with the key: which version of the text, when, and by whom. Purely
additive: three nullable columns on `provider_keys` (NULL on keys stored before the notice
existed). `terms_accepted_by` points at the user and is cleared if the user is deleted, so the
version and the date outlive the account. Pods still running the previous version ignore the
columns, so a rollout or a rollback keeps working. The table keeps the RLS it already has.
Nothing to backfill. The downgrade forgets the recorded acceptances.
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "0062"
down_revision: str | None = "0061"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# No new table: provider_keys keeps the RLS it already has, so this migration lists none.
WORKSPACE_TABLES: list[str] = []


def upgrade() -> None:
    op.add_column("provider_keys", sa.Column("terms_version", sa.String(length=40), nullable=True))
    op.add_column(
        "provider_keys", sa.Column("terms_accepted_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        "provider_keys",
        sa.Column(
            "terms_accepted_by",
            sa.Text(),
            sa.ForeignKey("user.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )


def downgrade() -> None:
    op.drop_column("provider_keys", "terms_accepted_by")
    op.drop_column("provider_keys", "terms_accepted_at")
    op.drop_column("provider_keys", "terms_version")
