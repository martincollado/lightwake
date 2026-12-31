# SPDX-License-Identifier: AGPL-3.0-or-later
"""archive and delete a project without losing its stage or what it spent

Revision ID: 0072
Revises: 0071
Create Date: 2026-12-31 12:00:00

- `generations.project_id` goes from ON DELETE CASCADE to SET NULL. Deleting a project erased its
  generations and, with them, money already spent: the month's total went down and the monthly cap
  and the daily limits gave it back.
- `generations.deleted_project_title`: the title of the project a kept generation belonged to. A
  generation with no project belongs to the whole workspace (a gear sheet); this column tells the
  two apart, so what a deleted project spent stays the owner's and is not shown to everyone.
- `projects.archived_from`: the status a project had when it was archived, so that recovering it
  puts back the one it had. NULL on a project archived before this.
- `projects.archived_at`: when, for the list of archived projects.

The three columns are nullable with no default: no table rewrite. No new table: `generations` and
`projects` keep their RLS. The downgrade drops the columns and restores the cascade (the generations
of projects already deleted stay, with no project).
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "0072"
down_revision: str | None = "0071"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# No new table, no RLS change.
WORKSPACE_TABLES: list[str] = []

FK = "fk_generations_project_id_projects"


def _project_fk(ondelete: str) -> None:
    op.drop_constraint(op.f(FK), "generations", type_="foreignkey")
    op.create_foreign_key(
        op.f(FK), "generations", "projects", ["project_id"], ["id"], ondelete=ondelete
    )


def upgrade() -> None:
    # projects is read by almost every request: do not queue behind a long transaction (and make
    # everyone queue behind us); a timeout fails the migration job, which retries.
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.add_column("projects", sa.Column("archived_from", sa.String(16), nullable=True))
    op.add_column("projects", sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("generations", sa.Column("deleted_project_title", sa.String(300), nullable=True))
    _project_fk("SET NULL")


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    _project_fk("CASCADE")
    op.drop_column("generations", "deleted_project_title")
    op.drop_column("projects", "archived_at")
    op.drop_column("projects", "archived_from")
