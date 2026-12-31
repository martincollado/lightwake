# SPDX-License-Identifier: AGPL-3.0-or-later
"""projects: the default narrator (`projects.default_narrator_id`)

Revision ID: 0070
Revises: 0069
Create Date: 2026-12-31 12:00:00

The narrator every voice block of the project inherits unless a block or a cue has its own. It
points at a row of the workspace's `narrators` registry (0063) with ON DELETE SET NULL: deleting a
narrator leaves the project without a default.

Additive: a nullable column, nothing is backfilled, so every existing project has no default. No
new table: `projects` keeps its RLS. The downgrade drops the column (the choices are lost).
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "0070"
down_revision: str | None = "0069"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# No new table, no RLS change.
WORKSPACE_TABLES: list[str] = []


def upgrade() -> None:
    # projects is read by almost every request: do not queue behind a long transaction (and make
    # everyone queue behind us); a timeout fails the migration job, which retries.
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.add_column("projects", sa.Column("default_narrator_id", sa.UUID(), nullable=True))
    op.create_foreign_key(
        op.f("fk_projects_default_narrator_id_narrators"),
        "projects",
        "narrators",
        ["default_narrator_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(op.f("ix_projects_default_narrator_id"), "projects", ["default_narrator_id"])


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.drop_index(op.f("ix_projects_default_narrator_id"), table_name="projects")
    op.drop_constraint(
        op.f("fk_projects_default_narrator_id_narrators"), "projects", type_="foreignkey"
    )
    op.drop_column("projects", "default_narrator_id")
