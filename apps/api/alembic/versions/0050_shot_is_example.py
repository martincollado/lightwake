# SPDX-License-Identifier: AGPL-3.0-or-later
"""example shots: `shots.is_example` (project templates, ADR-043)

Revision ID: 0050
Revises: 0049
Create Date: 2026-11-28 12:00:00

A project made from a template brings example shots. They are marked with `is_example` so the
shooting guide and the dossier leave them out, and so one call can delete the ones nobody
adopted. The flag turns false when a person edits the shot. Additive: a NOT NULL column with a
false default, so every existing shot stays a real one and nothing needs a backfill. The table
keeps the `workspace_id` and RLS it already has.
The downgrade drops the column (which shots were examples is lost; the shots stay).
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "0050"
down_revision: str | None = "0049"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Only a column is added: `shots` keeps the RLS it got in 0001.
WORKSPACE_TABLES: list[str] = []


def upgrade() -> None:
    op.add_column(
        "shots",
        sa.Column("is_example", sa.Boolean(), nullable=False, server_default=sa.false()),
    )


def downgrade() -> None:
    op.drop_column("shots", "is_example")
