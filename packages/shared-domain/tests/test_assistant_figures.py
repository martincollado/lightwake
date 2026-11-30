# SPDX-License-Identifier: AGPL-3.0-or-later
"""ADR-025 §3: the figures a read tool returns are computed in code, so the model never sums.

Pure tests of `assistant.figures`, then the tools against a real PostgreSQL: each aggregate is
checked against an independent sum made here from the same export. No model is called."""

from decimal import Decimal
import json

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker

from lightwake_domain import exchange
from lightwake_domain.assistant import figures, service, tools
from lightwake_domain.assistant.model import ModelReply
from lightwake_domain.assistant.profiles import COMMON_RULES, SPECIALISTS
from lightwake_domain.schemas import ShotIn
from lightwake_domain.services import projects

from .test_assistant_chat import final, make_runner, run
from .test_assistant_service import Scripted

D = Decimal


@pytest.fixture
def factory(engines):
    return async_sessionmaker(engines[1], expire_on_commit=False)


@pytest.fixture
async def project(scope, owner, example_v0):
    async with scope(owner) as s:
        return (await exchange.import_v0(s, owner, example_v0)).slug


def body(res):
    return json.loads(res.text.split("\n", 1)[1].rsplit("\n", 1)[0])


# ── pure ────────────────────────────────────────────────────────────────────


def test_formatting_is_one_way():
    assert figures.text(D("26")) == "26 s" and figures.text(D("26.5")) == "26.5 s"
    assert figures.text(D("65")) == "65 s (1:05)" and figures.text(D("0.25")) == "0.25 s"
    assert figures.text(None) is None and figures.num(None) is None
    assert figures.num(D("26.000")) == 26 and figures.num(D("26.5")) == 26.5
    assert figures.fields("duration", D("12")) == {"duration_s": 12, "duration": "12 s"}


def test_durations_never_invent_a_time():
    assert figures.duration(10, 12.5) == D("2.5")
    assert figures.duration(None, 5) is None and figures.duration(9, 5) is None
    assert figures.shots_summary([{"code": "1.1", "start_s": 0, "end_s": 12}, {"code": "1.2"}]) == {
        "shots": 2,
        "timed": 1,
        "untimed": 1,
        "total_s": 12,
        "total": "12 s",
    }


def test_gaps_and_overlaps_between_consecutive_windows():
    w = {"V1": (D(0), D(10)), "V2": (D(12), D("15.5")), "V3": (D(15), D(20)), "V4": (D(20), D(25))}
    g = figures.gaps_between(w)
    assert g["V1"]["relation"] is None and g["V1"]["previous"] is None
    assert (g["V2"]["relation"], g["V2"]["gap_before_s"], g["V2"]["gap_before"]) == (
        "gap",
        2,
        "2 s",
    )
    assert (g["V3"]["relation"], g["V3"]["overlap_before_s"]) == ("overlap", 0.5)
    assert g["V3"]["gap_before_s"] is None
    assert g["V4"]["relation"] == "touching"
    s = figures.voice_summary(w, 5)
    assert (s["with_window"], s["without_window"], s["gaps"], s["overlaps"]) == (4, 1, 1, 1)
    assert s["gaps_total_s"] == 2 and s["voice_total_s"] == 10 + 3.5 + 5 + 5


def test_coverage_counts_what_is_covered_once():
    cov = figures.coverage([(D(0), D(30)), (D(20), D(40)), (D(60), D(200))], D(100))
    assert cov["covered_s"] == 80 and cov["uncovered_s"] == 20 and cov["coverage_percent"] == 80.0
    assert [(g["start_s"], g["end_s"], g["duration"]) for g in cov["gaps"]] == [(40, 60, "20 s")]
    assert figures.coverage([], None)["coverage_percent"] is None


# ── the tools ───────────────────────────────────────────────────────────────


async def test_list_shots_has_a_duration_per_shot_and_the_total_of_the_filter(
    factory, scope, owner, project
):
    async with scope(owner) as s:
        doc = await exchange.export_project(s, owner, project)
    runner, _ = make_runner(factory, owner, project)
    data = body(await runner("list_shots", {"limit": 2}))  # a page of 2, totals over all
    all_total = sum(D(str(x["end_s"])) - D(str(x["start_s"])) for x in doc["shots"])
    assert data["filter_totals"]["shots"] == len(doc["shots"]) > data["returned"]
    assert data["filter_totals"]["total_s"] == figures.num(all_total)
    first = doc["shots"][0]
    assert data["items"][0]["duration_s"] == first["end_s"] - first["start_s"]
    part1 = [x for x in doc["shots"] if x["code"].startswith("1.")]
    only = body(await runner("list_shots", {"part": 1}))
    assert only["filter_totals"]["total_s"] == figures.num(
        sum(D(str(x["end_s"])) - D(str(x["start_s"])) for x in part1)
    )
    one = body(await runner("get_shot", {"code": "1.1"}))["item"]
    assert one["duration_s"] == first["end_s"] - first["start_s"]


async def test_list_parts_gives_span_total_and_target_against_content(
    factory, scope, owner, project
):
    async with scope(owner) as s:
        doc = await exchange.export_project(s, owner, project)
    runner, _ = make_runner(factory, owner, project)
    data = body(await runner("list_parts", {}))
    for row, part in zip(data["items"], doc["parts"], strict=True):
        mine = [x for x in doc["shots"] if x["code"].split(".")[0] == str(part["order"])]
        assert row["shots"] == len(mine)
        assert row["first_shot_start_s"] == min(x["start_s"] for x in mine)
        assert row["last_shot_end_s"] == max(x["end_s"] for x in mine)
        assert row["span_s"] == row["last_shot_end_s"] - row["first_shot_start_s"]
        assert row["shots_total_s"] == figures.num(
            sum(D(str(x["end_s"])) - D(str(x["start_s"])) for x in mine)
        )
        assert row["span"].endswith(" s") or row["span"].endswith(")")
    # planned length: up to the next part, and the last part up to the end of the project
    assert data["items"][0]["planned_length_s"] == data["items"][1]["start_s"]
    timing = data["project_timing"]
    assert timing["target_s"] == doc["project"]["target_duration_s"]
    assert timing["last_shot_end_s"] == max(x["end_s"] for x in doc["shots"])
    ref = doc["project"]["content_end_s"] or timing["last_shot_end_s"]
    diff = ref - timing["target_s"]
    assert timing["difference_to_target_s"] == diff
    assert timing["against_target"] == (
        "over" if diff > 0 else "under" if diff < 0 else "on_target"
    )


async def test_list_voice_blocks_places_each_block_and_computes_the_gaps(
    factory, scope, owner, project
):
    async with scope(owner) as s:  # a second block on a later shot leaves a silence after V1
        await projects.upsert_voice_blocks(s, owner, project, [_vb("V2", "Segunda.")])
        await projects.upsert_shots(
            s, owner, project, [ShotIn(code="2.1", spoken=True, voice_block="V2")]
        )
        doc = await exchange.export_project(s, owner, project)
    holes: dict[str, tuple[D, D]] = {}
    for b in doc["voice_blocks"]:
        mine = [x for x in doc["shots"] if x["voice_block"] == b["code"]]
        holes[b["code"]] = (
            min(D(str(x["start_s"])) for x in mine),
            max(D(str(x["end_s"])) for x in mine),
        )
    runner, _ = make_runner(factory, owner, project)
    data = body(await runner("list_voice_blocks", {}))
    rows = {r["code"]: r for r in data["items"]}
    assert set(rows) == set(holes) and len(rows) >= 2
    for code, (start, end) in holes.items():
        w = rows[code]["window"]
        assert (w["start_s"], w["end_s"]) == (figures.num(start), figures.num(end))
        assert w["duration_s"] == figures.num(end - start) and w["basis"] == "shots"
    expect = figures.gaps_between(holes)
    for code, row in rows.items():
        assert row["relation"] == expect[code]["relation"]
        assert row.get("gap_before_s") == expect[code].get("gap_before_s")
    assert data["totals"]["voice_total_s"] == figures.num(sum(e - s for s, e in holes.values()))
    assert data["totals"]["blocks"] == len(rows)


async def test_music_and_cues_have_durations_and_coverage(factory, scope, owner, project):
    runner, _ = make_runner(factory, owner, project)
    data = body(await runner("list_music_and_cues", {}))
    assert "music_coverage" in data and "cues_total" in data
    cov = data["music_coverage"]
    assert cov["project_length_s"] and cov["covered_s"] == 0  # the example has no music piece
    assert cov["uncovered_s"] == cov["project_length_s"] and cov["coverage_percent"] == 0.0
    assert cov["gaps"][0]["duration_s"] == cov["project_length_s"]
    for cue in data["items"]:
        assert cue["duration_s"] == figures.num(D(str(cue["end_s"])) - D(str(cue["start_s"])))


async def test_the_prompts_forbid_computing_and_the_tools_say_where_the_figure_is():
    assert "Never compute a figure yourself" in COMMON_RULES
    assert "not available" in COMMON_RULES
    for spec in SPECIALISTS.values():
        assert "Never compute a figure yourself" in spec.system_prompt
    assert "filter_totals" in SPECIALISTS["director"].system_prompt
    assert "gap_before" in SPECIALISTS["sound_editor"].system_prompt
    assert "music_coverage" in tools.REGISTRY["list_music_and_cues"].description


async def test_a_scripted_turn_quotes_what_the_tool_returned(factory, owner, project):
    """The fake model answers from the tool result it was given, nothing computed by it."""
    runner, _ = make_runner(factory, owner, project)
    data = body(await runner("list_parts", {}))
    quoted = data["items"][0]["span"]  # what a faithful model would write
    model = Scripted(ModelReply(text=f"La parte 1 dura {quoted}."))
    events = await run(factory, owner, project, model)
    assert quoted in final(events)["content"]
    assert service  # the same service path as production


def _vb(code: str, text: str):
    from lightwake_domain.schemas import VoiceBlockIn

    return VoiceBlockIn(code=code, text=text)
