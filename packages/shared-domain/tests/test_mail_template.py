# SPDX-License-Identifier: AGPL-3.0-or-later
"""The email shell (design/lightwake.pen, «Sección · Correos»): its colours are the web's tokens,
every value from outside is escaped, the only image is the static header shot, and every case of
`scripts/mail_preview.py` renders. No network, no database."""

from datetime import date
from pathlib import Path
import re

from lightwake_domain import mail_template as t
from lightwake_domain import mail_templates as m

ROOT = Path(__file__).resolve().parents[3]
CSS = (ROOT / "apps/web/src/styles/global.css").read_text()


def _block(selector: str) -> dict[str, str]:
    start = CSS.index(selector)
    body = CSS[CSS.index("{", start) + 1 : CSS.index("}", start)]
    return {k: v.lower() for k, v in re.findall(r"--([\w-]+):\s*(#[0-9a-fA-F]{6})", body)}


def test_colours_are_the_web_tokens():
    dark = _block(":root[data-theme='dark']")
    light = _block(":root[data-theme='light']")
    pairs = [
        (t.CARD, dark["bg"]),
        (t.PANEL, dark["surface"]),
        (t.LINE, dark["border"]),
        (t.FG, dark["fg"]),
        (t.MUTED, dark["fg-muted"]),
        (t.ACCENT, dark["accent"]),
        (t.WARN, dark["warn"]),
        (t.PRIMARY, dark["primary"]),
        (t.PRIMARY_INK, dark["primary-fg"]),
    ]
    assert [a for a, _ in pairs] == [b for _, b in pairs]
    pairs = [
        (t.L_CANVAS, light["surface-2"]),
        (t.L_CARD, light["surface"]),
        (t.L_PANEL, light["surface-2"]),
        (t.L_LINE, light["border"]),
        (t.L_FG, light["fg"]),
        (t.L_MUTED, light["fg-muted"]),
        (t.L_ACCENT, light["accent"]),
        (t.L_WARN, light["warn"]),
        (t.L_PRIMARY, light["primary"]),
        (t.L_PRIMARY_INK, light["primary-fg"]),
    ]
    assert [a for a, _ in pairs] == [b for _, b in pairs]


def _luminance(hex_: str) -> float:
    rgb = [int(hex_[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def _contrast(a: str, b: str) -> float:
    la, lb = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def test_small_text_meets_aa_on_both_themes():
    for fg in (t.DIM, t.MUTED, t.BODY, t.ACCENT, t.WARN):
        for bg in (t.CARD, t.PANEL):
            assert _contrast(fg, bg) >= 4.5, (fg, bg)
    for fg in (t.L_MUTED, t.L_BODY, t.L_ACCENT, t.L_WARN):
        assert _contrast(fg, t.L_CARD) >= 4.5, fg
        assert _contrast(fg, t.L_PANEL) >= 4.5, fg
    assert _contrast(t.PRIMARY_INK, t.PRIMARY) >= 4.5
    assert _contrast(t.L_PRIMARY_INK, t.L_PRIMARY) >= 4.5


def test_blocks_escape_and_refuse_odd_links():
    html = t.page(
        lang="es",
        preheader="<p>",
        slate="<s>",
        kicker="<k>",
        title='"><script>',
        blocks=[
            t.paragraph("<b>x</b>"),
            t.quote("a & b"),
            t.rows([("<k>", "<v>")]),
            t.button("go", "javascript:alert(1)"),
        ],
        reason="<r>",
        signature="<sig>",
    )
    assert "<script>" not in html and "<b>x</b>" not in html and "<v>" not in html
    assert "a &amp; b" in html and 'href=""' in html and "javascript:" not in html


def test_the_only_image_is_the_static_shot():
    door = m.render_magic_link(
        lang="es", url="https://lw.example/v?t=1", minutes=5, origin="https://lw.example"
    )
    srcs = re.findall(r'<img[^>]+src="([^"]*)"', door.html)
    assert srcs == ["https://lw.example/correo/plano-1200.jpg"]
    assert (ROOT / "apps/web/public" / t.HERO_PATH.lstrip("/")).is_file()
    note = m.render_notification(
        "mention",
        {"label": "1.2", "excerpt": "x"},
        lang="es",
        origin="https://lw.example",
        project_slug="p",
        project_title="P",
    )
    assert "<img" not in note.html
    # without an origin there is no image at all, never a relative URL
    assert "<img" not in m.render_magic_link(lang="es", url="https://x/v", minutes=5).html


def test_every_preview_case_renders_in_both_languages():
    import importlib.util

    spec = importlib.util.spec_from_file_location("mail_preview", ROOT / "scripts/mail_preview.py")
    assert spec and spec.loader
    preview = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(preview)
    cases = preview.cases("https://lw.example")
    assert len(cases) == 16
    for name, r in cases.items():
        lang = name.split("-", 1)[0]
        assert f'<html lang="{lang}">' in r.html, name
        assert r.subject and r.text.strip() and "LIGHTWAKE" in r.html, name
        assert "{" not in r.subject and "{" not in r.text, name


def test_sign_in_mail_says_its_lifetime_and_carries_the_link():
    r = m.render_magic_link(
        lang="en",
        url="https://lw.example/v?token=a&b=1",
        minutes=5,
        origin="https://lw.example",
        today=date(2026, 12, 6),
    )
    assert r.subject == "Your link to sign in to Lightwake"
    assert "https://lw.example/v?token=a&b=1" in r.text and "5 minutes" in r.text
    assert "https://lw.example/v?token=a&amp;b=1" in r.html and "6 Dec" in r.html
