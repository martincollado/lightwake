# SPDX-License-Identifier: AGPL-3.0-or-later
"""files of deleted workspaces waiting to be removed from object storage

Revision ID: 0054
Revises: 0053
Create Date: 2026-12-01 12:00:00

Deleting a workspace (today: with the account of its only member) removes its rows by cascade, but
its files stay in object storage under `<workspace id>/`. `storage_purges` is the durable note that
they still have to go: written in the same transaction that deletes the workspace, read by the
worker, which removes the objects and then the row. It cannot be a `jobs` row, because `jobs` goes
away with the workspace.

It has NO `workspace_id` (the workspace no longer exists), so no workspace policy; it has FORCE row
level security with NO policy at all, so the app role sees and writes nothing even though later
migrations re-grant writes on all tables. Only the owner role (BYPASSRLS) uses it.
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

from lightwake_domain.persistence import rls

revision: str = "0054"
down_revision: str | None = "0053"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Instance-level, no workspace_id: no workspace policy. Declared empty for test_migrations_rls.
WORKSPACE_TABLES: list[str] = []


def upgrade() -> None:
    op.create_table(
        "storage_purges",
        sa.Column("purged_workspace_id", sa.UUID(), nullable=False),
        sa.Column(
            "requested_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("purged_workspace_id", name=op.f("pk_storage_purges")),
    )
    for stmt in rls.owner_only_statements(["storage_purges"]):
        op.execute(stmt)


def downgrade() -> None:
    op.drop_table("storage_purges")
