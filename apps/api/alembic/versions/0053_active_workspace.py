# SPDX-License-Identifier: AGPL-3.0-or-later
"""active workspace of a session, last use of a membership

Revision ID: 0053
Revises: 0052
Create Date: 2026-11-29 12:00:00

Phase B of ADR-002 (issue #43): one person may belong to several workspaces of an instance, so a
web session has to say which one it is acting in.

- `session.active_workspace_id` (Better Auth's table, instance-level: it has no `workspace_id`, so
  there is no policy to add; indexed, so deleting a workspace does not scan `session`): the workspace the person chose for this session, `ON DELETE SET
  NULL`. It is a HINT, never authority: every request re-checks that the person is still a member
  of it and falls back to the last used one, or to the only one.
- `members.last_used_at`: when the person last chose that workspace, so a new session lands where
  they were. `members` already has `workspace_id` and its row level security: the column changes
  nothing there.

No new table, so no new RLS list (`WORKSPACE_TABLES` is explicitly empty). Nothing to backfill:
NULL means "no choice yet" and a person with one membership resolves to it as before. The
downgrade drops both columns (the choices are lost; nobody loses access).
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "0053"
down_revision: str | None = "0052"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

WORKSPACE_TABLES: list[str] = []


def upgrade() -> None:
    # `session` is read by every authenticated request: do not queue behind a long transaction
    # (and make the requests queue behind us); a timeout fails the migration job, which retries.
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.add_column("session", sa.Column("active_workspace_id", sa.UUID(), nullable=True))
    op.create_foreign_key(
        op.f("fk_session_active_workspace_id_workspaces"),
        "session",
        "workspaces",
        ["active_workspace_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(op.f("ix_session_active_workspace_id"), "session", ["active_workspace_id"])
    op.add_column("members", sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("members", "last_used_at")
    op.drop_index(op.f("ix_session_active_workspace_id"), table_name="session")
    op.drop_constraint(
        op.f("fk_session_active_workspace_id_workspaces"), "session", type_="foreignkey"
    )
    op.drop_column("session", "active_workspace_id")
