# SPDX-License-Identifier: AGPL-3.0-or-later
# ruff: noqa: F811  (fixtures imported from the OAuth suite are used as arguments)
"""The consent screen as drawn (Pen E110a-c, M110a-c): what it says about the account, the
workspace, the permissions and the return address, and what it loads. The flow itself (CSRF, state,
redirect checks) is tested in test_oauth.py, unchanged by the redesign."""

from urllib.parse import parse_qs, urlsplit

from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_domain.persistence.models import Member, Workspace
from lightwake_domain.services.workspaces import instance_workspace
from lightwake_mcp.oauth.config import known_origins, normalize_origin
from lightwake_mcp.oauth.messages import MESSAGES
from lightwake_mcp.oauth.pages import redirect_display, redirect_kind

from .test_oauth import (  # noqa: F401  (fixtures and helpers of the OAuth suite)
    BASE,
    app,
    consent,
    cookies,
    hidden_fields,
    http,
    make_user,
    pkce,
    query,
    register,
    settings,
)

KNOWN = known_origins("https://claude.ai,https://claude.com")


async def _page(http, session, *, uris=None, redirect=None, name="Claude", lang="es", scope=None):
    client_id = await register(http, uris=uris, name=name)
    _, challenge = pkce()
    q = query(client_id, challenge, scope=scope, **({"redirect": redirect} if redirect else {}))
    r = await http.get("/oauth/authorize", params=q, cookies={**cookies(session), "rd_lang": lang})
    assert r.status_code == 200, r.text
    return r, q


def test_redirect_kind_compares_hosts_exactly():
    assert redirect_kind("http://localhost:53682/callback", KNOWN) == "local"
    assert redirect_kind("http://127.0.0.1:9/cb", KNOWN) == "local"
    assert redirect_kind("http://[::1]:9/cb", KNOWN) == "local"
    assert redirect_kind("lightwake://oauth/callback", KNOWN) == "app"
    assert redirect_kind("https://claude.ai/api/mcp/auth_callback", KNOWN) == "known"
    # never by substring, suffix, credentials or another scheme or port
    for uri in (
        "https://localhost@evil.test/cb",
        "https://claude.ai.evil.test/cb",
        "https://evilclaude.ai/cb",
        "http://claude.ai/cb",
        "https://claude.ai:8443/cb",
        "https://localhost/cb",  # https on loopback is not a loopback client
        "https://abcdefghijklmnopabcdefghijklmnop.chromiumapp.org/cb",
        "lightwake://oauth/callback?x=1",
        "https://sync-notas.example.net/oauth",
    ):
        assert redirect_kind(uri, KNOWN) == "unknown", uri
    # an extension is known only by its exact origin
    ext = "https://abcdefghijklmnopabcdefghijklmnop.chromiumapp.org"
    assert redirect_kind(f"{ext}/cb", known_origins(ext)) == "known"


def test_known_origins_are_normalised():
    assert normalize_origin("HTTPS://Claude.AI/") == "https://claude.ai"
    assert normalize_origin("https://u:p@claude.ai") is None
    assert normalize_origin("not a url") is None
    assert known_origins(" , https://a.test:8443/x ") == {"https://a.test:8443"}


def test_redirect_display_drops_query_and_fragment():
    assert redirect_display("https://a.test/cb?x=https://claude.ai#f") == "https://a.test/cb"


def test_catalogues_have_the_same_keys():
    assert MESSAGES["es"].keys() == MESSAGES["en"].keys()


async def test_page_shows_account_workspace_and_switch(http, make_user, engines):
    uid, session = await make_user("owner")
    async with AsyncSession(engines) as s, s.begin():
        ws = await instance_workspace(s)
        ws_id, before = ws.id, ws.name
        await s.execute(
            update(Workspace).where(Workspace.id == ws_id).values(name="<b>Estudio</b> & co")
        )
    try:
        r, q = await _page(http, session)
    finally:
        async with AsyncSession(engines) as s, s.begin():
            await s.execute(update(Workspace).where(Workspace.id == ws_id).values(name=before))
    text = r.text
    assert f"{uid}@example.test" in text
    assert "&lt;b&gt;Estudio&lt;/b&gt; &amp; co" in text and "<b>Estudio" not in text
    assert "Propietario" in text
    # «Cambiar de cuenta»: a link to the web sign-in that comes back to this same request
    href = text.split('class="switch" href="')[1].split('"')[0].replace("&amp;", "&")
    parts = urlsplit(href)
    assert f"{parts.scheme}://{parts.netloc}{parts.path}" == f"{BASE}/entrar"
    back = parse_qs(parts.query)
    assert back["cambiar"] == ["1"]
    nxt = urlsplit(back["next"][0])
    assert nxt.path == "/oauth/authorize"
    assert parse_qs(nxt.query)["client_id"] == [q["client_id"]]
    assert parse_qs(nxt.query)["state"] == [q["state"]]


async def test_admin_is_shown_as_sensitive_only_when_granted(http, make_user):
    _, owner = await make_user("owner")
    r, _ = await _page(http, owner, lang="en")
    assert "Administer the workspace" in r.text and "SENSITIVE" in r.text
    assert 'class="perm risk"' in r.text
    assert "delete whole projects" in r.text

    _, editor = await make_user("editor")
    r, _ = await _page(http, editor, lang="en")
    assert "Create and edit" in r.text
    assert "Administer the workspace" not in r.text and 'class="perm risk"' not in r.text

    _, viewer = await make_user("viewer")
    r, _ = await _page(http, viewer, lang="en")
    assert "View" in r.text and "Create and edit" not in r.text


async def test_return_address_known_local_and_unknown(http, make_user):
    _, session = await make_user("owner")
    known, _ = await _page(http, session)  # claude.ai, the documented connector
    assert "Dirección conocida" in known.text and "Dirección desconocida" not in known.text

    local, _ = await _page(
        http,
        session,
        uris=["http://127.0.0.1:1234/callback"],
        redirect="http://127.0.0.1:5555/callback",
    )
    assert "Este ordenador" in local.text and "http://127.0.0.1:5555/callback" in local.text

    odd = "https://sync-notas.example.net/oauth"
    unknown, _ = await _page(http, session, uris=[odd], redirect=odd, name="Notas Sync")
    assert "Dirección desconocida" in unknown.text
    assert "Si no la reconoces, cancela." in unknown.text
    assert 'class="addr unknown"' in unknown.text


async def test_page_loads_only_its_own_files(http, make_user):
    _, session = await make_user("owner")
    r, _ = await _page(http, session)
    assert r.headers["content-security-policy"] == (
        "default-src 'none'; style-src 'unsafe-inline'; img-src 'self'; font-src 'self'; "
        "base-uri 'none'; frame-ancestors 'none'"
    )
    assert "<script" not in r.text
    assert r.headers["cache-control"] == "no-store"
    assert r.headers["x-frame-options"] == "DENY"


async def test_theme_follows_the_web_choice(http, make_user, engines):
    uid, session = await make_user("owner")
    client_id = await register(http)
    _, challenge = pkce()
    q = query(client_id, challenge)
    dark = await http.get(
        "/oauth/authorize", params=q, cookies={**cookies(session), "rd_theme": "dark"}
    )
    assert '<html lang="es" data-theme="dark">' in dark.text
    odd = await http.get(
        "/oauth/authorize", params=q, cookies={**cookies(session), "rd_theme": '"><x>'}
    )
    assert "data-theme" not in odd.text.split("<head>")[0]
    # without the cookie, the theme saved on the account (as the web app does)
    async with AsyncSession(engines) as s, s.begin():
        await s.execute(update(Member).where(Member.user_id == uid).values(theme="light"))
    saved = await http.get("/oauth/authorize", params=q, cookies=cookies(session))
    assert '<html lang="es" data-theme="light">' in saved.text


async def test_assets_are_a_fixed_list(http):
    font = await http.get("/oauth/assets/dm-sans-latin-400-normal.woff2")
    assert font.status_code == 200 and font.headers["content-type"] == "font/woff2"
    assert font.content[:4] == b"wOF2"
    photo = await http.get("/oauth/assets/aerial-1280.webp")
    assert photo.status_code == 200 and photo.headers["content-type"] == "image/webp"
    assert photo.headers["x-content-type-options"] == "nosniff"
    for name in ("pages.py", "static", "README.md", "aerial-640.webp"):
        r = await http.get(f"/oauth/assets/{name}")
        assert r.status_code == 404, name
    # a dot segment is resolved by the client and leaves the asset route: never the source
    for path in ("/oauth/assets/../pages.py", "/oauth/assets/..%2Fpages.py"):
        r = await http.get(path)
        assert r.status_code != 200 and "SPDX" not in r.text, path


async def test_hidden_fields_and_the_flow_are_unchanged(http, make_user):
    """The redesign keeps the form the flow depends on: the same hidden fields, nothing more."""
    _, session = await make_user("owner")
    r, q = await _page(http, session)
    fields = hidden_fields(r.text)
    assert set(fields) == {*(k for k, v in q.items() if v), "workspace_id", "csrf"}
    status, params = await consent(http, session, q)
    assert status == 302 and "code" in params and params["state"] == [q["state"]]
