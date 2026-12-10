# SPDX-License-Identifier: AGPL-3.0-or-later
"""cine chunks: ts_config from regconfig to text, so pg_upgrade can move the database

Revision ID: 0064
Revises: 0063
Create Date: 2026-12-11 12:00:00

`pg_upgrade` refuses a cluster whose user tables have a `reg*` column ("Checking for reg* data
types in user tables"): those types store catalogue OIDs, which a new major version does not keep.
`cine_chunks.ts_config` and `cine_note_chunks.ts_config` (0033, 0035) were `regconfig`, and they
were the only such columns, so they blocked the move of the shared database clusters to
PostgreSQL 19.

Both become `text` with a CHECK on the two configurations the corpus uses (`spanish`, `english`).
The generated `tsv` cannot cast `ts_config::regconfig` (that cast reads the catalogue, so it is
not immutable), so it maps the text to a regconfig constant with a CASE. The constants are folded
when the expression is parsed and dumped by name, so they survive pg_upgrade. The CHECK keeps the
CASE's `ELSE` from stemming a wrong value as English without anyone noticing.

The tsvector each row gets is the same as before (the migration test compares them row by row), so
search results do not change. Postgres will not change the type of a column a generated column
reads, so `tsv` and its GIN index are dropped and made again: a table rewrite, cheap at the corpus
size (a few thousand rows). Downgrade is the mirror image and puts the `regconfig` column back.
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0064"
down_revision: str | None = "0063"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# No new table: no RLS change (the policies of both tables do not read these columns).
WORKSPACE_TABLES: list[str] = []

TABLES = ("cine_chunks", "cine_note_chunks")

CONFIG = "CASE ts_config WHEN 'spanish' THEN 'spanish'::regconfig ELSE 'english'::regconfig END"
TSV = (
    f"setweight(to_tsvector({CONFIG}, coalesce(section, '')), 'A') || "
    f"setweight(to_tsvector({CONFIG}, body), 'B')"
)
OLD_TSV = (
    "setweight(to_tsvector(ts_config, coalesce(section, '')), 'A') || "
    "setweight(to_tsvector(ts_config, body), 'B')"
)
CHECK = "ts_config IN ('spanish', 'english')"


def _add_tsv(table: str, expression: str) -> None:
    op.add_column(
        table,
        sa.Column(
            "tsv", postgresql.TSVECTOR(), sa.Computed(expression, persisted=True), nullable=False
        ),
    )
    op.create_index(f"ix_{table}_tsv", table, ["tsv"], postgresql_using="gin")


def upgrade() -> None:
    for table in TABLES:
        op.drop_column(table, "tsv")  # takes ix_<table>_tsv with it
        op.alter_column(
            table,
            "ts_config",
            type_=sa.Text(),
            existing_type=postgresql.REGCONFIG(),
            existing_nullable=False,
            postgresql_using="ts_config::text",
        )
        # Also stops the migration if the cast ever gave a schema-qualified name.
        op.create_check_constraint(op.f(f"ck_{table}_ts_config"), table, CHECK)
        _add_tsv(table, TSV)


def downgrade() -> None:
    for table in TABLES:
        op.drop_column(table, "tsv")
        op.drop_constraint(op.f(f"ck_{table}_ts_config"), table, type_="check")
        op.alter_column(
            table,
            "ts_config",
            type_=postgresql.REGCONFIG(),
            existing_type=sa.Text(),
            existing_nullable=False,
            postgresql_using="ts_config::regconfig",
        )
        _add_tsv(table, OLD_TSV)
