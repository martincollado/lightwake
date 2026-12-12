# SPDX-License-Identifier: AGPL-3.0-or-later
"""jobs: the stale-job requeue reaches an index (`ix_jobs_running_updated`)

Revision ID: 0066
Revises: 0065
Create Date: 2026-12-12 22:00:00

The worker gives back jobs left `running` by a worker that died with
`UPDATE jobs ... WHERE status = 'running' AND updated_at < :cutoff`. Nothing indexed that
predicate (`ix_jobs_pending` only covers `status = 'pending'`), so every pass read the whole
table. `jobs` is never pruned: done and failed jobs stay with their payload and result.

Measured on a stg laboratory copy of the schema with 1,000,000 jobs (about a year of history at a
modest volume): 3.6-4.2 s per pass, a sequential scan of 650 MB. With this partial index the same
statement is an index scan over the handful of running jobs. In production today the table is
small (hundreds of rows), so this is protection for when it grows, not a fix for a slow page.

Partial on `status = 'running'`, which is a literal in the worker's statement, so the planner can
match it whatever plan it caches. A few running jobs at a time: the index stays tiny.

Plain `CREATE INDEX`, not `CONCURRENTLY`: the table is small today and the lock lasts
milliseconds; no migration here runs outside a transaction. The downgrade drops it.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0066"
down_revision: str | None = "0065"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Only an index: no new table, no RLS change.
WORKSPACE_TABLES: list[str] = []


def upgrade() -> None:
    op.create_index(
        "ix_jobs_running_updated",
        "jobs",
        ["updated_at"],
        postgresql_where="status = 'running'",
    )


def downgrade() -> None:
    op.drop_index("ix_jobs_running_updated", table_name="jobs")
