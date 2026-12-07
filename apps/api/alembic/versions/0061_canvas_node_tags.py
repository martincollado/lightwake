# SPDX-License-Identifier: AGPL-3.0-or-later
"""canvas node tags

Revision ID: 0061
Revises: 0060
Create Date: 2026-12-07 10:00:00

Free tags on a canvas node (Pen E104a-c): the owner tags cards on the board and «Ordenar por
etiquetas» lays them out in one column per tag. Tags are board organisation only (ADR-008: the
canvas is layout), so they live on the node and never on the shot or the other domain rows. The
order of the array is meaningful: a node with several tags goes to the column of its first one, so
nothing sorts or rewrites it. Purely additive: `tags text[] NOT NULL DEFAULT '{}'`, every existing
node starts untagged and pods still running the previous version ignore the column, so a rollout or
a rollback keeps working. The table keeps the RLS it already has. The downgrade forgets the tags.
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0061"
down_revision: str | None = "0060"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# No new table: canvas_nodes keeps its RLS, so this migration lists none.
WORKSPACE_TABLES: list[str] = []


def upgrade() -> None:
    # canvas_nodes is read by every board: do not queue behind a long transaction (and make the
    # board queue behind us); a timeout fails the migration job, which retries.
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.add_column(
        "canvas_nodes",
        sa.Column(
            "tags",
            postgresql.ARRAY(sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::text[]"),
        ),
    )


def downgrade() -> None:
    op.drop_column("canvas_nodes", "tags")
