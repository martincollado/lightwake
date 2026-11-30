# SPDX-License-Identifier: AGPL-3.0-or-later
"""Security-audit regressions at the HTTP layer (database lightwake_test_api_harden)."""

from datetime import date
import json

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from lightwake_api import auth as auth_mod
from lightwake_domain.persistence.models import AuditEntry, Workspace
from lightwake_domain.services.access import project_target
from lightwake_domain.testing import database_urls
from lightwake_mcp import auth as mcp_auth_mod

from .conftest import ROOT, db_unavailable, running_app

OWNER, APP = database_urls("api", "harden")


@pytest.fixture(scope="module")
async def client(tmp_path_factory):
    async with running_app(OWNER, APP, tmp_path_factory.mktemp("storage")) as c:
        yield c


async def _project(client) -> str:
    example = json.loads((ROOT / "fixtures/example/planos.json").read_text())
    return (await client.post("/v1/import/v0", json=example)).json()["slug"]


# ── 2. stored XSS through assets ─────────────────────────────────────────────


@pytest.mark.parametrize("mime", ["text/html", "image/svg+xml", "application/xhtml+xml"])
async def test_upload_refuses_active_content(client, mime):
    slug = await _project(client)
    r = await client.post(
        f"/v1/projects/{slug}/assets",
        files={"file": ("x.html", b"<script>alert(1)</script>", mime)},
    )
    assert r.status_code == 422, r.text


async def test_assets_are_served_hardened(client):
    slug = await _project(client)
    png = b"\x89PNG\r\n\x1a\n" + b"0" * 16
    up = await client.post(
        f"/v1/projects/{slug}/assets", files={"file": ("a.png", png, "image/png")}
    )
    img = await client.get(f"/v1/assets/{up.json()['id']}")
    assert img.headers["x-content-type-options"] == "nosniff"
    assert img.headers["content-security-policy"] == "sandbox"
    assert "content-disposition" not in img.headers

    pdf = await client.post(
        f"/v1/projects/{slug}/assets", files={"file": ("a.pdf", b"%PDF-1.7", "application/pdf")}
    )
    doc = await client.get(f"/v1/assets/{pdf.json()['id']}")
    assert doc.headers["content-disposition"].startswith("attachment")
    assert doc.headers["x-content-type-options"] == "nosniff"


# ── 5. SSE over-match ────────────────────────────────────────────────────────


async def test_events_filter_matches_only_the_project(client):
    engine = create_async_engine(OWNER)
    async with AsyncSession(engine) as s, s.begin():
        ws = (await s.execute(select(Workspace))).scalars().first()
        assert ws is not None
        for t in ["a", "a/1.1", "abc/1.1", "abc", "a_b/1.1", "ab"]:
            s.add(AuditEntry(workspace_id=ws.id, actor="t", action="x", target=t, detail={}))
    async with AsyncSession(engine) as s:
        rows = (await s.execute(select(AuditEntry.target).where(project_target("a")))).scalars()
        assert sorted(rows) == ["a", "a/1.1"]
        rows = (await s.execute(select(AuditEntry.target).where(project_target("a_b")))).scalars()
        assert sorted(rows) == ["a_b/1.1"]
    await engine.dispose()


# ── 6. bare ValueError -> 500 ────────────────────────────────────────────────


async def test_sun_with_unknown_timezone_is_422(client):
    r = await client.get(
        "/v1/sun", params={"lat": 43.7, "lon": -3.8, "date": date.today(), "tz": "Nope/Zone"}
    )
    assert r.status_code == 422


@pytest.mark.parametrize("code", ["abc", "1", "1.2.3", "x.y"])
async def test_bad_shot_code_is_422_not_500(client, code):
    slug = await _project(client)
    r = await client.get(f"/v1/projects/{slug}/shots/{code}/frames")
    assert r.status_code in (404, 422), r.text
    assert r.status_code != 500


# ── 12. auth caches ──────────────────────────────────────────────────────────


def test_revoked_sessions_expire_from_caches_quickly():
    assert auth_mod._TTL <= 15
    assert mcp_auth_mod._TTL <= 15


# ── 11. CI must not skip database suites ──────────────────────────────────────


def test_missing_database_fails_under_ci_and_skips_locally(monkeypatch):
    monkeypatch.setenv("CI", "true")
    with pytest.raises(pytest.fail.Exception):
        db_unavailable("no database")
    monkeypatch.delenv("CI")
    with pytest.raises(pytest.skip.Exception):
        db_unavailable("no database")


async def test_system_generated_html_assets_are_never_rendered_inline(client):
    """The worker stores the shooting guide as text/html; opening it must download, not run."""
    import uuid

    from lightwake_api.main import app
    from lightwake_domain.persistence.models import Asset

    me = (await client.get("/v1/me")).json()
    ws = uuid.UUID(me["workspace"]["id"])
    key, sha = await app.state.storage.put(ws, b"<script>alert(1)</script>", ".html")
    engine = create_async_engine(OWNER)
    async with AsyncSession(engine) as s, s.begin():
        asset = Asset(
            workspace_id=ws, kind="guide", key=key, sha256=sha, mime="text/html", bytes=25,
            origin="generated",
        )  # fmt: skip
        s.add(asset)
        await s.flush()
        asset_id = asset.id
    await engine.dispose()
    r = await client.get(f"/v1/assets/{asset_id}")
    assert r.headers["content-disposition"].startswith("attachment")
    assert r.headers["content-security-policy"] == "sandbox"
    assert r.headers["x-content-type-options"] == "nosniff"
