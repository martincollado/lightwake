# SPDX-License-Identifier: AGPL-3.0-or-later
"""audit events: the platform audit trail

Revision ID: 0068
Revises: 0067
Create Date: 2026-12-14 12:00:00

`audit_events` records who signed in, what was refused, what failed and what was changed, for the
operator of the instance. `audit_log` (the project activity feed) is not touched.

Not a workspace table: `workspace_id` is nullable and has no foreign key (a sign-in has no
workspace; the events of a deleted workspace outlive it until retention). FORCE row level security
with ONE policy, `FOR INSERT WITH CHECK (true)`, and an INSERT-only grant for the app role: the app
(API, MCP, Better Auth) can add rows and nothing else. The owner role (BYPASSRLS) reads them, and
deletes them for the retention sweep and for an account deletion. `grant_statements()` keeps the
REVOKE for every later migration. The downgrade drops the table and the trail with it.
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from lightwake_domain.persistence import rls

revision: str = "0068"
down_revision: str | None = "0067"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Insert-only, not isolated per workspace: no workspace policy.
WORKSPACE_TABLES: list[str] = []


def upgrade() -> None:
    op.create_table(
        "audit_events",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column("product", sa.Text(), nullable=False),
        sa.Column("env", sa.Text(), nullable=False),
        sa.Column("category", sa.Text(), nullable=False),
        sa.Column("action", sa.Text(), nullable=False),
        sa.Column("outcome", sa.Text(), server_default=sa.text("'success'"), nullable=False),
        sa.Column("actor_type", sa.Text(), nullable=False),
        sa.Column("actor_id", sa.Text(), nullable=True),
        sa.Column("workspace_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("target_type", sa.Text(), nullable=True),
        sa.Column("target_id", sa.Text(), nullable=True),
        sa.Column("request_id", sa.Text(), nullable=True),
        sa.Column("trace_id", sa.Text(), nullable=True),
        sa.Column("ip", postgresql.INET(), nullable=True),
        sa.Column("user_agent", sa.Text(), nullable=True),
        sa.Column(
            "metadata",
            postgresql.JSONB(),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "category IN ('user', 'admin', 'system', 'security', 'error')",
            name=op.f("ck_audit_events_category"),
        ),
        sa.CheckConstraint(
            "outcome IN ('success', 'failure', 'denied')", name=op.f("ck_audit_events_outcome")
        ),
        sa.CheckConstraint(
            "actor_type IN ('user', 'operator', 'service', 'worker', 'webhook', 'api_key', "
            "'mcp', 'anonymous')",
            name=op.f("ck_audit_events_actor_type"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_audit_events")),
    )
    op.create_index("ix_audit_events_at", "audit_events", [sa.text("at DESC")])
    op.create_index(
        "ix_audit_events_workspace_at", "audit_events", ["workspace_id", sa.text("at DESC")]
    )
    op.create_index("ix_audit_events_actor_at", "audit_events", ["actor_id", sa.text("at DESC")])
    op.create_index("ix_audit_events_category_at", "audit_events", ["category", sa.text("at DESC")])
    op.create_index(
        "ix_audit_events_request_id",
        "audit_events",
        ["request_id"],
        postgresql_where=sa.text("request_id IS NOT NULL"),
    )
    for stmt in [*rls.insert_only_statements(["audit_events"]), *rls.grant_statements()]:
        op.execute(stmt)


def downgrade() -> None:
    op.drop_table("audit_events")
