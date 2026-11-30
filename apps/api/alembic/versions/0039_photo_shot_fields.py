# SPDX-License-Identifier: AGPL-3.0-or-later
"""photo shot fields: validated orientation, takes and a delivery target (ADR-007)

Revision ID: 0039
Revises: 0037
Create Date: 2026-11-24 12:00:00

`orientation`, `takes_target` and `delivery` have been free columns since 0001. A photo shot now
carries a validated set: orientation (landscape, portrait, square), takes 1..99 and a delivery
target (web, print, instagram_feed, instagram_story, other) in the new `delivery_target` column,
with `delivery` kept as the optional size or aspect text ("4:5", "30x40 cm").

Before the CHECKs go on, the data is brought in line: an orientation outside the three values and
takes outside 1..99 become NULL (the value was never usable), a best-effort `delivery_target` is
read from the old free text, and every photo-only field of a shot of a VIDEO project is cleared,
because only photo projects keep them. Additive and self-contained: nothing else changes.
The downgrade drops the CHECKs and the column (the target is lost; the free text stays).
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "0039"
down_revision: str | None = "0037"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# no new table: `shots` already has its row level security (0001)
WORKSPACE_TABLES: list[str] = []

ORIENTATION = "orientation IS NULL OR orientation IN ('landscape', 'portrait', 'square')"
TAKES = "takes_target IS NULL OR takes_target BETWEEN 1 AND 99"
TARGET = (
    "delivery_target IS NULL OR delivery_target IN "
    "('web', 'print', 'instagram_feed', 'instagram_story', 'other')"
)


def upgrade() -> None:
    op.add_column("shots", sa.Column("delivery_target", sa.String(16), nullable=True))
    op.execute(
        "UPDATE shots SET orientation = NULL "
        "WHERE orientation IS NOT NULL AND orientation NOT IN ('landscape', 'portrait', 'square')"
    )
    op.execute(
        "UPDATE shots SET takes_target = NULL "
        "WHERE takes_target IS NOT NULL AND takes_target NOT BETWEEN 1 AND 99"
    )
    # the more specific words first: a story is also on Instagram
    op.execute(
        """
        UPDATE shots SET delivery_target = CASE
            WHEN delivery ILIKE '%story%' OR delivery ILIKE '%stories%' THEN 'instagram_story'
            WHEN delivery ILIKE '%instagram%' OR delivery ILIKE '%feed%' THEN 'instagram_feed'
            WHEN delivery ILIKE '%print%' OR delivery ILIKE '%impres%' THEN 'print'
            WHEN delivery ILIKE '%web%' THEN 'web'
        END
        WHERE delivery IS NOT NULL
        """
    )
    op.execute(
        "UPDATE shots SET orientation = NULL, takes_target = NULL, delivery_target = NULL, "
        "delivery = NULL FROM projects "
        "WHERE projects.id = shots.project_id AND projects.kind <> 'photo'"
    )
    op.create_check_constraint(op.f("ck_shots_orientation"), "shots", ORIENTATION)
    op.create_check_constraint(op.f("ck_shots_takes_target"), "shots", TAKES)
    op.create_check_constraint(op.f("ck_shots_delivery_target"), "shots", TARGET)


def downgrade() -> None:
    op.drop_constraint(op.f("ck_shots_delivery_target"), "shots", type_="check")
    op.drop_constraint(op.f("ck_shots_takes_target"), "shots", type_="check")
    op.drop_constraint(op.f("ck_shots_orientation"), "shots", type_="check")
    op.drop_column("shots", "delivery_target")
