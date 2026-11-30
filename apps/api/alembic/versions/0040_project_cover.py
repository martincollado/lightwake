# SPDX-License-Identifier: AGPL-3.0-or-later
"""project cover

Revision ID: 0040
Revises: 0039
Create Date: 2026-11-24 12:00:00

`projects.cover_asset_id` is the image shown on the project card. It points at an asset the
project already uses (a storyboard frame, a reference or a scouting photo); the service checks
that. ON DELETE SET NULL: deleting the image never deletes the project, it only loses its cover.
`projects` already has row level security; a new column needs nothing more.
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "0040"
down_revision: str | None = "0039"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# No new table: `projects` was protected by the migration that created it.
WORKSPACE_TABLES: list[str] = []


def upgrade() -> None:
    op.add_column("projects", sa.Column("cover_asset_id", sa.UUID(), nullable=True))
    op.create_foreign_key(
        op.f("fk_projects_cover_asset_id_assets"),
        "projects",
        "assets",
        ["cover_asset_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(op.f("ix_projects_cover_asset_id"), "projects", ["cover_asset_id"])


def downgrade() -> None:
    op.drop_index(op.f("ix_projects_cover_asset_id"), table_name="projects")
    op.drop_constraint(op.f("fk_projects_cover_asset_id_assets"), "projects", type_="foreignkey")
    op.drop_column("projects", "cover_asset_id")
