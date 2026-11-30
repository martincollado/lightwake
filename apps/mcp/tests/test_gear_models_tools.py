# SPDX-License-Identifier: AGPL-3.0-or-later
"""The spec-sheet tools (ADR-031 §6 bis) over the real MCP path: scopes, a proposal with sources, and
an enrichment that only budgets. Nothing reaches a provider."""

from fastmcp.exceptions import ToolError
import pytest
from sqlalchemy import text

from lightwake_domain.enums import Role

from .conftest import API_KEY
from .test_music_tools import call
from .test_user_tokens import _token_for

OFFICIAL = "https://www.dji.com/global/testcopter-x1/specs"
SHOP = "https://shop.example.com/testcopter-x1"
READS = {"list_gear_models"}
WRITES = {"propose_gear_model", "enrich_gear_model"}


@pytest.fixture
def ai_network() -> bool:
    return True


async def _add_key(engines, provider="anthropic"):
    async with engines.begin() as conn:
        ws = (await conn.execute(text("SELECT id FROM workspaces LIMIT 1"))).scalar_one()
        await conn.execute(
            text(
                "INSERT INTO provider_keys(id, workspace_id, provider, ciphertext, last4) "
                "VALUES (gen_random_uuid(), :w, :p, :c, '6789')"
            ),
            {"w": ws, "p": provider, "c": b"not-decrypted-here"},
        )


PROPOSAL = {
    "brand": "DJI",
    "model": "Testcopter X1",
    "category": "drone",
    "fields": {
        "weight_g": {"value": 249, "source_url": OFFICIAL, "confidence": "high"},
        "mtom_g": {"value": 250, "source_url": SHOP, "confidence": "low"},
    },
}


async def _scopes(connect, engines):
    async with connect(API_KEY) as c:
        assert {t.name for t in await c.list_tools()} >= READS | WRITES
    token, _ = await _token_for(engines, Role.VIEWER)
    async with connect(token) as c:
        names = {t.name for t in await c.list_tools()}
        assert names >= READS and not (WRITES & names)
        for name, args in [
            ("propose_gear_model", {"proposal": PROPOSAL}),
            ("enrich_gear_model", {"query": "Testcopter X1"}),
        ]:
            with pytest.raises(ToolError):
                await c.call_tool(name, args)
        assert await call(c, "list_gear_models") == []


async def _propose(connect):
    async with connect(API_KEY) as c:
        first = await call(c, "propose_gear_model", proposal=PROPOSAL)
        again = await call(c, "propose_gear_model", proposal=PROPOSAL)
        assert first["id"] == again["id"]  # idempotent per brand + model
        assert first["status"] == "proposed" and first["origin"] == "mcp"
        assert first["generation_id"] is None
        assert first["fields"]["weight_g"]["official"] is True
        assert first["fields"]["mtom_g"]["official"] is False
        assert first["flags"] == {"mtom_g": "red"}
        listed = await call(c, "list_gear_models", status="proposed")
        assert [m["id"] for m in listed] == [first["id"]]
        assert await call(c, "list_gear_models", status="accepted") == []
        with pytest.raises(ToolError):  # a lens field on a drone
            await call(
                c,
                "propose_gear_model",
                proposal={**PROPOSAL, "fields": {"focal_min_mm": {"value": 24}}},
            )
        with pytest.raises(ToolError):  # nothing to propose
            await call(c, "propose_gear_model", proposal={**PROPOSAL, "fields": {}})
        with pytest.raises(ToolError):  # a made-up status is not a thing
            await call(c, "list_gear_models", status="bogus")


async def _enrich(connect, engines):
    async with connect(API_KEY) as c:
        none = await call(c, "enrich_gear_model", query="Testcopter X1", category="drone")
        assert none["unavailable"] is True and none["reason"] == "no_key"

        known = await call(c, "enrich_gear_model", query="Mini 4 Pro")
        assert any(m["key"] == "dji-mini-4-pro" for m in known["found"])

        await _add_key(engines)
        out = await call(c, "enrich_gear_model", query="Testcopter X1", category="drone")
        assert out["found"] == [] and out["provider"] == "anthropic"
        assert out["generation"]["status"] == "budgeted" and out["estimate"] == pytest.approx(0.12)
        assert "approves" in out["note"]
    async with engines.begin() as conn:
        rows = (await conn.execute(text("SELECT kind, status FROM generations"))).all()
        jobs = (await conn.execute(text("SELECT count(*) FROM jobs"))).scalar_one()
    assert rows == [("gear_specs", "budgeted")] and jobs == 0  # nothing approved, nothing queued


async def test_spec_sheet_tools(connect, engines):
    """One test, one app: scopes, a sourced proposal, and an enrichment that only budgets."""
    await _scopes(connect, engines)
    await _propose(connect)
    async with engines.begin() as conn:  # the proposal above is not part of the next steps
        await conn.execute(text("DELETE FROM gear_models"))
    await _enrich(connect, engines)
