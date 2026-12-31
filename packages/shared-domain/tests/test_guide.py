# SPDX-License-Identifier: AGPL-3.0-or-later
from datetime import date
import re

from sqlalchemy import select

from lightwake_domain import exchange, guide, messages
from lightwake_domain.schemas import LocationIn
from lightwake_domain.services import projects as svc


async def _doc(scope, owner, example_v0, language="es"):
    async with scope(owner) as s:
        project = await exchange.import_v0(s, owner, example_v0)
        project.language = language
        await svc.upsert_locations(
            s,
            owner,
            project.slug,
            [
                LocationIn(
                    name="Muelle viejo Villaverde de Mar",
                    lat=51.4769,
                    lon=-0.0005,
                    timezone="Europe/London",
                )
            ],
        )
        return await exchange.export_project(s, owner, project.slug)


async def test_guide_is_self_contained_and_loads_nothing_from_the_network(scope, owner, example_v0):
    doc = await _doc(scope, owner, example_v0)
    html = guide.render_guide(
        guide.build_guide_data(
            doc, sun_dates=[date(2026, 11, 25)], frames={"1.1": (b"\x89PNG", "image/png")}
        )
    )
    assert "<script src" not in html
    assert "<link" not in html
    assert "@import" not in html and "url(http" not in html
    # the only absolute URLs are map links the user taps
    for url in re.findall(r"https?://[^\s\"'`]+", html):
        assert url.startswith("https://www.google.com/maps/")
    assert "data:image/png;base64," in html


async def test_guide_has_every_section_and_every_shot(scope, owner, example_v0):
    doc = await _doc(scope, owner, example_v0)
    data = guide.build_guide_data(
        doc, checklists={"before_leaving": ["Baterías cargadas"], "sounds": ["Room tone"]}
    )
    html = guide.render_guide(data)
    for key in ("guide.before_leaving", "guide.sounds", "guide.permits", "guide.only_missing"):
        assert messages.ES[key] in html
    assert [s["code"] for s in data["shots"]] == ["1.1", "1.2", "1.3", "2.1", "2.2"]
    assert "Room tone" in data["sounds"]
    assert data["voice_share"]["total"] == "2:00"


async def test_sun_appears_only_where_there_are_coordinates(scope, owner, example_v0):
    doc = await _doc(scope, owner, example_v0)
    data = guide.build_guide_data(doc, sun_dates=[date(2026, 11, 25)])
    by_code = {s["code"]: s for s in data["shots"]}
    assert by_code["1.1"]["sun"] and by_code["1.1"]["sun"][0]["sunrise"]
    assert by_code["1.3"]["sun"] == []


async def test_guide_can_be_narrowed_to_some_shots(scope, owner, example_v0):
    doc = await _doc(scope, owner, example_v0)
    data = guide.build_guide_data(doc, shots=["1.2", "2.1"])
    assert [s["code"] for s in data["shots"]] == ["1.2", "2.1"]
    assert [p["order"] for p in data["parts"]] == [1, 2]
    only_part_two = guide.build_guide_data(doc, shots=["2.2"])
    assert [p["order"] for p in only_part_two["parts"]] == [2]
    assert len(guide.build_guide_data(doc)["shots"]) == 5  # no filter keeps everything
    assert len(guide.build_guide_data(doc, shots=[])["shots"]) == 5


async def test_guide_in_english(scope, owner, example_v0):
    doc = await _doc(scope, owner, example_v0, language="en")
    html = guide.render_guide(guide.build_guide_data(doc))
    assert 'lang="en"' in html
    assert messages.EN["guide.before_leaving"] in html


def test_every_locale_has_every_key():
    keys = set(messages.ES)
    for locale, catalogue in messages.CATALOGUE.items():
        assert set(catalogue) == keys, locale


async def test_guide_carries_the_forecast_snapshot_with_its_age_and_the_disclaimer(
    scope, owner, example_v0
):
    from datetime import UTC, datetime, timedelta

    from lightwake_domain.persistence.models import Location
    from lightwake_domain.services import weather as svc_weather

    from .test_weather_service import FakeTransport

    now = datetime(2026, 11, 22, 9, 0, tzinfo=UTC)
    doc = await _doc(scope, owner, example_v0)
    async with scope(owner) as s:
        project = await svc_weather.get_project(s, owner, doc["project"]["slug"])
        # one provider call fills the cache; the guide itself only reads it
        london = (
            (
                await s.execute(
                    select(Location)
                    .where(Location.project_id == project.id, Location.lat.is_not(None))
                    .order_by(Location.name)
                )
            )
            .scalars()
            .first()
        )
        assert london is not None
        await svc_weather.lookup(
            s,
            svc_weather.WeatherSource(
                FakeTransport(), True, provider=svc_weather.weather.OPEN_METEO
            ),
            float(london.lat),
            float(london.lon),
            svc_weather.weather.Thresholds(),
            now,
        )
        snapshot = await svc_weather.guide_snapshot_for_project(
            s, owner, project, [date(2026, 11, 25), date(2026, 12, 8)], now=now + timedelta(hours=8)
        )
    for locale, note, none_text in (
        ("es", "Previsión, no garantía", "Sin previsión todavía"),
        ("en", "A forecast, not a guarantee", "No forecast yet"),
    ):
        doc["project"]["language"] = locale
        data = guide.build_guide_data(
            doc, sun_dates=[date(2026, 11, 25), date(2026, 12, 8)], forecast=snapshot
        )
        html = guide.render_guide(data)
        assert note in html and none_text in html
        assert "Open-Meteo.com (CC BY 4.0)" in html
        assert "2026-11-22 09:00" in html  # fetched_at, in the location's zone
        assert "<script src" not in html and "<link" not in html
        for url in re.findall(r"https?://[^\s\"'`]+", html):
            assert url.startswith("https://www.google.com/maps/")
    assert messages.t("es", "guide.weather_stale") in guide.render_guide(
        guide.build_guide_data(
            doc | {"project": {**doc["project"], "language": "es"}},
            sun_dates=[date(2026, 11, 25)],
            forecast=snapshot,
        )
    )


async def test_guide_without_a_snapshot_has_no_weather_section(scope, owner, example_v0):
    doc = await _doc(scope, owner, example_v0)
    html = guide.render_guide(guide.build_guide_data(doc, sun_dates=[date(2026, 11, 25)]))
    assert 'id="weather"' not in html


async def test_progress_export_carries_the_project_identity(scope, owner, example_v0):
    doc = await _doc(scope, owner, example_v0)
    data = guide.build_guide_data(doc)
    html = guide.render_guide(data)
    assert data["project"]["slug"] == doc["project"]["slug"]
    assert data["project"]["id"] == doc["project"]["id"]
    assert "lightwake-progress/2" in html and "lightwake-progress/1" not in html


# --- theme, screens M1-M5, README §9.1 sections and the phone/offline contract ---------------


async def test_project_theme_reaches_the_html_over_the_neutral_one(scope, owner, example_v0):
    doc = await _doc(scope, owner, example_v0)
    neutral = guide.render_guide(guide.build_guide_data(doc))
    assert f"--accent:{guide.NEUTRAL_THEME['accent']}" in neutral
    assert "Spectral" not in neutral
    doc["project"]["guide_theme"] = {
        "accent": "#E3A823",
        "night": "#0F2A33",
        "serif": "Spectral, Georgia, serif",
        "sans": "Archivo, system-ui, sans-serif",
    }
    data = guide.build_guide_data(doc)
    html = guide.render_guide(data)
    assert "--accent:#E3A823" in html and "--night:#0F2A33" in html
    assert "--serif:Spectral, Georgia, serif" in html
    assert "--sans:Archivo, system-ui, sans-serif" in html
    # keys the project does not set keep the neutral value
    assert data["theme"]["paper"] == guide.NEUTRAL_THEME["paper"]
    assert f"--paper:{guide.NEUTRAL_THEME['paper']}" in html
    root = html.split(":root{")[1].split("}")[0]
    assert guide.NEUTRAL_THEME["accent"] not in root


async def test_video_guide_has_the_animatic_room_m1_to_m4(scope, owner, example_v0):
    doc = await _doc(scope, owner, example_v0)
    html = guide.render_guide(
        guide.build_guide_data(
            doc, audio=(b"ID3", "audio/mpeg"), checklists={"before_leaving": ["x"]}
        )
    )
    # M1: animatic (stage, subtitles, clock, play), proportional strip with ruler and lanes
    for marker in (
        'id="animatic"',
        'id="sub"',
        'id="clock"',
        'id="play"',
        'id="strip"',
        'id="ruler"',
        'id="laneV"',
        'id="laneR"',
        "data:audio/mpeg;base64,",
    ):
        assert marker in html, marker
    assert messages.ES["guide.breathes"] in html
    # M2: filters and the diptych card; M3: viewer; M4: lists + progress export
    for key in ("guide.where", "guide.only_missing"):
        assert messages.ES[key] in html
    assert 'T["guide.then"]' in html and 'T["guide.today"]' in html
    for marker in ('id="viewer"', 'id="vPrev"', 'id="vNext"', 'id="vMark"', 'id="export"'):
        assert marker in html, marker
    # the mix is embedded once, not duplicated in the JSON
    assert html.count("base64,SUQz") == 1


async def test_photo_guide_shows_photo_fields_and_drops_video_only_sections(
    scope, owner, example_v0
):
    doc = await _doc(scope, owner, example_v0)
    doc["project"]["kind"] = "photo"
    doc["shots"][0] |= {
        "orientation": "portrait",
        "takes_target": 7,
        "delivery": "Entrega-10-fotos-JPEG",
        "shot_size": "close_up",
        "rig": "tripod",
        "sound": "motor lejano",
    }
    data = guide.build_guide_data(doc, audio=(b"ID3", "audio/mpeg"))
    html = guide.render_guide(data)
    first = data["shots"][0]
    assert first["extra"] == [
        ["Orientación", "Vertical"],
        ["Tomas", "7"],
        ["Entrega", "Entrega-10-fotos-JPEG"],
    ]
    assert first["framing"] == [["Encuadre", "Primer plano, Trípode"]]
    assert 'id="photogrid"' in html
    for gone in (
        'id="animatic"',
        'id="strip"',
        'id="laneV"',
        'id="ruler"',
        'id="moments"',
        'id="sounds"',
        "data:audio",
        f"<h2>{messages.ES['guide.breathes']}</h2>",
        f"<h2>{messages.ES['guide.sounds']}</h2>",
    ):
        assert gone not in html, gone
    assert "motor lejano" not in html
    assert all(
        s["voice"] is None and not s["spoken"] and s["t"] == [None, None] for s in data["shots"]
    )
    assert data["voice"] == [] and data["real"] == [] and data["moments"] == []
    # the shared parts stay: permits and the progress export
    assert messages.ES["guide.permits"] in html and 'id="export"' in html
    english = {**doc, "project": {**doc["project"], "language": "en"}}
    assert guide.build_guide_data(english)["shots"][0]["extra"][0] == ["Orientation", "Portrait"]


async def test_guide_has_every_readme_9_1_section_for_the_example_project(scope, owner, example_v0):
    doc = await _doc(scope, owner, example_v0)
    data = guide.build_guide_data(
        doc,
        frames={"1.1": (b"\x89PNG", "image/png")},
        sun_dates=[date(2026, 11, 25)],
        checklists={"before_leaving": ["Baterías"], "sounds": ["Room tone"], "permits": ["DNI"]},
        audio=(b"ID3", "audio/mpeg"),
    )
    html = guide.render_guide(data)
    # 1. data: shots with part, code and image; parts; duration; voice with subtitle text;
    #    real-sound/silence spans; highlighted markers; sounds; permits; before leaving
    assert [s["code"] for s in data["shots"]] == ["1.1", "1.2", "1.3", "2.1", "2.2"]
    assert data["shots"][0]["img"].startswith("data:image/png;base64,")
    assert len(data["parts"]) == 2 and data["duration"] == 120
    assert data["voice"] and all(len(v) == 3 for v in data["voice"])
    assert isinstance(data["real"], list) and isinstance(data["moments"], list)
    assert "Room tone" in data["sounds"] and "DNI" in data["permits"]
    assert data["before"] == ["Baterías"]
    # 2. template with the project theme and system fonts only
    assert data["theme"]["serif"] and data["theme"]["sans"]
    # 3. audio: the reference mix travels inside the file
    assert "<audio" in html
    for key in (
        "guide.before_leaving",
        "guide.sounds",
        "guide.permits",
        "guide.breathes",
        "guide.export_progress",
        "guide.sun",
    ):
        assert messages.ES[key] in html, key
    assert 'data-k="Room tone"> Room tone</label></li>' in html and "<li>DNI</li>" in html


async def test_guide_works_at_390px_and_loads_nothing_from_the_network(scope, owner, example_v0):
    doc = await _doc(scope, owner, example_v0)
    html = guide.render_guide(
        guide.build_guide_data(
            doc,
            frames={"1.1": (b"\x89PNG", "image/png")},
            audio=(b"ID3", "audio/mpeg"),
            sun_dates=[date(2026, 11, 25)],
        )
    )
    assert '<meta name="viewport" content="width=device-width, initial-scale=1">' in html
    style = html.split("<style>")[1].split("</style>")[0]
    # no fixed width wider than a phone (max-width is a ceiling, not a width)
    for prop, px in re.findall(r"(?<![-\w])((?:min-)?width):\s*(\d+)px", style):
        assert int(px) <= 390, (prop, px)
    # every src/href in the markup is a data: URI; the only absolute URLs are map links
    for attr in re.findall(r'(?:src|href)="([^"]*)"', html.split("<script>")[0]):
        assert attr.startswith("data:"), attr
    assert "fetch(" not in html and "XMLHttpRequest" not in html and "@font-face" not in html
    for url in re.findall(r"https?://[^\s\"'`]+", html):
        assert url.startswith("https://www.google.com/maps/")


async def test_guide_script_is_valid_javascript(scope, owner, example_v0, tmp_path):
    import asyncio
    import shutil

    import pytest

    node = shutil.which("node")
    if node is None:
        pytest.skip("node not available")
    doc = await _doc(scope, owner, example_v0)
    for kind in ("video", "photo"):
        doc["project"]["kind"] = kind
        html = guide.render_guide(guide.build_guide_data(doc))
        script = html.split("<script>")[1].split("</script>")[0]
        path = tmp_path / f"{kind}.js"
        path.write_text(script, encoding="utf-8")
        proc = await asyncio.create_subprocess_exec(
            node, "--check", str(path), stderr=asyncio.subprocess.PIPE
        )
        _, err = await proc.communicate()
        assert proc.returncode == 0, err.decode()


async def _doc_with_music(scope, owner, example_v0, language="es"):
    """Invented example: two cuts of an active piece, one inactive piece, a NO_MUSIC span and two
    source documents (one with a link and a file path that must never reach the HTML)."""
    from decimal import Decimal

    from lightwake_domain.schemas import DocumentIn, MixSpanIn
    from lightwake_domain.services import audio as audio_svc
    from lightwake_domain.services.audio import MusicPieceIn, MusicSegmentIn

    async with scope(owner) as s:
        project = await exchange.import_v0(s, owner, example_v0)
        project.language = language
        slug = project.slug
        await audio_svc.upsert_music(
            s,
            owner,
            slug,
            [
                MusicPieceIn(name="Old draft", active=True, segments=[]),
                MusicPieceIn(
                    name="Cello arrangement",
                    source="https://example.com/private-link.mp3",
                    license="CC BY 4.0, by A. Composer",
                    active=True,
                    segments=[
                        MusicSegmentIn(
                            source_start_s=Decimal(0), source_end_s=Decimal(40), start_s=Decimal(0)
                        ),
                        MusicSegmentIn(
                            source_start_s=Decimal(10),
                            source_end_s=Decimal(50),
                            start_s=Decimal(60),
                        ),
                    ],
                ),
            ],
        )
        await svc.upsert_mix_spans(
            s, owner, slug, [MixSpanIn(kind="no_music", start_s=20, end_s=30)]
        )
        await svc.upsert_documents(
            s,
            owner,
            slug,
            [
                DocumentIn(
                    kind="source",
                    title="Public poem",
                    order=1,
                    source={
                        "author": "I. Poet",
                        "work": "Collected verse",
                        "edition": "1901",
                        "license": "Public domain",
                        "url": "https://example.com/poem",
                        "file": "/Users/someone/private/poem.txt",
                    },
                ),
                DocumentIn(kind="source", title="Bare source", order=2),
                DocumentIn(kind="note", title="Not a credit"),
            ],
        )
        return await exchange.export_project(s, owner, slug)


async def test_export_carries_only_the_active_piece_without_its_link(scope, owner, example_v0):
    doc = await _doc_with_music(scope, owner, example_v0)
    assert [m["title"] for m in doc["music"]] == ["Cello arrangement"]
    assert doc["music"][0]["segments"] == [
        {"start_s": 0, "end_s": 40},
        {"start_s": 60, "end_s": 100},
    ]
    assert "private-link" not in str(doc["music"])


async def test_music_lane_is_the_segments_minus_no_music_in_the_strip(scope, owner, example_v0):
    doc = await _doc_with_music(scope, owner, example_v0)
    data = guide.build_guide_data(doc)
    assert data["music"] == [
        [0.0, 20.0, "Cello arrangement"],
        [30.0, 40.0, "Cello arrangement"],
        [60.0, 100.0, "Cello arrangement"],
    ]
    html = guide.render_guide(data)
    assert 'id="laneM"' in html and "var(--music)" in html
    assert messages.ES["guide.music"] in html
    # stays inside the 390 px rules: the lane is a percentage-positioned strip, not a fixed width
    assert "min-width" not in html.split("</style>")[0].split(".lane.m")[1].split("}")[0]


async def test_footer_credits_list_only_recorded_texts_and_sounding_music(scope, owner, example_v0):
    doc = await _doc_with_music(scope, owner, example_v0)
    data = guide.build_guide_data(doc)
    assert data["credits"]["texts"] == [
        "Public poem · I. Poet · Collected verse (1901) · Licencia: Public domain",
        "Bare source",
    ]
    assert data["credits"]["music"] == ["Cello arrangement · Licencia: CC BY 4.0, by A. Composer"]
    html = guide.render_guide(data)
    assert 'class="credits"' in html and messages.ES["guide.credits"] in html
    assert "Collected verse (1901)" in html and "Not a credit" not in html
    # no link, no private file path, nothing from the network
    assert "private-link" not in html and "/Users/someone" not in html
    assert "example.com" not in html
    assert "<script src" not in html and "<link" not in html
    for url in re.findall(r"https?://[^\s\"'`]+", html):
        assert url.startswith("https://www.google.com/maps/")
    en = guide.build_guide_data(await _doc_with_music(scope, owner, example_v0, language="en"))
    assert en["credits"]["music"] == ["Cello arrangement · Licence: CC BY 4.0, by A. Composer"]


async def test_guide_without_music_or_sources_has_no_lane_and_no_credits(scope, owner, example_v0):
    doc = await _doc(scope, owner, example_v0)
    data = guide.build_guide_data(doc)
    html = guide.render_guide(data)
    assert data["music"] == [] and data["credits"] == {"texts": [], "music": []}
    assert 'id="laneM"' not in html and 'class="credits"' not in html


async def test_photo_guide_has_no_music_lane_but_keeps_text_credits(scope, owner, example_v0):
    doc = await _doc_with_music(scope, owner, example_v0)
    doc["project"]["kind"] = "photo"
    data = guide.build_guide_data(doc)
    html = guide.render_guide(data)
    assert data["music"] == [] and data["credits"]["music"] == []
    assert 'id="laneM"' not in html and "Cello arrangement" not in html
    assert data["credits"]["texts"]


async def test_tides_render_as_their_own_section_only_when_there_are_rows(scope, owner, example_v0):
    doc = await _doc(scope, owner, example_v0)
    data = guide.build_guide_data(doc)
    assert 'id="tides"' not in guide.render_guide(data)
    data["tides"] = [
        {
            "date": "25 nov",
            "place": "Faro",
            "lines": ["pleamar 03:25 (4,4 m)", "bajamar 09:30 (0,6 m)"],
            "findings": [],
            "notes": [],
        }
    ]
    html = guide.render_guide(data)
    assert 'id="tides"' in html and "pleamar 03:25" in html
    assert messages.ES["guide.tides_note"] in html and data["tides_attribution"] in html


BRIEF = {
    "written": ["client", "due_date", "tone", "key_points", "deliverables"],
    "client": "Turismo Costa Norte",
    "self_initiated": False,
    "due_date": "2026-12-12",
    "tone": "Tranquilo, con luz de amanecer y sin música épica.",
    "objective": "Que quieran ir al faro",
    "audience": "",
    "key_points": ["Más bonito en invierno", "Se reserva en la web"],
    "constraints": {"max_duration_s": 60, "formats": ["16:9", "9:16"], "mandatory": ["logo"]},
    "deliverables": [
        {"name": "Principal", "format": "MP4", "duration_s": 60, "orientation": "landscape"},
        {"name": "Vertical", "format": "", "duration_s": 30, "orientation": "portrait"},
        {"name": "Teaser", "format": "", "duration_s": 15, "orientation": "portrait"},
    ],
}


async def test_guide_carries_the_essentials_and_a_read_only_brief_card(scope, owner, example_v0):
    doc = await _doc(scope, owner, example_v0)
    for i, shot in enumerate(doc["shots"]):
        shot["essential"] = i < 2
    data = guide.build_guide_data(doc, brief=BRIEF)
    assert [c["code"] for c in data["shots"] if c["essential"]] == [
        s["code"] for s in doc["shots"][:2]
    ]
    # what the app already knows travels, so the phone starts where the app is
    assert {c["status"] for c in data["shots"]} <= {"pending", "shot", "discarded"}
    assert 'status === "shot"' in guide.render_guide(data)
    card = data["brief"]
    assert card["title"] == "Brief · Turismo Costa Norte"
    assert card["line"] == "Entrega 12 dic · 3 entregables · tono tranquilo"
    labels = [b["label"] for b in card["blocks"]]
    assert labels == [
        "Objetivo",
        "Puntos clave",
        "Tono",
        "Restricciones",
        "Entregables",
    ]  # no audience
    html = guide.render_guide(data)
    assert 'id="essentials"' in html and 'class="brief"' in html
    assert messages.ES["guide.brief_readonly"] in html and "Turismo Costa Norte" in html
    en = guide.build_guide_data(
        {**doc, "project": {**doc["project"], "language": "en"}}, brief=BRIEF
    )
    assert en["brief"]["line"] == "Delivery 12 Dec · 3 deliverables · tone tranquilo"


def test_no_brief_or_an_empty_one_leaves_no_card():
    from lightwake_domain.guide import _brief_card

    assert _brief_card(None, "es") is None
    assert _brief_card({"written": []}, "es") is None
    solo = _brief_card({**BRIEF, "client": None, "self_initiated": True, "due_date": None}, "es")
    assert solo["title"] == "Brief · Encargo propio"


async def test_the_reference_mix_is_synced_and_offers_a_toggle_only_with_audio(
    scope, owner, example_v0
):
    doc = await _doc(scope, owner, example_v0)
    with_audio = guide.render_guide(guide.build_guide_data(doc, audio=(b"\x00\x00", "audio/mp4")))
    assert "data:audio/mp4;base64," in with_audio and 'id="mixBtn"' in with_audio
    assert messages.ES["guide.mix"] in with_audio
    # no autoplay, and the audio element is the clock while it plays
    assert "autoplay" not in with_audio
    assert "mix.currentTime" in with_audio and "mix.muted" in with_audio
    assert "D.fps" in with_audio and "25.0" in with_audio  # the data carries the frame rate
    assert "http" not in with_audio.split("<audio")[1].split(">")[0]
    without = guide.render_guide(guide.build_guide_data(doc))
    assert "<audio" not in without and 'id="mixBtn"' not in without


async def test_theme_presets_are_neutral_and_validated(scope, owner, example_v0):
    doc = await _doc(scope, owner, example_v0)
    assert guide.theme_ids()[0] == "neutral"
    night = guide.render_guide(guide.build_guide_data(doc, theme="night"))
    assert (
        "color-scheme:dark" in night
        and f"--bg:{guide.GUIDE_THEMES['night']['colors']['bg']}" in night
    )
    # a preset beats the project's own palette; no id keeps it
    doc["project"]["guide_theme"] = {"accent": "#E3A823"}
    assert "--accent:#E3A823" in guide.render_guide(guide.build_guide_data(doc))
    assert "--accent:#E3A823" not in guide.render_guide(guide.build_guide_data(doc, theme="dawn"))
    import pytest

    from lightwake_domain.errors import ValidationError

    with pytest.raises(ValidationError):
        guide.build_guide_data(doc, theme="not-a-theme")
