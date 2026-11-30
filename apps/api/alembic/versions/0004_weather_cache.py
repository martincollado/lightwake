# SPDX-License-Identifier: AGPL-3.0-or-later
"""weather forecast cache

Revision ID: 0004
Revises: 0001
Create Date: 2026-11-22 12:00:00

The chain is deliberately written against 0001: other lanes add 0002 (assistant) and 0003 (MCP
OAuth). At merge this migration must be rebased onto the head of that chain (change
`down_revision`); nothing else in it depends on them.

`weather_cache` is UNLOGGED on purpose (CLAUDE.md: recomputable caches are UNLOGGED and the
migration says why). Everything in it is one HTTP call away from being rebuilt, so durability
is worth nothing: after a crash PostgreSQL truncates an UNLOGGED table and the next request
refetches the forecast. Skipping the WAL also keeps the frequent upserts cheap.

It has NO `workspace_id` and NO row level security, deliberately. It is not workspace data: a row
is what a public weather API answered for a ~1 km grid cell (coordinates rounded to 0.01 degrees),
with no project, user or workspace attached and nothing personal in it. Two workspaces asking
about the same place share one provider call. The app role gets read and write access like any
other table (the grant below), and nothing here can leak another workspace's data because
nothing here belongs to a workspace.
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from lightwake_domain.persistence import rls

revision: str = "0004"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# No workspace table: `weather_cache` is instance-level (provider data by grid cell, no
# workspace_id), so it carries no RLS. Declared empty on purpose for test_migrations_rls.
WORKSPACE_TABLES: list[str] = []


def upgrade() -> None:
    op.create_table(
        "weather_cache",
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("lat_e2", sa.Integer(), nullable=False),
        sa.Column("lon_e2", sa.Integer(), nullable=False),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("model", sa.String(length=64), nullable=False),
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
        sa.PrimaryKeyConstraint("provider", "lat_e2", "lon_e2", name=op.f("pk_weather_cache")),
        prefixes=["UNLOGGED"],
    )
    # 0001's grant ran before this table existed; it is idempotent and conditional.
    for stmt in rls.grant_statements():
        op.execute(stmt)


def downgrade() -> None:
    op.drop_table("weather_cache")
