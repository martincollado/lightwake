# SPDX-License-Identifier: AGPL-3.0-or-later
"""Voice studio over the API (ADR-029), on its own database (`lightwake_test_api_studio`)."""

import json
from pathlib import Path
import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from lightwake_domain.auth import Actor
from lightwake_domain.db import make_engine, make_sessionmaker, workspace_scope
from lightwake_domain.enums import Role
from lightwake_domain.errors import NotFoundError
from lightwake_domain.services import studio

from . import conftest

DB = "studio"
EXAMPLE = json.loads(
    (Path(__file__).resolve().parents[3] / "fixtures/example/planos.json").read_text("utf-8")
)
TEXT = "Aquí estaba el faro. Después se hizo el silencio. Nadie volvió a encender la luz."
SPLIT = TEXT.index("Después")
ZERO = "00000000-0000-0000-0000-000000000000"


@pytest.fixture(scope="module")
def _studio_db():
    owner, app = conftest.OWNER, conftest.APP
    conftest.OWNER, conftest.APP = conftest.database_urls("api", DB)
    yield
    conftest.OWNER, conftest.APP = owner, app


@pytest.fixture(scope="module")
async def client(_studio_db, client):
    return client


@pytest.fixture(scope="module")
async def editor(_studio_db, make_member):
    return await make_member("editor")


@pytest.fixture(scope="module")
async def viewer(_studio_db, make_member):
    return await make_member("viewer")


@pytest.fixture(scope="module")
async def slug(client):
    r = await client.post("/v1/import/v0", json=EXAMPLE)
    assert r.status_code == 201, r.text
    slug = r.json()["slug"]
    r = await client.put(f"/v1/projects/{slug}/voice-blocks", json=[{"code": "V1", "text": TEXT}])
    assert r.status_code in (200, 201), r.text
    return slug


async def _upload(client, slug: str, name: str = "t.wav") -> str:
    r = await client.post(
        f"/v1/projects/{slug}/assets",
        files={"file": (name, b"RIFF....WAVEfmt ", "audio/wav")},
        data={"kind": "voice"},
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _cue(view, code):
    return next(c for b in view["blocks"] for c in b["cues"] if c["code"] == code)


def _take_body(asset_id: str, **kw) -> dict:
    return {
        "asset_id": asset_id,
        "voice": "Ana",
        "duration_s": 4,
        "slot_offset_s": -1,
        "capture": {"hole_duration_s": 18, "preroll_s": 1},
        **kw,
    }


async def test_full_flow(client, slug, editor):
    base = f"/v1/projects/{slug}/studio"
    r = await client.get(base)
    assert r.status_code == 200, r.text
    view = r.json()
    assert next(c["code"] for b in view["blocks"] for c in b["cues"]) == "V1.1"

    r = await client.post(f"{base}/blocks/V1/split", json={"position": SPLIT}, headers=editor)
    assert r.status_code == 200, r.text
    assert [c["code"] for c in r.json()["blocks"][0]["cues"]] == ["V1.1", "V1.2"]

    r = await client.patch(
        f"{base}/cues/V1.1", json={"speaker": "Narrador", "direction": "cálido"}, headers=editor
    )
    assert r.status_code == 200, r.text
    cue = _cue(r.json(), "V1.1")
    assert (cue["speaker"], cue["direction"]) == ("Narrador", "cálido")

    a1, a2 = await _upload(client, slug, "a.wav"), await _upload(client, slug, "b.wav")
    r = await client.post(f"{base}/cues/V1.1/takes", json=_take_body(a1), headers=editor)
    assert r.status_code == 201, r.text
    t1 = _cue(r.json(), "V1.1")["takes"][0]
    assert t1["active"] is True

    # recording a take asks the worker to measure it
    engine = create_async_engine(conftest.OWNER)
    async with engine.begin() as conn:
        jobs = (
            await conn.execute(text("SELECT payload FROM jobs WHERE kind = 'measure_voice_take'"))
        ).all()
    await engine.dispose()
    assert any(row[0]["take_id"] == t1["id"] for row in jobs)

    r = await client.post(f"{base}/cues/V1.1/takes", json=_take_body(a2), headers=editor)
    t2 = _cue(r.json(), "V1.1")["takes"][-1]
    assert t2["id"] != t1["id"]

    r = await client.put(f"{base}/cues/V1.1/chosen", json={"take_id": t2["id"]}, headers=editor)
    assert r.status_code == 200, r.text
    assert [t["id"] for t in _cue(r.json(), "V1.1")["takes"] if t["active"]] == [t2["id"]]

    r = await client.post(
        f"{base}/cues/V1.1/retake", json={"take_id": t2["id"], "text": "más lento"}, headers=editor
    )
    assert r.status_code == 200, r.text
    assert _cue(r.json(), "V1.1")["retake_request"]

    r = await client.patch(
        f"{base}/takes/{t2['id']}", json={"note": "buena", "placement": "rule"}, headers=editor
    )
    assert r.status_code == 200, r.text
    got = next(t for t in _cue(r.json(), "V1.1")["takes"] if t["id"] == t2["id"])
    assert (got["note"], got["placement"]) == ("buena", "rule")

    r = await client.post(f"{base}/takes/{t2['id']}/keep-here", headers=editor)
    assert r.status_code == 200, r.text

    r = await client.put(f"{base}/vision", json={"body_md": "Voz cálida."}, headers=editor)
    assert r.status_code == 200, r.text
    assert r.json()["vision"]["body_md"] == "Voz cálida."

    r = await client.post(f"{base}/cues/V1.1/merge-next", headers=editor)
    assert r.status_code == 200, r.text
    assert [c["code"] for c in r.json()["blocks"][0]["cues"]] == ["V1.1"]

    r = await client.get(f"{base}/history?limit=5")
    assert r.status_code == 200, r.text
    hist = r.json()
    assert 0 < len(hist) <= 5
    assert all(h["action"].startswith("studio.") for h in hist)


async def test_viewer_reads_but_cannot_write(client, slug, viewer):
    base = f"/v1/projects/{slug}/studio"
    assert (await client.get(base, headers=viewer)).status_code == 200
    assert (await client.get(f"{base}/history", headers=viewer)).status_code == 200
    calls = [
        ("post", f"{base}/blocks/V1/split", {"position": 3}),
        ("post", f"{base}/cues/V1.1/merge-next", None),
        ("patch", f"{base}/cues/V1.1", {"speaker": "x"}),
        ("post", f"{base}/cues/V1.1/retake", {"take_id": ZERO, "text": "x"}),
        ("post", f"{base}/cues/V1.1/takes", _take_body(ZERO)),
        ("put", f"{base}/cues/V1.1/chosen", {"take_id": ZERO}),
        ("patch", f"{base}/takes/{ZERO}", {"note": "x"}),
        ("post", f"{base}/takes/{ZERO}/keep-here", None),
        ("put", f"{base}/vision", {"body_md": "x"}),
    ]
    for method, url, body in calls:
        r = await client.request(method, url, json=body, headers=viewer)
        assert r.status_code == 403, (method, url, r.text)
        assert r.headers["content-type"].startswith("application/problem+json")


async def test_unknown_things_are_404_problem_json(client, slug):
    base = f"/v1/projects/{slug}/studio"
    for r in (
        await client.patch(f"{base}/cues/V9.9", json={"speaker": "x"}),
        await client.put(f"{base}/cues/V1.1/chosen", json={"take_id": ZERO}),
        await client.patch(f"{base}/takes/{ZERO}", json={"note": "x"}),
        await client.get("/v1/projects/nope/studio"),
    ):
        assert r.status_code == 404, r.text
        assert r.headers["content-type"].startswith("application/problem+json")
    r = await client.patch(f"{base}/cues/V1.1", json={"bogus": 1})
    assert r.status_code == 422


async def test_another_workspace_cannot_see_the_project(client, slug):
    """Under RLS the app role bound to a different workspace finds neither the project nor cues."""
    other = Actor(workspace_id=uuid.uuid4(), user_id="u-other", role=Role.OWNER)
    engine = make_engine(conftest.APP, pool_size=1)
    factory = make_sessionmaker(engine)
    try:
        async with workspace_scope(factory, other.workspace_id) as s:
            with pytest.raises(NotFoundError):
                await studio.studio_view(s, other, slug)
            assert (await s.execute(text("SELECT count(*) FROM voice_cues"))).scalar_one() == 0
    finally:
        await engine.dispose()
