# SPDX-License-Identifier: AGPL-3.0-or-later
"""How a project's frames look (E101): five presets and a custom text.

A project stores the preset KEY (`projects.frame_style_preset`); the text each preset adds to the
prompt lives here, so it can be tuned without a migration. `custom` uses the project's own
`frame_style` text as written. The style goes AFTER the shot's own prompt (shot first, look
second), in English because the image models follow it better. The sample of every preset in the
web (`apps/web/public/frame-styles/<key>.webp`) was made with this exact text and one invented
scene, so what the card shows is what the preset gives.

Pure functions: no database, no I/O.
"""

from __future__ import annotations

from typing import Final

from lightwake_domain.enums import FrameStylePreset

DEFAULT: Final = FrameStylePreset.CINEMATIC

FRAGMENTS: Final[dict[FrameStylePreset, str]] = {
    FrameStylePreset.CINEMATIC: (
        "Cinematic film still, motivated naturalistic light, shallow depth of field, subtle film "
        "grain, restrained colour grade, composed like a frame from a feature film."
    ),
    FrameStylePreset.WIREFRAME: (
        "Storyboard wireframe: clean black line art on white, simple geometric figures and "
        "blocking, light perspective guide lines, arrows for camera and subject movement, no "
        "shading, no colour, no text."
    ),
    FrameStylePreset.COMIC: (
        "Graphic novel panel: bold confident ink outlines, flat cel colours with hard-edged "
        "shadows, dynamic composition, light halftone texture, no speech bubbles, no lettering."
    ),
    FrameStylePreset.CHARCOAL: (
        "Charcoal storyboard sketch on textured paper: loose expressive strokes, smudged tonal "
        "values, strong light and shadow, monochrome, visible paper grain, no text."
    ),
    FrameStylePreset.WATERCOLOR: (
        "Watercolour illustration: soft washes and bleeding edges, light pencil underdrawing, "
        "muted harmonious palette, the white of the paper left in the highlights."
    ),
}


def initial_preset(frame_style: str | None) -> FrameStylePreset:
    """The preset of a project that did not pick one: its own text when it wrote one (so nothing
    it had changes), the house look otherwise. Matches the backfill of migration 0062."""
    return FrameStylePreset.CUSTOM if (frame_style or "").strip() else DEFAULT


def style_text(preset: str | None, frame_style: str | None) -> str:
    """The text the style adds to every frame prompt. Empty for a custom style with no text."""
    try:
        key = FrameStylePreset(preset) if preset else initial_preset(frame_style)
    except ValueError:
        key = initial_preset(frame_style)
    if key is FrameStylePreset.CUSTOM:
        return (frame_style or "").strip()
    return FRAGMENTS[key]


def with_style(prompt: str, style: str) -> str:
    """`prompt` with the style after it, once. A prompt that already carries the style (the web
    previews the whole prompt, a batch composes it here) is returned unchanged."""
    prompt, style = (prompt or "").strip(), (style or "").strip()
    if not style or style in prompt:
        return prompt
    return "\n\n".join(part for part in (prompt, style) if part)
