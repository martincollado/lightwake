# SPDX-License-Identifier: AGPL-3.0-or-later
"""shot takes: the rushes of a project, with their still, rating and montage position

Revision ID: 0030
Revises: 0020
Create Date: 2026-11-22 20:00:00

One table, `shot_takes`, with `workspace_id` and ENABLE + FORCE row level security with the
standard policy. `shot_id` is SET NULL on delete so a snapshot restore (which recreates shots)
never loses a rating. `montage_pos` holds the montage order (null = not in it). The unique key
`(project_id, source_ref, in_s, out_s)` makes the runner's upload idempotent.
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

from lightwake_domain.persistence import rls

revision: str = "0030"
down_revision: str | None = "0020"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

WORKSPACE_TABLES = ["shot_takes"]


def _ts(name: str) -> sa.Column:
    return sa.Column(
        name, sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
    )


def upgrade() -> None:
    op.create_table(
        "shot_takes",
        sa.Column("project_id", sa.UUID(), nullable=False),
        sa.Column("shot_id", sa.UUID(), nullable=True),
        sa.Column("source_ref", sa.Text(), nullable=False),
        sa.Column("clip_name", sa.String(length=300), nullable=False),
        sa.Column("in_s", sa.Numeric(precision=9, scale=3), nullable=False),
        sa.Column("out_s", sa.Numeric(precision=9, scale=3), nullable=False),
        sa.Column("rating", sa.SmallInteger(), server_default=sa.text("0"), nullable=False),
        sa.Column("best", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("metaphor", sa.Text(), nullable=True),
        sa.Column("thumbnail_asset_id", sa.UUID(), nullable=True),
        sa.Column("montage_pos", sa.Integer(), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        _ts("created_at"),
        _ts("updated_at"),
        sa.Column("workspace_id", sa.UUID(), nullable=False),
        sa.CheckConstraint("in_s >= 0 AND out_s > in_s", name=op.f("ck_shot_takes_range")),
        sa.CheckConstraint("rating BETWEEN 0 AND 5", name=op.f("ck_shot_takes_rating")),
        sa.CheckConstraint(
            "montage_pos IS NULL OR montage_pos >= 0", name=op.f("ck_shot_takes_montage_pos")
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name=op.f("fk_shot_takes_project_id_projects"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["shot_id"],
            ["shots.id"],
            name=op.f("fk_shot_takes_shot_id_shots"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["thumbnail_asset_id"],
            ["assets.id"],
            name=op.f("fk_shot_takes_thumbnail_asset_id_assets"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name=op.f("fk_shot_takes_workspace_id_workspaces"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_shot_takes")),
        sa.UniqueConstraint(
            "project_id", "source_ref", "in_s", "out_s", name=op.f("uq_shot_takes_project_id")
        ),
    )
    op.create_index(op.f("ix_shot_takes_project_id"), "shot_takes", ["project_id"])
    op.create_index(op.f("ix_shot_takes_shot_id"), "shot_takes", ["shot_id"])
    op.create_index(op.f("ix_shot_takes_thumbnail_asset_id"), "shot_takes", ["thumbnail_asset_id"])
    op.create_index(op.f("ix_shot_takes_workspace_id"), "shot_takes", ["workspace_id"])
    op.create_index("ix_shot_takes_project_montage", "shot_takes", ["project_id", "montage_pos"])
    for stmt in [*rls.enable_statements(WORKSPACE_TABLES, core=False), *rls.grant_statements()]:
        op.execute(stmt)


def downgrade() -> None:
    for stmt in rls.disable_statements(WORKSPACE_TABLES, core=False):
        op.execute(stmt)
    op.drop_table("shot_takes")
