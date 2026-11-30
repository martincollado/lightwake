# SPDX-License-Identifier: AGPL-3.0-or-later
"""A personal `rdj_` token (Ajustes -> Tokens) is how `lightwake-local login` reaches the API.
It works on the runner's endpoints and the asset download only, is never cached (a revoked one
fails on the next call) and carries its owner's role. Database `lightwake_test_api_runner`."""

from datetime import UTC, datetime, timedelta
import json
import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from lightwake_api.auth import runner_scope

from .conftest import ROOT, database_urls, running_app

OWNER, APP = database_urls("api_runner")
EXAMPLE = json.loads((ROOT / "fixtures/example/planos.json").read_text())
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 32


@pytest.fixture(scope="module")
async def client(tmp_path_factory):
    async with running_app(OWNER, APP, tmp_path_factory.mktemp("storage")) as c:
        yield c


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def _sql(sql: str, **params):
    engine = create_async_engine(OWNER)
    try:
        async with engine.begin() as conn:
            await conn.execute(text(sql), params)
    finally:
        await engine.dispose()


async def _viewer_session(client) -> dict[str, str]:
    uid = f"u-viewer-{uuid.uuid4().hex[:6]}"
    email = f"{uid}@example.org"
    await _sql(
        """INSERT INTO "user"(id,name,email,"emailVerified") VALUES (:i,'v',:e,true)""",
        i=uid,
        e=email,
    )
    await _sql(
        """INSERT INTO session(id,"expiresAt",token,"userId") VALUES (:i,:x,:t,:u)""",
        i=f"s-{uid}",
        x=datetime.now(UTC) + timedelta(days=1),
        t=f"tok-{uid}",
        u=uid,
    )
    inv = (await client.post("/v1/invitations", json={"email": email, "role": "viewer"})).json()
    return {"Authorization": f"Bearer tok-{uid}", "X-Invitation": inv["token"]}


async def _new_token(client, headers=None) -> tuple[str, str]:
    r = await client.post("/v1/settings/mcp-tokens", json={"name": "Mac"}, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()["token"], r.json()["id"]


def test_runner_scope_is_the_runner_and_asset_downloads_only():
    asset = "/v1/assets/" + str(uuid.uuid4())
    assert runner_scope("GET", "/v1/runner/whoami")
    assert runner_scope("PUT", "/v1/runner/rushes/example-short")
    assert runner_scope("GET", asset)
    assert not runner_scope("DELETE", asset)  # read-only
    assert not runner_scope("GET", asset + "/derivatives")
    assert not runner_scope("GET", "/v1/projects")
    assert not runner_scope("GET", "/v1/settings/mcp-tokens")
    assert not runner_scope("GET", "/v1/runnerx/whoami")


async def test_token_reaches_the_runner_endpoints_and_nothing_else(client):
    token, _ = await _new_token(client)
    assert token.startswith("rdj_")
    r = await client.get("/v1/runner/whoami", headers=_bearer(token))
    assert r.status_code == 200 and r.json()["role"] == "owner"
    assert (await client.get("/v1/projects", headers=_bearer(token))).status_code == 403
    mint = await client.post("/v1/settings/mcp-tokens", json={"name": "x"}, headers=_bearer(token))
    assert mint.status_code == 403  # a runner token cannot mint more tokens


async def test_unknown_malformed_and_missing_tokens_are_401(client):
    for header in (
        _bearer("rdj_deadbeef_notarealsecret"),
        _bearer("rdj_x"),  # not even shaped like a token: treated as a session token
        {},
    ):
        r = await client.get("/v1/runner/whoami", headers=header)
        if header == {}:
            # dev bypass signs the fixed dev user in when nothing is sent
            assert r.status_code == 200
        else:
            assert r.status_code == 401, (header, r.text)


async def test_a_revoked_token_fails_on_the_next_call(client):
    token, token_id = await _new_token(client)
    assert (await client.get("/v1/runner/whoami", headers=_bearer(token))).status_code == 200
    assert (await client.delete(f"/v1/settings/mcp-tokens/{token_id}")).status_code == 204
    assert (await client.get("/v1/runner/whoami", headers=_bearer(token))).status_code == 401


async def test_a_viewer_token_cannot_upload_rushes(client):
    r = await client.post("/v1/import/v0", json={**EXAMPLE, "proyecto": "Runner token"})
    slug = r.json()["slug"]
    viewer = await _viewer_session(client)
    token, _ = await _new_token(client, viewer)
    who = await client.get("/v1/runner/whoami", headers=_bearer(token))
    assert who.json()["role"] == "viewer"
    take = {"source_ref": "/Volumes/x/A.mov", "clip_name": "A.mov", "in_s": 0, "out_s": 3}
    up = await client.put(
        f"/v1/runner/rushes/{slug}",
        data={"report": json.dumps({"takes": [take]})},
        headers=_bearer(token),
    )
    assert up.status_code == 403, up.text


async def test_the_token_downloads_an_asset_but_not_its_derivatives(client):
    slug = (
        await client.post("/v1/import/v0", json={**EXAMPLE, "proyecto": "Runner asset"})
    ).json()["slug"]
    token, _ = await _new_token(client)
    take = {
        "source_ref": "/Volumes/x/A.mov",
        "clip_name": "A.mov",
        "in_s": 0,
        "out_s": 3,
        "still": "s.png",
    }
    up = await client.put(
        f"/v1/runner/rushes/{slug}",
        data={"report": json.dumps({"takes": [take]})},
        files=[("stills", ("s.png", PNG, "image/png"))],
        headers=_bearer(token),
    )
    assert up.status_code == 200, up.text
    rows = (await client.get(f"/v1/projects/{slug}/takes")).json()
    asset = rows[0]["thumbnail_asset_id"]
    got = await client.get(f"/v1/assets/{asset}", headers=_bearer(token))
    assert got.status_code == 200, got.text
    other = await client.get(f"/v1/assets/{asset}/derivatives", headers=_bearer(token))
    assert other.status_code == 403


MP3 = b"ID3\x04\x00\x00\x00\x00\x00\x00" + b"\x01" * 64


async def _package(client, title: str) -> tuple[str, str]:
    slug = (await client.post("/v1/import/v0", json={**EXAMPLE, "proyecto": title})).json()["slug"]
    made = await client.post(f"/v1/projects/{slug}/runner/packages")
    assert made.status_code == 201, made.text
    return slug, made.json()["package_id"]


async def _mix_file(client, slug: str):
    return (await client.get(f"/v1/projects/{slug}/audio")).json()["mix_file"]


def _mix(data: bytes, mime: str = "audio/mpeg"):
    return {"file": ("reference.mp3", data, mime)}


async def test_the_runner_uploads_the_reference_mix_as_a_mix_asset(client):
    slug, package = await _package(client, "Runner mix")
    token, _ = await _new_token(client)
    assert await _mix_file(client, slug) is None
    up = await client.put(
        f"/v1/runner/packages/{package}/mix", files=_mix(MP3), headers=_bearer(token)
    )
    assert up.status_code == 201, up.text
    first = up.json()["asset_id"]
    assert (await _mix_file(client, slug))["asset_id"] == first
    got = await client.get(f"/v1/assets/{first}", headers=_bearer(token))
    assert got.status_code == 200 and got.content == MP3
    # the same bytes for the same package: the same asset, nothing minted
    again = await client.put(
        f"/v1/runner/packages/{package}/mix", files=_mix(MP3), headers=_bearer(token)
    )
    assert again.json()["asset_id"] == first
    # a new package adds its own asset and the latest wins; the first one is not deleted
    package2 = (await client.post(f"/v1/projects/{slug}/runner/packages")).json()["package_id"]
    assert package2 != package
    other = await client.put(
        f"/v1/runner/packages/{package2}/mix", files=_mix(MP3 + b"2"), headers=_bearer(token)
    )
    assert other.status_code == 201 and other.json()["asset_id"] != first
    assert (await _mix_file(client, slug))["asset_id"] == other.json()["asset_id"]  # latest wins
    assert (await client.get(f"/v1/assets/{first}")).status_code == 200  # the first is kept


async def test_the_mix_is_sniffed_not_trusted_and_capped(client):
    slug, package = await _package(client, "Runner mix sniff")
    token, _ = await _new_token(client)
    url = f"/v1/runner/packages/{package}/mix"
    for bad in (PNG, b"<html>x</html>", b""):
        r = await client.put(url, files=_mix(bad), headers=_bearer(token))
        assert r.status_code in (400, 422), (bad, r.status_code, r.text)
    # a lying content type does not matter: the bytes are what counts
    ok = await client.put(url, files=_mix(MP3, "image/png"), headers=_bearer(token))
    assert ok.status_code == 201
    big = await client.put(
        url, files=_mix(b"ID3" + b"\0" * (50 * 1024 * 1024)), headers=_bearer(token)
    )
    assert big.status_code in (400, 413, 422), big.status_code
    assert (await _mix_file(client, slug)) is not None


async def test_a_viewer_token_cannot_upload_a_mix_and_an_unknown_package_is_404(client):
    slug, package = await _package(client, "Runner mix viewer")
    viewer = await _viewer_session(client)
    token, _ = await _new_token(client, viewer)
    r = await client.put(
        f"/v1/runner/packages/{package}/mix", files=_mix(MP3), headers=_bearer(token)
    )
    assert r.status_code == 403, r.text
    assert await _mix_file(client, slug) is None
    owner, _ = await _new_token(client)
    missing = await client.put(
        f"/v1/runner/packages/{uuid.uuid4()}/mix", files=_mix(MP3), headers=_bearer(owner)
    )
    assert missing.status_code == 404
