# SPDX-License-Identifier: AGPL-3.0-or-later
"""Narrators over the API (E110g/E110f), on its own database (`lightwake_test_api_narrators`):
the registry, roles, names, archive, and linking blocks and cues with the four transitions
(link, unlink, rename, archive). All names are invented."""

import json
from pathlib import Path
import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from . import conftest

DB = "narrators"
EXAMPLE = json.loads(
    (Path(__file__).resolve().parents[3] / "fixtures/example/planos.json").read_text("utf-8")
)
TEXT = "Aquí estaba el faro. Después se hizo el silencio. Nadie volvió a encender la luz."
SPLIT = TEXT.index("Después")


@pytest.fixture(scope="module")
def _db():
    owner, app = conftest.OWNER, conftest.APP
    conftest.OWNER, conftest.APP = conftest.database_urls("api", DB)
    yield
    conftest.OWNER, conftest.APP = owner, app


@pytest.fixture(scope="module")
async def client(_db, client):
    return client


@pytest.fixture(scope="module")
async def viewer(_db, make_member):
    return await make_member("viewer")


@pytest.fixture(scope="module")
async def slug(client):
    r = await client.post("/v1/import/v0", json=EXAMPLE)
    assert r.status_code == 201, r.text
    slug = r.json()["slug"]
    r = await client.put(f"/v1/projects/{slug}/voice-blocks", json=[{"code": "V1", "text": TEXT}])
    assert r.status_code in (200, 201), r.text
    return slug


async def _sql(sql: str, **params):
    engine = create_async_engine(conftest.OWNER)
    try:
        async with engine.begin() as conn:
            result = await conn.execute(text(sql), params)
            return result.all() if result.returns_rows else []
    finally:
        await engine.dispose()


async def _new(client, name: str, **extra) -> dict:
    r = await client.post("/v1/narrators", json={"name": name, **extra})
    assert r.status_code == 201, r.text
    return r.json()


def _block(view: dict, code: str = "V1") -> dict:
    return next(b for b in view["blocks"] if b["code"] == code)


def _cue(view: dict, code: str) -> dict:
    return next(c for b in view["blocks"] for c in b["cues"] if c["code"] == code)


async def test_registry_names_kinds_and_archive(client):
    human = await _new(client, "Marta Ruiz", notes="Pausada")
    assert human["kind"] == "human" and human["ai_voice_id"] is None and not human["archived"]
    ai = await _new(client, "Voz Nube", kind="ai", ai_voice_id="abc123XYZ", ai_model="eleven_v3")
    assert ai["kind"] == "ai" and ai["ai_model"] == "eleven_v3"
    # an AI narrator needs its voice id; a malformed one is refused
    assert (await client.post("/v1/narrators", json={"name": "X", "kind": "ai"})).status_code == 422
    bad = {"name": "Y", "kind": "ai", "ai_voice_id": "no spaces"}
    assert (await client.post("/v1/narrators", json=bad)).status_code == 422
    odd = {"name": "Z", "kind": "ai", "ai_voice_id": "abc", "ai_model": "eleven_nope"}
    assert (await client.post("/v1/narrators", json=odd)).status_code == 422
    # names are unique among the live ones, case-insensitively
    assert (await client.post("/v1/narrators", json={"name": "marta ruiz"})).status_code == 409
    r = await client.patch(f"/v1/narrators/{ai['id']}", json={"name": "MARTA RUIZ"})
    assert r.status_code == 409
    # archived frees the name; bringing it back while taken is a conflict, not a 500
    r = await client.patch(f"/v1/narrators/{human['id']}", json={"archived": True})
    assert r.status_code == 200 and r.json()["archived"]
    again = await _new(client, "Marta Ruiz")
    r = await client.patch(f"/v1/narrators/{human['id']}", json={"archived": False})
    assert r.status_code == 409
    names = [n["name"] for n in (await client.get("/v1/narrators")).json()]
    assert names.index("Marta Ruiz") < len(names) - 1  # live ones first, archived last
    live = (await client.get("/v1/narrators?archived=false")).json()
    assert all(not n["archived"] for n in live) and again["id"] in {n["id"] for n in live}
    # switching to a person drops the AI fields
    r = await client.patch(f"/v1/narrators/{ai['id']}", json={"kind": "human"})
    assert r.json()["ai_voice_id"] is None and r.json()["ai_model"] is None


async def test_roles_viewer_reads_and_client_is_refused(client, viewer, make_member):
    n = await _new(client, f"Rol {uuid.uuid4().hex[:4]}")
    assert (await client.get("/v1/narrators", headers=viewer)).status_code == 200
    r = await client.post("/v1/narrators", json={"name": "Nope"}, headers=viewer)
    assert r.status_code == 403
    r = await client.patch(f"/v1/narrators/{n['id']}", json={"notes": "x"}, headers=viewer)
    assert r.status_code == 403
    guest = await make_member("client")
    assert (await client.get("/v1/narrators", headers=guest)).status_code == 403


async def test_block_and_cue_links_follow_the_four_transitions(client, slug):
    ana = await _new(client, "Ana Bloque")
    leo = await _new(client, "Leo Toma")
    audio = f"/v1/projects/{slug}/audio"
    # link the block: its author becomes the narrator's name, the audio view shows it
    r = await client.put(f"{audio}/blocks/V1/narrator", json={"narrator_id": ana["id"]})
    assert r.status_code == 200, r.text
    voice = next(v for v in r.json()["voice"] if v["code"] == "V1")
    assert voice["narrator"]["name"] == "Ana Bloque" and voice["author"] == "Ana Bloque"
    assert any(n["id"] == ana["id"] for n in r.json()["narrators"])
    # a cue of its own: split, override the second cue
    r = await client.post(f"/v1/projects/{slug}/studio/blocks/V1/split", json={"position": SPLIT})
    assert r.status_code == 200, r.text
    r = await client.patch(f"/v1/projects/{slug}/studio/cues/V1.2", json={"narrator_id": leo["id"]})
    assert r.status_code == 200, r.text
    view = r.json()
    assert _block(view)["narrator"]["name"] == "Ana Bloque"
    assert _cue(view, "V1.1")["narrator"] is None
    assert _cue(view, "V1.1")["voice_narrator"]["name"] == "Ana Bloque"
    assert _cue(view, "V1.2")["speaker"] == "Leo Toma"
    assert _cue(view, "V1.2")["voice_narrator"]["name"] == "Leo Toma"
    # rename: every linked row follows
    await client.patch(f"/v1/narrators/{leo['id']}", json={"name": "Leo Segundo"})
    view = (await client.get(f"/v1/projects/{slug}/studio")).json()
    assert _cue(view, "V1.2")["speaker"] == "Leo Segundo"
    used = next(n for n in (await client.get("/v1/narrators")).json() if n["id"] == ana["id"])
    assert used["projects"] == 1
    # archive: the links stay, but an archived narrator cannot be picked again
    await client.patch(f"/v1/narrators/{ana['id']}", json={"archived": True})
    view = (await client.get(f"/v1/projects/{slug}/studio")).json()
    assert _block(view)["narrator"]["archived"] is True
    assert all(n["id"] != ana["id"] for n in view["narrators"])
    r = await client.patch(f"/v1/projects/{slug}/studio/cues/V1.1", json={"narrator_id": ana["id"]})
    assert r.status_code == 422
    # unlink the cue: its own name goes and it falls back to the block's
    r = await client.patch(f"/v1/projects/{slug}/studio/cues/V1.2", json={"narrator_id": None})
    cue = _cue(r.json(), "V1.2")
    assert cue["narrator"] is None and cue["speaker"] is None
    assert cue["voice_narrator"]["name"] == "Ana Bloque"
    # unlink the block: the author it wrote goes too
    r = await client.put(f"{audio}/blocks/V1/narrator", json={"narrator_id": None})
    voice = next(v for v in r.json()["voice"] if v["code"] == "V1")
    assert voice["narrator"] is None and voice["author"] is None
    # a free-text author written by hand through the upsert stays (nothing was linked)
    await client.put(f"/v1/projects/{slug}/voice-blocks", json=[{"code": "V1", "author": "A mano"}])
    view = (await client.get(f"/v1/projects/{slug}/studio")).json()
    assert _block(view)["author"] == "A mano" and _block(view)["narrator"] is None


async def test_voice_blocks_upsert_links_by_id(client, slug):
    n = await _new(client, "Upsert Voz")
    r = await client.put(
        f"/v1/projects/{slug}/voice-blocks", json=[{"code": "V2", "text": "Otro bloque."}]
    )
    assert r.status_code in (200, 201)
    r = await client.put(
        f"/v1/projects/{slug}/voice-blocks", json=[{"code": "V2", "narrator_id": n["id"]}]
    )
    assert r.status_code in (200, 201), r.text
    view = (await client.get(f"/v1/projects/{slug}/studio")).json()
    assert _block(view, "V2")["narrator"]["name"] == "Upsert Voz"
    assert _block(view, "V2")["author"] == "Upsert Voz"


async def test_another_workspaces_narrator_is_refused(client, slug):
    ws, foreign = uuid.uuid4(), uuid.uuid4()
    await _sql(
        "INSERT INTO workspaces (id, name, default_language, settings) "
        "VALUES (:w, 'Other', 'es', '{}'::jsonb)",
        w=ws,
    )
    await _sql(
        "INSERT INTO narrators (id, workspace_id, name, kind) VALUES (:n, :w, 'Ajeno', 'human')",
        n=foreign,
        w=ws,
    )
    assert all(n["id"] != str(foreign) for n in (await client.get("/v1/narrators")).json())
    r = await client.patch(f"/v1/narrators/{foreign}", json={"notes": "x"})
    assert r.status_code == 404
    r = await client.put(
        f"/v1/projects/{slug}/audio/blocks/V1/narrator", json={"narrator_id": str(foreign)}
    )
    assert r.status_code == 404
    r = await client.patch(
        f"/v1/projects/{slug}/studio/cues/V1.1", json={"narrator_id": str(foreign)}
    )
    assert r.status_code == 404
    r = await client.put(
        f"/v1/projects/{slug}/voice-blocks", json=[{"code": "V1", "narrator_id": str(foreign)}]
    )
    assert r.status_code == 404


async def _fresh(client) -> str:
    r = await client.post("/v1/import/v0", json=EXAMPLE)
    assert r.status_code == 201, r.text
    slug = r.json()["slug"]
    r = await client.put(f"/v1/projects/{slug}/voice-blocks", json=[{"code": "V1", "text": TEXT}])
    assert r.status_code in (200, 201), r.text
    return slug


async def test_hand_written_names_unlink_and_the_picker_none_clears_them(client):
    slug = await _fresh(client)
    n = await _new(client, f"Deriva {uuid.uuid4().hex[:4]}")
    base = f"/v1/projects/{slug}"
    await client.put(f"{base}/audio/blocks/V1/narrator", json={"narrator_id": n["id"]})
    # an author written by hand that is not the narrator's name unlinks it
    await client.put(f"{base}/voice-blocks", json=[{"code": "V1", "author": "Otra voz"}])
    view = (await client.get(f"{base}/studio")).json()
    assert _block(view)["narrator"] is None and _block(view)["author"] == "Otra voz"
    # the same name keeps the link
    await client.put(f"{base}/audio/blocks/V1/narrator", json={"narrator_id": n["id"]})
    await client.put(f"{base}/voice-blocks", json=[{"code": "V1", "author": n["name"]}])
    assert _block((await client.get(f"{base}/studio")).json())["narrator"]["id"] == n["id"]
    # the picker's «none» clears a hand-written author too
    await client.put(f"{base}/voice-blocks", json=[{"code": "V1", "author": "A mano"}])
    r = await client.put(f"{base}/audio/blocks/V1/narrator", json={"narrator_id": None})
    assert next(v for v in r.json()["voice"] if v["code"] == "V1")["author"] is None
    # a cue: a typed speaker unlinks; «none» (narrator and speaker null) clears both
    await client.patch(f"{base}/studio/cues/V1.1", json={"narrator_id": n["id"]})
    r = await client.patch(f"{base}/studio/cues/V1.1", json={"speaker": "Abuela"})
    cue = _cue(r.json(), "V1.1")
    assert cue["narrator"] is None and cue["speaker"] == "Abuela"
    r = await client.patch(f"{base}/studio/cues/V1.1", json={"narrator_id": None, "speaker": None})
    assert _cue(r.json(), "V1.1")["speaker"] is None


async def test_split_merge_and_snapshots_carry_the_links(client):
    slug = await _fresh(client)
    block_n = await _new(client, f"Bloque {uuid.uuid4().hex[:4]}")
    cue_n = await _new(client, f"Toma {uuid.uuid4().hex[:4]}")
    base = f"/v1/projects/{slug}"
    await client.put(f"{base}/audio/blocks/V1/narrator", json={"narrator_id": block_n["id"]})
    await client.patch(f"{base}/studio/cues/V1.1", json={"narrator_id": cue_n["id"]})
    # split: both halves keep the take's narrator
    r = await client.post(f"{base}/studio/blocks/V1/split", json={"position": SPLIT})
    assert r.status_code == 200, r.text
    assert {_cue(r.json(), c)["narrator"]["id"] for c in ("V1.1", "V1.2")} == {cue_n["id"]}
    # snapshot, then change everything, then restore
    r = await client.post(f"{base}/snapshots", json={"label": "con narradores"})
    assert r.status_code == 201, r.text
    snap = r.json()["id"]
    await client.put(f"{base}/audio/blocks/V1/narrator", json={"narrator_id": None})
    await client.patch(f"{base}/studio/cues/V1.1", json={"narrator_id": None, "speaker": None})
    await client.patch(f"/v1/narrators/{block_n['id']}", json={"archived": True})
    r = await client.post(f"{base}/snapshots/{snap}/restore")
    assert r.status_code in (200, 201), r.text
    view = (await client.get(f"{base}/studio")).json()
    assert _block(view)["narrator"]["id"] == block_n["id"]  # archived, still brought back
    assert _cue(view, "V1.1")["narrator"]["id"] == cue_n["id"]
    # merge: the first cue's narrator wins, a lone one on the second is kept
    r = await client.post(f"{base}/studio/cues/V1.1/merge-next")
    assert r.status_code == 200, r.text
    assert _cue(r.json(), "V1.1")["narrator"]["id"] == cue_n["id"]


async def test_only_editors_get_the_workspace_list_in_project_views(client, viewer):
    slug = await _fresh(client)
    await _new(client, f"Visible {uuid.uuid4().hex[:4]}")
    assert (await client.get(f"/v1/projects/{slug}/audio")).json()["narrators"]
    as_viewer = await client.get(f"/v1/projects/{slug}/audio", headers=viewer)
    assert as_viewer.status_code == 200 and as_viewer.json()["narrators"] == []
