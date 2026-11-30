# SPDX-License-Identifier: AGPL-3.0-or-later
import pytest

from lightwake_domain import exchange
from lightwake_domain.enums import AssetKind
from lightwake_domain.errors import NotFoundError, ValidationError
from lightwake_domain.persistence.models import Asset
from lightwake_domain.services import media
from lightwake_domain.storage import LocalStorage

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 32


async def test_first_frame_is_active_and_later_versions_are_not(scope, owner, example_v0, tmp_path):
    store = LocalStorage(tmp_path)
    async with scope(owner) as s:
        p = await exchange.import_v0(s, owner, example_v0)
        a1 = await media.store_asset(
            s, owner, store, PNG, kind=AssetKind.FRAME, mime="image/png", project=p
        )
        a2 = await media.store_asset(
            s, owner, store, PNG + b"x", kind=AssetKind.FRAME, mime="image/png", project=p
        )
        f1 = await media.add_frame(s, owner, p.slug, "1.1", a1.id)
        f2 = await media.add_frame(s, owner, p.slug, "1.1", a2.id)
        assert (f1.version, f1.active, f2.version, f2.active) == (1, True, 2, False)
        await media.activate_frame(s, owner, p.slug, "1.1", 2)
        frames = await media.list_frames(s, owner, p.slug, "1.1")
        assert [f.active for f in frames] == [False, True]
        doc = await exchange.export_project(s, owner, p.slug)
    assert doc["shots"][0]["frame"]["version"] == 2


async def test_same_bytes_are_stored_once(scope, owner, tmp_path):
    store = LocalStorage(tmp_path)
    async with scope(owner) as s:
        a = await media.store_asset(
            s, owner, store, PNG, kind=AssetKind.REFERENCE, mime="image/png"
        )
        b = await media.store_asset(
            s, owner, store, PNG, kind=AssetKind.REFERENCE, mime="image/png"
        )
    assert a.key == b.key
    assert len(list(tmp_path.rglob("*.png"))) == 1


async def test_a_frame_must_be_an_image(scope, owner, example_v0, tmp_path):
    store = LocalStorage(tmp_path)
    async with scope(owner) as s:
        p = await exchange.import_v0(s, owner, example_v0)
        pdf = await media.store_asset(
            s, owner, store, b"%PDF-1.7", kind=AssetKind.FILE, mime="application/pdf", project=p
        )
        with pytest.raises(ValidationError):
            await media.add_frame(s, owner, p.slug, "1.1", pdf.id)


async def test_reference_library_filters_by_tag(scope, owner, tmp_path):
    store = LocalStorage(tmp_path)
    async with scope(owner) as s:
        a = await media.store_asset(
            s, owner, store, PNG, kind=AssetKind.REFERENCE, mime="image/png"
        )
        await media.add_reference(s, owner, a.id, title="Contraluz", tags=["Plano", "luz"])
        assert len(await media.list_references(s, owner, "luz")) == 1
        assert await media.list_references(s, owner, "paleta") == []


async def test_references_are_isolated_between_workspaces(scope, owner, stranger, tmp_path):
    store = LocalStorage(tmp_path)
    async with scope(owner) as s:
        a = await media.store_asset(
            s, owner, store, PNG, kind=AssetKind.REFERENCE, mime="image/png"
        )
        await media.add_reference(s, owner, a.id, title="Mía")
    async with scope(stranger) as s:
        assert await media.list_references(s, stranger) == []


async def test_reference_licenses_name_the_licence_without_its_url(scope, owner, tmp_path):
    store = LocalStorage(tmp_path)
    async with scope(owner) as s:
        a = await media.store_asset(
            s, owner, store, PNG, kind=AssetKind.REFERENCE, mime="image/png"
        )
        a.license = "CC BY-SA 4.0 — https://creativecommons.org/licenses/by-sa/4.0/"
        b = await media.store_asset(
            s, owner, store, PNG + b"1", kind=AssetKind.REFERENCE, mime="image/png"
        )
        with_licence = await media.add_reference(s, owner, a.id, title="Con")
        without = await media.add_reference(s, owner, b.id, title="Sin")
        found = await media.reference_licenses(s, [with_licence, without])
        assert found == {with_licence.id: "CC BY-SA 4.0"}
        assert await media.reference_licenses(s, []) == {}


async def test_a_reference_can_be_removed_and_only_from_the_own_workspace(
    scope, owner, stranger, tmp_path
):
    store = LocalStorage(tmp_path)
    async with scope(owner) as s:
        a = await media.store_asset(
            s, owner, store, PNG, kind=AssetKind.REFERENCE, mime="image/png"
        )
        ref = await media.add_reference(s, owner, a.id, title="Mía")
        ref_id = ref.id
    async with scope(stranger) as s:
        with pytest.raises(NotFoundError):
            await media.remove_reference(s, stranger, ref_id)
    async with scope(owner) as s:
        await media.remove_reference(s, owner, ref_id)
        assert await media.list_references(s, owner) == []
        with pytest.raises(NotFoundError):
            await media.remove_reference(s, owner, ref_id)
        assert await s.get(Asset, a.id) is not None  # the image itself stays


@pytest.mark.parametrize(
    "mime", ["text/html", "image/svg+xml", "application/xhtml+xml", "application/octet-stream", ""]
)
async def test_dangerous_or_unknown_mime_types_are_refused(scope, owner, tmp_path, mime):
    async with scope(owner) as s:
        with pytest.raises(ValidationError):
            await media.store_asset(
                s,
                owner,
                LocalStorage(tmp_path),
                b"<script>1</script>",
                kind=AssetKind.FILE,
                mime=mime,
            )


async def test_whitelisted_mime_is_normalised(scope, owner, tmp_path):
    async with scope(owner) as s:
        a = await media.store_asset(
            s,
            owner,
            LocalStorage(tmp_path),
            b"RIFFxxxx",
            kind=AssetKind.FILE,
            mime="Audio/WAV; x=1",
        )
    assert a.mime == "audio/wav"


def test_only_passive_media_is_inline():
    assert media.is_inline_safe("image/png") and media.is_inline_safe("video/mp4")
    assert not media.is_inline_safe("application/pdf")
    assert not media.is_inline_safe("image/svg+xml")
    assert not media.is_inline_safe("text/html")


async def test_add_frame_image_stores_versions_and_is_idempotent(
    scope, owner, example_v0, tmp_path
):
    store = LocalStorage(tmp_path)
    async with scope(owner) as s:
        p = await exchange.import_v0(s, owner, example_v0)
        f1 = await media.add_frame_image(s, owner, store, p.slug, "1.1", PNG, "image/png")
        again = await media.add_frame_image(s, owner, store, p.slug, "1.1", PNG, "image/png")
        f2 = await media.add_frame_image(s, owner, store, p.slug, "1.1", PNG + b"2", "image/png")
        assert again.id == f1.id
        assert (f1.version, f1.active, f2.version, f2.active) == (1, True, 2, False)
        back = await media.add_frame_image(
            s, owner, store, p.slug, "1.1", PNG, "image/png", activate=True
        )
        assert back.version == 1 and back.active  # the same image, asked to be the active one
        with pytest.raises(ValidationError):
            await media.add_frame_image(s, owner, store, p.slug, "1.1", b"x", "audio/wav")


async def test_people_cues_checklists_and_markers_are_idempotent(scope, owner, example_v0):
    from lightwake_domain.schemas import MarkerIn, MixSpanIn, PersonIn, SoundCueIn
    from lightwake_domain.services import projects as svc

    async with scope(owner) as s:
        p = await exchange.import_v0(s, owner, example_v0)
        for _ in range(2):
            await svc.upsert_people(
                s, owner, p.slug, [PersonIn(name="Rafa"), PersonIn(name="rafa", notes="again")]
            )
            await svc.add_cues(
                s,
                owner,
                p.slug,
                [SoundCueIn(kind="ambience", name="Gulls", start_s=0, end_s=10)],
            )
            await svc.add_checklist_items(s, owner, p.slug, "sounds", ["Room tone", "Room tone"])
            await svc.upsert_mix_spans(
                s, owner, p.slug, [MixSpanIn(kind="real_sound_only", start_s=30, end_s=60)]
            )
            await svc.upsert_markers(
                s, owner, p.slug, [MarkerIn(time_s=30, name="Light", highlighted=True)]
            )
        people = [x for x in await media.list_people(s, owner, p.slug) if x.name.lower() == "rafa"]
        doc = await exchange.export_project(s, owner, p.slug)
    assert len(people) == 1 and people[0].notes == "again"
    assert [c["name"] for c in doc["sound_cues"]].count("Gulls") == 1
    assert [c["text"] for c in doc["checklists"]].count("Room tone") == 1
    assert [m["name"] for m in doc["markers"]] == ["Light"]
    assert [(m["kind"], m["start_s"]) for m in doc["mix_spans"]] == [("real_sound_only", 30)]
