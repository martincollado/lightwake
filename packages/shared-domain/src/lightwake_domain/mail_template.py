# SPDX-License-Identifier: AGPL-3.0-or-later
"""Lightwake's face in an email (design/lightwake.pen, «Sección · Correos»): one shell and a few
blocks that every mail is built from, in the base and in the extensions (Cloud imports this).

## Hexadecimals, on purpose

In the app the colours are CSS tokens. A mail has no tokens: Gmail drops `<style>` in some
clients, Outlook's Word engine knows no CSS variables. Only inline styles with hexadecimals
survive. The values are the tokens of `apps/web/src/styles/global.css` (dark block and light
block) and `tests/test_mail_template.py` reads that file and compares them, so a token changed in
the web and not here turns the suite red instead of repainting a mail in silence. The few values
that are not tokens (the canvas, the body grey, the dim grey) are named constants below, with
their measured contrast.

## Dark first, light on top

The studio is dark by default and the design was approved dark, so dark is what goes INLINE: it
is what Gmail (which ignores `prefers-color-scheme`) shows. Light is served on top through
`@media (prefers-color-scheme: light)` where the client honours it (Apple Mail, Outlook.com, iOS).
The header stays dark in both: it is the "slate" of the mail, the same in every theme. Every cell
that carries text also carries its own `background` (and `bgcolor`), so a client that inverts
colours on its own always has the whole pair and inverts it together.

## Tables, system fonts, one image

Tables, not flex or grid: Outlook implements neither. Brand fonts first in each stack (a reader
who has them installed sees them), the system right after: no web font is loaded, almost no
client applies one. The only image is the header shot of the three "door" mails (sign-in link,
invitation, waitlist): one static file of the web app, the same URL for everyone, no query
string, so it can tell nobody who opened what. It carries `alt`, its size and a dark background
behind it, so a client that blocks images shows a dark band with the caption, not a hole.

Every block takes PLAIN text and escapes it here: names, workspaces, excerpts and ticket subjects
are written by other people.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from functools import wraps
from html import escape
from typing import Literal, NewType

# ── palette: dark (inline) ────────────────────────────────────────────────────
#: not a token: one step below `--bg`, so the card reads as a sheet on the canvas
CANVAS = "#050505"
CARD = "#0a0a0a"  # --bg (dark)
PANEL = "#141414"  # --surface (dark): quote and data blocks
LINE = "#262626"  # --border (dark)
FG = "#fafafa"  # --fg (dark): titles, values; 19.3:1 on the card
#: not a token: body copy, softer than titles; 13.4:1 on the card
BODY = "#d4d4d4"
MUTED = "#a1a1a1"  # --fg-muted (dark): the footer reason, the slate; 7.7:1
#: not a token: keys, notes, fallback link. The Pen had #6F6F6F, which gives 3.9:1 on the card
#: and 3.7:1 on the panel (below AA for 11-12 px text); this gives 5.7:1 and 5.3:1.
DIM = "#8a8a8a"
ACCENT = "#4fb6bf"  # --accent (dark): the kicker; 8.3:1
WARN = "#f5aa00"  # --warn (dark): the kicker of a mail that asks for a decision; 10:1
PRIMARY = "#e5e5e5"  # --primary (dark): the button
PRIMARY_INK = "#171717"  # --primary-fg (dark)

# ── palette: light (only inside the media query) ─────────────────────────────
L_CANVAS = "#f5f5f5"  # --surface-2 (light)
L_CARD = "#ffffff"  # --surface (light)
L_PANEL = "#f5f5f5"  # --surface-2 (light)
L_LINE = "#e5e5e5"  # --border (light)
L_FG = "#0a0a0a"  # --fg (light)
#: not a token: body copy in light; 15.1:1 on white
L_BODY = "#262626"
L_MUTED = "#6f6f6f"  # --fg-muted (light): 5.0:1 on white
L_ACCENT = "#0e6b75"  # --accent (light): 6.2:1
L_WARN = "#874f00"  # --warn (light): 6.7:1
L_PRIMARY = "#171717"  # --primary (light)
L_PRIMARY_INK = "#fafafa"  # --primary-fg (light)

RADIUS = "10px"  # the card; Outlook paints it square, which breaks nothing
BUTTON_RADIUS = "6px"
WIDTH = 600

DISPLAY = (
    "'Space Grotesk', -apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif"
)
SANS = "'DM Sans', -apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif"
MONO = "'JetBrains Mono', ui-monospace, SFMono-Regular, Menlo, Consolas, monospace"

#: the header shot, served by the web app (apps/web/public/correo/), 1200×502 (2.39:1)
HERO_PATH = "/correo/plano-1200.jpg"
HERO_HEIGHT = 251  # at 600 px wide

Tone = Literal["accent", "warn"]
#: an HTML fragment made by one of the block helpers below (already escaped); `page` takes only these
Block = NewType("Block", str)


def _block[**P](helper: Callable[P, str]) -> Callable[P, Block]:
    @wraps(helper)
    def made(*args: P.args, **kwargs: P.kwargs) -> Block:
        return Block(helper(*args, **kwargs))

    return made


@dataclass(frozen=True)
class Hero:
    """The header shot: its absolute URL, the caption under it and the image's `alt`."""

    src: str
    caption: str
    alt: str


def hero_src(origin: str) -> str:
    """The shot's URL on this instance, or "" without an origin (then the mail has no image)."""
    return f"{origin.rstrip('/')}{HERO_PATH}" if origin else ""


def _t(value: object) -> str:
    """Anything into escaped text, never raising: a strange value makes an odd mail, not a failed
    job."""
    if value is None:
        return ""
    try:
        return escape(str(value), quote=True)
    except Exception:  # pragma: no cover - str() of a hostile object
        return ""


def _unlinked(value: str) -> str:
    """Escaped text a client will not turn into a link (Gmail links a bare host name in blue): a
    zero-width space before each dot breaks the detection and is invisible."""
    return _t(value).replace(".", "&#8203;.")


def _href(value: str) -> str:
    """Only http(s) links reach a mail; anything else becomes an empty link."""
    v = (value or "").strip()
    return _t(v) if v.startswith(("https://", "http://")) else ""


# ── blocks ───────────────────────────────────────────────────────────────────


@_block
def paragraph(text: str) -> str:
    """A paragraph of body copy (plain text)."""
    return (
        f'<p class="lw-body" style="margin:0 0 18px;font-family:{SANS};font-size:16px;'
        f'line-height:1.55;color:{BODY};">{_t(text)}</p>'
    )


@_block
def quote(text: str) -> str:
    """A quoted excerpt (a comment): panel with the accent rule on the left. The rule is a cell,
    not a `border-left`: Word's engine paints borders unevenly, a 2 px cell always."""
    return f"""\
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="width:100%;margin:0 0 22px;">
  <tr><td class="lw-panel" bgcolor="{PANEL}" style="background:{PANEL};border-radius:8px;padding:16px 20px;">
    <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0">
      <tr>
        <td class="lw-rule-accent" width="2" bgcolor="{ACCENT}" style="width:2px;background:{ACCENT};font-size:0;line-height:0;">&nbsp;</td>
        <td class="lw-panel lw-fg" bgcolor="{PANEL}" style="padding:0 0 0 22px;background:{PANEL};font-family:{SANS};font-size:16px;line-height:1.55;color:{FG};">{_t(text)}</td>
      </tr>
    </table>
  </td></tr>
</table>"""


@_block
def rows(items: Sequence[tuple[str, str]]) -> str:
    """Key/value rows on a panel («ESPACIO · Productora Norte»), hairline separators. Empty values
    are left out; no rows, no block."""
    shown = [(k, v) for k, v in items if v]
    if not shown:
        return ""
    cells = []
    for i, (key, value) in enumerate(shown):
        top = "" if i == 0 else f"border-top:1px solid {LINE};"
        cells.append(
            f"""\
      <tr>
        <td class="lw-panel lw-dim lw-line" width="150" valign="top" bgcolor="{PANEL}" style="width:150px;padding:14px 12px 14px 0;{top}background:{PANEL};font-family:{MONO};font-size:11px;line-height:1.6;letter-spacing:1.5px;text-transform:uppercase;color:{DIM};">{_t(key)}</td>
        <td class="lw-panel lw-fg lw-line" valign="top" bgcolor="{PANEL}" style="padding:12px 0;{top}background:{PANEL};font-family:{SANS};font-size:16px;line-height:1.5;color:{FG};">{_t(value)}</td>
      </tr>"""
        )
    body = "\n".join(cells)
    return f"""\
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="width:100%;margin:0 0 26px;">
  <tr><td class="lw-panel" bgcolor="{PANEL}" style="background:{PANEL};border-radius:8px;padding:4px 24px;">
    <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0">
{body}
    </table>
  </td></tr>
</table>"""


@_block
def button(label: str, href: str) -> str:
    """The mail's one action. A table, not a padded `<a>`: Outlook ignores a link's padding."""
    return f"""\
<table role="presentation" cellpadding="0" cellspacing="0" border="0" style="margin:4px 0 18px;">
  <tr><td class="lw-btn" bgcolor="{PRIMARY}" style="background:{PRIMARY};border-radius:{BUTTON_RADIUS};">
    <a class="lw-btn-ink" href="{_href(href)}" style="display:inline-block;padding:14px 24px;font-family:{SANS};font-size:15px;font-weight:600;line-height:1.2;color:{PRIMARY_INK};text-decoration:none;border-radius:{BUTTON_RADIUS};">{_t(label)}</a>
  </td></tr>
</table>"""


@_block
def note(text: str) -> str:
    """Small print in mono caps under the button («CADUCA EN 5 MINUTOS · UN SOLO USO»)."""
    return (
        f'<p class="lw-dim" style="margin:0 0 14px;font-family:{MONO};font-size:11px;'
        f'line-height:1.6;letter-spacing:1.5px;text-transform:uppercase;color:{DIM};">{_t(text)}</p>'
    )


@_block
def fallback_link(lead: str, href: str) -> str:
    """«If the button does not work, copy this link…» with the whole URL, which may wrap."""
    url = _href(href)
    return (
        f'<p class="lw-dim" style="margin:0 0 6px;font-family:{SANS};font-size:12px;'
        f'line-height:1.6;color:{DIM};">{_t(lead)} '
        f'<a class="lw-dim" href="{url}" style="color:{DIM};text-decoration:underline;word-break:break-all;">{url}</a></p>'
    )


# ── the shell ────────────────────────────────────────────────────────────────


def _style() -> str:
    return f"""\
:root {{ color-scheme: light dark; supported-color-schemes: light dark; }}
body {{ margin:0; padding:0; -webkit-text-size-adjust:100%; }}
a {{ text-decoration-skip-ink:auto; }}
@media (max-width: 640px) {{
  .lw-outer {{ padding:0 !important; }}
  .lw-card {{ border-radius:0 !important; width:100% !important; }}
  .lw-brand {{ padding:22px 24px 20px !important; }}
  .lw-hero img {{ width:100% !important; height:auto !important; }}
  .lw-caption {{ padding:10px 24px 0 !important; }}
  .lw-pad {{ padding:28px 24px 32px !important; }}
  .lw-foot {{ padding:0 24px 28px !important; }}
  .lw-title {{ font-size:24px !important; }}
  .lw-slate {{ display:none !important; }}
}}
@media (prefers-color-scheme: light) {{
  .lw-canvas {{ background:{L_CANVAS} !important; }}
  .lw-card, .lw-cell {{ background:{L_CARD} !important; }}
  .lw-panel {{ background:{L_PANEL} !important; }}
  .lw-fg {{ color:{L_FG} !important; }}
  .lw-body {{ color:{L_BODY} !important; }}
  .lw-muted, .lw-dim {{ color:{L_MUTED} !important; }}
  .lw-line {{ border-color:{L_LINE} !important; }}
  .lw-rule {{ background:{L_LINE} !important; }}
  .lw-kicker-accent {{ color:{L_ACCENT} !important; }}
  .lw-kicker-warn {{ color:{L_WARN} !important; }}
  .lw-rule-accent {{ background:{L_ACCENT} !important; }}
  .lw-btn {{ background:{L_PRIMARY} !important; }}
  .lw-btn-ink {{ color:{L_PRIMARY_INK} !important; }}
}}"""


def _header(slate: str, hero: Hero | None) -> str:
    """The slate: wordmark and the mail's label, then the shot with its caption (or a hairline).
    Always dark: no light class touches it."""
    brand = f"""\
      <tr><td class="lw-brand" bgcolor="{CARD}" style="padding:28px 40px 24px;background:{CARD};border-radius:{RADIUS} {RADIUS} 0 0;">
        <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0">
          <tr>
            <td bgcolor="{CARD}" style="background:{CARD};font-family:{DISPLAY};font-size:18px;line-height:1;letter-spacing:5px;color:{FG};">LIGHTWAKE</td>
            <td class="lw-slate" align="right" bgcolor="{CARD}" style="background:{CARD};font-family:{MONO};font-size:10px;line-height:1;letter-spacing:1.5px;text-transform:uppercase;color:{MUTED};">{_t(slate)}</td>
          </tr>
        </table>
      </td></tr>"""
    if hero is None or not hero.src:
        return (
            brand
            + f"""
      <tr><td bgcolor="{LINE}" style="height:1px;line-height:1px;font-size:0;background:{LINE};">&nbsp;</td></tr>"""
        )
    return (
        brand
        + f"""
      <tr><td class="lw-hero" bgcolor="{PANEL}" style="background:{PANEL};line-height:0;font-size:0;">
        <img src="{_href(hero.src)}" width="{WIDTH}" height="{HERO_HEIGHT}" alt="{_t(hero.alt)}" style="display:block;width:100%;max-width:{WIDTH}px;height:auto;border:0;outline:none;text-decoration:none;background:{PANEL};color:{MUTED};font-family:{SANS};font-size:13px;line-height:1.4;">
      </td></tr>
      <tr><td class="lw-caption" bgcolor="{CARD}" style="padding:12px 40px 0;background:{CARD};font-family:{MONO};font-size:10px;line-height:1.4;letter-spacing:1.5px;text-transform:uppercase;color:{DIM};">{_t(hero.caption)}</td></tr>"""
    )


def page(
    *,
    lang: str,
    preheader: str,
    slate: str,
    kicker: str,
    title: str,
    blocks: Sequence[Block],
    reason: str,
    signature: str,
    tone: Tone = "accent",
    hero: Hero | None = None,
    reason_link: tuple[str, str] | None = None,
) -> str:
    """The whole document. `blocks` come from the helpers above (already escaped); every other
    argument is plain text. `reason` is why this mail arrived; with `reason_link` (label, URL) the
    label is appended to it as a link. `signature` is the mono line at the very bottom."""
    kicker_color, kicker_class = (
        (WARN, "lw-kicker-warn") if tone == "warn" else (ACCENT, "lw-kicker-accent")
    )
    why = _t(reason)
    if reason_link and _href(reason_link[1]):
        label, href = reason_link
        why += (
            f' <a class="lw-muted" href="{_href(href)}" style="color:{MUTED};'
            f'text-decoration:underline;">{_t(label)}</a>'
        )
    content = "\n".join(b for b in blocks if b)
    return f"""\
<!doctype html>
<html lang="{_t(lang)}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="x-apple-disable-message-reformatting">
<meta name="color-scheme" content="light dark">
<meta name="supported-color-schemes" content="light dark">
<title>{_t(title)}</title>
<style>
{_style()}
</style>
</head>
<body class="lw-canvas" bgcolor="{CANVAS}" style="margin:0;padding:0;background:{CANVAS};">
<div style="display:none;max-height:0;max-width:0;overflow:hidden;opacity:0;mso-hide:all;font-size:1px;line-height:1px;color:{CANVAS};">{_t(preheader)}&#8199;&#847;&#8199;&#847;&#8199;&#847;&#8199;&#847;&#8199;&#847;&#8199;&#847;&#8199;&#847;&#8199;&#847;</div>
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" class="lw-canvas" bgcolor="{CANVAS}" style="width:100%;background:{CANVAS};">
  <tr><td class="lw-outer" align="center" style="padding:40px 16px;">
    <table role="presentation" width="{WIDTH}" cellpadding="0" cellspacing="0" border="0" class="lw-card" bgcolor="{CARD}" style="width:100%;max-width:{WIDTH}px;background:{CARD};border-radius:{RADIUS};">
{_header(slate, hero)}
      <tr><td class="lw-cell lw-pad" bgcolor="{CARD}" style="padding:36px 40px 40px;background:{CARD};">
        <p class="{kicker_class}" style="margin:0 0 14px;font-family:{MONO};font-size:11px;line-height:1.5;letter-spacing:2px;text-transform:uppercase;color:{kicker_color};">{_t(kicker)}</p>
        <h1 class="lw-fg lw-title" style="margin:0 0 20px;font-family:{DISPLAY};font-size:28px;line-height:1.2;font-weight:500;letter-spacing:-0.2px;color:{FG};">{_t(title)}</h1>
{content}
      </td></tr>
      <tr><td class="lw-cell lw-foot" bgcolor="{CARD}" style="padding:0 40px 32px;background:{CARD};border-radius:0 0 {RADIUS} {RADIUS};">
        <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0">
          <tr><td class="lw-rule" bgcolor="{LINE}" style="height:1px;line-height:1px;font-size:0;background:{LINE};">&nbsp;</td></tr>
          <tr><td class="lw-cell lw-muted" bgcolor="{CARD}" style="padding:20px 0 0;background:{CARD};font-family:{SANS};font-size:12px;line-height:1.6;color:{MUTED};">{why}</td></tr>
          <tr><td class="lw-cell lw-dim" bgcolor="{CARD}" style="padding:14px 0 0;background:{CARD};font-family:{MONO};font-size:10px;line-height:1.6;letter-spacing:1.5px;text-transform:uppercase;color:{DIM};">{_unlinked(signature)}</td></tr>
        </table>
      </td></tr>
    </table>
  </td></tr>
</table>
</body>
</html>"""
