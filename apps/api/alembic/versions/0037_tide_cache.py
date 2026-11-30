# SPDX-License-Identifier: AGPL-3.0-or-later
"""tide cache

Revision ID: 0037
Revises: 0036
Create Date: 2026-11-24 10:00:00

`tide_cache` is UNLOGGED on purpose (CLAUDE.md: recomputable caches are UNLOGGED and the
migration says why). Every row is one HTTP call to the IHM tide service away from being rebuilt
(a port's predicted high and low waters for one UTC day, or the port list), so durability is
worth nothing: after a crash PostgreSQL truncates an UNLOGGED table and the next request
refetches. Skipping the WAL also keeps the upserts cheap.

It has NO `workspace_id` and NO row level security, deliberately: a row is what a public service
answered for a port and a day, with no project, user or workspace attached and nothing personal
in it, so two workspaces asking about the same port share one provider call. The app role gets
read and write access like any other table (the grant below).
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from lightwake_domain.persistence import rls

revision: str = "0037"
down_revision: str | None = "0036"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Instance-level cache, no workspace_id: no RLS. Declared empty for test_migrations_rls.
WORKSPACE_TABLES: list[str] = []


def upgrade() -> None:
    op.create_table(
        "tide_cache",
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("station", sa.String(length=32), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("provider", "station", "day", name=op.f("pk_tide_cache")),
        prefixes=["UNLOGGED"],
    )
    for stmt in rls.grant_statements():
        op.execute(stmt)


def downgrade() -> None:
    op.drop_table("tide_cache")
