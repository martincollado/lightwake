# SPDX-License-Identifier: AGPL-3.0-or-later
"""One sequence of adapter calls with the placements Resolve Studio 21.2 gave (measured), run
against the real adapter in `test_real_resolve.py` and against `FakeResolve` in
`test_fake_resolve.py`, so the fake cannot drift from the real API."""

from typing import Any

from lightwake_local import plan as pl
from lightwake_local.resolve import Placed


def item(path: str, track: int, rec: int, frames: int, *, media_type: int | None = None) -> dict:
    return pl.AppendItem(path, media_type, track, rec, 0, pl.end_frame(0, frames), frames).as_dict()


EXPECTED = [
    (0, 50),  # endFrame is exclusive: 50 frames asked, 50 placed
    (50, 62),  # a 30 fps clip: 62 timeline frames asked, 75 source frames, 62 placed
    (112, 38),  # overlaps the previous clip: starts where it ends, the head is gone
    (150, 30),  # same again
    (0, 75),  # audio-only WAV on A2
]


def run(resolve: Any, name: str, clip25: str, clip30: str, tone: str) -> list[Placed]:
    resolve.ensure_project(name)
    resolve.create_folders(["Takes"])
    resolve.import_media([clip25, clip30], "Takes")
    resolve.import_media([tone])
    resolve.create_timeline("t", 25.0)
    resolve.name_tracks({"1": "V1"}, {"1": "A1", "2": "A2"})
    return resolve.append(
        [
            item(clip25, 1, 0, 50),
            item(clip30, 1, 50, 62),
            item(clip25, 1, 100, 50),
            item(clip25, 1, 130, 50),
            item(tone, 2, 0, 75, media_type=2),
        ]
    )
