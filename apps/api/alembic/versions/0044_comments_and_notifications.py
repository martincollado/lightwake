# SPDX-License-Identifier: AGPL-3.0-or-later
"""comments, notifications and their preferences (ADR-038 v2)

Revision ID: 0044
Revises: 0043
Create Date: 2026-11-24 22:00:00

Four tables, all with `workspace_id`, ENABLE + FORCE row level security and the standard policy:

- `comment_threads`: a conversation anchored to a row of the domain (`anchor_kind` + `target_id`,
  deliberately NOT a foreign key: deleting the row archives the thread, it does not take it along)
  or to an empty spot of the canvas (`canvas_x`, `canvas_y`). `status` is open, resolved or
  archived (`prev_status` remembers what it was, so a restore brings it back as it was).
- `comments`: the messages (soft delete, mentions as an array of member ids).
- `notifications`: one row per person and event, with a partial index for the unread ones.
- `notification_prefs`: per person and kind, in the app and by email.

Nothing to backfill. The downgrade drops the four tables.
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from lightwake_domain.persistence import rls

revision: str = "0044"
down_revision: str | None = "0043"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

WORKSPACE_TABLES = ["comment_threads", "comments", "notifications", "notification_prefs"]


def _ts(name: str) -> sa.Column:
    return sa.Column(
        name, sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
    )


def _fk(table: str, column: str, target: str, ondelete: str = "CASCADE") -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        [column],
        [f"{target}.id"],
        name=op.f(f"fk_{table}_{column}_{target}"),
        ondelete=ondelete,
    )


def upgrade() -> None:
    op.create_table(
        "comment_threads",
        sa.Column("project_id", sa.UUID(), nullable=False),
        sa.Column("anchor_kind", sa.String(length=16), nullable=False),
        sa.Column("target_id", sa.UUID(), nullable=True),
        sa.Column("field", sa.String(length=60), nullable=True),
        sa.Column("canvas_x", sa.Numeric(12, 2), nullable=True),
        sa.Column("canvas_y", sa.Numeric(12, 2), nullable=True),
        sa.Column("status", sa.String(length=10), server_default="open", nullable=False),
        sa.Column("prev_status", sa.String(length=10), nullable=True),
        sa.Column("created_by", sa.UUID(), nullable=True),
        sa.Column("resolved_by", sa.UUID(), nullable=True),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("workspace_id", sa.UUID(), nullable=False),
        _ts("created_at"),
        _ts("updated_at"),
        _fk("comment_threads", "workspace_id", "workspaces"),
        _fk("comment_threads", "project_id", "projects"),
        _fk("comment_threads", "created_by", "members", "SET NULL"),
        _fk("comment_threads", "resolved_by", "members", "SET NULL"),
        sa.CheckConstraint(
            "status IN ('open', 'resolved', 'archived')", name=op.f("ck_comment_threads_status")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_comment_threads")),
    )
    for col in ("workspace_id", "project_id", "created_by", "resolved_by"):
        op.create_index(op.f(f"ix_comment_threads_{col}"), "comment_threads", [col])
    op.create_index(
        "ix_comment_threads_project_target",
        "comment_threads",
        ["project_id", "anchor_kind", "target_id"],
    )

    op.create_table(
        "comments",
        sa.Column("thread_id", sa.UUID(), nullable=False),
        sa.Column("author", sa.UUID(), nullable=True),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column(
            "mentions",
            postgresql.ARRAY(sa.UUID()),
            server_default=sa.text("'{}'::uuid[]"),
            nullable=False,
        ),
        sa.Column("edited_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("workspace_id", sa.UUID(), nullable=False),
        _ts("created_at"),
        _ts("updated_at"),
        _fk("comments", "workspace_id", "workspaces"),
        _fk("comments", "thread_id", "comment_threads"),
        _fk("comments", "author", "members", "SET NULL"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_comments")),
    )
    for col in ("workspace_id", "thread_id", "author"):
        op.create_index(op.f(f"ix_comments_{col}"), "comments", [col])

    op.create_table(
        "notifications",
        sa.Column("recipient", sa.UUID(), nullable=False),
        sa.Column("kind", sa.String(length=24), nullable=False),
        sa.Column("project_id", sa.UUID(), nullable=True),
        sa.Column(
            "payload",
            postgresql.JSONB(),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("read_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("workspace_id", sa.UUID(), nullable=False),
        _ts("created_at"),
        _fk("notifications", "workspace_id", "workspaces"),
        _fk("notifications", "recipient", "members"),
        _fk("notifications", "project_id", "projects"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_notifications")),
    )
    for col in ("workspace_id", "recipient", "project_id"):
        op.create_index(op.f(f"ix_notifications_{col}"), "notifications", [col])
    op.create_index(
        "ix_notifications_unread",
        "notifications",
        ["recipient", "created_at"],
        postgresql_where=sa.text("read_at IS NULL"),
    )
    op.create_index(
        "ix_notifications_recipient_created", "notifications", ["recipient", "created_at"]
    )

    op.create_table(
        "notification_prefs",
        sa.Column("member_id", sa.UUID(), nullable=False),
        sa.Column("kind", sa.String(length=24), nullable=False),
        sa.Column("in_app", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("email", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("workspace_id", sa.UUID(), nullable=False),
        _ts("created_at"),
        _ts("updated_at"),
        _fk("notification_prefs", "workspace_id", "workspaces"),
        _fk("notification_prefs", "member_id", "members"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_notification_prefs")),
        sa.UniqueConstraint("member_id", "kind", name=op.f("uq_notification_prefs_member_id")),
    )
    for col in ("workspace_id", "member_id"):
        op.create_index(op.f(f"ix_notification_prefs_{col}"), "notification_prefs", [col])

    for stmt in [*rls.enable_statements(WORKSPACE_TABLES, core=False), *rls.grant_statements()]:
        op.execute(stmt)


def downgrade() -> None:
    for table in ("notification_prefs", "notifications", "comments", "comment_threads"):
        for stmt in rls.disable_statements([table], core=False):
            op.execute(stmt)
        op.drop_table(table)
