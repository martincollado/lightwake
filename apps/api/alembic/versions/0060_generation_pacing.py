# SPDX-License-Identifier: AGPL-3.0-or-later
"""generation pacing: the worker spaces paid calls per provider and model (E2E-08)

Revision ID: 0060
Revises: 0059
Create Date: 2026-12-07 10:00:00

Approved generations are run by the worker's job queue instead of the browser, so a batch of 23
images no longer hits a provider's per-minute quota all at once. `generation_pacing` keeps, per
provider bucket, when the next call may start. A provider the instance serves (Vertex) has ONE
quota for every workspace, so the table is instance-level: the bucket is `<provider>/<model>`, or
`ws:<workspace id>/<provider>/<model>` for a workspace's own key. It has NO `workspace_id`, so no
workspace policy; FORCE row level security with NO policy at all (like `storage_purges`), so the
app role reads and writes nothing even though migrations re-grant writes on all tables. Only the
worker's owner role (BYPASSRLS) uses it.

`ix_jobs_run_generation` finds the run of a generation (`payload->>'generation_id'`) without
reading every job of the workspace: the spend page asks for it while a run is in progress.
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

from lightwake_domain.persistence import rls

revision: str = "0060"
down_revision: str | None = "0059"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Instance-level, no workspace_id: no workspace policy. Declared empty for test_migrations_rls.
WORKSPACE_TABLES: list[str] = []


def upgrade() -> None:
    op.create_table(
        "generation_pacing",
        sa.Column("bucket", sa.String(length=240), nullable=False),
        sa.Column("next_start_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("bucket", name=op.f("pk_generation_pacing")),
    )
    for stmt in rls.owner_only_statements(["generation_pacing"]):
        op.execute(stmt)
    op.create_index(
        "ix_jobs_run_generation",
        "jobs",
        [sa.text("(payload ->> 'generation_id')")],
        postgresql_where=sa.text("kind = 'run_generation'"),
    )


def downgrade() -> None:
    op.drop_index("ix_jobs_run_generation", table_name="jobs")
    op.drop_table("generation_pacing")
