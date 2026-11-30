# SPDX-License-Identifier: AGPL-3.0-or-later
"""`cine_search` over the real MCP path, with an invented corpus and the test embedder."""

from fastmcp.exceptions import ToolError
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_domain.enums import Role
from lightwake_domain.services import cine
from lightwake_domain.testing import HashEmbedder

from .conftest import API_KEY
from .test_user_tokens import _token_for

SOURCE = cine.SourceIn(
    key="test:es:movimiento",
    kind="notes",
    title="Movimientos de prueba",
    author="Equipo de pruebas",
    license="CC BY-SA 4.0",
    license_url="https://creativecommons.org/licenses/by-sa/4.0/",
    url="https://example.org/movimiento?oldid=3",
    language="es",
    content="== Travelling ==\nEl travelling desplaza la cámara sobre unas vías para seguir al "
    "personaje.\n\n== Panorámica ==\nLa panorámica gira la cámara sobre su eje sin desplazarla.",
)


@pytest.fixture(autouse=True)
async def corpus(engines, monkeypatch):
    from lightwake_mcp import server

    async with AsyncSession(engines) as s, s.begin():
        await cine.index_source(s, await cine.upsert_source(s, SOURCE), HashEmbedder())
    monkeypatch.setattr(server, "CINE_EMBEDDER", HashEmbedder)


async def test_cine_search_cites_the_source(connect):
    async with connect(API_KEY) as c:
        out = (await c.call_tool("cine_search", {"query": "cámara sobre vías travelling"})).data
    assert out["mode"] == "hybrid"
    top = out["results"][0]
    assert top["section"] == "Travelling"
    assert top["source"]["license"] == "CC BY-SA 4.0"
    assert top["source"]["url"] == "https://example.org/movimiento?oldid=3"


async def test_viewer_can_search_and_bad_input_is_a_tool_error(connect, engines):
    viewer, _ = await _token_for(engines, Role.VIEWER)
    async with connect(viewer) as c:
        assert "cine_search" in {t.name for t in await c.list_tools()}
        out = (await c.call_tool("cine_search", {"query": "panorámica", "lang": "es"})).data
        assert out["results"][0]["section"] == "Panorámica"
        with pytest.raises(ToolError, match="validation_error"):
            await c.call_tool("cine_search", {"query": "x"})
