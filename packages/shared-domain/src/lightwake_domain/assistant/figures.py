# SPDX-License-Identifier: AGPL-3.0-or-later
"""Figures the read tools hand to the model, computed here and never by the model (ADR-025 §3).

A model that is given `start_s` and `end_s` will subtract them in prose, add a part's shots up and
guess the gap between two voice blocks, and it gets some of them wrong. So every duration, total,
gap, overlap and coverage a specialist may quote is computed in this module from the same rows the
timeline uses, as `Decimal` seconds, and reaches the model already formatted one way:

- `<name>_s`: the number of seconds (an int when whole, else at most three decimals);
- `<name>`: the same figure as text for the user, `26 s`, `26.5 s` or `65 s (1:05)`.

Everything here is pure and synchronous. A missing time gives `None`, never zero: «sin tiempo».
"""

from collections.abc import Iterable, Mapping, Sequence
from decimal import Decimal
from typing import Any, Final

_MS: Final = Decimal("0.001")
_ZERO: Final = Decimal(0)
_MINUTE: Final = Decimal(60)
Interval = tuple[Decimal, Decimal]


def to_dec(value: Any) -> Decimal | None:
    """A stored time (Decimal, float or int, as the export carries it) as exact milliseconds."""
    if value is None or isinstance(value, bool):
        return None
    try:
        return Decimal(str(value)).quantize(_MS)
    except ArithmeticError:
        return None


def num(value: Decimal | None) -> int | float | None:
    """JSON number for a figure: an int when whole, else a float of at most three decimals."""
    if value is None:
        return None
    q = value.quantize(_MS)
    return int(q) if q == q.to_integral_value() else float(q)


def text(value: Decimal | None) -> str | None:
    """`26 s`, `26.5 s`; from a minute on also `m:ss` (`65 s (1:05)`). No locale: units only."""
    if value is None:
        return None
    q = value.quantize(_MS)
    plain = format(q.normalize(), "f") if q != q.to_integral_value() else str(int(q))
    out = f"{plain} s"
    if abs(q) >= _MINUTE:
        whole = int(abs(q).to_integral_value(rounding="ROUND_HALF_UP"))
        out += f" ({'-' if q < 0 else ''}{whole // 60}:{whole % 60:02d})"
    return out


def fields(name: str, value: Decimal | None) -> dict[str, Any]:
    """`{name_s: 26, name: "26 s"}`, the pair every figure travels as."""
    return {f"{name}_s": num(value), name: text(value)}


def duration(start: Any, end: Any) -> Decimal | None:
    """`end - start`, only when both are known and the span is not backwards."""
    a, b = to_dec(start), to_dec(end)
    if a is None or b is None or b < a:
        return None
    return b - a


def total(values: Iterable[Decimal | None]) -> Decimal:
    return sum((v for v in values if v is not None), _ZERO)


# ── Shots ───────────────────────────────────────────────────────────────────


def shot_duration(shot: Mapping[str, Any]) -> Decimal | None:
    return duration(shot.get("start_s"), shot.get("end_s"))


def shots_summary(shots: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Totals over a set of shots: how many, how many have a time, and their summed duration."""
    durations = [shot_duration(s) for s in shots]
    timed = [d for d in durations if d is not None]
    return {
        "shots": len(shots),
        "timed": len(timed),
        "untimed": len(shots) - len(timed),
        **fields("total", total(timed)),
    }


def part_of(shot: Mapping[str, Any]) -> str:
    return str(shot["code"]).split(".")[0]


# ── Project and parts ───────────────────────────────────────────────────────


def project_timing(
    project: Mapping[str, Any], shots: Sequence[Mapping[str, Any]]
) -> dict[str, Any]:
    """The target length against the content: the stored content end, where the last shot ends
    and the sum of the shots, with the difference to the target worked out."""
    target = to_dec(project.get("target_duration_s"))
    content = to_dec(project.get("content_end_s"))
    ends = [e for s in shots if (e := to_dec(s.get("end_s"))) is not None]
    last_end = max(ends, default=None)
    reference = content if content is not None else last_end
    out: dict[str, Any] = {
        **fields("target", target),
        **fields("content_end", content),
        **fields("last_shot_end", last_end),
        **fields("shots_total", total(_durations(shots))),
    }
    if target is not None and reference is not None:
        diff = reference - target
        out.update(fields("difference_to_target", diff))
        out["against_target"] = "over" if diff > 0 else "under" if diff < 0 else "on_target"
    else:
        out.update(fields("difference_to_target", None))
        out["against_target"] = None
    return out


def _durations(shots: Sequence[Mapping[str, Any]]) -> list[Decimal | None]:
    return [shot_duration(s) for s in shots]


def part_rows(
    parts: Sequence[Mapping[str, Any]],
    shots: Sequence[Mapping[str, Any]],
    *,
    end_of_project: Decimal | None,
) -> list[dict[str, Any]]:
    """Per part: the shots it has, where its shots start and end, the span between them, the sum
    of their durations, and the length the part's own start gives it (up to the next part, or the
    end of the project for the last one)."""
    by_part: dict[str, list[Mapping[str, Any]]] = {}
    for s in shots:
        by_part.setdefault(part_of(s), []).append(s)
    ordered = sorted(parts, key=lambda p: p["order"])
    rows: list[dict[str, Any]] = []
    for i, p in enumerate(ordered):
        mine = by_part.get(str(p["order"]), [])
        starts = [v for s in mine if (v := to_dec(s.get("start_s"))) is not None]
        ends = [v for s in mine if (v := to_dec(s.get("end_s"))) is not None]
        first, last = min(starts, default=None), max(ends, default=None)
        start = to_dec(p.get("start_s"))
        nxt = to_dec(ordered[i + 1].get("start_s")) if i + 1 < len(ordered) else end_of_project
        summary = shots_summary(mine)
        rows.append(
            {
                "order": p["order"],
                "name": p["name"],
                "subtitle": p["subtitle"],
                "start_s": num(start),
                "shots": len(mine),
                "timed_shots": summary["timed"],
                "untimed_shots": summary["untimed"],
                **fields("first_shot_start", first),
                **fields("last_shot_end", last),
                **fields("span", duration(first, last)),
                **fields("shots_total", to_dec(summary["total_s"])),
                **fields("planned_length", duration(start, nxt)),
            }
        )
    return rows


# ── Voice ───────────────────────────────────────────────────────────────────


def gaps_between(windows: Mapping[str, Interval]) -> dict[str, dict[str, Any]]:
    """For each window, in time order, what lies between it and the one before: a gap (silence),
    an overlap, or neither (they touch). The first has no previous."""
    out: dict[str, dict[str, Any]] = {}
    prev_code: str | None = None
    prev_end: Decimal | None = None
    for code, (start, end) in sorted(windows.items(), key=lambda kv: (kv[1][0], kv[1][1], kv[0])):
        row: dict[str, Any] = {"previous": prev_code, "relation": None}
        if prev_end is not None:
            delta = start - prev_end
            row["relation"] = "gap" if delta > 0 else "overlap" if delta < 0 else "touching"
            row.update(fields("gap_before", delta if delta > 0 else None))
            row.update(fields("overlap_before", -delta if delta < 0 else None))
        out[code] = row
        prev_code, prev_end = code, max(end, prev_end) if prev_end is not None else end
    return out


def voice_summary(windows: Mapping[str, Interval], blocks: int) -> dict[str, Any]:
    """Over every block with a window (not just the page shown): the spoken time and the
    silences and overlaps between consecutive blocks."""
    gaps = gaps_between(windows)
    gap_total = total(
        to_dec(g.get("gap_before_s")) for g in gaps.values() if g["relation"] == "gap"
    )
    return {
        "blocks": blocks,
        "with_window": len(windows),
        "without_window": blocks - len(windows),
        **fields("voice_total", total(e - s for s, e in windows.values())),
        "gaps": sum(1 for g in gaps.values() if g["relation"] == "gap"),
        **fields("gaps_total", gap_total),
        "overlaps": sum(1 for g in gaps.values() if g["relation"] == "overlap"),
    }


# ── Music and cues ──────────────────────────────────────────────────────────


def union(intervals: Iterable[Interval]) -> list[Interval]:
    """The intervals merged: no two overlap or touch."""
    merged: list[Interval] = []
    for start, end in sorted(i for i in intervals if i[1] > i[0]):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def uncovered(covered: Sequence[Interval], span: Interval) -> list[Interval]:
    """The parts of `span` that `covered` (merged, sorted) leaves out."""
    out: list[Interval] = []
    cursor = span[0]
    for start, end in covered:
        if end <= cursor:
            continue
        if start >= span[1]:
            break
        if start > cursor:
            out.append((cursor, start))
        cursor = max(cursor, end)
    if cursor < span[1]:
        out.append((cursor, span[1]))
    return out


def coverage(intervals: Iterable[Interval], length: Decimal | None, *, max_gaps: int = 10) -> dict:
    """How much of `0..length` the intervals cover, in seconds and per cent, and where they do
    not (at most `max_gaps`, the longest kept in time order)."""
    merged = union(intervals)
    if length is None or length <= 0:
        return {
            **fields("covered", total(e - s for s, e in merged)),
            **fields("uncovered", None),
            "coverage_percent": None,
            "gaps": [],
        }
    clipped = [(max(s, _ZERO), min(e, length)) for s, e in merged]
    clipped = [(s, e) for s, e in clipped if e > s]
    covered = total(e - s for s, e in clipped)
    holes = uncovered(clipped, (_ZERO, length))
    percent = (covered * 100 / length).quantize(Decimal("0.1"))
    return {
        **fields("covered", covered),
        **fields("uncovered", length - covered),
        "coverage_percent": float(percent),
        "gaps": [
            {"start_s": num(s), "end_s": num(e), **fields("duration", e - s)}
            for s, e in holes[:max_gaps]
        ],
        "gaps_total": len(holes),
    }
