# SPDX-License-Identifier: AGPL-3.0-or-later
"""narrators: a workspace registry of voices, and `narrator_id` on voice blocks and cues

Revision ID: 0063
Revises: 0062
Create Date: 2026-12-10 13:00:00

`narrators` is a registry of the people and AI voices a workspace narrates with, reusable across
projects. `kind` is 'human' or 'ai'; an AI narrator must carry the provider voice id
(`ai_voice_id`, e.g. an ElevenLabs voice) and may name the model (`ai_model`). `sample_asset_id`
points at an audio sample and is cleared if the asset goes away. A narrator is archived, never
deleted by the app (`archived_at`); the name is unique per workspace, case-insensitively, among
the live ones, so an archived name can be reused.

`voice_blocks.narrator_id` and `voice_cues.narrator_id` are nullable references with ON DELETE
SET NULL. The free-text `author` and `speaker` columns are untouched: nothing is migrated or
backfilled here, and a row without a narrator keeps working exactly as before.

Additive. `narrators` is a workspace table: ENABLE + FORCE row level security and the standard
policy, plus the grants to `lightwake_app`. The downgrade drops the two columns and the table
(the links are lost; the free text stays).
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

from lightwake_domain.persistence import rls

revision: str = "0063"
down_revision: str | None = "0062"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

WORKSPACE_TABLES = ["narrators"]


def _ts(name: str) -> sa.Column:
    return sa.Column(
        name, sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
    )


def upgrade() -> None:
    op.create_table(
        "narrators",
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("kind", sa.String(8), server_default=sa.text("'human'"), nullable=False),
        sa.Column("ai_voice_id", sa.String(120), nullable=True),
        sa.Column("ai_model", sa.String(80), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("sample_asset_id", sa.UUID(), nullable=True),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("workspace_id", sa.UUID(), nullable=False),
        _ts("created_at"),
        _ts("updated_at"),
        sa.CheckConstraint("kind IN ('human', 'ai')", name=op.f("ck_narrators_kind")),
        sa.CheckConstraint(
            "kind <> 'ai' OR ai_voice_id IS NOT NULL", name=op.f("ck_narrators_ai_needs_voice")
        ),
        sa.ForeignKeyConstraint(
            ["sample_asset_id"],
            ["assets.id"],
            name=op.f("fk_narrators_sample_asset_id_assets"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name=op.f("fk_narrators_workspace_id_workspaces"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_narrators")),
    )
    op.create_index(op.f("ix_narrators_workspace_id"), "narrators", ["workspace_id"])
    op.create_index(op.f("ix_narrators_sample_asset_id"), "narrators", ["sample_asset_id"])
    # one live narrator per name in a workspace (case-insensitive); archived ones free the name
    op.create_index(
        "uq_narrators_live_name",
        "narrators",
        ["workspace_id", sa.text("lower(name)")],
        unique=True,
        postgresql_where=sa.text("archived_at IS NULL"),
    )

    for table in ("voice_blocks", "voice_cues"):
        op.add_column(table, sa.Column("narrator_id", sa.UUID(), nullable=True))
        op.create_foreign_key(
            op.f(f"fk_{table}_narrator_id_narrators"),
            table,
            "narrators",
            ["narrator_id"],
            ["id"],
            ondelete="SET NULL",
        )
        op.create_index(op.f(f"ix_{table}_narrator_id"), table, ["narrator_id"])

    for stmt in [*rls.enable_statements(WORKSPACE_TABLES, core=False), *rls.grant_statements()]:
        op.execute(stmt)


def downgrade() -> None:
    for table in ("voice_cues", "voice_blocks"):
        op.drop_index(op.f(f"ix_{table}_narrator_id"), table_name=table)
        op.drop_constraint(op.f(f"fk_{table}_narrator_id_narrators"), table, type_="foreignkey")
        op.drop_column(table, "narrator_id")
    for stmt in rls.disable_statements(WORKSPACE_TABLES, core=False):
        op.execute(stmt)
    op.drop_table("narrators")
