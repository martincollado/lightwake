# SPDX-License-Identifier: AGPL-3.0-or-later
# ruff: noqa: F811  (fixtures imported from the OAuth suite are used as arguments)
"""The `lightwake:capture` scope of the authorization server (ADR-044): capture-only grants for the
clipper and the mobile app, a token for another audience than the MCP, native redirect schemes."""

import base64
import json
from urllib.parse import parse_qs, urlsplit

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_domain import oauth_tokens
from lightwake_domain.services import mcp_oauth
from lightwake_domain.services.workspaces import instance_workspace
from lightwake_mcp.settings import Settings

from .conftest import API_KEY, APP_URL, OWNER_URL
from .test_oauth import (  # noqa: F401  (fixtures and helpers of the OAuth suite)
    BASE,
    SECRET,
    app,
    consent,
    cookies,
    get_tokens,
    hidden_fields,
    http,
    make_user,
    pkce,
    query,
    register,
)

CAPTURE = mcp_oauth.CAPTURE
EXT_REDIRECT = "https://abcdefghijklmnopabcdefghijklmnop.chromiumapp.org/cb"
APP_REDIRECT = "lightwake://oauth/callback"


@pytest.fixture
def settings() -> Settings:
    return Settings(
        database_url=APP_URL,
        owner_database_url=OWNER_URL,
        mcp_api_key=API_KEY,
        mcp_public_url=BASE,
        mcp_jwt_secret=SECRET,  # ty: ignore[invalid-argument-type]
        oauth_native_schemes="lightwake",
    )


def _verify(token: str, audience: str):
    return oauth_tokens.verify(SECRET.encode(), token, issuer=BASE, audience=audience)


async def _connect(http, session, redirect, scope):
    client_id = await register(http, uris=[redirect])
    verifier, challenge = pkce()
    status, params = await consent(
        http, session, query(client_id, challenge, scope=scope, redirect=redirect)
    )
    assert status == 302
    return client_id, verifier, params


async def test_native_scheme_only_when_configured(http):
    ok = await http.post(
        "/oauth/register", json={"client_name": "App", "redirect_uris": [APP_REDIRECT]}
    )
    assert ok.status_code == 201
    for bad in ("otherapp://cb", "javascript:alert(1)", "lightwake://cb#frag"):
        r = await http.post("/oauth/register", json={"client_name": "x", "redirect_uris": [bad]})
        assert r.status_code == 400 and r.json()["error"] == "invalid_redirect_uri", bad


async def test_extension_flow_gives_a_capture_only_token_for_the_capture_audience(http, make_user):
    _, session = await make_user("editor")
    client_id, verifier, params = await _connect(http, session, EXT_REDIRECT, CAPTURE)
    assert params["iss"] == [BASE]
    r = await get_tokens(http, client_id, verifier, params["code"][0], redirect=EXT_REDIRECT)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["scope"] == CAPTURE and body["refresh_token"]
    claims = _verify(body["access_token"], f"{BASE}/captures")
    assert claims.scopes == [CAPTURE]
    # never accepted as an MCP token, and an MCP token is never a capture token
    assert (
        await http.post(
            "/mcp", json={}, headers={"Authorization": f"Bearer {body['access_token']}"}
        )
    ).status_code == 401
    with pytest.raises(oauth_tokens.InvalidTokenError):
        _verify(body["access_token"], f"{BASE}/mcp")


def _payload(token: str) -> dict:
    """The token's claims as the app reads them: the payload segment, no verification."""
    return json.loads(base64.urlsafe_b64decode(token.split(".")[1] + "=="))


async def test_capture_token_carries_name_email_and_space(http, make_user, engines):
    uid, session = await make_user("editor", name="Marta Quintana")
    async with AsyncSession(engines) as s:
        space = await instance_workspace(s)
    client_id, verifier, params = await _connect(http, session, APP_REDIRECT, CAPTURE)
    body = (
        await get_tokens(http, client_id, verifier, params["code"][0], redirect=APP_REDIRECT)
    ).json()
    claims = _payload(body["access_token"])
    expected = {"id": str(space.id), "name": space.name}
    assert claims["name"] == "Marta Quintana" and claims["email"] == f"{uid}@example.test"
    assert claims["space"] == expected and expected["name"]
    assert claims["sub"] == uid and claims["scope"] == CAPTURE  # the scope is untouched
    # a refreshed token (every 15 minutes) keeps them
    again = await http.post(
        "/oauth/token",
        data={
            "grant_type": "refresh_token",
            "client_id": client_id,
            "refresh_token": body["refresh_token"],
        },
    )
    assert again.status_code == 200, again.text
    assert _payload(again.json()["access_token"])["space"] == expected
    assert _payload(again.json()["access_token"])["email"] == f"{uid}@example.test"
    _verify(again.json()["access_token"], f"{BASE}/captures")  # still a valid capture token


async def test_an_mcp_token_carries_no_personal_data(http, make_user):
    _, session = await make_user("editor", name="Marta Quintana")
    client_id, verifier, params = await _connect(http, session, EXT_REDIRECT, "lightwake:write")
    r = await get_tokens(http, client_id, verifier, params["code"][0], redirect=EXT_REDIRECT)
    claims = _payload(r.json()["access_token"])
    assert not {"name", "email", "space"} & claims.keys()


async def test_mobile_flow_with_a_custom_scheme(http, make_user):
    _, session = await make_user("owner")
    client_id, verifier, params = await _connect(http, session, APP_REDIRECT, CAPTURE)
    r = await get_tokens(http, client_id, verifier, params["code"][0], redirect=APP_REDIRECT)
    assert r.status_code == 200 and r.json()["scope"] == CAPTURE


async def test_an_mcp_token_is_not_a_capture_token(http, make_user):
    _, session = await make_user("owner")
    client_id, verifier, params = await _connect(http, session, EXT_REDIRECT, "lightwake:write")
    r = await get_tokens(http, client_id, verifier, params["code"][0], redirect=EXT_REDIRECT)
    token = r.json()["access_token"]
    assert _verify(token, f"{BASE}/mcp").scopes == ["lightwake:write"]
    with pytest.raises(oauth_tokens.InvalidTokenError):
        _verify(token, f"{BASE}/captures")


async def _refused(http, session, scope) -> dict[str, list[str]]:
    """A request the server turns down before any consent screen: an error to the redirect URI."""
    client_id = await register(http, uris=[EXT_REDIRECT])
    _, challenge = pkce()
    r = await http.get(
        "/oauth/authorize",
        params=query(client_id, challenge, scope=scope, redirect=EXT_REDIRECT),
        cookies=cookies(session),
    )
    assert r.status_code == 302
    return parse_qs(urlsplit(r.headers["location"]).query)


async def test_viewers_and_clients_cannot_get_the_scope(http, make_user):
    for role in ("viewer", "client"):
        _, session = await make_user(role)
        assert (await _refused(http, session, CAPTURE))["error"] == ["access_denied"], role


async def test_capture_cannot_be_mixed_with_other_scopes(http, make_user):
    _, session = await make_user("owner")
    params = await _refused(http, session, f"{CAPTURE} lightwake:read")
    assert params["error"] == ["invalid_scope"]


async def test_no_scope_asked_never_grants_capture(http, make_user):
    _, session = await make_user("owner")
    client_id, verifier, params = await _connect(http, session, EXT_REDIRECT, None)
    r = await get_tokens(http, client_id, verifier, params["code"][0], redirect=EXT_REDIRECT)
    assert CAPTURE not in r.json()["scope"].split()


async def test_refresh_rotates_and_a_replay_revokes_the_grant(http, make_user):
    _, session = await make_user("editor")
    client_id, verifier, params = await _connect(http, session, EXT_REDIRECT, CAPTURE)
    first = (
        await get_tokens(http, client_id, verifier, params["code"][0], redirect=EXT_REDIRECT)
    ).json()

    async def refresh(token: str):
        return await http.post(
            "/oauth/token",
            data={"grant_type": "refresh_token", "client_id": client_id, "refresh_token": token},
        )

    second = await refresh(first["refresh_token"])
    assert second.status_code == 200
    assert second.json()["refresh_token"] != first["refresh_token"]
    _verify(second.json()["access_token"], f"{BASE}/captures")  # still the capture audience
    # the old token again: the whole grant dies, the new refresh token with it
    assert (await refresh(first["refresh_token"])).status_code == 400
    assert (await refresh(second.json()["refresh_token"])).status_code == 400


async def test_the_consent_screen_names_the_capture_scope(http, make_user):
    _, session = await make_user("editor")
    client_id = await register(http, uris=[EXT_REDIRECT])
    _, challenge = pkce()
    page = await http.get(
        "/oauth/authorize",
        params=query(client_id, challenge, scope=CAPTURE, redirect=EXT_REDIRECT),
        cookies=cookies(session),
    )
    assert page.status_code == 200
    assert "Guardar páginas, imágenes y notas" in page.text or "Save pages, images" in page.text
    assert hidden_fields(page.text)["scope"] == CAPTURE
    assert urlsplit(EXT_REDIRECT).netloc in page.text
