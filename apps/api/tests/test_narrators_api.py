# SPDX-License-Identifier: AGPL-3.0-or-later
"""Narrators over the API (E110g/E110f), on its own database (`lightwake_test_api_narrators`):
the registry, roles, names, archive, and linking blocks and cues with the four transitions
(link, unlink, rename, archive). All names are invented."""

import json
from pathlib import Path
import uuid

import pytest
from sqlalchemy import select, text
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
    # link the block: the audio view shows the narrator, the author is not written
    r = await client.put(f"{audio}/blocks/V1/narrator", json={"narrator_id": ana["id"]})
    assert r.status_code == 200, r.text
    voice = next(v for v in r.json()["voice"] if v["code"] == "V1")
    assert voice["narrator"]["name"] == "Ana Bloque" and voice["author"] is None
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
    # unlink the block: nobody is left, and there was no author to lose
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
    assert _block(view, "V2")["author"] is None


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


async def test_the_author_and_the_narrator_are_independent(client):
    slug = await _fresh(client)
    n = await _new(client, f"Deriva {uuid.uuid4().hex[:4]}")
    base = f"/v1/projects/{slug}"
    await client.put(f"{base}/audio/blocks/V1/narrator", json={"narrator_id": n["id"]})
    # another author keeps the link, and no narrator operation touches it
    await client.put(f"{base}/voice-blocks", json=[{"code": "V1", "author": "Otra persona"}])
    view = (await client.get(f"{base}/studio")).json()
    assert _block(view)["narrator"]["id"] == n["id"] and _block(view)["author"] == "Otra persona"
    renamed = f"Nuevo {uuid.uuid4().hex[:4]}"
    await client.patch(f"/v1/narrators/{n['id']}", json={"name": renamed})
    view = (await client.get(f"{base}/studio")).json()
    assert _block(view)["author"] == "Otra persona"
    for value in (n["id"], None):  # link, then the picker's «none»
        r = await client.put(f"{base}/audio/blocks/V1/narrator", json={"narrator_id": value})
        assert next(v for v in r.json()["voice"] if v["code"] == "V1")["author"] == "Otra persona"
    # rows of the old coupling (author = narrator name) still follow a rename
    await client.put(f"{base}/voice-blocks", json=[{"code": "V1", "author": renamed}])
    await client.put(f"{base}/audio/blocks/V1/narrator", json={"narrator_id": n["id"]})
    await client.patch(f"/v1/narrators/{n['id']}", json={"name": renamed + " II"})
    view = (await client.get(f"{base}/studio")).json()
    assert _block(view)["author"] == renamed + " II"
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


async def _studio(client, slug: str) -> dict:
    r = await client.get(f"/v1/projects/{slug}/studio")
    assert r.status_code == 200, r.text
    return r.json()


def _who(item: dict) -> tuple[str | None, str | None]:
    narrator = item["voice_narrator"]
    return (narrator["name"] if narrator else None), item["narrator_source"]


async def test_the_project_narrator_applies_until_a_block_or_cue_differs(client):
    slug = await _fresh(client)
    base = f"/v1/projects/{slug}"
    tag = uuid.uuid4().hex[:4]
    all_n = await _new(client, f"Voz del proyecto {tag}")
    block_n = await _new(client, f"Voz del bloque {tag}")
    cue_n = await _new(client, f"Voz de la toma {tag}")
    await client.put(f"{base}/voice-blocks", json=[{"code": "V1", "author": "Quien escribe"}])
    assert _who(_block(await _studio(client, slug))) == (None, None)

    r = await client.put(f"{base}/narrator", json={"narrator_id": all_n["id"]})
    assert r.status_code == 200, r.text
    assert r.json()["default_narrator_id"] == all_n["id"]
    assert r.json()["default_narrator"]["name"] == all_n["name"]
    used = next(x for x in (await client.get("/v1/narrators")).json() if x["id"] == all_n["id"])
    assert used["projects"] == 1

    # old blocks and new ones, with nothing written on their rows
    await client.put(f"{base}/voice-blocks", json=[{"code": "V9", "text": "Bloque nuevo."}])
    view = await _studio(client, slug)
    assert view["default_narrator"]["id"] == all_n["id"]
    for block in view["blocks"]:
        assert block["narrator"] is None and _who(block) == (all_n["name"], "project")
        assert all(_who(c) == (all_n["name"], "project") for c in block["cues"])
        assert all(c["speaker"] is None and c["narrator_id"] is None for c in block["cues"])
    assert _block(view)["author"] == "Quien escribe" and _block(view, "V9")["author"] is None

    # a block and a cue that differ win; audio says which
    r = await client.post(f"{base}/studio/blocks/V1/split", json={"position": SPLIT})
    assert r.status_code == 200, r.text
    await client.put(f"{base}/audio/blocks/V9/narrator", json={"narrator_id": block_n["id"]})
    await client.patch(f"{base}/studio/cues/V1.2", json={"narrator_id": cue_n["id"]})
    view = await _studio(client, slug)
    assert _who(_block(view, "V9")) == (block_n["name"], "block")
    assert _who(_cue(view, "V9.1")) == (block_n["name"], "block")
    assert _who(_cue(view, "V1.1")) == (all_n["name"], "project")
    assert _who(_cue(view, "V1.2")) == (cue_n["name"], "cue")
    audio = (await client.get(f"{base}/audio")).json()
    voice = {v["code"]: v for v in audio["voice"]}
    assert audio["default_narrator"]["id"] == all_n["id"]
    assert _who(voice["V9"]) == (block_n["name"], "block")
    assert _who(voice["V1"]) == (all_n["name"], "project")
    assert [(c["code"], c["narrator"]["id"]) for c in voice["V1"]["cue_narrators"]] == [
        ("V1.2", cue_n["id"])
    ]

    # archived: it keeps applying, flagged; sending it again is fine, picking it elsewhere is not
    await client.patch(f"/v1/narrators/{all_n['id']}", json={"archived": True})
    view = await _studio(client, slug)
    assert _who(_cue(view, "V1.1")) == (all_n["name"], "project")
    assert view["default_narrator"]["archived"] is True
    r = await client.put(f"{base}/narrator", json={"narrator_id": all_n["id"]})
    assert r.status_code == 200, r.text
    other = await _fresh(client)
    r = await client.put(f"/v1/projects/{other}/narrator", json={"narrator_id": all_n["id"]})
    assert r.status_code == 422, r.text

    # clearing falls back to nothing, and the overrides stay
    r = await client.put(f"{base}/narrator", json={"narrator_id": None})
    assert r.status_code == 200 and r.json()["default_narrator"] is None, r.text
    view = await _studio(client, slug)
    assert view["default_narrator"] is None
    assert _who(_cue(view, "V1.1")) == (None, None)
    assert _who(_cue(view, "V1.2")) == (cue_n["name"], "cue")
    assert _who(_block(view, "V9")) == (block_n["name"], "block")


async def test_the_project_narrator_is_guarded(client, viewer):
    slug = await _fresh(client)
    base = f"/v1/projects/{slug}/narrator"
    n = await _new(client, f"Guardia {uuid.uuid4().hex[:4]}")
    assert (await client.put(base, json={})).status_code == 422  # null must be explicit
    r = await client.put(base, json={"narrator_id": n["id"]}, headers=viewer)
    assert r.status_code == 403, r.text
    stale = "2000-01-01T00:00:00+00:00"
    r = await client.put(base, json={"narrator_id": n["id"], "expected_updated_at": stale})
    assert r.status_code == 409, r.text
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
    r = await client.put(base, json={"narrator_id": str(foreign)})
    assert r.status_code == 404, r.text
    r = await client.put(base, json={"narrator_id": n["id"]})
    assert r.status_code == 200, r.text
    r = await client.put(
        base, json={"narrator_id": None, "expected_updated_at": r.json()["updated_at"]}
    )
    assert r.status_code == 200, r.text
    actions = await _sql(
        "SELECT action FROM audit_log WHERE action LIKE 'project.narrator%' AND target = :s "
        "ORDER BY action",
        s=slug,
    )
    assert [a[0] for a in actions] == ["project.narrator_cleared", "project.narrator_set"]


async def test_snapshots_carry_the_project_narrator(client):
    slug = await _fresh(client)
    base = f"/v1/projects/{slug}"
    n = await _new(client, f"Foto {uuid.uuid4().hex[:4]}")
    await client.put(f"{base}/narrator", json={"narrator_id": n["id"]})
    r = await client.post(f"{base}/snapshots", json={"label": "con voz"})
    assert r.status_code == 201, r.text
    await client.put(f"{base}/narrator", json={"narrator_id": None})
    r = await client.post(f"{base}/snapshots/{r.json()['id']}/restore")
    assert r.status_code in (200, 201), r.text
    assert (await _studio(client, slug))["default_narrator"]["id"] == n["id"]
    # the exchange document never carries it
    assert n["id"] not in (await client.get(base)).text


async def test_the_booths_fallback_name_becomes_the_narrators(client):
    """The web booth names a take `speaker || author || recordist`: with a narrator that applies
    and no speaker, neither of the last two is who is speaking."""
    slug = await _fresh(client)
    base = f"/v1/projects/{slug}"
    n = await _new(client, f"Cabina {uuid.uuid4().hex[:4]}")
    await client.put(f"{base}/voice-blocks", json=[{"code": "V1", "author": "Quien escribe"}])
    await client.put(f"{base}/narrator", json={"narrator_id": n["id"]})

    async def voice_of(sent: str) -> str:
        r = await client.post(
            f"{base}/assets",
            files={"file": ("t.wav", uuid.uuid4().bytes, "audio/wav")},
            data={"kind": "voice"},
        )
        assert r.status_code == 201, r.text
        body = {"asset_id": r.json()["id"], "voice": sent, "duration_s": 4}
        r = await client.post(f"{base}/studio/cues/V1.1/takes", json=body)
        assert r.status_code == 201, r.text
        return next(
            t["voice"] for t in _cue(r.json(), "V1.1")["takes"] if t["asset_id"] == body["asset_id"]
        )

    me = (await client.get("/v1/me")).json()
    assert await voice_of("Quien escribe") == n["name"]
    assert await voice_of(me["name"] or me["email"]) == n["name"]
    assert await voice_of("Otra voz escrita") == "Otra voz escrita"


async def test_generated_takes_and_spend_rows_are_named_after_the_narrator(client):
    from decimal import Decimal

    from lightwake_api.main import app
    from lightwake_domain.auth import Actor
    from lightwake_domain.db import bind_workspace
    from lightwake_domain.enums import Role
    from lightwake_domain.persistence.models import Asset, Generation, Project, VoiceTake
    from lightwake_domain.services import audio

    slug = await _fresh(client)
    base = f"/v1/projects/{slug}"
    n = await _new(client, f"Sintética {uuid.uuid4().hex[:4]}")
    await client.put(f"{base}/voice-blocks", json=[{"code": "V1", "author": "Quien escribe"}])
    r = await client.put(f"{base}/narrator", json={"narrator_id": n["id"]})
    assert r.status_code == 200, r.text
    view = (await client.get(f"{base}/studio")).json()
    assert view["project"]["updated_at"] == r.json()["updated_at"]
    cue_id = _cue(view, "V1.1")["id"]
    me = (await client.get("/v1/me")).json()
    ws = uuid.UUID(me["workspace"]["id"])
    async with app.state.app_factory() as s, s.begin():
        await bind_workspace(s, ws)
        project = (await s.execute(select(Project).where(Project.slug == slug))).scalar_one()
        gen = Generation(
            workspace_id=ws,
            project_id=project.id,
            kind="voice",
            status="completed",
            provider="elevenlabs",
            cost_unit="USD",
            actual_cost=Decimal("0.10"),
            target={"cue_id": cue_id},
        )
        s.add(gen)
        await s.flush()
        asset = Asset(
            workspace_id=ws,
            project_id=project.id,
            kind="voice",
            key=f"k/{gen.id}.mp3",
            mime="audio/mpeg",
            generation_id=gen.id,
            duration_s=Decimal("3"),
        )
        s.add(asset)
        await s.flush()
        actor = Actor(workspace_id=ws, user_id=me["user_id"], role=Role.OWNER)
        linked = await audio.link_generated(s, actor, gen, asset)
        take = await s.get(VoiceTake, uuid.UUID(linked["take_id"]))
        assert take.voice == n["name"]
        gen_id = str(gen.id)
    rows = (await client.get("/v1/spend/generations")).json()
    assert next(x for x in rows if x["id"] == gen_id)["label"]["speaker"] == n["name"]
