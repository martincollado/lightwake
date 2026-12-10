# SPDX-License-Identifier: AGPL-3.0-or-later
"""OpenTimelineIO JSON (https://opentimelineio.readthedocs.io, Apache-2.0) from a Resolve manifest.

Written by hand instead of depending on `opentimelineio`: it is a native-wheel dependency for a
dozen record types, and the on-disk format is a small documented schema (`Timeline.1`, `Stack.1`,
`Track.1`, `Clip.2`, `Gap.1`, `Marker.2`, `ExternalReference.1`, `MissingReference.1`,
`RationalTime.1`, `TimeRange.1`). Pure and sync; input is the `lightwake-resolve-package/1`
manifest, which already holds the animatic (shots), the placed voice takes, the music segments, the
sound cues and the markers, so voice placement is never recomputed here.

Times are seconds until this module (ADR-016). Frames appear only here: every boundary is rounded
on its own (half up) to the project frame rate and a clip's duration is the difference of its
boundaries, so rounding never drifts along a track. A track cannot hold overlapping items, so
overlaps (punch-ins over their parent take, overlapping music) go to extra tracks.
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction
import math
from typing import Any
from urllib.parse import quote

# Resolve marker colours that OTIO has no name for.
_MARKER_COLOR = {
    "red": "RED",
    "pink": "PINK",
    "orange": "ORANGE",
    "yellow": "YELLOW",
    "green": "GREEN",
    "cyan": "CYAN",
    "blue": "BLUE",
    "purple": "PURPLE",
    "magenta": "MAGENTA",
    "black": "BLACK",
    "white": "WHITE",
    "fuchsia": "MAGENTA",
    "rose": "PINK",
    "lavender": "PURPLE",
    "sky": "CYAN",
    "mint": "GREEN",
    "lemon": "YELLOW",
    "sand": "ORANGE",
    "cocoa": "ORANGE",
    "cream": "WHITE",
}


def to_frames(seconds: Decimal | Fraction | int | float, rate: Fraction) -> int:
    """Seconds to a whole frame count at `rate` (frames per second), exact, half rounded up."""
    exact = Fraction(Decimal(str(seconds)) if isinstance(seconds, float) else seconds) * rate
    return math.floor(exact + Fraction(1, 2))


def _rt(frames: int, rate: Fraction) -> dict[str, Any]:
    return {"OTIO_SCHEMA": "RationalTime.1", "rate": float(rate), "value": float(frames)}


def _range(start: int, duration: int, rate: Fraction) -> dict[str, Any]:
    return {
        "OTIO_SCHEMA": "TimeRange.1",
        "duration": _rt(duration, rate),
        "start_time": _rt(start, rate),
    }


def _item(schema: str, name: str, source_range: dict[str, Any] | None, **extra: Any) -> dict:
    return {
        "OTIO_SCHEMA": schema,
        "metadata": extra.pop("metadata", {}),
        "name": name,
        "source_range": source_range,
        "effects": [],
        "markers": extra.pop("markers", []),
        "enabled": True,
        **extra,
    }


def _reference(asset: Mapping[str, Any] | None, fallback: str) -> dict[str, Any]:
    """Media by name: relative `media/<name>` for uploaded assets (relink by name in the editor),
    a `file://` URL for files that live on the Mac. The instance URL stays in the metadata."""
    if asset is None:
        return {
            "OTIO_SCHEMA": "MissingReference.1",
            "metadata": {},
            "name": fallback,
            "available_range": None,
            "available_image_bounds": None,
        }
    name = str(asset.get("name") or fallback)
    local = asset.get("local_path")
    if local:
        target = "file://" + quote(str(local)) if str(local).startswith("/") else str(local)
    else:
        target = f"media/{name}"
    meta = {"lightwake": {"asset_url": asset["url"]}} if asset.get("url") else {}
    return {
        "OTIO_SCHEMA": "ExternalReference.1",
        "metadata": meta,
        "name": name,
        "available_range": None,
        "available_image_bounds": None,
        "target_url": target,
    }


def _clip(name: str, source: dict[str, Any], asset: Mapping[str, Any] | None, meta: dict) -> dict:
    return _item(
        "Clip.2",
        name,
        source,
        metadata={"lightwake": meta},
        media_references={"DEFAULT_MEDIA": _reference(asset, name)},
        active_media_reference_key="DEFAULT_MEDIA",
    )


@dataclass(frozen=True)
class _Placed:
    start: int  # frames on the timeline
    end: int
    build: Callable[[int], dict[str, Any]]  # duration in frames -> the clip


def _tracks(name: str, kind: str, placed: list[_Placed], rate: Fraction) -> list[dict[str, Any]]:
    """Lays items out on as many tracks as needed so none overlaps, with `Gap.1` for the holes."""
    lanes: list[list[_Placed]] = []
    for p in sorted((p for p in placed if p.end > p.start), key=lambda p: (p.start, p.end)):
        lane = next((ln for ln in lanes if ln[-1].end <= p.start), None)
        if lane is None:
            lanes.append(lane := [])
        lane.append(p)
    out = []
    for i, lane in enumerate(lanes or [[]]):
        children: list[dict[str, Any]] = []
        cursor = 0
        for p in lane:
            if p.start > cursor:
                children.append(_item("Gap.1", "", _range(0, p.start - cursor, rate)))
            children.append(p.build(p.end - p.start))
            cursor = p.end
        out.append(
            _item(
                "Track.1",
                name if i == 0 else f"{name} {i + 1}",
                None,
                children=children,
                kind=kind,
            )
        )
    return out


def to_otio(manifest: Mapping[str, Any]) -> dict[str, Any]:
    """The timeline JSON of a manifest: video track(s) with the animatic, then audio tracks for
    voice, music and sound cues (each only when it has clips), markers on the first video track."""
    rate = Fraction(Decimal(str(manifest["fps"])))
    f = lambda s: to_frames(s, rate)  # noqa: E731

    def source_of(src_s: Any, dur: int) -> dict[str, Any]:
        return _range(f(src_s), dur, rate)

    shots = [
        _Placed(
            f(s["start_s"]),
            f(s["end_s"]),
            lambda d, s=s: _clip(
                s["code"],
                _range(0, d, rate),
                s.get("frame"),
                {"kind": "shot", "code": s["code"], "start_s": s["start_s"], "end_s": s["end_s"]},
            ),
        )
        for s in manifest.get("shots", [])
    ]
    stock = [
        _Placed(
            f(u["start_s"]),
            f(u["end_s"]),
            lambda d, u=u: _clip(
                f"{u['shot_code']} stock",
                source_of(u["source_start_s"], d),
                u.get("asset"),
                {"kind": "stock", "shot_code": u["shot_code"]},
            ),
        )
        for u in manifest.get("stock_uses", [])
    ]

    voice: list[_Placed] = []
    for block in manifest.get("voice_blocks", []):
        for c in block.get("clips", []):
            # a punch-in plays its range; a whole take its voice window plus a handle
            # (`voice_cues.voice_source_window`); an older manifest plays the whole file
            if c.get("trim_in_s") is not None and c.get("trim_out_s") is not None:
                src_in = Decimal(str(c["trim_in_s"]))
                length = Decimal(str(c["trim_out_s"])) - src_in
            elif c.get("src_in_s") is not None and c.get("src_length_s") is not None:
                src_in = Decimal(str(c["src_in_s"]))
                length = Decimal(str(c["src_length_s"]))
            else:
                src_in = Decimal(0)
                length = Decimal(str(c["duration_s"]))
            begin = Decimal(str(c["file_start_s"])) + src_in
            label = c.get("cue") or block["code"]
            voice.append(
                _Placed(
                    f(begin),
                    f(begin + length),
                    lambda d, c=c, src_in=src_in, label=label, block=block: _clip(
                        f"{label} take {c['take_number']}",
                        source_of(src_in, d),
                        c.get("asset"),
                        {
                            "kind": "voice",
                            "block": block["code"],
                            "cue": c.get("cue"),
                            "take_number": c["take_number"],
                            "placement": c.get("placement"),
                            "punch_of": c.get("punch_of"),
                            "needs_review": c.get("needs_review", False),
                        },
                    ),
                )
            )

    music = []
    for m in manifest.get("music_segments", []):
        begin = Decimal(str(m["start_s"]))
        end = begin + Decimal(str(m["source_end_s"])) - Decimal(str(m["source_start_s"]))
        music.append(
            _Placed(
                f(begin),
                f(end),
                lambda d, m=m: _clip(
                    (m.get("asset") or {}).get("name", "music"),
                    source_of(m["source_start_s"], d),
                    m.get("asset"),
                    {
                        "kind": "music",
                        "gain_db": m["gain_db"],
                        "fade_in_s": m["fade_in_s"],
                        "fade_out_s": m["fade_out_s"],
                    },
                ),
            )
        )

    cues = [
        _Placed(
            f(c["start_s"]),
            f(c["end_s"]),
            lambda d, c=c: _clip(
                f"{c['code']} {c['name']}".strip(),
                _range(0, d, rate),
                c.get("asset"),
                {"kind": "cue", "code": c["code"], "cue_kind": c["kind"]},
            ),
        )
        for c in manifest.get("cues", [])
    ]

    video = _tracks("Animatic", "Video", shots, rate)
    if stock:
        video += _tracks("Stock", "Video", stock, rate)
    marks = [
        {
            "OTIO_SCHEMA": "Marker.2",
            "metadata": {"lightwake": {"color": m["color"], "highlighted": m.get("highlighted")}},
            "name": m["name"],
            "color": _MARKER_COLOR.get(str(m["color"]).lower(), "RED"),
            "marked_range": _range(f(m["time_s"]), 0, rate),
            "comment": m.get("note") or "",
        }
        for m in manifest.get("markers", [])
    ]
    video[0]["markers"] = marks
    audio = []
    for name, items in (("Voice", voice), ("Music", music), ("Sound cues", cues)):
        if items:
            audio += _tracks(name, "Audio", items, rate)
    stack = _item("Stack.1", "tracks", None, children=[*video, *audio])
    return {
        "OTIO_SCHEMA": "Timeline.1",
        "metadata": {
            "lightwake": {
                "project": manifest.get("project"),
                "source": manifest.get("format"),
                "fps": manifest["fps"],
            }
        },
        "name": manifest.get("project_name") or manifest.get("project") or "",
        "global_start_time": None,
        "tracks": stack,
    }
