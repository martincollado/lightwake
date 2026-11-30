# SPDX-License-Identifier: AGPL-3.0-or-later
from lightwake_domain import criteria
from lightwake_domain.criteria import BUILTIN_KEYS, MESSAGES, evaluate


def shot(code, **kw):
    base = {
        "code": code,
        "start_s": None,
        "end_s": None,
        "spoken": False,
        "text": None,
        "sound": "wind",
        "window": None,
        "locations": [],
        "frame": None,
        "reality": {"status": "to_check"},
        "voice_block": None,
        "shot_size": None,
    }
    return {**base, **kw}


def doc(shots, **project):
    return {
        "project": {"kind": "video", "contrasts": ["x"], **project},
        "shots": shots,
        "voice_blocks": [],
    }


def by(findings, key):
    return [f for f in findings if f["criterion"] == key]


def test_catalogue_covers_every_key_in_both_languages():
    for loc in MESSAGES.values():
        for k in BUILTIN_KEYS:
            assert loc[f"criteria.{k}.name"] and loc[f"criteria.{k}.explanation"]


def test_breathe():
    d = doc(
        [shot("1.1", start_s=0, end_s=60, spoken=True), shot("1.2", start_s=60, end_s=100)],
        content_end_s=100,
    )
    [f] = by(evaluate(d), "breathe")
    assert f["shots"] == ["1.1"]
    d["shots"][0]["end_s"] = 40
    d["shots"][1]["start_s"] = 40
    assert not by(evaluate(d), "breathe")


def test_silence_as_shot():
    d = doc([shot("1.1", start_s=0, end_s=2), shot("1.2", start_s=2, end_s=10, spoken=True)])
    assert by(evaluate(d), "silence_as_shot")
    d["shots"][0]["end_s"] = 5
    assert not by(evaluate(d), "silence_as_shot")


def test_j_cut_and_real_sound():
    d = doc([shot("1.1", spoken=True, voice_block="V1", sound=""), shot("1.2")])
    d["voice_blocks"] = [{"code": "V1", "lead_s": None}]
    out = evaluate(d)
    assert by(out, "j_cut")[0]["shots"] == ["1.1"]
    assert by(out, "real_sound_first")[0]["shots"] == ["1.1"]
    d["voice_blocks"][0]["lead_s"] = 0.5
    assert not by(evaluate(d), "j_cut")


def test_site_before_frame_and_light_with_time():
    d = doc(
        [
            shot("1.1", frame={"version": 1}, locations=["Quay"]),
            shot(
                "1.2",
                frame={"version": 1},
                reality={"status": "safe"},
                locations=["Quay"],
                window={"from": "07:00"},
            ),
            shot("1.3", locations=["Hall"], site="interior hall"),
        ]
    )
    out = evaluate(d)
    assert by(out, "site_before_frame")[0]["shots"] == ["1.1"]
    assert by(out, "light_with_time")[0]["shots"] == ["1.1"]


def test_contrast_and_coverage():
    d = doc(
        [
            shot("1.1", shot_size="wide"),
            shot("1.2", shot_size="medium"),
            shot("2.1", shot_size="close_up"),
            shot("3.1"),
        ],
        contrasts=[],
    )
    out = evaluate(d)
    assert by(out, "contrast")
    cov = by(out, "coverage")
    assert [(f["detail"]["part"], f["detail"]["missing"]) for f in cov] == [
        (1, ["close"]),
        (2, ["wide", "medium"]),
    ]


def test_clean_project_has_no_findings():
    d = doc(
        [
            shot("1.1", start_s=0, end_s=5, shot_size="wide"),
            shot("1.2", start_s=5, end_s=8, shot_size="medium"),
            shot("1.3", start_s=8, end_s=10, shot_size="detail"),
        ],
        content_end_s=10,
    )
    assert evaluate(d) == []
    assert criteria.evaluate(d, keys=["contrast"]) == []
