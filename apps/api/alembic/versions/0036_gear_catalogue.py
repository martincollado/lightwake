# SPDX-License-Identifier: AGPL-3.0-or-later
"""gear catalogue: pieces, kits, shot gear, maintenance log and drone paperwork (ADR-031)

Revision ID: 0036
Revises: 0035
Create Date: 2026-11-23 18:00:00

Seven new workspace tables (the six of the gear plus `gear_models`, the instance's catalogue of
spec sheets found by the AI search), each with ENABLE + FORCE row level security and the standard policy.
The gear is workspace-wide (one camera serves every project); `shot_gear` ties a shot to the
pieces it is shot with. Nothing existing changes, so the downgrade only drops what this adds.
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from lightwake_domain.persistence import rls

revision: str = "0036"
down_revision: str | None = "0035"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

WORKSPACE_TABLES = [
    "gear_items",
    "gear_kits",
    "gear_kit_items",
    "shot_gear",
    "gear_maintenance",
    "gear_documents",
    "gear_models",
]


def _ts() -> list[sa.Column]:
    return [
        sa.Column(name, sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False)
        for name in ("created_at", "updated_at")
    ]


def _ws(table: str) -> list[sa.Column | sa.ForeignKeyConstraint]:
    return [
        sa.Column("workspace_id", sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name=op.f(f"fk_{table}_workspace_id_workspaces"),
            ondelete="CASCADE",
        ),
    ]


def _fk(table: str, col: str, ref: str, ondelete: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        [col], [f"{ref}.id"], name=op.f(f"fk_{table}_{col}_{ref}"), ondelete=ondelete
    )


def upgrade() -> None:
    op.create_table(
        "gear_items",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("category", sa.String(16), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("brand", sa.String(100), nullable=True),
        sa.Column("model", sa.String(200), nullable=True),
        sa.Column("catalog_key", sa.String(80), nullable=True),
        sa.Column("serial_number", sa.String(120), nullable=True),
        sa.Column("status", sa.String(16), server_default="ready", nullable=False),
        sa.Column("purchased_on", sa.Date(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column(
            "specs",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("photo_asset_id", sa.UUID(), nullable=True),
        sa.Column("drone_class", sa.String(8), nullable=True),
        sa.Column("weight_g", sa.Integer(), nullable=True),
        sa.Column("aircraft_registration", sa.String(60), nullable=True),
        sa.Column("charge_cycles", sa.Integer(), nullable=True),
        sa.Column("cycle_limit", sa.Integer(), nullable=True),
        sa.Column("firmware_version", sa.String(40), nullable=True),
        sa.Column("firmware_checked_on", sa.Date(), nullable=True),
        sa.Column("next_service_on", sa.Date(), nullable=True),
        sa.Column("external_key", sa.String(120), nullable=True),
        *_ts(),
        *_ws("gear_items"),
        _fk("gear_items", "photo_asset_id", "assets", "SET NULL"),
        sa.CheckConstraint(
            "charge_cycles IS NULL OR charge_cycles >= 0", name=op.f("ck_gear_items_cycles")
        ),
        sa.CheckConstraint("weight_g IS NULL OR weight_g > 0", name=op.f("ck_gear_items_weight")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_gear_items")),
    )
    for col in ("workspace_id", "photo_asset_id"):
        op.create_index(op.f(f"ix_gear_items_{col}"), "gear_items", [col])
    op.create_index(
        "uq_gear_items_external_key",
        "gear_items",
        ["workspace_id", "external_key"],
        unique=True,
        postgresql_where=sa.text("external_key IS NOT NULL"),
    )

    op.create_table(
        "gear_kits",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        *_ts(),
        *_ws("gear_kits"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_gear_kits")),
        sa.UniqueConstraint("workspace_id", "name", name=op.f("uq_gear_kits_workspace_id")),
    )
    op.create_index(op.f("ix_gear_kits_workspace_id"), "gear_kits", ["workspace_id"])

    op.create_table(
        "gear_kit_items",
        sa.Column("kit_id", sa.UUID(), nullable=False),
        sa.Column("item_id", sa.UUID(), nullable=False),
        sa.Column("order", sa.Integer(), server_default=sa.text("0"), nullable=False),
        *_ws("gear_kit_items"),
        _fk("gear_kit_items", "kit_id", "gear_kits", "CASCADE"),
        _fk("gear_kit_items", "item_id", "gear_items", "CASCADE"),
        sa.PrimaryKeyConstraint("kit_id", "item_id", name=op.f("pk_gear_kit_items")),
    )
    for col in ("item_id", "workspace_id"):
        op.create_index(op.f(f"ix_gear_kit_items_{col}"), "gear_kit_items", [col])

    op.create_table(
        "shot_gear",
        sa.Column("shot_id", sa.UUID(), nullable=False),
        sa.Column("item_id", sa.UUID(), nullable=False),
        sa.Column("order", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("note", sa.String(200), nullable=True),
        *_ws("shot_gear"),
        _fk("shot_gear", "shot_id", "shots", "CASCADE"),
        _fk("shot_gear", "item_id", "gear_items", "CASCADE"),
        sa.PrimaryKeyConstraint("shot_id", "item_id", name=op.f("pk_shot_gear")),
    )
    for col in ("item_id", "workspace_id"):
        op.create_index(op.f(f"ix_shot_gear_{col}"), "shot_gear", [col])

    op.create_table(
        "gear_maintenance",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("item_id", sa.UUID(), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("done_on", sa.Date(), nullable=False),
        sa.Column("firmware_version", sa.String(40), nullable=True),
        sa.Column("next_due_on", sa.Date(), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        *_ts(),
        *_ws("gear_maintenance"),
        _fk("gear_maintenance", "item_id", "gear_items", "CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_gear_maintenance")),
    )
    for col in ("item_id", "workspace_id"):
        op.create_index(op.f(f"ix_gear_maintenance_{col}"), "gear_maintenance", [col])

    op.create_table(
        "gear_documents",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("kind", sa.String(24), nullable=False),
        sa.Column("holder", sa.String(200), nullable=True),
        sa.Column("number", sa.String(120), nullable=True),
        sa.Column("issuer", sa.String(200), nullable=True),
        sa.Column("valid_until", sa.Date(), nullable=True),
        sa.Column("item_id", sa.UUID(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        *_ts(),
        *_ws("gear_documents"),
        _fk("gear_documents", "item_id", "gear_items", "SET NULL"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_gear_documents")),
    )
    for col in ("item_id", "workspace_id"):
        op.create_index(op.f(f"ix_gear_documents_{col}"), "gear_documents", [col])

    op.create_table(
        "gear_models",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("brand", sa.String(100), server_default="", nullable=False),
        sa.Column("model", sa.String(200), server_default="", nullable=False),
        sa.Column("category", sa.String(16), server_default="accessory", nullable=False),
        sa.Column("status", sa.String(12), server_default="proposed", nullable=False),
        sa.Column(
            "specs",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("weight_g", sa.Integer(), nullable=True),
        sa.Column("drone_class", sa.String(8), nullable=True),
        sa.Column(
            "fields",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "sources",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("query", sa.Text(), nullable=True),
        sa.Column("origin", sa.String(12), server_default="ai_search", nullable=False),
        sa.Column("mode", sa.String(10), server_default="specs", nullable=False),
        sa.Column("searched_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("accepted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("accepted_by", sa.String(64), nullable=True),
        sa.Column("generation_id", sa.UUID(), nullable=True),
        *_ts(),
        *_ws("gear_models"),
        _fk("gear_models", "generation_id", "generations", "SET NULL"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_gear_models")),
    )
    for col in ("workspace_id", "generation_id"):
        op.create_index(op.f(f"ix_gear_models_{col}"), "gear_models", [col])
    # one ACCEPTED sheet per brand + model (case-insensitive); proposals may repeat
    op.create_index(
        "uq_gear_models_accepted",
        "gear_models",
        ["workspace_id", sa.text("lower(brand)"), sa.text("lower(model)")],
        unique=True,
        postgresql_where=sa.text("status = 'accepted'"),
    )

    for stmt in [*rls.enable_statements(WORKSPACE_TABLES, core=False), *rls.grant_statements()]:
        op.execute(stmt)


def downgrade() -> None:
    for stmt in rls.disable_statements(WORKSPACE_TABLES, core=False):
        op.execute(stmt)
    for table in reversed(WORKSPACE_TABLES):
        op.drop_table(table)
