# SPDX-License-Identifier: AGPL-3.0-or-later
"""drone briefings

Revision ID: 0058
Revises: 0057
Create Date: 2026-12-02 20:00:00

`drone_briefings` (ADR-047, lightwake-private-history#49): the last answer of Aerset's drone briefing for a point and a
day, per workspace. Per workspace and not instance-level like `weather_cache`, because each answer
was paid for by one studio's Aerset allowance with its own key. It holds the view Lightwake shows,
keyed by coordinates rounded to four decimals and the date: no project, location name or person.
ENABLE + FORCE row level security and the standard policy.

Who reads it: the drone briefing service (`services.drone_briefing`) and nothing else, reached from
the API route of a location and from the assistant's read tool (`ToolRunner`, inside
`workspace_scope`). The worker, the MCP server, the dossier and the exports do not read it. The
downgrade drops the table (the stored answers are lost; Aerset can be asked again).
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from lightwake_domain.persistence import rls

revision: str = "0058"
down_revision: str | None = "0057"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

WORKSPACE_TABLES = ["drone_briefings"]


def _ts(name: str) -> sa.Column:
    return sa.Column(
        name, sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
    )


def upgrade() -> None:
    op.create_table(
        "drone_briefings",
        sa.Column("lat_e4", sa.Integer(), nullable=False),
        sa.Column("lon_e4", sa.Integer(), nullable=False),
        sa.Column("on_date", sa.Date(), nullable=False),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("payload", postgresql.JSONB(), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("workspace_id", sa.UUID(), nullable=False),
        _ts("created_at"),
        _ts("updated_at"),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name=op.f("fk_drone_briefings_workspace_id_workspaces"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_drone_briefings")),
        sa.UniqueConstraint(
            "workspace_id",
            "lat_e4",
            "lon_e4",
            "on_date",
            name=op.f("uq_drone_briefings_workspace_id"),
        ),
    )
    op.create_index(op.f("ix_drone_briefings_workspace_id"), "drone_briefings", ["workspace_id"])

    for stmt in [*rls.enable_statements(WORKSPACE_TABLES, core=False), *rls.grant_statements()]:
        op.execute(stmt)


def downgrade() -> None:
    for stmt in rls.disable_statements(WORKSPACE_TABLES, core=False):
        op.execute(stmt)
    op.drop_table("drone_briefings")
