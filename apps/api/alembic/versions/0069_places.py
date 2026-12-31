# SPDX-License-Identifier: AGPL-3.0-or-later
"""places: a member's reusable places, and `place_id` / `setting` on project locations

Revision ID: 0069
Revises: 0068
Create Date: 2026-12-31 09:00:00

`places` is the private library behind project locations («Mis sitios»). Each row belongs to one
member (`owner_member_id`, removed with the membership); the name is unique per owner,
case-insensitively. `shared` is reserved and always false for now. `locations.place_id` points at
the place a project location was copied from (ON DELETE SET NULL: deleting a place leaves the
copies). `locations.setting` is 'interior' or 'exterior'; NULL means not said, which is what every
existing row gets.

Additive: no existing row is moved, changed or deleted. `places` is a workspace table: ENABLE +
FORCE row level security with the standard policy, plus the grants to `lightwake_app`. That only
isolates workspaces; who inside a workspace sees a place is the service's job. The downgrade drops
the two columns and the table (the places and the links are lost).
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

from lightwake_domain.persistence import rls

revision: str = "0069"
down_revision: str | None = "0068"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

WORKSPACE_TABLES = ["places"]


def _ts(name: str) -> sa.Column:
    return sa.Column(
        name, sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
    )


def upgrade() -> None:
    op.create_table(
        "places",
        sa.Column("owner_member_id", sa.UUID(), nullable=False),
        sa.Column("name", sa.String(300), nullable=False),
        sa.Column("setting", sa.String(8), server_default=sa.text("'interior'"), nullable=False),
        sa.Column("map_query", sa.Text(), nullable=True),
        sa.Column("lat", sa.Numeric(9, 6), nullable=True),
        sa.Column("lon", sa.Numeric(9, 6), nullable=True),
        sa.Column("timezone", sa.String(64), nullable=False),
        sa.Column("access", sa.Text(), nullable=True),
        sa.Column("tide_station", sa.String(120), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("shared", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("workspace_id", sa.UUID(), nullable=False),
        _ts("created_at"),
        _ts("updated_at"),
        sa.CheckConstraint("setting IN ('interior', 'exterior')", name=op.f("ck_places_setting")),
        sa.ForeignKeyConstraint(
            ["owner_member_id"],
            ["members.id"],
            name=op.f("fk_places_owner_member_id_members"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name=op.f("fk_places_workspace_id_workspaces"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_places")),
    )
    op.create_index(op.f("ix_places_workspace_id"), "places", ["workspace_id"])
    op.create_index(op.f("ix_places_owner_member_id"), "places", ["owner_member_id"])
    op.create_index(
        "uq_places_owner_name",
        "places",
        ["workspace_id", "owner_member_id", sa.text("lower(name)")],
        unique=True,
    )

    op.add_column("locations", sa.Column("place_id", sa.UUID(), nullable=True))
    op.add_column("locations", sa.Column("setting", sa.String(8), nullable=True))
    op.create_foreign_key(
        op.f("fk_locations_place_id_places"),
        "locations",
        "places",
        ["place_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(op.f("ix_locations_place_id"), "locations", ["place_id"])
    op.create_check_constraint(
        op.f("ck_locations_setting"), "locations", "setting IN ('interior', 'exterior')"
    )

    for stmt in [*rls.enable_statements(WORKSPACE_TABLES, core=False), *rls.grant_statements()]:
        op.execute(stmt)


def downgrade() -> None:
    op.drop_constraint(op.f("ck_locations_setting"), "locations", type_="check")
    op.drop_index(op.f("ix_locations_place_id"), table_name="locations")
    op.drop_constraint(op.f("fk_locations_place_id_places"), "locations", type_="foreignkey")
    op.drop_column("locations", "setting")
    op.drop_column("locations", "place_id")
    for stmt in rls.disable_statements(WORKSPACE_TABLES, core=False):
        op.execute(stmt)
    op.drop_table("places")
