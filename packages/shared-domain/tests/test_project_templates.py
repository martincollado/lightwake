# SPDX-License-Identifier: AGPL-3.0-or-later
"""Project templates (ADR-043): the catalogue, the files, creating a project from one (options,
RLS, roles), the example flag (it turns false when a person edits the shot), the bulk delete of the
examples (and its snapshot undo) and the guide and dossier leaving the examples out.
Real PostgreSQL through the app role (RLS on)."""

from datetime import date
from decimal import Decimal
import re

import pytest
from sqlalchemy import select

from lightwake_domain import dossier, exchange, guide, project_templates
from lightwake_domain.enums import ChecklistKind, Role, ShotSize
from lightwake_domain.errors import ForbiddenError, NotFoundError
from lightwake_domain.persistence.models import CanvasNode, ChecklistItem, Document, Shot
from lightwake_domain.project_templates import TemplateOptions
from lightwake_domain.schemas import PartIn, RealityIn, ShotIn
from lightwake_domain.services import deletes, snapshots
from lightwake_domain.services import dossier as dossier_svc
from lightwake_domain.services import project_templates as templates
from lightwake_domain.services import projects as svc

EXPECTED = {
    "cortometraje": ("video", 5, 24),
    "documental-corto": ("video", 4, 20),
    "pieza-de-marca": ("video", 3, 12),
    "viaje-o-familia": ("video", 4, 18),
    "videoclip": ("video", 6, 30),
    "sesion-de-foto": ("photo", 3, 15),
}


RANGES = {  # plausible running times, in seconds
    "cortometraje": (480, 600),
    "documental-corto": (360, 480),
    "pieza-de-marca": (45, 60),
    "viaje-o-familia": (180, 240),
    "videoclip": (180, 240),
}


def test_catalogue_structure_lists_each_part_with_times_counts_and_a_colour_key():
    items = {i["id"]: i for i in project_templates.catalogue()}
    assert items["blank"]["structure"] == []
    for template_id, (_kind, parts, shots) in EXPECTED.items():
        structure = items[template_id]["structure"]
        assert [p["order"] for p in structure] == list(range(1, parts + 1))
        assert sum(p["shots"] for p in structure) == shots
        assert {p["tone"] for p in structure} <= set(project_templates.PART_TONES)
    short = items["cortometraje"]["structure"]
    assert short[0]["start_s"] == 0 and short[0]["end_s"] == short[1]["start_s"]
    assert short[-1]["end_s"] and short[-1]["end_s"] > short[-1]["start_s"]
    assert [p["tone"] for p in short] == ["soft", "fg", "soft", "warn", "muted"]
    # photo templates have no running times
    assert all(
        p["start_s"] is None and p["end_s"] is None for p in items["sesion-de-foto"]["structure"]
    )


def test_catalogue_lists_blank_first_then_the_six_templates_with_counts():
    items = project_templates.catalogue()
    assert items[0]["id"] == "blank" and (items[0]["parts"], items[0]["shots"]) == (0, 0)
    assert {i["id"]: (i["kind"], i["parts"], i["shots"]) for i in items[1:]} == EXPECTED
    for item in items:
        assert item["name"] and item["description"] and item["language"] == "es"
    by_id = {i["id"]: i for i in items}
    assert by_id["sesion-de-foto"]["duration_hint_s"] is None
    assert all(
        by_id[t]["duration_hint_s"] for t, (kind, _, _) in EXPECTED.items() if kind == "video"
    )


@pytest.mark.parametrize("template_id", EXPECTED)
def test_every_template_file_is_valid_and_states_no_reality(template_id):
    doc = project_templates.build_document(template_id, "X", TemplateOptions())
    parts = [PartIn(**p) for p in doc["parts"]]
    assert [p.order for p in parts] == list(range(1, len(parts) + 1))
    photo = doc["project"]["kind"] == "photo"
    codes = set()
    for raw in doc["shots"]:
        ShotIn(**raw)  # extra keys would fail here
        assert raw["code"] not in codes
        codes.add(raw["code"])
        assert raw["is_example"] is True and "reality" not in raw  # imported as to_check
        assert raw["shot_size"] in {m.value for m in ShotSize}
        assert raw["what"] and raw["camera"] and raw["light"] and raw["when"]
        if photo:
            assert raw["orientation"] and raw["takes_target"] and raw["delivery_target"]
            assert "start_s" not in raw and "voice_block" not in raw
        else:
            assert raw["end_s"] > raw["start_s"]
    # shots sit inside the time range of their part, in order
    if not photo:
        starts = {p["order"]: p["start_s"] for p in doc["parts"]}
        for raw in doc["shots"]:
            assert raw["start_s"] >= starts[int(raw["code"].split(".")[0])]
        assert doc["shots"][-1]["end_s"] == doc["template"]["duration_hint_s"]
    assert {d["kind"] for d in doc["documents"]} == {"vision", "note"}
    assert len(doc["checklists"]) >= 8
    for block in doc["voice_blocks"]:
        assert any(s.get("voice_block") == block["code"] for s in doc["shots"])


# What a translation may change: the human text. Everything else (codes, enums, times, counts,
# flags, ids) must be identical in both catalogues, so the two never drift apart structurally.
TRANSLATED = {
    "template": {"name", "description", "language"},
    "project": {"title", "language"},
    "brief": {"piece_type", "name", "format"},
    "parts": {"name", "subtitle"},
    "shots": {"what", "site", "camera", "light", "when", "sound", "text"},
    "voice_blocks": {"note", "text"},
    "documents": {"title", "body_md"},
    "checklists": {"text"},
}
LONG_TEXT = {"name", "description", "title", "what", "text", "note", "body_md", "subtitle"}
SPANISH_ONLY_CHARS = set("¿¡ñáéíóúü")
# Unaccented Spanish that slips past the character check ("Por elegir"); none of these is English.
SPANISH_WORDS = re.compile(r"\b(el|la|los|las|del|con|para|una|por|que|sin|y)\b", re.IGNORECASE)


def _walk(section, es, en, path):
    """Yield (path, es, en) leaves, checking the shapes match; translated keys are text leaves."""
    keys = TRANSLATED.get(section, set())
    if isinstance(es, dict):
        assert set(es) == set(en), f"{path}: keys differ"
        for k in es:
            if k in keys and isinstance(es[k], str):
                yield f"{path}.{k}", es[k], en[k], True
            else:
                yield from _walk(section, es[k], en[k], f"{path}.{k}")
    elif isinstance(es, list):
        assert len(es) == len(en), f"{path}: length differs"
        for i, (x, y) in enumerate(zip(es, en, strict=True)):
            yield from _walk(section, x, y, f"{path}[{i}]")
    else:
        yield path, es, en, False


@pytest.mark.parametrize("template_id", EXPECTED)
def test_english_catalogue_mirrors_the_spanish_one(template_id):
    es = project_templates._raw("es")[template_id]
    en = project_templates._raw("en")[template_id]
    assert list(es) == list(en)
    for section in es:
        for path, a, b, text in _walk(section, es[section], en[section], section):
            if text:
                assert b.strip() and not (SPANISH_ONLY_CHARS & set(b.lower())), f"{path}: {b!r}"
                assert not SPANISH_WORDS.search(b), f"{path} has Spanish words: {b!r}"
                # short labels may be the same word in both languages ("Interior", "playback")
                if path.rsplit(".", 1)[-1] in LONG_TEXT:
                    assert a != b, f"{path} is not translated"
            else:
                assert a == b, f"{path}: {a!r} != {b!r}"
    assert en["template"]["language"] == "en" and en["project"]["language"] == "en"


def test_english_catalogue_has_every_template_and_no_extra():
    assert set(project_templates._raw("en")) == set(project_templates._raw("es")) == set(EXPECTED)


def test_catalogue_and_document_follow_the_locale():
    es = {i["id"]: i for i in project_templates.catalogue()}
    en = {i["id"]: i for i in project_templates.catalogue("en")}
    assert project_templates.catalogue("fr") == project_templates.catalogue("es")
    assert es["blank"]["name"] == "En blanco" and en["blank"]["name"] == "Blank"
    for template_id, item in en.items():
        assert item["language"] == "en"
        if template_id == "blank":
            continue
        assert item["name"] != es[template_id]["name"]
        names_en = [p["name"] for p in item["structure"]]
        names_es = [p["name"] for p in es[template_id]["structure"]]
        assert len(names_en) == len(names_es) and not set(names_en) & set(names_es)
        # only the words change: times, counts and colours are the same
        strip = lambda parts: [{k: v for k, v in p.items() if k != "name"} for p in parts]  # noqa: E731
        assert strip(item["structure"]) == strip(es[template_id]["structure"])
    doc = project_templates.build_document("videoclip", "Song", TemplateOptions(), "en")
    assert doc["project"]["language"] == "en"
    assert [p["name"] for p in doc["parts"]][:3] == ["Intro", "Verse 1", "Chorus"]
    assert (
        project_templates.build_document("videoclip", "Canción", TemplateOptions())["parts"][0][
            "name"
        ]
        == "Introducción"
    )


async def test_parts_created_from_a_template_follow_the_locale(scope, owner):
    async with scope(owner) as s:
        p = await templates.create_project_from_template(
            s, owner, "sesion-de-foto", "Faro", locale="en"
        )
        doc = await exchange.export_project(s, owner, p.slug)
        assert doc["project"]["language"] == "en"
        assert [x["name"] for x in doc["parts"]] == ["Portraits", "Details", "Atmosphere"]
        blank = await templates.create_project_from_template(
            s, owner, project_templates.BLANK, "Empty", locale="en"
        )
        assert blank.language == "en"
        es = await templates.create_project_from_template(s, owner, "sesion-de-foto", "Faro es")
        assert [x["name"] for x in (await exchange.export_project(s, owner, es.slug))["parts"]] == [
            "Retratos",
            "Detalles",
            "Ambiente",
        ]


async def test_create_from_a_template_brings_everything(scope, owner):
    async with scope(owner) as s:
        p = await templates.create_project_from_template(s, owner, "cortometraje", "Mi corto")
        doc = await exchange.export_project(s, owner, p.slug)
        assert doc["project"]["title"] == "Mi corto"
        assert [x["order"] for x in doc["parts"]] == [1, 2, 3, 4, 5]
        assert doc["parts"][1]["start_s"] == sum(
            x["end_s"] - x["start_s"] for x in doc["shots"][:5]
        )
        assert len(doc["shots"]) == 24 and all(x["is_example"] for x in doc["shots"])
        assert all(x["reality"]["status"] == "to_check" for x in doc["shots"])
        kinds = {d["kind"]: d for d in doc["documents"]}
        assert "La emoción final" in kinds["vision"]["body_md"]
        assert kinds["note"]["title"] == "Criterios del director"
        lists = {k: [c["text"] for c in doc["checklists"] if c["list"] == k] for k in ChecklistKind}
        assert len(lists["before_leaving"]) >= 8 and lists["sounds"]
        nodes = (
            await s.execute(select(CanvasNode).where(CanvasNode.workspace_id == owner.workspace_id))
        ).scalars()
        assert len(list(nodes)) >= 24  # the canvas is laid out by parts
        from lightwake_domain.services import briefs

        brief = await briefs.get_brief(s, owner, p.slug)
        assert brief["exists"] and brief["piece_type"] == "Cortometraje de ficción"
        assert brief["objective"] == ""  # the skeleton writes no answers for the person
        assert brief["deliverables"][0]["duration_s"] == 540


async def test_two_projects_from_the_same_template_get_their_own_slugs(scope, owner):
    async with scope(owner) as s:
        a = await templates.create_project_from_template(s, owner, "videoclip", "Clip")
        b = await templates.create_project_from_template(s, owner, "videoclip", "Clip")
        assert a.slug != b.slug


async def test_options_switch_pieces_off(scope, owner):
    off = TemplateOptions(
        example_shots=False, voice_texts=False, checklists=False, brief=False, criteria=False
    )
    async with scope(owner) as s:
        p = await templates.create_project_from_template(
            s, owner, "documental-corto", "Sin ejemplos", off
        )
        doc = await exchange.export_project(s, owner, p.slug)
        assert len(doc["parts"]) == 4 and doc["shots"] == [] and doc["voice_blocks"] == []
        assert doc["documents"] == [] and doc["checklists"] == []
        from lightwake_domain.services import briefs

        assert (await briefs.get_brief(s, owner, p.slug))["exists"] is False

        only_voice_off = await templates.create_project_from_template(
            s, owner, "documental-corto", "Sin voz", TemplateOptions(voice_texts=False)
        )
        d2 = await exchange.export_project(s, owner, only_voice_off.slug)
        assert len(d2["shots"]) == 20 and d2["voice_blocks"] == []
        assert all(not x["text"] and not x["spoken"] and not x["voice_block"] for x in d2["shots"])

        with_voice = await templates.create_project_from_template(
            s, owner, "documental-corto", "Con voz"
        )
        d3 = await exchange.export_project(s, owner, with_voice.slug)
        assert len(d3["voice_blocks"]) == 3 and any(x["spoken"] for x in d3["shots"])


async def test_photo_template_keeps_the_photo_fields_and_no_times(scope, owner):
    async with scope(owner) as s:
        p = await templates.create_project_from_template(s, owner, "sesion-de-foto", "Sesión")
        doc = await exchange.export_project(s, owner, p.slug)
        assert doc["project"]["kind"] == "photo" and len(doc["shots"]) == 15
        assert doc["voice_blocks"] == []
        assert all(x["start_s"] is None and x["takes_target"] for x in doc["shots"])
        assert {x["orientation"] for x in doc["shots"]} == {"landscape", "portrait", "square"}


async def test_blank_is_a_plain_project_and_takes_a_kind(scope, owner):
    async with scope(owner) as s:
        p = await templates.create_project_from_template(
            s, owner, "blank", "Vacío", TemplateOptions(kind="photo")
        )
        doc = await exchange.export_project(s, owner, p.slug)
        assert doc["project"]["kind"] == "photo" and doc["parts"] == [] and doc["shots"] == []


async def test_unknown_template_and_roles(scope, owner, member_of):
    viewer = await member_of(owner, Role.VIEWER, "v1")
    async with scope(owner) as s:
        with pytest.raises(NotFoundError):
            await templates.create_project_from_template(s, owner, "nope", "X")
    async with scope(viewer) as s:
        with pytest.raises(ForbiddenError):
            await templates.create_project_from_template(s, viewer, "cortometraje", "X")


async def test_a_template_project_is_invisible_to_another_workspace(scope, owner, stranger):
    async with scope(owner) as s:
        p = await templates.create_project_from_template(s, owner, "pieza-de-marca", "Marca")
        slug = p.slug
    async with scope(stranger) as s:
        with pytest.raises(NotFoundError):
            await exchange.export_project(s, stranger, slug)
        assert (await s.execute(select(Shot))).scalars().all() == []
        assert (await s.execute(select(Document))).scalars().all() == []
        assert (await s.execute(select(ChecklistItem))).scalars().all() == []
        with pytest.raises(NotFoundError):
            await deletes.delete_example_shots(s, stranger, slug)


async def _example_flags(s, owner, slug) -> dict[str, bool]:
    doc = await exchange.export_project(s, owner, slug)
    return {x["code"]: x["is_example"] for x in doc["shots"]}


async def test_the_flag_turns_false_only_when_the_shot_really_changes(scope, owner):
    async with scope(owner) as s:
        p = await templates.create_project_from_template(s, owner, "pieza-de-marca", "Marca")
        doc = await exchange.export_project(s, owner, p.slug)
        first = doc["shots"][0]
        # a form that sends every field back unchanged is not an edit
        echo = {k: v for k, v in first.items() if k in ShotIn.model_fields and k != "gear"}
        echo["reality"] = RealityIn(**first["reality"])
        echo["start_s"], echo["end_s"] = (
            Decimal(str(first["start_s"])),
            Decimal(str(first["end_s"])),
        )
        await svc.upsert_shots(s, owner, p.slug, [ShotIn(**echo)])
        assert (await _example_flags(s, owner, p.slug))["1.1"] is True
        # ... and a client cannot flip it back up by sending true with a change
        await svc.upsert_shots(
            s, owner, p.slug, [ShotIn(code="1.2", what="Mi plano propio", is_example=True)]
        )
        flags = await _example_flags(s, owner, p.slug)
        assert flags["1.2"] is False and flags["1.1"] is True and flags["1.3"] is True
        # checking the place is working on the shot
        await svc.set_reality(s, owner, p.slug, "1.3", RealityIn(status="safe", note="visto"))
        assert (await _example_flags(s, owner, p.slug))["1.3"] is False
        # assigning a real place or permit is adopting the shot too; the same ones again is not
        await svc.upsert_shots(s, owner, p.slug, [ShotIn(code="2.1", locations=["Plaza"])])
        flags = await _example_flags(s, owner, p.slug)
        assert flags["2.1"] is False
        await svc.upsert_shots(s, owner, p.slug, [ShotIn(code="2.2", permits=["Ayuntamiento"])])
        assert (await _example_flags(s, owner, p.slug))["2.2"] is False
        await svc.upsert_shots(s, owner, p.slug, [ShotIn(code="2.3", locations=[])])
        assert (await _example_flags(s, owner, p.slug))["2.3"] is True  # no change
        # explicit keep
        await svc.upsert_shots(s, owner, p.slug, [ShotIn(code="1.4", is_example=False)])
        assert (await _example_flags(s, owner, p.slug))["1.4"] is False
        # a new shot of the person's own is never an example
        await svc.upsert_shots(s, owner, p.slug, [ShotIn(part=3, what="Nuevo")])
        assert (await _example_flags(s, owner, p.slug))["3.5"] is False


async def test_bulk_delete_removes_only_the_examples_and_snapshot_undoes_it(scope, owner):
    async with scope(owner) as s:
        p = await templates.create_project_from_template(s, owner, "pieza-de-marca", "Marca")
        await svc.upsert_shots(s, owner, p.slug, [ShotIn(code="1.2", what="Mío")])
        result = await deletes.delete_example_shots(s, owner, p.slug)
        assert len(result.deleted) == 11 and result.snapshot_id
        doc = await exchange.export_project(s, owner, p.slug)
        assert [x["what"] for x in doc["shots"]] == ["Mío"]
        assert doc["shots"][0]["code"] == "1.1"  # renumbered
        # nothing left: no error and no second snapshot
        again = await deletes.delete_example_shots(s, owner, p.slug)
        assert again.deleted == [] and again.snapshot_id is None
        # the undo: the flags come back with the rows
        await snapshots.restore(s, owner, p.slug, result.snapshot_id)
        flags = await _example_flags(s, owner, p.slug)
        assert len(flags) == 12 and sum(flags.values()) == 11


async def test_bulk_delete_needs_an_editor(scope, owner, member_of):
    viewer = await member_of(owner, Role.VIEWER, "v2")
    async with scope(owner) as s:
        p = await templates.create_project_from_template(s, owner, "pieza-de-marca", "Marca")
    async with scope(viewer) as s:
        with pytest.raises(ForbiddenError):
            await deletes.delete_example_shots(s, viewer, p.slug)


async def test_guide_and_dossier_leave_the_examples_out(scope, owner):
    async with scope(owner) as s:
        p = await templates.create_project_from_template(s, owner, "pieza-de-marca", "Marca")
        await svc.upsert_shots(s, owner, p.slug, [ShotIn(code="1.2", what="Mío de verdad")])
        doc = await exchange.export_project(s, owner, p.slug)
        assert len(doc["shots"]) == 12  # the export keeps everything
        data = guide.build_guide_data(doc)
        assert [c["code"] for c in data["shots"]] == ["1.2"]
        example = "Un gesto cotidiano muy cercano que anuncia el producto"
        assert example in doc["shots"][0]["what"] and example not in guide.render_guide(data)
        d_doc = await dossier_svc.collect(s, owner, p.slug)
        d_data = dossier.build_dossier_data(d_doc, today=date(2026, 11, 28))
        assert d_data["counts"]["shots"] == 1
        assert example not in dossier.render_dossier(d_data)
        # adopting every shot (any edit) brings them all back
        await svc.upsert_shots(
            s,
            owner,
            p.slug,
            [ShotIn(code=x["code"], what=x["what"] + " ·") for x in doc["shots"]],
        )
        assert (
            len(guide.build_guide_data(await exchange.export_project(s, owner, p.slug))["shots"])
            == 12
        )


async def test_the_resolve_manifest_leaves_the_examples_out(scope, owner):
    from lightwake_domain.services import runner_packages

    async with scope(owner) as s:
        p = await templates.create_project_from_template(s, owner, "pieza-de-marca", "Marca")
        manifest = await runner_packages.build_manifest(s, owner, p.slug, package_id="p1")
        assert manifest["shots"] == []  # nothing adopted yet
        await svc.upsert_shots(s, owner, p.slug, [ShotIn(code="1.2", what="Mío")])
        manifest = await runner_packages.build_manifest(s, owner, p.slug, package_id="p2")
        assert [x["code"] for x in manifest["shots"]] == ["1.2"]
