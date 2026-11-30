# SPDX-License-Identifier: AGPL-3.0-or-later
"""/v1/cine: hybrid search with citations over an invented two-source corpus (ADR-030)."""

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from lightwake_domain.services import cine
from lightwake_domain.testing import HashEmbedder

from .conftest import OWNER

SOURCES = [
    cine.SourceIn(
        key="test:es:encuadre",
        kind="notes",
        title="Encuadre de prueba",
        license="CC BY-SA 4.0",
        license_url="https://creativecommons.org/licenses/by-sa/4.0/",
        url="https://example.org/encuadre?oldid=7",
        language="es",
        content="== Plano general ==\nEl plano general sitúa al personaje en su entorno y "
        "da aire a la escena.\n\n== Primer plano ==\nEl primer plano acerca la emoción del rostro.",
    ),
    cine.SourceIn(
        key="test:en:sound",
        kind="notes",
        title="Location sound test",
        license="CC0 1.0",
        url="https://example.org/sound",
        language="en",
        content="## Room tone\nRecord a minute of room tone on every location for the edit.",
    ),
]


@pytest.fixture(scope="module", autouse=True)
async def corpus(client):
    from lightwake_api.routes import cine as route

    engine = create_async_engine(OWNER)
    async with AsyncSession(engine) as s, s.begin():
        for src in SOURCES:
            await cine.index_source(s, await cine.upsert_source(s, src), HashEmbedder())
    await engine.dispose()
    route.EMBEDDER = HashEmbedder
    yield
    route.EMBEDDER = cine.query_embedder


async def test_search_returns_cited_hits(client):
    r = await client.get("/v1/cine/search", params={"q": "¿para qué sirve el plano general?"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["mode"] == "hybrid"
    top = body["results"][0]
    assert top["section"] == "Plano general"
    assert top["source"] == {
        "id": top["source"]["id"],
        "kind": "notes",
        "title": "Encuadre de prueba",
        "author": None,
        "license": "CC BY-SA 4.0",
        "license_url": "https://creativecommons.org/licenses/by-sa/4.0/",
        "url": "https://example.org/encuadre?oldid=7",
        "language": "es",
        "published": None,
    }


async def test_lang_filter_limit_and_validation(client):
    r = await client.get("/v1/cine/search", params={"q": "room tone", "lang": "en", "limit": 1})
    assert [x["source"]["language"] for x in r.json()["results"]] == ["en"]
    assert (await client.get("/v1/cine/search", params={"q": "x"})).status_code == 422
    bad = await client.get("/v1/cine/search", params={"q": "tono", "lang": "fr"})
    assert bad.status_code == 422


async def test_lexical_mode_without_model(client):
    from lightwake_api.routes import cine as route

    route.EMBEDDER = lambda: None
    try:
        r = await client.get("/v1/cine/search", params={"q": "primer plano rostro"})
    finally:
        route.EMBEDDER = HashEmbedder
    assert r.json()["mode"] == "lexical"
    assert r.json()["results"][0]["section"] == "Primer plano"


async def test_sources_list(client, make_member):
    viewer = await make_member("viewer")
    r = await client.get("/v1/cine/sources", headers=viewer)
    assert r.status_code == 200
    assert {s["key"]: s["chunks"] for s in r.json()} == {"test:es:encuadre": 2, "test:en:sound": 1}
