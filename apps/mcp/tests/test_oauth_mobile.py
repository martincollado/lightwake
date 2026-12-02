# SPDX-License-Identifier: AGPL-3.0-or-later
# ruff: noqa: F811  (fixtures imported from the OAuth suite are used as arguments)
"""The `lightwake:mobile` scope of the authorization server (ADR-049): one grant for the native app
that includes capture, its own audience, the roles that may hold it, and revocation."""

import base64
import json
from urllib.parse import parse_qs, urlsplit
import uuid

import pytest

from lightwake_domain import oauth_tokens
from lightwake_domain.services import mcp_oauth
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

MOBILE = mcp_oauth.MOBILE
CAPTURE = mcp_oauth.CAPTURE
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


def _payload(token: str) -> dict:
    return json.loads(base64.urlsafe_b64decode(token.split(".")[1] + "=="))


async def _connect(http, session, scope):
    client_id = await register(http, uris=[APP_REDIRECT])
    verifier, challenge = pkce()
    status, params = await consent(
        http, session, query(client_id, challenge, scope=scope, redirect=APP_REDIRECT)
    )
    assert status == 302, params
    return client_id, verifier, params


def test_scope_parsing_keeps_mobile_apart_from_the_connector_scopes():
    assert mcp_oauth.parse_scope(MOBILE) == [MOBILE]
    # the app may ask for capture too: mobile includes it, so it is one grant
    assert mcp_oauth.parse_scope(f"{MOBILE} {CAPTURE}") == [MOBILE]
    assert mcp_oauth.parse_scope(f"{CAPTURE} {MOBILE} offline_access") == [MOBILE]
    for mixed in (f"{MOBILE} lightwake:read", f"{MOBILE} lightwake:write {CAPTURE}"):
        with pytest.raises(mcp_oauth.OAuthError) as exc:
            mcp_oauth.parse_scope(mixed)
        assert exc.value.error == "invalid_scope"
    # capture alone still cannot be mixed
    with pytest.raises(mcp_oauth.OAuthError):
        mcp_oauth.parse_scope(f"{CAPTURE} lightwake:read")


def test_roles_that_may_hold_mobile():
    # editors and the owner write, viewers read, clients (who read nothing) cannot connect the app
    for role, expected in (("owner", True), ("editor", True), ("viewer", True), ("client", False)):
        assert mcp_oauth.mobile_allowed(role) is expected
        assert mcp_oauth.cap_scopes([MOBILE], role) == ([MOBILE] if expected else [])
    # never granted by default: asking for nothing never gives an app scope
    assert MOBILE not in mcp_oauth.cap_scopes(None, "owner")
    # asking for mobile + capture is just mobile
    assert mcp_oauth.cap_scopes([MOBILE, CAPTURE], "editor") == [MOBILE]
    # a mobile grant satisfies a capture check, never the MCP's ladder
    assert mcp_oauth.has_scope([MOBILE], CAPTURE)
    assert not mcp_oauth.has_scope([MOBILE], mcp_oauth.READ)
    assert not mcp_oauth.has_scope([CAPTURE], MOBILE)


async def test_the_app_flow_gives_one_mobile_token_for_the_mobile_audience(http, make_user):
    _, session = await make_user("editor")
    client_id, verifier, params = await _connect(http, session, f"{MOBILE} {CAPTURE}")
    r = await get_tokens(http, client_id, verifier, params["code"][0], redirect=APP_REDIRECT)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["scope"] == MOBILE and body["refresh_token"]
    claims = _verify(body["access_token"], f"{BASE}/mobile")
    assert claims.scopes == [MOBILE]
    # it is neither an MCP token nor a capture token
    for audience in ("mcp", "captures"):
        with pytest.raises(oauth_tokens.InvalidTokenError):
            _verify(body["access_token"], f"{BASE}/{audience}")
    assert (
        await http.post(
            "/mcp", json={}, headers={"Authorization": f"Bearer {body['access_token']}"}
        )
    ).status_code == 401
    # name, email and space for the app's own screens
    payload = _payload(body["access_token"])
    assert payload["email"] and payload["space"]["id"] and payload["scope"] == MOBILE


async def test_a_refresh_keeps_the_mobile_audience_and_cannot_widen_the_scope(http, make_user):
    _, session = await make_user("editor")
    client_id, verifier, params = await _connect(http, session, MOBILE)
    first = (
        await get_tokens(http, client_id, verifier, params["code"][0], redirect=APP_REDIRECT)
    ).json()

    async def refresh(token: str, scope: str | None = None):
        data = {"grant_type": "refresh_token", "client_id": client_id, "refresh_token": token}
        if scope:
            data["scope"] = scope
        return await http.post("/oauth/token", data=data)

    wider = await refresh(first["refresh_token"], "lightwake:write")
    assert wider.status_code == 400 and wider.json()["error"] == "invalid_scope"
    # (a refused widening does not burn the token: the app asks again with what it had)
    again = await refresh(first["refresh_token"], f"{MOBILE} {CAPTURE}")
    assert again.status_code == 200, again.text
    _verify(again.json()["access_token"], f"{BASE}/mobile")
    assert again.json()["scope"] == MOBILE


async def test_viewers_may_connect_the_app_clients_may_not(http, make_user):
    _, viewer = await make_user("viewer")
    client_id, verifier, params = await _connect(http, viewer, MOBILE)
    r = await get_tokens(http, client_id, verifier, params["code"][0], redirect=APP_REDIRECT)
    assert r.json()["scope"] == MOBILE
    _, client_role = await make_user("client")
    client_id = await register(http, uris=[APP_REDIRECT])
    _, challenge = pkce()
    refused = await http.get(
        "/oauth/authorize",
        params=query(client_id, challenge, scope=MOBILE, redirect=APP_REDIRECT),
        cookies=cookies(client_role),
    )
    assert parse_qs(urlsplit(refused.headers["location"]).query)["error"] == ["access_denied"]


async def test_mobile_cannot_be_mixed_with_the_connector_scopes(http, make_user):
    _, session = await make_user("owner")
    client_id = await register(http, uris=[APP_REDIRECT])
    _, challenge = pkce()
    r = await http.get(
        "/oauth/authorize",
        params=query(
            client_id, challenge, scope=f"{MOBILE} lightwake:admin", redirect=APP_REDIRECT
        ),
        cookies=cookies(session),
    )
    assert parse_qs(urlsplit(r.headers["location"]).query)["error"] == ["invalid_scope"]


@pytest.mark.parametrize(
    ("accept_language", "expected"),
    [
        (
            "es",
            ["Ver tus espacios, proyectos, planos y sitios", "bocetos", "No puede cambiar ajustes"],
        ),
        (
            "en",
            [
                "See your workspaces, projects, shots and sites",
                "sketches",
                "cannot change settings",
            ],
        ),
    ],
)
async def test_the_consent_screen_lists_exactly_what_the_app_may_do(
    http, make_user, accept_language, expected
):
    _, session = await make_user("editor")
    client_id = await register(http, uris=[APP_REDIRECT])
    _, challenge = pkce()
    page = await http.get(
        "/oauth/authorize",
        params=query(client_id, challenge, scope=f"{MOBILE} {CAPTURE}", redirect=APP_REDIRECT),
        cookies=cookies(session),
        headers={"Accept-Language": accept_language},
    )
    assert page.status_code == 200
    for text in expected:
        assert text in page.text, text
    assert page.text.count("<li>") == 5  # one line per thing it may do, plus the limits
    assert hidden_fields(page.text)["scope"] == f"{MOBILE} {CAPTURE}"  # what the app asked for
    assert "lightwake:write" not in page.text


async def test_revoking_with_the_access_token_finds_the_mobile_grant(http, make_user):
    _, session = await make_user("editor")
    client_id, verifier, params = await _connect(http, session, MOBILE)
    body = (
        await get_tokens(http, client_id, verifier, params["code"][0], redirect=APP_REDIRECT)
    ).json()
    assert (
        await http.post(
            "/oauth/revoke", data={"token": body["access_token"], "client_id": client_id}
        )
    ).status_code == 200
    refreshed = await http.post(
        "/oauth/token",
        data={
            "grant_type": "refresh_token",
            "client_id": client_id,
            "refresh_token": body["refresh_token"],
        },
    )
    assert refreshed.status_code == 400  # the grant is dead, the refresh token with it


async def test_the_server_metadata_lists_the_scope(http):
    meta = (await http.get("/.well-known/oauth-authorization-server")).json()
    assert MOBILE in meta["scopes_supported"]
    # the MCP resource's own scopes stay the ladder
    resource = (await http.get("/.well-known/oauth-protected-resource")).json()
    assert MOBILE not in resource["scopes_supported"]


async def _asks(http, session, redirect, scope=MOBILE):
    client_id = await register(http, uris=[redirect])
    _, challenge = pkce()
    return await http.get(
        "/oauth/authorize",
        params=query(client_id, challenge, scope=scope, redirect=redirect),
        cookies=cookies(session),
    )


@pytest.mark.parametrize(
    "redirect",
    [
        "https://abcdefghijklmnopabcdefghijklmnop.chromiumapp.org/cb",
        "https://evil.example/cb",
        "http://127.0.0.1:8123/callback",
        "http://localhost/cb",
        "lightwake://oauth/other",
        "lightwake://other/callback",
        "lightwake://oauth/callback?x=1",
    ],
)
async def test_mobile_is_only_issued_to_the_apps_own_return_address(http, make_user, redirect):
    _, session = await make_user("owner")
    r = await _asks(http, session, redirect)
    assert r.status_code == 302
    params = parse_qs(urlsplit(r.headers["location"]).query)
    assert params["error"] == ["invalid_scope"], redirect
    assert "code" not in params
    # the same client still gets what its address allows (capture, the connector scopes)
    ok = await _asks(http, session, redirect, scope="lightwake:read")
    assert ok.status_code != 302 or "error" not in parse_qs(urlsplit(ok.headers["location"]).query)


async def test_the_consent_screen_shows_where_the_browser_goes_back_to(http, make_user):
    _, session = await make_user("editor")
    page = await _asks(http, session, APP_REDIRECT)
    assert page.status_code == 200
    assert "lightwake://oauth" in page.text


def test_the_app_token_carries_the_account_photo_when_it_is_a_short_https_url():
    # build 6: the avatar never showed the Google photo, because no token carried it
    def claims(picture):
        return oauth_tokens.Profile(
            name="Ana", email="a@example.test", space_id=uuid.uuid4(), space_name="S",
            picture=picture,
        ).claims()  # fmt: skip

    photo = "https://lh3.googleusercontent.com/a/abc=s96-c"
    assert claims(photo)["picture"] == photo
    for refused in (None, "", "http://example.test/a.png", "data:image/png;base64,AAAA",
                    "https://example.test/" + "a" * 600):  # fmt: skip
        assert "picture" not in claims(refused)
