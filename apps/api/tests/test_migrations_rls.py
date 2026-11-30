# SPDX-License-Identifier: AGPL-3.0-or-later
"""Migrations pass the literal tables they protect to the RLS helpers (the metadata keeps growing
and a live read would touch tables of later migrations). So a table added to the models but to no
migration's list would reach production without row level security while every test, which builds
the schema with `create_all`, stays green. This keeps the lists complete and disjoint."""

import importlib.util
from pathlib import Path

from lightwake_domain.persistence import (
    models,  # noqa: F401
    rls,
)

VERSIONS = Path(__file__).resolve().parents[1] / "alembic" / "versions"


def _lists() -> list[tuple[str, list[str]]]:
    out = []
    for path in sorted(VERSIONS.glob("[0-9]*.py")):
        spec = importlib.util.spec_from_file_location(path.stem, path)
        assert spec and spec.loader
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        # An explicit empty list is allowed (an instance-level table with no RLS); a missing
        # declaration is not.
        tables = getattr(mod, "WORKSPACE_TABLES", None)
        if tables is None:
            tables = getattr(mod, "TABLES", None)
        assert tables is not None, f"{path.name} must declare the tables it protects"
        out.append((path.name, list(tables)))
    return out


def test_every_workspace_table_is_protected_by_exactly_one_migration():
    lists = _lists()
    flat = [t for _, tables in lists for t in tables]
    assert len(flat) == len(set(flat)), "a table is protected by two migrations"
    assert sorted(flat) == rls.workspace_tables(), (
        "a workspace table in the models is in no migration's RLS list (or the reverse)"
    )
