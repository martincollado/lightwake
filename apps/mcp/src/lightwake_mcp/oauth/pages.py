# SPDX-License-Identifier: AGPL-3.0-or-later
"""Server-rendered consent and error pages. Every dynamic value is HTML-escaped.

`client_name` is attacker-controlled (registration is open), so it is escaped and always shown
next to the host the browser will return to. Colours are system colours, so light and dark follow
the browser.
"""

from html import escape

from starlette.responses import HTMLResponse

from lightwake_mcp.oauth.messages import t

_STYLE = """
:root{color-scheme:light dark}
body{font:16px/1.5 system-ui,sans-serif;max-width:30rem;margin:12vh auto;padding:0 1.25rem;
background:Canvas;color:CanvasText}
h1{font-size:1.4rem;margin:0 0 .5rem}
.muted{opacity:.7;font-size:.9rem}
ul{padding-left:1.2rem}
.warn{border-left:3px solid AccentColor;padding-left:.75rem;margin:1.25rem 0}
.row{display:flex;gap:.75rem;margin-top:1.5rem}
button{font:inherit;padding:.6rem 1.2rem;border-radius:.4rem;border:1px solid CanvasText;
background:Canvas;color:CanvasText;cursor:pointer}
button.primary{background:AccentColor;color:AccentColorText;border-color:AccentColor}
"""

_HEADERS = {
    "Cache-Control": "no-store",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    # No `form-action`: Chrome applies it to the redirect that follows the submit.
    "Content-Security-Policy": (
        "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; frame-ancestors 'none'"
    ),
}


def _page(locale: str, title: str, body: str, status: int = 200) -> HTMLResponse:
    html = (
        f'<!doctype html><html lang="{escape(locale)}"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f"<title>{escape(title)}</title><style>{_STYLE}</style></head><body>{body}</body></html>"
    )
    return HTMLResponse(html, status_code=status, headers=_HEADERS)


def error_page(locale: str, key: str, status: int = 400) -> HTMLResponse:
    body = f"<h1>{escape(t(locale, 'error.title'))}</h1><p>{escape(t(locale, 'error.' + key))}</p>"
    return _page(locale, t(locale, "error.title"), body, status)


def consent_page(
    locale: str,
    *,
    action: str,
    client_name: str,
    redirect_host: str,
    email: str,
    scopes: list[str],
    fields: dict[str, str],
    csrf: str,
) -> HTMLResponse:
    hidden = "".join(
        f'<input type="hidden" name="{escape(k)}" value="{escape(v)}">' for k, v in fields.items()
    )
    # a scope's text may list several things, one per line (the app's lists exactly what it allows)
    items = "".join(
        f"<li>{escape(line)}</li>" for s in scopes for line in t(locale, "scope." + s).split("\n")
    )
    body = (
        f"<h1>{escape(t(locale, 'consent.title'))}</h1>"
        f"<p><strong>{escape(t(locale, 'consent.intro', client=client_name))}</strong></p>"
        f'<p class="muted">{escape(t(locale, "consent.signed_in_as", email=email))}<br>'
        f"{escape(t(locale, 'consent.redirect', host=redirect_host))}</p>"
        f"<p>{escape(t(locale, 'consent.scopes'))}</p><ul>{items}</ul>"
        f'<p class="warn">{escape(t(locale, "consent.warning"))}</p>'
        f'<form method="post" action="{escape(action)}">{hidden}'
        f'<input type="hidden" name="csrf" value="{escape(csrf)}">'
        '<div class="row">'
        f'<button class="primary" name="decision" value="allow">'
        f"{escape(t(locale, 'consent.allow'))}</button>"
        f'<button name="decision" value="deny">{escape(t(locale, "consent.deny"))}</button>'
        "</div></form>"
    )
    return _page(locale, t(locale, "consent.title"), body)
