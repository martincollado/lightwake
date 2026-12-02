# SPDX-License-Identifier: AGPL-3.0-or-later
"""integration last test

Revision ID: 0057
Revises: 0056
Create Date: 2026-12-02 16:00:00

Settings > Integrations (ADR-047, Pen E96b-f) says whether the stored credential was tested and
how it went ("Conectada · probada hoy a las 12:41", "Clave rechazada: respondió 401"). Purely
additive: three nullable columns on `workspace_integrations` hold the result code of the last
connection test (`ok`, `invalid`, `unreachable`, `vertex_*`), the provider's HTTP status when there
was one, and when it ran. NULL means "never tested" (every row before this migration). Pods still
running the previous version ignore the columns, so a rollout or a rollback keeps working. The
table keeps the RLS 0052 gave it. Nothing to backfill. The downgrade forgets the test results.
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "0057"
down_revision: str | None = "0056"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# No new table: workspace_integrations keeps the RLS 0052 gave it, so this migration lists none.
WORKSPACE_TABLES: list[str] = []


def upgrade() -> None:
    op.add_column(
        "workspace_integrations", sa.Column("last_test_result", sa.String(length=40), nullable=True)
    )
    op.add_column(
        "workspace_integrations", sa.Column("last_test_status", sa.Integer(), nullable=True)
    )
    op.add_column(
        "workspace_integrations",
        sa.Column("last_tested_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("workspace_integrations", "last_tested_at")
    op.drop_column("workspace_integrations", "last_test_status")
    op.drop_column("workspace_integrations", "last_test_result")
