# SPDX-License-Identifier: AGPL-3.0-or-later
"""409 `stale` on the sheets that save a whole row (ADR-038 §3): the HTTP contract."""

import json

import pytest

from lightwake_domain.testing import database_urls

from .conftest import ROOT, running_app

OWNER, APP = database_urls("api", "stale")


@pytest.fixture(scope="module")
async def client(tmp_path_factory):
    async with running_app(OWNER, APP, tmp_path_factory.mktemp("storage")) as c:
        yield c


async def _project(client) -> str:
    example = json.loads((ROOT / "fixtures/example/planos.json").read_text())
    return (await client.post("/v1/import/v0", json=example)).json()["slug"]


async def _doc(client, slug: str) -> dict:
    return (await client.get(f"/v1/projects/{slug}")).json()


async def test_a_shot_sheet_that_read_an_old_row_gets_409_stale_with_the_current_row(client):
    slug = await _project(client)
    shot = (await _doc(client, slug))["shots"][0]
    seen = shot["updated_at"]
    first = await client.put(
        f"/v1/projects/{slug}/shots",
        json=[{"code": shot["code"], "what": "La otra persona", "expected_updated_at": seen}],
    )
    assert first.status_code == 200, first.text
    late = await client.put(
        f"/v1/projects/{slug}/shots",
        json=[
            {"code": shot["code"], "what": "Yo, con la ficha vieja", "expected_updated_at": seen}
        ],
    )
    assert late.status_code == 409
    assert late.headers["content-type"].startswith("application/problem+json")
    body = late.json()
    assert body["code"] == "stale"
    assert body["status"] == 409
    assert body["current"]["what"] == "La otra persona"  # real JSON, not stringified
    assert body["current"]["code"] == shot["code"]
    assert body["current"]["updated_at"] != seen
    after = next(s for s in (await _doc(client, slug))["shots"] if s["code"] == shot["code"])
    assert after["what"] == "La otra persona"  # the stale save changed nothing


async def test_overwriting_means_sending_the_current_revision(client):
    slug = await _project(client)
    shot = (await _doc(client, slug))["shots"][0]
    await client.put(f"/v1/projects/{slug}/shots", json=[{"code": shot["code"], "what": "uno"}])
    stale = await client.put(
        f"/v1/projects/{slug}/shots",
        json=[{"code": shot["code"], "what": "dos", "expected_updated_at": shot["updated_at"]}],
    )
    current = stale.json()["current"]["updated_at"]
    again = await client.put(
        f"/v1/projects/{slug}/shots",
        json=[{"code": shot["code"], "what": "dos", "expected_updated_at": current}],
    )
    assert again.status_code == 200  # «Sobrescribir» = save again against what is there now


async def test_no_field_means_no_check_so_the_mcp_keeps_working(client):
    slug = await _project(client)
    shot = (await _doc(client, slug))["shots"][0]
    for what in ("a", "b", "c"):
        r = await client.put(
            f"/v1/projects/{slug}/shots", json=[{"code": shot["code"], "what": what}]
        )
        assert r.status_code == 200


async def test_location_patch_is_guarded(client):
    slug = await _project(client)
    loc = (await client.get(f"/v1/projects/{slug}/locations")).json()[0]
    ok = await client.patch(
        f"/v1/projects/{slug}/locations/{loc['id']}",
        json={"notes": "primera", "expected_updated_at": loc["updated_at"]},
    )
    assert ok.status_code == 200, ok.text
    assert ok.json()["updated_at"] != loc["updated_at"]
    late = await client.patch(
        f"/v1/projects/{slug}/locations/{loc['id']}",
        json={"notes": "segunda", "expected_updated_at": loc["updated_at"]},
    )
    assert late.status_code == 409
    assert late.json()["code"] == "stale"
    assert late.json()["current"]["notes"] == "primera"


async def test_voice_cue_patch_is_guarded(client):
    slug = await _project(client)
    view = (await client.get(f"/v1/projects/{slug}/studio")).json()
    cue = view["blocks"][0]["cues"][0]
    ok = await client.patch(
        f"/v1/projects/{slug}/studio/cues/{cue['code']}",
        json={"speaker": "Ana", "expected_updated_at": cue["updated_at"]},
    )
    assert ok.status_code == 200, ok.text
    late = await client.patch(
        f"/v1/projects/{slug}/studio/cues/{cue['code']}",
        json={"speaker": "Luis", "expected_updated_at": cue["updated_at"]},
    )
    assert late.status_code == 409
    assert late.json()["code"] == "stale"
    assert late.json()["current"]["speaker"] == "Ana"


async def test_permit_document_and_voice_block_puts_are_guarded(client):
    slug = await _project(client)
    doc = await _doc(client, slug)
    permit, block = doc["permits"][0], doc["voice_blocks"][0]
    await client.put(
        f"/v1/projects/{slug}/permits", json=[{"entity": permit["entity"], "scope": "cambiado"}]
    )
    r = await client.put(
        f"/v1/projects/{slug}/permits",
        json=[{"entity": permit["entity"], "expected_updated_at": permit["updated_at"]}],
    )
    assert (r.status_code, r.json()["code"]) == (409, "stale")
    await client.put(
        f"/v1/projects/{slug}/voice-blocks", json=[{"code": block["code"], "text": "cambiado"}]
    )
    r = await client.put(
        f"/v1/projects/{slug}/voice-blocks",
        json=[{"code": block["code"], "expected_updated_at": block["updated_at"]}],
    )
    assert (r.status_code, r.json()["code"]) == (409, "stale")
