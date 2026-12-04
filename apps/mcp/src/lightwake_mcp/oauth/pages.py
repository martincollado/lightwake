# SPDX-License-Identifier: AGPL-3.0-or-later
"""Server-rendered consent and error pages (Pen: E110a-c, M110a-c). Every dynamic value is
HTML-escaped.

`client_name` is attacker-controlled (registration is open), so it is escaped, never given an icon
of its own (only its first letter) and always shown next to the address the browser will return
to, classified by `redirect_kind`. The page loads nothing but its own fonts and photo from
`/oauth/assets/` (same origin); no script. Light and dark follow the web app's choice, else the
system.
"""

from dataclasses import dataclass
from html import escape
from urllib.parse import urlsplit

from starlette.responses import HTMLResponse

from lightwake_domain.services import mcp_oauth
from lightwake_mcp.oauth.messages import t

ASSET_PREFIX = "/oauth/assets/"

# Lightwake's sun on the horizon and the lockup (apps/web/src/components/brand/Logo.astro).
_SUN = (
    '<circle cx="17.1" cy="33.1" r="7.5"/><circle cx="30.9" cy="26.8" r="2.5"/>'
    '<circle cx="39.4" cy="28.2" r="2.5"/><circle cx="46.6" cy="32.8" r="2.5"/>'
    '<circle cx="52.1" cy="39.5" r="2.5"/><rect x="4" y="46" width="56" height="6" rx="3"/>'
)
_WORDMARK = (
    "M69.04 40V12H73.16V40ZM79.28 40V20.28H83.4V40ZM81.36 17.6Q80.16 17.6 79.34 16.82Q78.52 16.04 "
    "78.52 14.8Q78.52 13.56 79.34 12.78Q80.16 12 81.36 12Q82.6 12 83.4 12.78Q84.2 13.56 84.2 14.8Q"
    "84.2 16.04 83.4 16.82Q82.6 17.6 81.36 17.6ZM88.56 30.24V29.64Q88.56 26.52 89.82 24.32Q91.08 "
    "22.12 93.16 20.92Q95.24 19.72 97.72 19.72Q100.6 19.72 102.14 20.8Q103.68 21.88 104.4 23.12H105"
    ".04V20.28H109.04V44.04Q109.04 45.84 107.98 46.92Q106.92 48 105.08 48H91.8V44.4H103.8Q104.96 "
    "44.4 104.96 43.2V36.92H104.32Q103.88 37.64 103.08 38.4Q102.28 39.16 100.98 39.64Q99.68 40.12 "
    "97.72 40.12Q95.24 40.12 93.14 38.94Q91.04 37.76 89.8 35.54Q88.56 33.32 88.56 30.24ZM98.84 "
    "36.52Q101.52 36.52 103.26 34.82Q105 33.12 105 30.12V29.76Q105 26.68 103.28 25.02Q101.56 23.36 "
    "98.84 23.36Q96.2 23.36 94.46 25.02Q92.72 26.68 92.72 29.76V30.12Q92.72 33.12 94.46 34.82Q96.2 "
    "36.52 98.84 36.52ZM115.12 40V12H119.24V23.08H119.88Q120.28 22.32 121.02 21.6Q121.76 20.88 "
    "122.98 20.42Q124.2 19.96 126.08 19.96Q128.32 19.96 130.06 20.96Q131.8 21.96 132.8 23.78Q133.8 "
    "25.6 133.8 28.16V40H129.68V28.48Q129.68 25.92 128.4 24.7Q127.12 23.48 124.88 23.48Q122.32 "
    "23.48 120.78 25.16Q119.24 26.84 119.24 30.04V40ZM146.56 40Q144.76 40 143.7 38.92Q142.64 37.84 "
    "142.64 36.04V23.76H137.2V20.28H142.64V13.76H146.76V20.28H152.64V23.76H146.76V35.32Q146.76 "
    "36.52 147.88 36.52H152V40ZM159.64 40 156.28 20.28H160.4L162.88 37.24H163.52L166.96 20.28H173"
    ".64L177.04 37.24H177.68L180.16 20.28H184.28L180.92 40H174L170.6 23.08H169.96L166.56 40ZM195.12 "
    "40.56Q193 40.56 191.34 39.84Q189.68 39.12 188.7 37.72Q187.72 36.32 187.72 34.32Q187.72 32.28 "
    "188.7 30.94Q189.68 29.6 191.38 28.92Q193.08 28.24 195.24 28.24H201.24V26.96Q201.24 25.24 200.2 "
    "24.2Q199.16 23.16 197 23.16Q194.88 23.16 193.76 24.16Q192.64 25.16 192.28 26.76L188.44 25.52Q"
    "188.92 23.92 189.98 22.62Q191.04 21.32 192.8 20.52Q194.56 19.72 197.04 19.72Q200.88 19.72 "
    "203.08 21.68Q205.28 23.64 205.28 27.24V35.36Q205.28 36.56 206.4 36.56H208.08V40H205Q203.6 40 "
    "202.72 39.28Q201.84 38.56 201.84 37.32V37.2H201.24Q200.92 37.8 200.28 38.6Q199.64 39.4 198.4 "
    "39.98Q197.16 40.56 195.12 40.56ZM195.72 37.16Q198.2 37.16 199.72 35.74Q201.24 34.32 201.24 "
    "31.84V31.44H195.48Q193.84 31.44 192.84 32.14Q191.84 32.84 191.84 34.2Q191.84 35.56 192.88 "
    "36.36Q193.92 37.16 195.72 37.16ZM212.08 40V12H216.2V27.96H216.84L224.6 20.28H230.08L220.12 "
    "29.84L230.4 40H224.96L216.84 31.8H216.2V40ZM242.04 40.56Q239.04 40.56 236.8 39.3Q234.56 38.04 "
    "233.3 35.74Q232.04 33.44 232.04 30.4V29.92Q232.04 26.84 233.28 24.54Q234.52 22.24 236.74 "
    "20.98Q238.96 19.72 241.88 19.72Q244.72 19.72 246.86 20.98Q249 22.24 250.2 24.48Q251.4 26.72 "
    "251.4 29.72V31.28H236.24Q236.32 33.88 237.98 35.42Q239.64 36.96 242.12 36.96Q244.44 36.96 "
    "245.62 35.92Q246.8 34.88 247.44 33.52L250.84 35.28Q250.28 36.4 249.22 37.64Q248.16 38.88 "
    "246.44 39.72Q244.72 40.56 242.04 40.56ZM236.28 28.12H247.2Q247.04 25.88 245.6 24.62Q244.16 "
    "23.36 241.84 23.36Q239.52 23.36 238.06 24.62Q236.6 25.88 236.28 28.12Z"
)


def _logo(label: str) -> str:
    return (
        f'<svg class="logo" viewBox="0 11 254 38" fill="currentColor" role="img" '
        f'aria-label="{escape(label)}"><g transform="translate(-4 -12)">{_SUN}</g>'
        f'<path d="{_WORDMARK}"/></svg>'
    )


_SUN_MARK = (
    f'<svg viewBox="2 14 60 40" fill="currentColor" aria-hidden="true">'
    f'<g transform="translate(-4 -12)">{_SUN}</g></svg>'
)

# Lucide icons (ISC), inline: the page loads no script and no remote image.
_ICONS = {
    "eye": '<path d="M2.06 12.35a1 1 0 0 1 0-.7 10.75 10.75 0 0 1 19.88 0 1 1 0 0 1 0 .7 10.75 '
    '10.75 0 0 1-19.88 0"/><circle cx="12" cy="12" r="3"/>',
    "pencil": '<path d="M21.17 6.81a1 1 0 0 0-3.99-3.99L3.84 16.17a2 2 0 0 0-.5.83l-1.32 4.35a.5.5 '
    '0 0 0 .62.62l4.35-1.32a2 2 0 0 0 .83-.5z"/><path d="m15 5 4 4"/>',
    "bookmark": '<path d="m19 21-7-4-7 4V5a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2v16z"/>',
    "smartphone": '<rect width="14" height="20" x="5" y="2" rx="2" ry="2"/><path d="M12 18h.01"/>',
    "shield-alert": '<path d="M20 13c0 5-3.5 7.5-7.66 8.95a1 1 0 0 1-.67-.01C7.5 20.5 4 18 4 13V6a1 '
    "1 0 0 1 1-1c2 0 4.5-1.2 6.24-2.72a1.17 1.17 0 0 1 1.52 0C14.51 3.81 17 5 19 5a1 1 0 0 1 1 1z"
    '"/><path d="M12 8v4"/><path d="M12 16h.01"/>',
    "clapperboard": '<path d="M20.2 6 3 11l-.9-2.4c-.3-1.1.3-2.2 1.3-2.5l13.5-4c1.1-.3 2.2.3 2.5 '
    '1.3Z"/><path d="m6.2 5.3 3.1 3.9"/><path d="m12.4 3.4 3.1 4"/><path d="M3 11h18v8a2 2 0 0 '
    '1-2 2H5a2 2 0 0 1-2-2Z"/>',
    "laptop": '<path d="M18 5a2 2 0 0 1 2 2v8.526a2 2 0 0 0 .212.897l1.068 2.127a1 1 0 0 1-.9 '
    '1.45H3.62a1 1 0 0 1-.9-1.45l1.068-2.127A2 2 0 0 0 4 15.526V7a2 2 0 0 1 2-2z"/><path '
    'd="M20.054 15.987H3.946"/>',
    "check-circle": '<circle cx="12" cy="12" r="10"/><path d="m9 12 2 2 4-4"/>',
    "triangle-alert": '<path d="m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 '
    '1.73-3"/><path d="M12 9v4"/><path d="M12 17h.01"/>',
    "check": '<path d="M20 6 9 17l-5-5"/>',
    "arrow-left-right": '<path d="M8 3 4 7l4 4"/><path d="M4 7h16"/><path d="m16 21 4-4-4-4"/>'
    '<path d="M20 17H4"/>',
}


def _icon(name: str) -> str:
    return (
        '<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" '
        f'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">{_ICONS[name]}</svg>'
    )


_TOKENS_DARK = (
    "--bg:#0A0A0A;--surface:#141414;--surface-2:#1F1F1F;--fg:#FAFAFA;--muted:#A1A1A1;"
    "--border:#262626;--control:#717171;--primary:#E5E5E5;--primary-fg:#171717;--accent:#4FB6BF;"
    "--accent-soft:#0F2A2D;--ok:#56D980;--warn:#F5AA00;color-scheme:dark"
)
_TOKENS_LIGHT = (
    "--bg:#FFFFFF;--surface:#FFFFFF;--surface-2:#F5F5F5;--fg:#0A0A0A;--muted:#6F6F6F;"
    "--border:#E5E5E5;--control:#868686;--primary:#171717;--primary-fg:#FAFAFA;--accent:#0E6B75;"
    "--accent-soft:#E3F2F3;--ok:#008235;--warn:#874F00;color-scheme:light"
)

_STYLE = f"""
@font-face{{font-family:"Space Grotesk";font-weight:600;font-display:swap;
src:url({ASSET_PREFIX}space-grotesk-latin-600-normal.woff2) format("woff2")}}
@font-face{{font-family:"DM Sans";font-weight:400;font-display:swap;
src:url({ASSET_PREFIX}dm-sans-latin-400-normal.woff2) format("woff2")}}
@font-face{{font-family:"DM Sans";font-weight:500;font-display:swap;
src:url({ASSET_PREFIX}dm-sans-latin-500-normal.woff2) format("woff2")}}
@font-face{{font-family:"JetBrains Mono";font-weight:400;font-display:swap;
src:url({ASSET_PREFIX}jetbrains-mono-latin-400-normal.woff2) format("woff2")}}
:root{{{_TOKENS_LIGHT}}}
@media (prefers-color-scheme:dark){{:root:not([data-theme=light]){{{_TOKENS_DARK}}}}}
:root[data-theme=dark]{{{_TOKENS_DARK}}}
*{{box-sizing:border-box}}
body{{margin:0;min-height:100dvh;background:var(--bg);color:var(--fg);
font:400 14px/1.45 "DM Sans",ui-sans-serif,system-ui,sans-serif;display:grid}}
@media (min-width:900px){{body{{grid-template-columns:1fr 1fr}}}}
.photo{{display:none}}
@media (min-width:900px){{.photo{{display:flex;align-items:flex-end;padding:40px;
background:#0F2A33 url({ASSET_PREFIX}aerial-1280.webp) center/cover no-repeat}}}}
.mono{{font:400 10px/1.4 "JetBrains Mono",ui-monospace,monospace;letter-spacing:.15em;
text-transform:uppercase;color:var(--muted)}}
.caption{{background:#0A0A0ACC;color:#E5E5E5;border-radius:4px;padding:6px 10px;font-size:11px}}
main{{display:flex;flex-direction:column;justify-content:center;gap:22px;padding:28px 20px 32px;
max-width:720px;width:100%}}
@media (min-width:900px){{main{{gap:24px;padding:48px 104px}}}}
.brand{{display:flex;align-items:center;gap:12px}}
.logo{{height:18px;width:auto;color:var(--fg)}}
.sep{{width:1px;height:14px;background:var(--border)}}
.pair{{display:flex;align-items:center;gap:10px;margin-top:20px;color:var(--muted)}}
.tile{{width:44px;height:44px;border-radius:10px;border:1px solid var(--border);display:grid;
place-items:center;font:600 20px "Space Grotesk",ui-sans-serif,system-ui,sans-serif;
background:var(--surface-2);color:var(--fg)}}
.tile.lw{{background:var(--primary);color:var(--primary-fg)}}
.tile.lw svg{{width:26px;height:auto}}
.ic{{width:14px;height:14px;flex:none}}
h1{{margin:14px 0 0;font:600 24px/1.15 "Space Grotesk",ui-sans-serif,system-ui,sans-serif;
letter-spacing:-.01em;overflow-wrap:anywhere}}
@media (min-width:900px){{h1{{font-size:30px}}}}
.note{{margin:14px 0 0;color:var(--muted);font-size:13px}}
.who{{border:1px solid var(--border);border-radius:10px;background:var(--surface)}}
.row{{display:flex;align-items:center;gap:12px;padding:12px 14px}}
.row+.row{{border-top:1px solid var(--border)}}
.av{{width:28px;height:28px;flex:none;display:grid;place-items:center;border-radius:6px;
background:var(--surface-2);color:var(--muted)}}
.av.round{{border-radius:50%;background:var(--accent-soft);color:var(--accent);font-weight:500;
font-size:13px}}
.grow{{flex:1;min-width:0}}
.val{{font-weight:500;overflow-wrap:break-word}}
.switch{{color:var(--accent);font-weight:500;font-size:13px;text-decoration:none;flex:none}}
.switch:hover,.switch:focus-visible{{text-decoration:underline}}
@media (max-width:440px){{.row.acct{{flex-wrap:wrap;row-gap:4px}}
.row.acct .switch{{flex-basis:100%;padding-left:40px}}}}
.role{{color:var(--muted);font-size:13px;flex:none}}
.perms{{display:flex;flex-direction:column;gap:12px}}
.perms ul{{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;gap:10px}}
.perm{{display:flex;gap:12px}}
.perm .av{{color:var(--fg)}}
.perm b{{font-weight:500;display:flex;align-items:center}}
.perm span{{color:var(--muted);font-size:13px;line-height:1.4}}
.perm.risk{{border:1px solid var(--warn);border-radius:10px;padding:12px}}
.perm.risk .av{{color:var(--warn)}}
.perm.risk .mono{{color:var(--warn);margin-left:8px;font-size:10px;line-height:1.4}}
.perms li:not(.perm):last-child{{color:var(--muted);font-size:13px}}
.ret{{display:flex;flex-direction:column;gap:8px}}
.addr{{border-radius:6px;background:var(--surface-2);padding:10px 12px;display:flex;
flex-direction:column;gap:8px}}
.addr.unknown{{background:var(--bg);border:1px solid var(--warn)}}
.addr .line{{display:flex;align-items:center;gap:10px}}
.url{{flex:1;min-width:0;font:400 13px/1.4 "JetBrains Mono",ui-monospace,monospace;
overflow-wrap:anywhere}}
.kind{{font-size:12px;font-weight:500;color:var(--ok)}}
.ok{{color:var(--ok)}}
.addr.unknown .kind,.addr.unknown .ic{{color:var(--warn)}}
.decision{{display:flex;flex-direction:column;gap:12px}}
.muted{{color:var(--muted);font-size:13px}}
.buttons{{display:flex;flex-direction:column;gap:10px}}
@media (min-width:900px){{.buttons{{flex-direction:row}}}}
button{{font:500 15px "DM Sans",ui-sans-serif,system-ui,sans-serif;padding:12px 22px;
border-radius:6px;cursor:pointer;display:inline-flex;align-items:center;justify-content:center;
gap:8px;border:1px solid var(--control);background:transparent;color:var(--fg)}}
button.primary{{background:var(--primary);color:var(--primary-fg);border-color:var(--primary)}}
button:focus-visible,.switch:focus-visible{{outline:2px solid var(--accent);outline-offset:2px}}
.foot{{color:var(--muted);font-size:12px;margin:0}}
.ic16{{width:16px;height:16px}}
"""

_HEADERS = {
    "Cache-Control": "no-store",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    # No `form-action`: Chrome applies it to the redirect that follows the submit. No script at
    # all; fonts and the photo come only from this origin.
    "Content-Security-Policy": (
        "default-src 'none'; style-src 'unsafe-inline'; img-src 'self'; font-src 'self'; "
        "base-uri 'none'; frame-ancestors 'none'"
    ),
}

_LOOPBACK = {"localhost", "127.0.0.1", "::1"}


def redirect_kind(uri: str, known_origins: frozenset[str]) -> str:
    """How the consent screen describes where the browser returns: `local` (a loopback address,
    the same hosts `redirect_uri_allowed` treats as loopback), `app` (the Lightwake app's exact
    address), `known` (an origin the instance lists exactly) or `unknown`. Display only: what is
    allowed is decided by `redirect_uri_allowed`. Hosts are compared parsed and exactly, never by
    substring or suffix (any browser extension gets a `chromiumapp.org` address)."""
    if uri == mcp_oauth.MOBILE_REDIRECT_URI:
        return "app"
    parts = urlsplit(uri)
    if parts.username is not None or parts.password is not None:
        return "unknown"
    host = (parts.hostname or "").lower()
    if parts.scheme == "http" and host in _LOOPBACK:
        return "local"
    try:
        port = parts.port
    except ValueError:
        return "unknown"
    origin = f"{parts.scheme.lower()}://{host}" + (f":{port}" if port else "")
    return "known" if origin in known_origins else "unknown"


def redirect_display(uri: str) -> str:
    """The address as shown: scheme, host and path, never the query (it may carry noise, or a
    lookalike host) or a fragment."""
    parts = urlsplit(uri)
    return f"{parts.scheme}://{parts.netloc}{parts.path}"


def _page(locale: str, title: str, body: str, theme: str | None, status: int = 200) -> HTMLResponse:
    attr = f' data-theme="{theme}"' if theme in ("light", "dark") else ""
    html = (
        f'<!doctype html><html lang="{escape(locale)}"{attr}><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<meta name="robots" content="noindex">'
        f"<title>{escape(title)}</title><style>{_STYLE}</style></head><body>{body}</body></html>"
    )
    return HTMLResponse(html, status_code=status, headers=_HEADERS)


def _photo(locale: str) -> str:
    return (
        '<div class="photo" aria-hidden="true">'
        f'<span class="mono caption">{escape(t(locale, "consent.caption"))}</span></div>'
    )


def error_page(locale: str, key: str, status: int = 400, theme: str | None = None) -> HTMLResponse:
    body = (
        f"{_photo(locale)}<main>"
        f'<div class="brand">{_logo("Lightwake")}</div>'
        f"<div><h1>{escape(t(locale, 'error.title'))}</h1>"
        f'<p class="note">{escape(t(locale, "error." + key))}</p></div></main>'
    )
    return _page(locale, t(locale, "error.title"), body, theme, status)


@dataclass(frozen=True)
class Redirect:
    uri: str
    kind: str  # redirect_kind


_SCOPE_ICON = {
    mcp_oauth.READ: "eye",
    mcp_oauth.WRITE: "pencil",
    mcp_oauth.CAPTURE: "bookmark",
}
_KIND_ICON = {"local": "laptop", "app": "smartphone", "known": "check-circle"}


def _permissions(locale: str, scopes: list[str]) -> str:
    items = []
    for s in scopes:
        if s == mcp_oauth.MOBILE:
            # one line per thing it may do, the last one is its limits
            items.extend(f"<li>{escape(line)}</li>" for line in t(locale, "scope." + s).split("\n"))
        elif s == mcp_oauth.ADMIN:
            items.append(
                f'<li class="perm risk"><span class="av">{_icon("shield-alert")}</span>'
                f'<div class="grow"><b>{escape(t(locale, "scope." + s))}'
                f'<span class="mono">{escape(t(locale, "consent.sensitive"))}</span></b>'
                f"<span>{escape(t(locale, 'scope.' + s + '.detail'))}</span></div></li>"
            )
        else:
            items.append(
                f'<li class="perm"><span class="av">{_icon(_SCOPE_ICON[s])}</span>'
                f'<div class="grow"><b>{escape(t(locale, "scope." + s))}</b>'
                f"<span>{escape(t(locale, 'scope.' + s + '.detail'))}</span></div></li>"
            )
    return "".join(items)


def _return_address(locale: str, redirect: Redirect) -> str:
    unknown = redirect.kind == "unknown"
    icon = _icon("triangle-alert") if unknown else _icon(_KIND_ICON[redirect.kind])
    warning = (
        f"<span>{escape(t(locale, 'consent.redirect.unknown_text'))}</span>" if unknown else ""
    )
    return (
        f'<div class="addr{" unknown" if unknown else ""}"><div class="line">'
        f'<span class="{"" if unknown else "ok"}">{icon}</span>'
        f'<span class="url">{escape(redirect_display(redirect.uri))}</span>'
        f'<span class="kind">{escape(t(locale, "consent.redirect." + redirect.kind))}</span>'
        f"</div>{warning}</div>"
    )


def consent_page(
    locale: str,
    *,
    action: str,
    client_name: str,
    redirect: Redirect,
    email: str,
    workspace_name: str,
    role: str,
    switch_url: str,
    scopes: list[str],
    fields: dict[str, str],
    csrf: str,
    theme: str | None = None,
) -> HTMLResponse:
    hidden = "".join(
        f'<input type="hidden" name="{escape(k)}" value="{escape(v)}">' for k, v in fields.items()
    )
    initial = (client_name.strip()[:1] or "?").upper()
    body = (
        f"{_photo(locale)}<main>"
        "<header>"
        f'<div class="brand">{_logo("Lightwake")}<span class="sep"></span>'
        f'<span class="mono">{escape(t(locale, "consent.label"))}</span></div>'
        f'<div class="pair" aria-hidden="true"><span class="tile">{escape(initial)}</span>'
        f'{_icon("arrow-left-right")}<span class="tile lw">{_SUN_MARK}</span></div>'
        f"<h1>{escape(t(locale, 'consent.intro', client=client_name))}</h1>"
        f'<p class="note">{escape(t(locale, "consent.name_note"))}</p>'
        "</header>"
        '<section class="who">'
        f'<div class="row acct"><span class="av round">{escape((email[:1] or "?").upper())}</span>'
        f'<div class="grow"><div class="mono">{escape(t(locale, "consent.account"))}</div>'
        f'<div class="val">{escape(email)}</div></div>'
        f'<a class="switch" href="{escape(switch_url)}">{escape(t(locale, "consent.switch"))}</a>'
        "</div>"
        f'<div class="row"><span class="av">{_icon("clapperboard")}</span>'
        f'<div class="grow"><div class="mono">{escape(t(locale, "consent.workspace"))}</div>'
        f'<div class="val">{escape(workspace_name)}</div></div>'
        f'<span class="role">{escape(t(locale, "role." + role))}</span></div>'
        "</section>"
        f'<section class="perms"><div class="mono">{escape(t(locale, "consent.scopes"))}</div>'
        f"<ul>{_permissions(locale, scopes)}</ul></section>"
        f'<section class="ret"><div class="mono">{escape(t(locale, "consent.redirect"))}</div>'
        f"{_return_address(locale, redirect)}</section>"
        f'<form class="decision" method="post" action="{escape(action)}">{hidden}'
        f'<input type="hidden" name="csrf" value="{escape(csrf)}">'
        f'<p class="muted" style="margin:0">{escape(t(locale, "consent.warning"))}</p>'
        '<div class="buttons">'
        f'<button class="primary" name="decision" value="allow">'
        f'<svg class="ic ic16" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        f'stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
        f"{_ICONS['check']}</svg>{escape(t(locale, 'consent.allow'))}</button>"
        f'<button name="decision" value="deny">{escape(t(locale, "consent.deny"))}</button>'
        "</div></form>"
        f'<p class="foot">{escape(t(locale, "consent.footer"))}</p>'
        "</main>"
    )
    return _page(locale, t(locale, "consent.title"), body, theme)
