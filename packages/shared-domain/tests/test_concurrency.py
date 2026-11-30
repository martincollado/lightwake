# SPDX-License-Identifier: AGPL-3.0-or-later
"""`expected_updated_at` (ADR-038 §3): a sheet saves only if the row is still the one it read."""

import asyncio
from datetime import datetime

import pytest

from lightwake_domain import exchange
from lightwake_domain.errors import ConflictError
from lightwake_domain.schemas import (
    DocumentIn,
    LocationIn,
    PermitIn,
    PersonIn,
    ProjectIn,
    ShotIn,
    VoiceBlockIn,
)
from lightwake_domain.services import locations as loc_svc
from lightwake_domain.services import projects as svc
from lightwake_domain.services.concurrency import StaleError


async def _doc(scope, owner, slug) -> dict:
    async with scope(owner) as s:
        return await exchange.export_project(s, owner, slug)


async def _seed(scope, owner) -> str:
    async with scope(owner) as s:
        p = await svc.create_project(s, owner, ProjectIn(title="Fichas"))
        slug = p.slug
        await svc.upsert_shots(s, owner, slug, [ShotIn(code="1.1", what="Uno")])
        await svc.upsert_locations(s, owner, slug, [LocationIn(name="Faro")])
        await svc.upsert_permits(s, owner, slug, [PermitIn(entity="Ayuntamiento")])
        await svc.upsert_people(s, owner, slug, [PersonIn(name="Ana")])
        await svc.upsert_documents(s, owner, slug, [DocumentIn(kind="note", title="T")])
        await svc.upsert_voice_blocks(s, owner, slug, [VoiceBlockIn(code="V1", text="Hola")])
    return slug


async def test_the_export_carries_the_revision_of_each_sheet(scope, owner):
    slug = await _seed(scope, owner)
    doc = await _doc(scope, owner, slug)
    for key in ("shots", "locations", "permits", "documents", "voice_blocks"):
        assert datetime.fromisoformat(doc[key][0]["updated_at"]).tzinfo is not None, key


async def test_shot_saves_when_fresh_and_is_stale_after_another_save(scope, owner):
    slug = await _seed(scope, owner)
    seen = (await _doc(scope, owner, slug))["shots"][0]["updated_at"]
    async with scope(owner) as s:  # matches: saved
        await svc.upsert_shots(
            s, owner, slug, [ShotIn(code="1.1", what="Mío", expected_updated_at=seen)]
        )
    with pytest.raises(StaleError) as stale:  # the same read again: another save came in between
        async with scope(owner) as s:
            await svc.upsert_shots(
                s, owner, slug, [ShotIn(code="1.1", what="Pisado", expected_updated_at=seen)]
            )
    assert stale.value.code == "stale"
    assert isinstance(stale.value, ConflictError)
    assert stale.value.current["what"] == "Mío"
    assert stale.value.current["code"] == "1.1"
    assert (await _doc(scope, owner, slug))["shots"][0]["what"] == "Mío"  # nothing was overwritten


async def test_without_the_field_there_is_no_check(scope, owner):
    slug = await _seed(scope, owner)
    for what in ("a", "b"):
        async with scope(owner) as s:
            await svc.upsert_shots(s, owner, slug, [ShotIn(code="1.1", what=what)])
    assert (await _doc(scope, owner, slug))["shots"][0]["what"] == "b"


async def test_every_sheet_kind_is_guarded(scope, owner):
    slug = await _seed(scope, owner)
    doc = await _doc(scope, owner, slug)
    old = {
        k: doc[k][0]["updated_at"] for k in ("locations", "permits", "documents", "voice_blocks")
    }
    # touch each row once so the revision read above is stale
    async with scope(owner) as s:
        await svc.upsert_locations(s, owner, slug, [LocationIn(name="Faro", notes="otro")])
        await svc.upsert_permits(s, owner, slug, [PermitIn(entity="Ayuntamiento", scope="otro")])
        await svc.upsert_people(s, owner, slug, [PersonIn(name="Ana", notes="otro")])
        await svc.upsert_documents(
            s, owner, slug, [DocumentIn(kind="note", title="T", body_md="otro")]
        )
        await svc.upsert_voice_blocks(s, owner, slug, [VoiceBlockIn(code="V1", text="Otro")])
    calls = {
        "location": lambda s: svc.upsert_locations(
            s, owner, slug, [LocationIn(name="Faro", expected_updated_at=old["locations"])]
        ),
        "permit": lambda s: svc.upsert_permits(
            s, owner, slug, [PermitIn(entity="Ayuntamiento", expected_updated_at=old["permits"])]
        ),
        "document": lambda s: svc.upsert_documents(
            s,
            owner,
            slug,
            [DocumentIn(kind="note", title="T", expected_updated_at=old["documents"])],
        ),
        "voice block": lambda s: svc.upsert_voice_blocks(
            s, owner, slug, [VoiceBlockIn(code="V1", expected_updated_at=old["voice_blocks"])]
        ),
    }
    for name, call in calls.items():
        with pytest.raises(StaleError):
            async with scope(owner) as s:
                await call(s)
        assert name


async def test_person_guard_uses_the_row_revision(scope, owner):
    slug = await _seed(scope, owner)
    async with scope(owner) as s:
        (person,) = await svc.upsert_people(s, owner, slug, [PersonIn(name="Ana")])
        stamp = person.updated_at.isoformat()
    async with scope(owner) as s:
        await svc.upsert_people(s, owner, slug, [PersonIn(name="Ana", notes="x")])
    with pytest.raises(StaleError):
        async with scope(owner) as s:
            await svc.upsert_people(
                s, owner, slug, [PersonIn(name="Ana", notes="y", expected_updated_at=stamp)]
            )


async def test_location_patch_is_guarded_and_returns_the_new_revision(scope, owner):
    slug = await _seed(scope, owner)
    seen = (await _doc(scope, owner, slug))["locations"][0]["updated_at"]
    async with scope(owner) as s:
        saved = await loc_svc.update_location(
            s, owner, slug, "faro", loc_svc.LocationPatch(notes="uno", expected_updated_at=seen)
        )
    assert saved["updated_at"] != seen
    assert saved["notes"] == "uno"
    with pytest.raises(StaleError) as stale:
        async with scope(owner) as s:
            await loc_svc.update_location(
                s, owner, slug, "faro", loc_svc.LocationPatch(notes="dos", expected_updated_at=seen)
            )
    assert stale.value.current["notes"] == "uno"
    async with scope(owner) as s:  # the fresh stamp saves
        await loc_svc.update_location(
            s,
            owner,
            slug,
            "faro",
            loc_svc.LocationPatch(notes="tres", expected_updated_at=saved["updated_at"]),
        )


async def test_two_saves_at_once_cannot_both_pass(scope, owner):
    slug = await _seed(scope, owner)
    seen = (await _doc(scope, owner, slug))["shots"][0]["updated_at"]

    async def save(what: str):
        async with scope(owner) as s:
            await svc.upsert_shots(
                s, owner, slug, [ShotIn(code="1.1", what=what, expected_updated_at=seen)]
            )

    results = await asyncio.gather(save("a"), save("b"), return_exceptions=True)
    assert sum(isinstance(r, StaleError) for r in results) == 1
    assert sum(r is None for r in results) == 1
