# SPDX-License-Identifier: AGPL-3.0-or-later
"""voice studio: takes of the dubbing convention (voice_cues) and recording columns (ADR-029)

Revision ID: 0032
Revises: 0031
Create Date: 2026-11-23 12:00:00

`voice_cues` is new (workspace_id, ENABLE + FORCE row level security, standard policy): one row
per existing voice block covering its whole text, so nothing changes until someone splits a block.
`voice_takes` gains the cue it hangs from (null = whole-block take, every existing row), its number,
source, placement, slot offset, voice window, capture and measurements, notes and the punch-in
columns. The single "one active take per block" index is replaced by one per cue and one per block
among the block takes.
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from lightwake_domain.persistence import rls

revision: str = "0032"
down_revision: str | None = "0031"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

WORKSPACE_TABLES = ["voice_cues"]
S = sa.Numeric(9, 3)


def _ts(name: str) -> sa.Column:
    return sa.Column(
        name, sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
    )


def upgrade() -> None:
    op.create_table(
        "voice_cues",
        sa.Column("block_id", sa.UUID(), nullable=False),
        sa.Column("order", sa.Integer(), nullable=False),
        sa.Column("text_start", sa.Integer(), nullable=False),
        sa.Column("text_end", sa.Integer(), nullable=False),
        sa.Column("tc_in_s", S, nullable=True),
        sa.Column("tc_out_s", S, nullable=True),
        sa.Column("speaker", sa.String(length=200), nullable=True),
        sa.Column("direction", sa.Text(), nullable=True),
        sa.Column("marks", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("retake_request", sa.Text(), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        _ts("created_at"),
        _ts("updated_at"),
        sa.Column("workspace_id", sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(
            ["block_id"],
            ["voice_blocks.id"],
            name=op.f("fk_voice_cues_block_id_voice_blocks"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name=op.f("fk_voice_cues_workspace_id_workspaces"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_voice_cues")),
        sa.UniqueConstraint(
            "block_id",
            "order",
            name=op.f("uq_voice_cues_block_id"),
            deferrable=True,
            initially="DEFERRED",
        ),
    )
    for col in ("block_id", "workspace_id"):
        op.create_index(op.f(f"ix_voice_cues_{col}"), "voice_cues", [col])
    # one cue per existing block, covering its whole text
    op.execute(
        """
        INSERT INTO voice_cues (id, workspace_id, block_id, "order", text_start, text_end)
        SELECT gen_random_uuid(), workspace_id, id, 1, 0, char_length(text) FROM voice_blocks
        """
    )

    op.add_column("voice_takes", sa.Column("cue_id", sa.UUID(), nullable=True))
    op.add_column("voice_takes", sa.Column("take_number", sa.Integer(), nullable=True))
    op.add_column(
        "voice_takes",
        sa.Column("source", sa.String(length=12), server_default="uploaded", nullable=False),
    )
    op.add_column(
        "voice_takes",
        sa.Column("placement", sa.String(length=8), server_default="measured", nullable=False),
    )
    for name in ("slot_offset_s", "speech_start_s", "speech_end_s"):
        op.add_column("voice_takes", sa.Column(name, S, nullable=True))
    for name in ("capture", "measurements"):
        op.add_column(
            "voice_takes", sa.Column(name, postgresql.JSONB(astext_type=sa.Text()), nullable=True)
        )
    for name in ("note", "director_note", "direction_given"):
        op.add_column("voice_takes", sa.Column(name, sa.Text(), nullable=True))
    op.add_column("voice_takes", sa.Column("punch_of_take_id", sa.UUID(), nullable=True))
    op.add_column("voice_takes", sa.Column("punch_in_s", S, nullable=True))
    op.add_column("voice_takes", sa.Column("punch_out_s", S, nullable=True))
    op.create_foreign_key(
        op.f("fk_voice_takes_cue_id_voice_cues"),
        "voice_takes",
        "voice_cues",
        ["cue_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_foreign_key(
        op.f("fk_voice_takes_punch_of_take_id_voice_takes"),
        "voice_takes",
        "voice_takes",
        ["punch_of_take_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.create_index(op.f("ix_voice_takes_cue_id"), "voice_takes", ["cue_id"])
    op.create_index(op.f("ix_voice_takes_punch_of_take_id"), "voice_takes", ["punch_of_take_id"])

    op.execute(
        """
        UPDATE voice_takes SET source = CASE WHEN generation_id IS NOT NULL
            THEN 'generated' ELSE 'uploaded' END
        """
    )
    op.execute(
        """
        UPDATE voice_takes t SET take_number = n.rn
        FROM (
            SELECT id, row_number() OVER (PARTITION BY block_id ORDER BY created_at, id) AS rn
            FROM voice_takes
        ) n WHERE n.id = t.id
        """
    )

    op.create_check_constraint(
        op.f("ck_voice_takes_punch_triple"),
        "voice_takes",
        "(punch_of_take_id IS NULL AND punch_in_s IS NULL AND punch_out_s IS NULL) OR "
        "(punch_of_take_id IS NOT NULL AND punch_in_s IS NOT NULL AND punch_out_s IS NOT NULL)",
    )
    op.create_check_constraint(
        op.f("ck_voice_takes_punch_not_active"),
        "voice_takes",
        "punch_of_take_id IS NULL OR NOT active",
    )
    op.drop_index("uq_voice_takes_active", table_name="voice_takes")
    op.create_index(
        "uq_voice_takes_active_cue",
        "voice_takes",
        ["cue_id"],
        unique=True,
        postgresql_where=sa.text("active AND cue_id IS NOT NULL"),
    )
    op.create_index(
        "uq_voice_takes_active_block",
        "voice_takes",
        ["block_id"],
        unique=True,
        postgresql_where=sa.text("active AND cue_id IS NULL"),
    )
    op.create_index(
        "uq_voice_takes_block_number",
        "voice_takes",
        ["block_id", "take_number"],
        unique=True,
        postgresql_where=sa.text("cue_id IS NULL AND take_number IS NOT NULL"),
    )
    op.create_index(
        "uq_voice_takes_cue_number",
        "voice_takes",
        ["cue_id", "take_number"],
        unique=True,
        postgresql_where=sa.text("cue_id IS NOT NULL AND take_number IS NOT NULL"),
    )
    for stmt in [*rls.enable_statements(WORKSPACE_TABLES, core=False), *rls.grant_statements()]:
        op.execute(stmt)


def downgrade() -> None:
    for stmt in rls.disable_statements(WORKSPACE_TABLES, core=False):
        op.execute(stmt)
    # Takes hanging from a cue go back to be block takes; keep at most one active per block.
    op.execute(
        """
        DELETE FROM voice_takes WHERE punch_of_take_id IS NOT NULL
        """
    )
    for name in (
        "uq_voice_takes_cue_number",
        "uq_voice_takes_block_number",
        "uq_voice_takes_active_block",
        "uq_voice_takes_active_cue",
    ):
        op.drop_index(name, table_name="voice_takes")
    op.execute(
        """
        UPDATE voice_takes SET active = false WHERE active AND id NOT IN (
            SELECT DISTINCT ON (block_id) id FROM voice_takes WHERE active
            ORDER BY block_id, (cue_id IS NULL) DESC, created_at
        )
        """
    )
    op.create_index(
        "uq_voice_takes_active",
        "voice_takes",
        ["block_id"],
        unique=True,
        postgresql_where=sa.text("active"),
    )
    op.drop_constraint(op.f("ck_voice_takes_punch_not_active"), "voice_takes", type_="check")
    op.drop_constraint(op.f("ck_voice_takes_punch_triple"), "voice_takes", type_="check")
    op.drop_index(op.f("ix_voice_takes_punch_of_take_id"), table_name="voice_takes")
    op.drop_index(op.f("ix_voice_takes_cue_id"), table_name="voice_takes")
    op.drop_constraint(
        op.f("fk_voice_takes_punch_of_take_id_voice_takes"), "voice_takes", type_="foreignkey"
    )
    op.drop_constraint(op.f("fk_voice_takes_cue_id_voice_cues"), "voice_takes", type_="foreignkey")
    for name in (
        "punch_out_s",
        "punch_in_s",
        "punch_of_take_id",
        "direction_given",
        "director_note",
        "note",
        "measurements",
        "capture",
        "speech_end_s",
        "speech_start_s",
        "slot_offset_s",
        "placement",
        "source",
        "take_number",
        "cue_id",
    ):
        op.drop_column("voice_takes", name)
    op.drop_table("voice_cues")
