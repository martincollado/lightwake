# SPDX-License-Identifier: AGPL-3.0-or-later
from dataclasses import replace
import json
import os
from pathlib import Path

import pytest
from sqlalchemy import func, select

from lightwake_domain import exchange
from lightwake_domain.enums import RealityStatus, Role
from lightwake_domain.errors import ForbiddenError, NotFoundError, ValidationError
from lightwake_domain.persistence.models import Project, Shot
from lightwake_domain.schemas import ProjectIn, RealityIn, ShotIn
from lightwake_domain.services import projects as svc


async def test_import_v0_then_export_compat_gives_the_same_document(scope, owner, example_v0):
    async with scope(owner) as s:
        project = await exchange.import_v0(s, owner, example_v0)
        doc = await exchange.export_project(s, owner, project.slug)
    assert doc["format"] == "lightwake/2"
    assert exchange.to_v0(doc) == example_v0


async def test_export_carries_derived_codes_and_links(scope, owner, example_v0):
    async with scope(owner) as s:
        project = await exchange.import_v0(s, owner, example_v0)
        doc = await exchange.export_project(s, owner, str(project.id))
    assert [x["code"] for x in doc["shots"]] == ["1.1", "1.2", "1.3", "2.1", "2.2"]
    assert doc["shots"][1]["voice_block"] == "V1"
    assert doc["shots"][1]["permits"] == ["Autorización de imagen firmada"]
    assert {b["code"] for b in doc["voice_blocks"]} == {"V1", "V2"}


async def test_upsert_is_idempotent(scope, owner):
    shot = ShotIn(code="1.1", what="un plano", locations=["Sitio A"], permits=["Ayuntamiento"])
    async with scope(owner) as s:
        p = await svc.create_project(s, owner, ProjectIn(title="Prueba"))
        await svc.upsert_shots(s, owner, p.slug, [shot])
        await svc.upsert_shots(s, owner, p.slug, [shot])
        doc = await exchange.export_project(s, owner, p.slug)
    assert (len(doc["shots"]), len(doc["locations"]), len(doc["permits"])) == (1, 1, 1)


async def test_external_key_survives_reordering(scope, owner):
    async with scope(owner) as s:
        p = await svc.create_project(s, owner, ProjectIn(title="Orden"))
        await svc.upsert_shots(
            s,
            owner,
            p.slug,
            [
                ShotIn(code="1.1", external_key="a", what="A"),
                ShotIn(code="1.2", external_key="b", what="B"),
            ],
        )
        await svc.move_shots(s, owner, p.slug, ["1.2", "1.1"])
        await svc.upsert_shots(s, owner, p.slug, [ShotIn(external_key="a", what="A editado")])
        doc = await exchange.export_project(s, owner, p.slug)
    assert [(x["code"], x["what"]) for x in doc["shots"]] == [("1.1", "B"), ("1.2", "A editado")]


async def test_slugs_are_unique_per_workspace(scope, owner):
    async with scope(owner) as s:
        a = await svc.create_project(s, owner, ProjectIn(title="Marea baja"))
        b = await svc.create_project(s, owner, ProjectIn(title="Marea baja"))
    assert (a.slug, b.slug) == ("marea-baja", "marea-baja-2")


async def test_postgres_isolates_workspaces(scope, owner, stranger, example_v0):
    """RLS, not the WHERE clause: the other workspace's scope sees zero rows of any table."""
    async with scope(owner) as s:
        project = await exchange.import_v0(s, owner, example_v0)
    async with scope(stranger) as s:
        assert (await s.execute(select(func.count()).select_from(Project))).scalar_one() == 0
        assert (await s.execute(select(func.count()).select_from(Shot))).scalar_one() == 0
        with pytest.raises(NotFoundError):
            await exchange.export_project(s, stranger, project.slug)


async def test_no_workspace_context_means_no_rows(engines, scope, owner, example_v0):
    from sqlalchemy.ext.asyncio import AsyncSession

    async with scope(owner) as s:
        await exchange.import_v0(s, owner, example_v0)
    _, app = engines
    async with AsyncSession(app) as s:
        assert (await s.execute(select(func.count()).select_from(Shot))).scalar_one() == 0


async def test_viewer_cannot_write(scope, owner):
    viewer = replace(owner, role=Role.VIEWER)
    async with scope(owner) as s:
        p = await svc.create_project(s, owner, ProjectIn(title="Lectura"))
    async with scope(viewer) as s:
        await exchange.export_project(s, viewer, p.slug)
        with pytest.raises(ForbiddenError):
            await svc.upsert_shots(s, viewer, p.slug, [ShotIn(code="1.1")])


async def test_set_reality(scope, owner, example_v0):
    async with scope(owner) as s:
        project = await exchange.import_v0(s, owner, example_v0)
        shot = await svc.set_reality(
            s, owner, project.slug, "1.3", RealityIn(status=RealityStatus.SAFE, note="Comprobado")
        )
    assert shot.reality_status == RealityStatus.SAFE


async def test_new_shot_without_code_or_part_is_rejected(scope, owner):
    async with scope(owner) as s:
        p = await svc.create_project(s, owner, ProjectIn(title="Sin código"))
        with pytest.raises(ValidationError):
            await svc.upsert_shots(s, owner, p.slug, [ShotIn(external_key="x")])


async def test_delete_needs_owner_and_title(scope, owner):
    async with scope(owner) as s:
        p = await svc.create_project(s, owner, ProjectIn(title="Borrar"))
        with pytest.raises(ForbiddenError):
            await svc.delete_project(s, replace(owner, role=Role.EDITOR), p.slug, "Borrar")
        with pytest.raises(ValidationError):
            await svc.delete_project(s, owner, p.slug, "otro")
        await svc.delete_project(s, owner, p.slug, "Borrar")


@pytest.mark.parametrize("code", ["", "x", "1", "a.b", "1.2.3"])
def test_malformed_shot_codes_are_validation_errors(code):
    from lightwake_domain.errors import ValidationError
    from lightwake_domain.services.common import parse_shot_code

    with pytest.raises(ValidationError):
        parse_shot_code(code)


async def test_malformed_voice_block_code_is_a_validation_error(scope, owner, example_v0):
    from lightwake_domain.errors import ValidationError
    from lightwake_domain.services.common import get_voice_block

    async with scope(owner) as s:
        p = await exchange.import_v0(s, owner, example_v0)
        with pytest.raises(ValidationError):
            await get_voice_block(s, p, "Vx")


def _real_planos() -> dict:
    path = os.environ.get("LIGHTWAKE_REAL_PLANOS_JSON", "")
    if not path or not Path(path).is_file():
        pytest.skip("LIGHTWAKE_REAL_PLANOS_JSON does not point to an existing file")
    return json.loads(Path(path).read_text(encoding="utf-8"))


async def test_real_planos_json_round_trips(scope, owner):
    """Acceptance criterion 1 against a real hand-made file; skipped unless the env var points at one."""
    data = _real_planos()
    async with scope(owner) as s:
        project = await exchange.import_v0(s, owner, data)
        doc = await exchange.export_project(s, owner, project.slug)
    assert exchange.to_v0(doc) == data
