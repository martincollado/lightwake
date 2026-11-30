# SPDX-License-Identifier: AGPL-3.0-or-later
"""teams and per-project access (ADR-038)

Revision ID: 0043
Revises: 0042
Create Date: 2026-11-24 18:00:00

Three tables, all with `workspace_id`, ENABLE + FORCE row level security and the standard policy:

- `teams`: a named group of members inside the single workspace (unique name per workspace).
- `team_members`: which members are in which team.
- `project_members`: who sees a project and with which role (`editor`, `viewer`, `client`), a
  person OR a team (a CHECK enforces the XOR; two partial unique indexes dedupe each side, because
  a plain UNIQUE over a nullable column does not).

`invitations` gains an optional landing spot (`team_id`, `project_id`, `project_role`).

Backfill, so nothing changes for the people who use the app today: every existing non-owner member
becomes a member of every existing project, with their workspace role capped to what a project role
can be (owner is not a project role, and the workspace owner sees every project without a row).
The migration role (`lightwake_owner`) has BYPASSRLS, so the INSERT ... SELECT sees every
workspace's rows; the downgrade drops the tables and the invitation columns.

`assistant_threads` already has `user_id` (0002) and the service already filters on it: the
per-user threads of ADR-038 §2 need no schema change.
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

from lightwake_domain.persistence import rls

revision: str = "0043"
down_revision: str | None = "0042"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

WORKSPACE_TABLES = ["teams", "team_members", "project_members"]


def _ts(name: str) -> sa.Column:
    return sa.Column(
        name, sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
    )


def _workspace_fk(table: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        ["workspace_id"],
        ["workspaces.id"],
        name=op.f(f"fk_{table}_workspace_id_workspaces"),
        ondelete="CASCADE",
    )


def _fk(table: str, column: str, target: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        [column],
        [f"{target}.id"],
        name=op.f(f"fk_{table}_{column}_{target}"),
        ondelete="CASCADE",
    )


def upgrade() -> None:
    op.create_table(
        "teams",
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("workspace_id", sa.UUID(), nullable=False),
        _ts("created_at"),
        _ts("updated_at"),
        _workspace_fk("teams"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_teams")),
        sa.UniqueConstraint("workspace_id", "name", name=op.f("uq_teams_workspace_id")),
    )
    op.create_index(op.f("ix_teams_workspace_id"), "teams", ["workspace_id"])

    op.create_table(
        "team_members",
        sa.Column("team_id", sa.UUID(), nullable=False),
        sa.Column("member_id", sa.UUID(), nullable=False),
        _ts("created_at"),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("workspace_id", sa.UUID(), nullable=False),
        _workspace_fk("team_members"),
        _fk("team_members", "team_id", "teams"),
        _fk("team_members", "member_id", "members"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_team_members")),
        sa.UniqueConstraint("team_id", "member_id", name=op.f("uq_team_members_team_id")),
    )
    op.create_index(op.f("ix_team_members_workspace_id"), "team_members", ["workspace_id"])
    op.create_index(op.f("ix_team_members_team_id"), "team_members", ["team_id"])
    op.create_index(op.f("ix_team_members_member_id"), "team_members", ["member_id"])

    op.create_table(
        "project_members",
        sa.Column("project_id", sa.UUID(), nullable=False),
        sa.Column("member_id", sa.UUID(), nullable=True),
        sa.Column("team_id", sa.UUID(), nullable=True),
        sa.Column("role", sa.String(length=16), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("workspace_id", sa.UUID(), nullable=False),
        _ts("created_at"),
        _ts("updated_at"),
        _workspace_fk("project_members"),
        _fk("project_members", "project_id", "projects"),
        _fk("project_members", "member_id", "members"),
        _fk("project_members", "team_id", "teams"),
        sa.CheckConstraint(
            "(member_id IS NOT NULL) <> (team_id IS NOT NULL)",
            name=op.f("ck_project_members_member_xor_team"),
        ),
        sa.CheckConstraint(
            "role IN ('editor', 'viewer', 'client')", name=op.f("ck_project_members_role")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_project_members")),
    )
    op.create_index(op.f("ix_project_members_workspace_id"), "project_members", ["workspace_id"])
    op.create_index(op.f("ix_project_members_project_id"), "project_members", ["project_id"])
    op.create_index(op.f("ix_project_members_member_id"), "project_members", ["member_id"])
    op.create_index(op.f("ix_project_members_team_id"), "project_members", ["team_id"])
    op.create_index(
        "uq_project_members_member",
        "project_members",
        ["project_id", "member_id"],
        unique=True,
        postgresql_where=sa.text("member_id IS NOT NULL"),
    )
    op.create_index(
        "uq_project_members_team",
        "project_members",
        ["project_id", "team_id"],
        unique=True,
        postgresql_where=sa.text("team_id IS NOT NULL"),
    )

    op.add_column("invitations", sa.Column("team_id", sa.UUID(), nullable=True))
    op.add_column("invitations", sa.Column("project_id", sa.UUID(), nullable=True))
    op.add_column("invitations", sa.Column("project_role", sa.String(length=16), nullable=True))
    op.create_foreign_key(
        op.f("fk_invitations_team_id_teams"),
        "invitations",
        "teams",
        ["team_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_foreign_key(
        op.f("fk_invitations_project_id_projects"),
        "invitations",
        "projects",
        ["project_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(op.f("ix_invitations_team_id"), "invitations", ["team_id"])
    op.create_index(op.f("ix_invitations_project_id"), "invitations", ["project_id"])

    # Nothing changes for the people who use the app today: they keep seeing every project.
    op.execute(
        """
        INSERT INTO project_members (id, workspace_id, project_id, member_id, role)
        SELECT gen_random_uuid(), p.workspace_id, p.id, m.id,
               CASE m.role WHEN 'editor' THEN 'editor' WHEN 'viewer' THEN 'viewer'
                           ELSE 'client' END
        FROM projects p
        JOIN members m ON m.workspace_id = p.workspace_id
        WHERE m.role <> 'owner'
        """
    )

    for stmt in [*rls.enable_statements(WORKSPACE_TABLES, core=False), *rls.grant_statements()]:
        op.execute(stmt)


def downgrade() -> None:
    op.drop_index(op.f("ix_invitations_project_id"), table_name="invitations")
    op.drop_index(op.f("ix_invitations_team_id"), table_name="invitations")
    op.drop_constraint(
        op.f("fk_invitations_project_id_projects"), "invitations", type_="foreignkey"
    )
    op.drop_constraint(op.f("fk_invitations_team_id_teams"), "invitations", type_="foreignkey")
    op.drop_column("invitations", "project_role")
    op.drop_column("invitations", "project_id")
    op.drop_column("invitations", "team_id")
    for table in ("project_members", "team_members", "teams"):
        for stmt in rls.disable_statements([table], core=False):
            op.execute(stmt)
        op.drop_table(table)
