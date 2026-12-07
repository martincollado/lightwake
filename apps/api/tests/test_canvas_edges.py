# SPDX-License-Identifier: AGPL-3.0-or-later
"""Removing a canvas edge (DELETE /canvas/edges/{id}) and the domain data the canvas view carries.

Database: run with TEST_OWNER_DATABASE_URL / TEST_DATABASE_URL pointing at `lightwake_test_canvasweb`.
"""

import uuid

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from .conftest import OWNER, ROOT

EXAMPLE_JSON = (ROOT / "fixtures/example/planos.json").read_text()


async def _project(client, title: str) -> str:
    slug = (await client.post("/v1/projects", json={"title": title})).json()["slug"]
    r = await client.put(
        f"/v1/projects/{slug}/shots",
        json=[{"code": "1.1", "what": "A"}, {"code": "1.2", "what": "B"}],
    )
    assert r.status_code == 200, r.text
    assert (await client.post(f"/v1/projects/{slug}/canvas/layout")).status_code == 200
    return slug


async def _view(client, slug: str) -> dict:
    return (await client.get(f"/v1/projects/{slug}/canvas")).json()


async def _connect(client, slug: str) -> tuple[list[dict], str]:
    nodes = (await _view(client, slug))["nodes"]
    r = await client.post(
        f"/v1/projects/{slug}/canvas/edges",
        json=[{"source": nodes[0]["id"], "target": nodes[1]["id"], "kind": "sequence"}],
    )
    assert r.status_code == 201, r.text
    return nodes, (await _view(client, slug))["edges"][0]["id"]


async def test_remove_edge_keeps_nodes_and_audits(client):
    slug = await _project(client, "Edges one")
    nodes, edge_id = await _connect(client, slug)

    r = await client.delete(f"/v1/projects/{slug}/canvas/edges/{edge_id}")
    assert r.status_code == 204

    view = await _view(client, slug)
    assert view["edges"] == []
    assert len(view["nodes"]) == len(nodes)  # only the edge went away

    engine = create_async_engine(OWNER)
    async with engine.connect() as conn:
        rows = (
            await conn.execute(
                text("SELECT target FROM audit_log WHERE action = 'canvas.edge_removed'")
            )
        ).all()
    await engine.dispose()
    assert slug in {row.target for row in rows}

    again = await client.delete(f"/v1/projects/{slug}/canvas/edges/{edge_id}")
    assert again.status_code == 404
    missing = await client.delete(f"/v1/projects/{slug}/canvas/edges/{uuid.uuid4()}")
    assert missing.status_code == 404


async def test_remove_edge_is_scoped_to_its_project_and_needs_editor(client, make_member):
    slug = await _project(client, "Edges two")
    other = await _project(client, "Edges three")
    _, edge_id = await _connect(client, slug)

    # the edge belongs to another project of the same workspace
    r = await client.delete(f"/v1/projects/{other}/canvas/edges/{edge_id}")
    assert r.status_code == 404

    viewer = await make_member("viewer")
    r = await client.delete(f"/v1/projects/{slug}/canvas/edges/{edge_id}", headers=viewer)
    assert r.status_code == 403
    assert len((await _view(client, slug))["edges"]) == 1


async def test_view_carries_data_for_location_and_permit_nodes(client):
    slug = await _project(client, "Edges four")
    await client.put(f"/v1/projects/{slug}/locations", json=[{"name": "Faro de Cabo Mayor"}])
    await client.put(
        f"/v1/projects/{slug}/permits", json=[{"entity": "Ayuntamiento", "scope": "Drone"}]
    )
    r = await client.post(
        f"/v1/projects/{slug}/canvas/nodes",
        json=[
            {"kind": "location", "ref": "Faro de Cabo Mayor"},
            {"kind": "permit", "ref": "Ayuntamiento"},
            {"kind": "note", "content": {"text": "free text"}},
        ],
    )
    assert r.status_code == 201, r.text
    by_kind = {n["kind"]: n for n in r.json()["nodes"]}
    # reference nodes carry the id of their row (where a comment thread hangs from); a note has none
    import uuid

    assert uuid.UUID(by_kind["location"]["ref"]) and uuid.UUID(by_kind["permit"]["ref"])
    assert by_kind["note"]["ref"] is None
    made = await client.post(
        f"/v1/projects/{slug}/comments",
        json={"anchor_kind": "location", "target_ref": by_kind["location"]["ref"], "body": "Hola"},
    )
    assert made.status_code == 201, made.text
    assert made.json()["anchor"]["label"] == "Faro de Cabo Mayor"
    assert by_kind["location"]["data"] == {"name": "Faro de Cabo Mayor"}
    assert by_kind["permit"]["data"]["title"] == "Ayuntamiento"
    assert by_kind["permit"]["data"]["status"] == "not_requested"


async def test_imported_project_opens_on_a_laid_out_canvas(client):
    import json

    example = json.loads(EXAMPLE_JSON)
    example = {**example, "proyecto": example["proyecto"] + " (lienzo)"}
    r = await client.post("/v1/import/v0", json=example)
    assert r.status_code == 201, r.text
    view = (await client.get(f"/v1/projects/{r.json()['slug']}/canvas")).json()
    kinds = [n["kind"] for n in view["nodes"]]
    assert kinds.count("shot") == 5 and kinds.count("part") == 2


async def test_layout_modes_leave_no_overlaps_and_selection_moves_only_its_nodes(client):
    from lightwake_domain.canvas_layout import Box, find_overlaps

    slug = (await client.post("/v1/projects", json={"title": "Layout API"})).json()["slug"]
    shots = [
        {"code": f"{p}.{i}", "what": "texto largo " * (i * 9 % 23)}
        for p in (1, 2)
        for i in range(1, 7)
    ]
    assert (await client.put(f"/v1/projects/{slug}/shots", json=shots)).status_code == 200
    # notes dropped on top of each other and of the shots: the state «Ordenar» has to fix
    notes = [
        {"kind": "note", "x": 0, "y": 0, "content": {"text": "nota " * (n * 7)}} for n in range(5)
    ]
    assert (await client.post(f"/v1/projects/{slug}/canvas/nodes", json=notes)).status_code == 201

    async def overlaps() -> list:
        nodes = (await _view(client, slug))["nodes"]
        boxes = {n["id"]: Box(n["x"], n["y"], n["width"], n["height"]) for n in nodes}
        frames = {n["id"]: [] for n in nodes if n["kind"] == "part"}
        return find_overlaps(boxes, frames)

    for mode in ("parts", "time", "sites", "grid"):
        r = await client.post(f"/v1/projects/{slug}/canvas/layout", json={"mode": mode})
        assert r.status_code == 200, r.text
        assert r.json()["count"] == 12
        assert await overlaps() == [], mode

    before = {n["id"]: (n["x"], n["y"]) for n in (await _view(client, slug))["nodes"]}
    picked = [n["id"] for n in (await _view(client, slug))["nodes"] if n["kind"] == "note"][:3]
    r = await client.post(
        f"/v1/projects/{slug}/canvas/layout", json={"mode": "selection", "ids": picked}
    )
    assert r.status_code == 200, r.text
    after = {n["id"]: (n["x"], n["y"]) for n in (await _view(client, slug))["nodes"]}
    assert all(after[i] == before[i] for i in before if i not in picked)
    assert await overlaps() == []
    # a bad mode is a 422, not a 500
    assert (
        await client.post(f"/v1/projects/{slug}/canvas/layout", json={"mode": "zigzag"})
    ).status_code == 422


async def test_a_removed_node_goes_back_by_its_row_id_with_its_edge(client):
    """What the web canvas's undo does: a removed shot node is placed back with the row id the
    view gave as `ref`, at its old box, and its edge is drawn again with the new id."""
    slug = await _project(client, "Edges undo")
    nodes, _ = await _connect(client, slug)
    shot, other = nodes[0], nodes[1]
    assert shot["kind"] == "shot" and shot["ref"]

    assert (
        await client.delete(f"/v1/projects/{slug}/canvas/nodes/{shot['id']}")
    ).status_code == 204
    assert (await _view(client, slug))["edges"] == []  # the edge went with its node

    r = await client.post(
        f"/v1/projects/{slug}/canvas/nodes",
        json=[
            {
                "kind": "shot",
                "ref": shot["ref"],
                "x": shot["x"],
                "y": shot["y"],
                "width": shot["width"],
                "height": shot["height"],
            }
        ],
    )
    assert r.status_code == 201, r.text
    placed = r.json()["placed"]
    assert len(placed) == 1 and placed[0] != shot["id"]
    back = next(n for n in r.json()["nodes"] if n["id"] == placed[0])
    assert back["ref"] == shot["ref"]
    assert (back["x"], back["y"]) == (shot["x"], shot["y"])

    r = await client.post(
        f"/v1/projects/{slug}/canvas/edges",
        json=[{"source": placed[0], "target": other["id"], "kind": "sequence"}],
    )
    assert r.status_code == 201, r.text
    assert r.json()["ids"] == [(await _view(client, slug))["edges"][0]["id"]]


async def test_a_row_id_of_another_project_is_not_found(client):
    slug = await _project(client, "Edges ref one")
    other = await _project(client, "Edges ref two")
    foreign = (await _view(client, other))["nodes"][0]["ref"]
    r = await client.post(
        f"/v1/projects/{slug}/canvas/nodes",
        json=[{"kind": "shot", "ref": foreign, "x": 0, "y": 0}],
    )
    assert r.status_code == 404


async def test_tags_round_trip_and_the_tags_layout_frames_them(client, make_member):
    slug = await _project(client, "Tags API")
    nodes = (await _view(client, slug))["nodes"]
    shots = [n for n in nodes if n["kind"] == "shot"]
    a, b = shots[0]["id"], shots[1]["id"]

    r = await client.put(
        f"/v1/projects/{slug}/canvas/nodes/tags",
        json={
            "nodes": [{"id": a, "tags": [" Niebla ", "amanecer", "niebla"]}, {"id": b, "tags": []}]
        },
    )
    assert r.status_code == 200, r.text
    assert r.json()["changed"] == 1
    tags = {n["id"]: n["tags"] for n in (await _view(client, slug))["nodes"]}
    assert tags[a] == ["niebla", "amanecer"] and tags[b] == []

    r = await client.post(
        f"/v1/projects/{slug}/canvas/layout", json={"mode": "tags", "within": "as_is"}
    )
    assert r.status_code == 200, r.text
    groups = {
        n["content"]["group"]
        for n in (await _view(client, slug))["nodes"]
        if n["kind"] == "group" and isinstance(n.get("content"), dict) and "group" in n["content"]
    }
    assert groups == {"tag:niebla", "untagged"}

    bad = await client.post(
        f"/v1/projects/{slug}/canvas/layout", json={"mode": "tags", "within": "sideways"}
    )
    assert bad.status_code == 422
    other = await _project(client, "Tags API other")
    r = await client.put(
        f"/v1/projects/{other}/canvas/nodes/tags", json={"nodes": [{"id": a, "tags": ["x"]}]}
    )
    assert r.status_code == 404
    viewer = await make_member("viewer")
    r = await client.put(
        f"/v1/projects/{slug}/canvas/nodes/tags",
        json={"nodes": [{"id": a, "tags": ["x"]}]},
        headers=viewer,
    )
    assert r.status_code == 403
