# SPDX-License-Identifier: AGPL-3.0-or-later
"""FakeResolve models the placement rules measured on a real Resolve (see `resolve_scenario`)."""

import pytest

from lightwake_local import plan as pl
from lightwake_local.resolve import FakeResolve
from lightwake_local.runner import placement_warnings

from . import resolve_scenario


def test_fake_places_clips_like_the_real_api():
    fake = FakeResolve(clip_fps={"/c30": 30.0})
    placed = resolve_scenario.run(fake, "p", "/c25", "/c30", "/tone")
    assert [(p.record_frame, p.duration_frames) for p in placed] == resolve_scenario.EXPECTED
    assert fake.add_marker(10, "Blue", "a", "", 1) == 10
    assert fake.add_marker(10, "Red", "b", "", 1) == 11


def test_fake_converts_audio_files_at_their_own_rate_too():
    # a WAV imported at 25 fps in a 30 fps timeline: 180 timeline frames are 150 WAV frames
    fake = FakeResolve(clip_fps={"/tone": 25.0})
    fake.create_timeline("t", 30.0)
    (p,) = fake.append([resolve_scenario.item("/tone", 1, 0, 180, media_type=2)])
    assert p.duration_frames == 180


def test_fake_drops_a_clip_inside_another_and_unique_names():
    fake = FakeResolve()
    fake.create_timeline("t", 25.0)
    fake.append([resolve_scenario.item("/a", 1, 0, 100, media_type=2)])
    with pytest.raises(RuntimeError, match="AppendToTimeline failed"):
        fake.append([resolve_scenario.item("/b", 1, 20, 30, media_type=2)])
    fake.create_timeline("t", 25.0)
    assert fake.timeline_name == "t (2)"


def test_placement_warnings_name_the_clips_that_moved():
    items = [resolve_scenario.item("/x/a.mov", 1, 10, 50)]
    got = [type("P", (), {"record_frame": 12, "duration_frames": 48})()]
    (w,) = placement_warnings(items, got)
    assert "a.mov" in w and "48" in w
    assert (
        placement_warnings(items, [type("P", (), {"record_frame": 10, "duration_frames": 50})()])
        == []
    )
    assert pl.end_frame(0, 5) == 5
