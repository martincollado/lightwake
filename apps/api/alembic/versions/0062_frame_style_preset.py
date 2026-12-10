# SPDX-License-Identifier: AGPL-3.0-or-later
"""frame style preset: `projects.frame_style_preset` (project settings, E101)

Revision ID: 0062
Revises: 0061
Create Date: 2026-12-10 12:00:00

A project now picks how its frames look from five presets (cinematic, wireframe, comic, charcoal,
watercolor) or writes its own (custom). The preset is stored by key; the text each preset adds to
the prompt lives in code, so it can be tuned without a migration. `frame_style` stays as the text
of the custom style.

A NOT NULL column with the 'cinematic' default, so new projects start with the house look. A
project that already has a style written keeps it word for word: the backfill marks it 'custom',
so its prompts do not change. A project with an empty style starts cinematic (the owner's call,
9 Dec 2026). A CHECK keeps the key to the six values. Additive: `projects` keeps the RLS it got
in 0001. The downgrade drops the CHECK and the column (the choice of preset is lost; a custom
text stays in `frame_style`).
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "0062"
down_revision: str | None = "0061"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Only a column is added: `projects` keeps the RLS it got in 0001.
WORKSPACE_TABLES: list[str] = []

PRESET = (
    "frame_style_preset IN ('cinematic', 'wireframe', 'comic', 'charcoal', 'watercolor', 'custom')"
)


def upgrade() -> None:
    op.add_column(
        "projects",
        sa.Column(
            "frame_style_preset",
            sa.String(16),
            nullable=False,
            server_default=sa.text("'cinematic'"),
        ),
    )
    op.execute(r"UPDATE projects SET frame_style_preset = 'custom' WHERE frame_style ~ '\S'")
    op.create_check_constraint(op.f("ck_projects_frame_style_preset"), "projects", PRESET)


def downgrade() -> None:
    op.drop_constraint(op.f("ck_projects_frame_style_preset"), "projects", type_="check")
    op.drop_column("projects", "frame_style_preset")
