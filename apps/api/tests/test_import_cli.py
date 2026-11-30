# SPDX-License-Identifier: AGPL-3.0-or-later
"""The import CLI: same service as the endpoint, owner role, inside the workspace scope (RLS)."""

from datetime import UTC, datetime
import hashlib
import json
import uuid

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import create_async_engine

from lightwake_api.scripts import import_v0 as cli
from lightwake_domain import exchange
from lightwake_domain.db import make_engine, make_sessionmaker, owner_scope, workspace_scope
from lightwake_domain.persistence.models import Asset, Frame, Project
from lightwake_domain.services.common import get_shot_by_code
from lightwake_domain.services.workspaces import resolve_member
from lightwake_domain.storage import LocalStorage
from lightwake_domain.testing import DB_DOWN, DB_HOST, database_urls, db_unavailable, reset_schema

from .conftest import ROOT

OWNER, APP = database_urls("api", "import")
EXAMPLE = ROOT / "fixtures" / "example" / "planos.json"
VIGNETTES = ROOT / "fixtures" / "example" / "vinetas"


@pytest.fixture
async def fresh():
    try:
        await reset_schema(OWNER)
    except DB_DOWN:
        db_unavailable(f"no PostgreSQL on {DB_HOST}")


async def _claim_instance() -> None:
    engine = create_async_engine(OWNER)
    async with engine.begin() as conn:
        await conn.execute(
            text(
                """INSERT INTO "user"(id,name,email,"emailVerified") VALUES ('u1','o','o@example.org',true)"""
            )
        )
    await engine.dispose()
    owner_engine = make_engine(OWNER, pool_size=1)
    async with owner_scope(make_sessionmaker(owner_engine)) as s:
        await resolve_member(s, user_id="u1", email="o@example.org")
    await owner_engine.dispose()


async def test_import_runs_as_owner_under_rls_and_round_trips(fresh):
    await _claim_instance()
    data = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    result = await cli.import_file(data, OWNER, APP)

    app_engine = make_engine(APP, pool_size=1)
    factory = make_sessionmaker(app_engine)
    actor = await cli._owner_actor(make_sessionmaker(make_engine(OWNER, pool_size=1)))
    async with workspace_scope(factory, actor.workspace_id) as s:
        doc = await exchange.export_project(s, actor, result["slug"])
        assert exchange.to_v0(doc) == data
    async with factory() as s, s.begin():  # no workspace bound: RLS shows nothing
        assert (await s.execute(select(func.count()).select_from(Project))).scalar_one() == 0
    await app_engine.dispose()


async def test_example_import_brings_a_vignette_per_shot_and_the_cover(fresh, tmp_path):
    await _claim_instance()
    data = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    storage = LocalStorage(tmp_path / "storage")
    result = await cli.import_file(data, OWNER, APP, storage=storage, vignettes=VIGNETTES)

    app_engine = make_engine(APP, pool_size=1)
    owner_engine = make_engine(OWNER, pool_size=1)
    actor = await cli._owner_actor(make_sessionmaker(owner_engine))
    async with workspace_scope(make_sessionmaker(app_engine), actor.workspace_id) as s:
        project = await s.get(Project, uuid.UUID(result["id"]))
        frames_by_code: dict[str, list[Frame]] = {}
        for planned in data["planos"]:
            code = planned["id"]
            shot = await get_shot_by_code(s, project, code)
            frames = (
                (
                    await s.execute(
                        select(Frame).where(Frame.shot_id == shot.id).order_by(Frame.version)
                    )
                )
                .scalars()
                .all()
            )
            frames_by_code[code] = list(frames)
            # exactly one active vignette in every shot
            assert [f.active for f in frames].count(True) == 1, code
        # the 1.1 keeps its first take as the earlier version; the active one is the later file
        assert [f.version for f in frames_by_code["1.1"]] == [1, 2]
        assert [f.active for f in frames_by_code["1.1"]] == [False, True]
        sha = {f.version: (await s.get(Asset, f.asset_id)).sha256 for f in frames_by_code["1.1"]}
        assert sha[1] == hashlib.sha256((VIGNETTES / "1.1-v2.jpg").read_bytes()).hexdigest()
        assert sha[2] == hashlib.sha256((VIGNETTES / "1.1.jpg").read_bytes()).hexdigest()
        assert project.cover_asset_id == frames_by_code["1.3"][0].asset_id
    await app_engine.dispose()
    await owner_engine.dispose()


async def test_example_import_brings_its_shoot_day_ahead_of_today(fresh):
    await _claim_instance()
    data = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    day = json.loads((EXAMPLE.parent / "rodaje.json").read_text(encoding="utf-8"))
    result = await cli.import_file(data, OWNER, APP, shoot_day=day)

    app_engine = make_engine(APP, pool_size=1)
    owner_engine = make_engine(OWNER, pool_size=1)
    actor = await cli._owner_actor(make_sessionmaker(owner_engine))
    async with workspace_scope(make_sessionmaker(app_engine), actor.workspace_id) as s:
        project = await s.get(Project, uuid.UUID(result["id"]))
        assert project.shoot_from == project.shoot_to
        assert project.shoot_from > datetime.now(UTC).date()  # always ahead, never the past
        doc = await exchange.export_project(s, actor, result["slug"])
        # the v0 round trip is untouched: the day lives in the window, places and flags
        assert exchange.to_v0(doc) == data
        essential = [x["code"] for x in doc["shots"] if x["essential"]]
        assert essential == [c for c, p in day["planos"].items() if p.get("imprescindible")]
        assert all(x["window"]["dates"] == [project.shoot_from.isoformat()] for x in doc["shots"])
        assert all(loc["lat"] is not None for loc in doc["locations"])
    await app_engine.dispose()
    await owner_engine.dispose()


def test_vignette_manifest_matches_the_example_and_its_files():
    manifest = json.loads((VIGNETTES / "manifest.json").read_text(encoding="utf-8"))
    data = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    assert list(manifest["planos"]) == [p["id"] for p in data["planos"]]
    assert manifest["portada"] in manifest["planos"]
    files = {n for names in manifest["planos"].values() for n in names}
    assert files == {p.name for p in VIGNETTES.glob("*.jpg")}


async def test_import_without_an_owner_fails_cleanly(fresh):
    with pytest.raises(cli.NoOwnerError):
        await cli.import_file(json.loads(EXAMPLE.read_text(encoding="utf-8")), OWNER, APP)


def test_main_reports_a_missing_file(tmp_path, capsys):
    assert cli.main([str(tmp_path / "nope.json")]) == 1
    assert "import failed" in capsys.readouterr().err
