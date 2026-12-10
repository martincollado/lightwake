# SPDX-License-Identifier: AGPL-3.0-or-later
"""The frame style of a project (E101): the preset's text, a custom text, the default of a project
that did not pick one, and that the style goes after a prompt exactly once. Pure: no database."""

import pytest

from lightwake_domain import frame_styles
from lightwake_domain.enums import FrameStylePreset


@pytest.mark.parametrize("preset", [p for p in FrameStylePreset if p != FrameStylePreset.CUSTOM])
def test_every_preset_has_an_english_text_of_its_own(preset):
    text = frame_styles.style_text(preset.value, "ignored for a preset")
    assert text == frame_styles.FRAGMENTS[preset] and text.isascii() and len(text) > 60
    assert "ignored" not in text


def test_the_presets_say_different_things():
    texts = list(frame_styles.FRAGMENTS.values())
    assert len(set(texts)) == len(texts) == 5


def test_custom_uses_the_project_text_as_written():
    assert frame_styles.style_text("custom", "  soft 35mm look \n") == "soft 35mm look"
    assert frame_styles.style_text("custom", "   ") == ""


def test_without_a_preset_a_written_style_is_custom_and_an_empty_one_cinematic():
    assert frame_styles.initial_preset("soft 35mm look") is FrameStylePreset.CUSTOM
    assert frame_styles.initial_preset(" \n") is FrameStylePreset.CINEMATIC
    assert frame_styles.initial_preset(None) is FrameStylePreset.CINEMATIC
    assert frame_styles.style_text(None, "soft") == "soft"
    assert frame_styles.style_text(None, "") == frame_styles.FRAGMENTS[FrameStylePreset.CINEMATIC]
    assert frame_styles.style_text("oil", "") == frame_styles.FRAGMENTS[FrameStylePreset.CINEMATIC]


def test_the_style_goes_after_the_prompt_once():
    style = frame_styles.FRAGMENTS[FrameStylePreset.COMIC]
    once = frame_styles.with_style("a lighthouse at dusk", style)
    assert once == f"a lighthouse at dusk\n\n{style}"
    assert frame_styles.with_style(once, style) == once  # already there: unchanged
    assert frame_styles.with_style("a lighthouse", "") == "a lighthouse"
    assert frame_styles.with_style("", style) == style
