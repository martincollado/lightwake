# SPDX-License-Identifier: AGPL-3.0-or-later
"""Instagram links as references and the import of the saved posts (issue #10).

The export fixtures in `fixtures/instagram/` are written by hand with invented accounts and codes.
"""

import io
import json
import zipfile

import pytest
from sqlalchemy import func, select

from lightwake_domain import exchange
from lightwake_domain.auth import Actor
from lightwake_domain.enums import Role
from lightwake_domain.errors import ForbiddenError, NotFoundError, ValidationError
from lightwake_domain.persistence.models import Asset, AuditEntry, Reference
from lightwake_domain.references import instagram as ig
from lightwake_domain.references import instagram_service as svc
from lightwake_domain.services import media as media_svc
from lightwake_domain.storage import LocalStorage

from .conftest import ROOT

FIX = ROOT / "fixtures" / "instagram"
PNG = b"\x89PNG\r\n\x1a\n" + b"7" * 32


def _read(name: str) -> bytes:
    return (FIX / name).read_bytes()


# ── the URL ─────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("raw", "url", "kind", "author"),
    [
        (
            "https://www.instagram.com/p/AAAAA11111/",
            "https://www.instagram.com/p/AAAAA11111/",
            "p",
            None,
        ),
        ("instagram.com/p/AAAAA11111", "https://www.instagram.com/p/AAAAA11111/", "p", None),
        (
            "http://m.instagram.com/reel/BBBBB22222/?igsh=xyz#c",
            "https://www.instagram.com/reel/BBBBB22222/",
            "reel",
            None,
        ),
        (
            "https://www.instagram.com/reels/BBBBB22222/",
            "https://www.instagram.com/reel/BBBBB22222/",
            "reel",
            None,
        ),
        (
            "https://www.instagram.com/tv/EEEEE55555/",
            "https://www.instagram.com/tv/EEEEE55555/",
            "tv",
            None,
        ),
        (
            "https://www.instagram.com/Some.Maker/reel/DDDDD44444/",
            "https://www.instagram.com/reel/DDDDD44444/",
            "reel",
            "some.maker",
        ),
        (
            "  https://instagr.am/p/AAAAA11111/  ",
            "https://www.instagram.com/p/AAAAA11111/",
            "p",
            None,
        ),
    ],
)
def test_urls_are_normalised(raw, url, kind, author):
    link = ig.parse_url(raw)
    assert (link.url, link.kind, link.author) == (url, kind, author)


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "https://example.com/p/AAAAA11111/",
        "https://www.instagram.com/example.studio/",
        "https://www.instagram.com/stories/demo/123/",
        "https://www.instagram.com/p/",
        "https://www.instagram.com/p/a/",
        "ftp://www.instagram.com/p/AAAAA11111/",
        "https://evil.example/https://www.instagram.com/p/AAAAA11111/",
        "https://instagram.com.evil.example/p/AAAAA11111/",
    ],
)
def test_other_links_are_refused(raw):
    with pytest.raises(ig.InvalidInstagramUrlError) as exc:
        ig.parse_url(raw)
    assert exc.value.code == "invalid_instagram_url"


def test_explore_is_not_an_author():
    with pytest.raises(ig.InvalidInstagramUrlError):
        ig.parse_url("https://www.instagram.com/explore/p/AAAAA11111/")


# ── the export (pure) ───────────────────────────────────────────────────────


def test_classic_saved_posts():
    parsed = ig.parse_export({"saved_posts.json": _read("saved_posts.json")})
    codes = [(i.link.shortcode, i.link.kind, i.author) for i in parsed.items]
    assert codes == [
        ("AAAAA11111", "p", "example.studio"),
        ("BBBBB22222", "reel", "demo_reels"),
        ("CCCCC33333", "p", "example.studio"),  # the handle came from the URL (empty title)
    ]
    assert parsed.skipped == 1  # the story link


def test_string_list_data_layout():
    parsed = ig.parse_export({"saved_posts.json": _read("saved_posts_list.json")})
    assert [(i.link.shortcode, i.author) for i in parsed.items] == [("HHHHH88888", "list.maker")]


def test_a_non_post_link_in_collections_is_not_a_header():
    parsed = ig.parse_export(
        {
            "saved_posts.json": _read("saved_posts.json"),
            "saved_collections.json": _read("saved_collections.json"),
        }
    )
    assert parsed.skipped == 2  # the story in each file
    by = {i.link.shortcode: i for i in parsed.items}
    # the story row sits between two posts of "Cocina": it must not open a collection named after
    # its handle
    assert by["FFFFF66666"].collections == ["Cocina \u00f1ora"]


def test_label_values_layout():
    parsed = ig.parse_export({"saved_posts.json": _read("saved_posts_labels.json")})
    assert [(i.link.shortcode, i.link.kind, i.author) for i in parsed.items] == [
        ("DDDDD44444", "reel", "sample.maker"),
        ("EEEEE55555", "tv", None),
    ]


def test_collections_flat_with_headers_and_text_repair():
    parsed = ig.parse_export(
        {
            "saved_posts.json": _read("saved_posts.json"),
            "saved_collections.json": _read("saved_collections.json"),
        }
    )
    by = {i.link.shortcode: i for i in parsed.items}
    assert by["AAAAA11111"].collections == ["Light & Mood"]
    # in two collections, in file order; the file's mojibake is repaired
    assert by["BBBBB22222"].collections == ["Light & Mood", "Cocina ñora"]
    assert by["CCCCC33333"].collections == []
    # only in a collection: still a saved item, with its author from the file
    assert by["FFFFF66666"].collections == ["Cocina ñora"]
    assert by["FFFFF66666"].author == "sample.maker"


def test_collections_nested_and_bare_list():
    parsed = ig.parse_export({"saved_collections.json": _read("saved_collections_nested.json")})
    assert {i.link.shortcode: i.collections for i in parsed.items} == {
        "AAAAA11111": ["Travel"],
        "GGGGG77777": ["Travel"],
    }


def test_files_are_found_by_name_anywhere_in_a_zip():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("your_instagram_activity/saved/saved_posts.json", _read("saved_posts.json"))
        z.writestr("connections/followers.json", "[]")
        z.writestr("media/huge.bin", b"0" * 1024)
    found = ig.read_files([("export.zip", buf.getvalue())])
    assert list(found) == ["saved_posts.json"]


def test_bad_inputs():
    with pytest.raises(ig.InvalidExportError):
        ig.read_files([("followers.json", b"[]")])
    with pytest.raises(ig.InvalidExportError):
        ig.read_files([("x.zip", b"PK\x03\x04garbage")])
    with pytest.raises(ig.InvalidExportError):
        ig.parse_export({"saved_posts.json": b"{not json"})
    with pytest.raises(ig.InvalidExportError):
        ig.parse_export({"saved_posts.json": b'"a string"'})
    assert ig.parse_export({"saved_posts.json": b"{}"}).items == []


def test_size_limits(monkeypatch):
    monkeypatch.setattr(ig, "MAX_FILE_BYTES", 100)
    with pytest.raises(ig.ExportTooLargeError):
        ig.read_files([("saved_posts.json", b"x" * 101)])
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("saved_posts.json", b"0" * 5000)
    with pytest.raises(ig.ExportTooLargeError):
        ig.read_files([("e.zip", buf.getvalue())])
    monkeypatch.setattr(ig, "MAX_ITEMS", 2)
    monkeypatch.setattr(ig, "MAX_FILE_BYTES", 10_000_000)
    with pytest.raises(ig.ExportTooLargeError):
        ig.parse_export({"saved_posts.json": _read("saved_posts.json")})


# ── the library ─────────────────────────────────────────────────────────────


async def test_save_link_is_idempotent_and_keeps_the_link_only(scope, owner):
    async with scope(owner) as s:
        first = await svc.save_link(
            s,
            owner,
            None,
            url="https://www.instagram.com/Example.Studio/reel/BBBBB22222/?x=1",
            notes="  grade of the first shot  ",
        )
        assert first.created and first.link.kind == "reel"
        ref = first.reference
        assert ref.source == "https://www.instagram.com/reel/BBBBB22222/"
        assert ref.note == "grade of the first shot"
        assert ref.title == "@example.studio"
        assert ref.tags == ["instagram", "author:example.studio"]
        assert (first.asset.storage, first.asset.mime, first.asset.key) == (
            "external",
            "text/plain",
            ref.source,
        )
        # same post as /p/ with more tags: nothing new, tags added, notes kept
        again = await svc.save_link(
            s,
            owner,
            None,
            url="https://www.instagram.com/p/BBBBB22222/",
            tags=["Mood"],
            notes="other",
        )
        assert not again.created and again.reference.id == ref.id
        assert again.reference.tags == ["instagram", "author:example.studio", "mood"]
        assert again.reference.note == "grade of the first shot"
        assert (await s.scalar(select(func.count()).select_from(Reference))) == 1
        # it shows in the library like any other reference
        assert [r.id for r in await media_svc.list_references(s, owner, "instagram")] == [ref.id]


async def test_save_link_to_a_shot_and_a_bad_link(scope, owner, example_v0):
    async with scope(owner) as s:
        project = await exchange.import_v0(s, owner, example_v0)
        out = await svc.save_link(
            s,
            owner,
            None,
            url="https://www.instagram.com/p/AAAAA11111/",
            shot="1.1",
            project=project.slug,
        )
        assert out.reference.tags == ["instagram", "shot:1.1", f"project:{project.slug}"]
        with pytest.raises(NotFoundError):
            await svc.save_link(
                s,
                owner,
                None,
                url="https://www.instagram.com/p/AAAAA11111/",
                shot="9.9",
                project=project.slug,
            )
        with pytest.raises(ig.InvalidInstagramUrlError):
            await svc.save_link(s, owner, None, url="https://www.instagram.com/someone/")
        with pytest.raises(ValidationError):
            await svc.save_link(
                s, owner, None, url="https://www.instagram.com/p/AAAAA11111/", notes="x" * 5001
            )


async def test_screenshot_replaces_the_placeholder(scope, owner, tmp_path):
    store = LocalStorage(tmp_path)
    async with scope(owner) as s:
        out = await svc.save_link(
            s,
            owner,
            store,
            url="https://www.instagram.com/p/AAAAA11111/",
            image=PNG,
            image_mime="image/png",
        )
        assert out.asset.mime == "image/png" and out.asset.storage == "object"
        assert (await s.scalar(select(func.count()).select_from(Asset))) == 1  # no placeholder left
        plain = await svc.save_link(s, owner, store, url="https://www.instagram.com/p/BBBBB22222/")
        assert plain.asset.mime == "text/plain"
        shot = await svc.set_screenshot(
            s, owner, store, plain.reference.id, PNG + b"2", "image/png"
        )
        assert shot.asset.mime == "image/png"
        assert shot.reference.asset_id == shot.asset.id
        with pytest.raises(ValidationError):
            await svc.set_screenshot(
                s, owner, store, plain.reference.id, b"<svg/>", "image/svg+xml"
            )
        # a reference that is not an Instagram one does not take it
        stored = await media_svc.store_asset(
            s, owner, store, PNG + b"3", kind="reference", mime="image/png"
        )
        other = await media_svc.add_reference(s, owner, stored.id, title="plain")
        with pytest.raises(NotFoundError):
            await svc.set_screenshot(s, owner, store, other.id, PNG, "image/png")


async def test_batch_collapses_repeats_and_reports_invalid(scope, owner):
    async with scope(owner) as s:
        rows, invalid = await svc.save_many(
            s,
            owner,
            [
                svc.Entry("https://www.instagram.com/p/AAAAA11111/", "A.B", "n1", ["x"]),
                svc.Entry(
                    "https://www.instagram.com/reel/AAAAA11111/", None, None, ["y"], ["Trips"]
                ),
                svc.Entry("https://example.com/p/AAAAA11111/"),
                svc.Entry("https://www.instagram.com/tv/EEEEE55555/"),
            ],
        )
        assert [r.created for r in rows] == [True, True]
        assert rows[0].reference.tags == ["instagram", "author:a.b", "x", "collection:trips", "y"]
        assert invalid == [("https://example.com/p/AAAAA11111/", "invalid_instagram_url")]
        rows2, _ = await svc.save_many(
            s, owner, [svc.Entry("https://www.instagram.com/p/AAAAA11111/")]
        )
        assert [r.created for r in rows2] == [False]
        with pytest.raises(ValidationError):
            await svc.save_many(s, owner, [svc.Entry("x")] * (svc.MAX_BATCH + 1))


async def test_import_is_idempotent_and_tags_collections(scope, owner):
    uploads = [
        ("saved_posts.json", _read("saved_posts.json")),
        ("saved_collections.json", _read("saved_collections.json")),
    ]
    async with scope(owner) as s:
        dry = await svc.import_export(s, owner, uploads, dry_run=True)
        assert (dry.total, dry.created, dry.existing, dry.skipped) == (4, 4, 0, 2)
        assert (await s.scalar(select(func.count()).select_from(Reference))) == 0
        report = await svc.import_export(s, owner, uploads)
        assert (report.total, report.created, report.existing) == (4, 4, 0)
        assert report.collections == ["Cocina ñora", "Light & Mood"]
        again = await svc.import_export(s, owner, uploads)
        assert (again.created, again.existing) == (0, 4)
        assert (await s.scalar(select(func.count()).select_from(Reference))) == 4
        refs = {r.source: r for r in await media_svc.list_references(s, owner)}
        two = refs["https://www.instagram.com/reel/BBBBB22222/"]
        assert two.tags == [
            "instagram",
            "author:demo_reels",
            "collection:light & mood",
            "collection:cocina ñora",
        ]
        assert svc.describe(two) == {
            "url": two.source,
            "shortcode": "BBBBB22222",
            "kind": "reel",
            "author": "demo_reels",
            "collections": ["light & mood", "cocina ñora"],
        }
        # a link saved by hand first is reused by the import, with its notes
        mine = await svc.save_link(
            s, owner, None, url="https://instagram.com/p/DDDDD44444", notes="mine"
        )
        await svc.import_export(s, owner, [("saved_posts.json", _read("saved_posts_labels.json"))])
        assert (await s.get(Reference, mine.reference.id)).note == "mine"  # type: ignore[union-attr]
        actions = (await s.execute(select(AuditEntry.action))).scalars().all()
        assert actions.count("reference.imported") == 3


async def test_import_from_a_zip_and_bad_files(scope, owner):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("a/saved_posts.json", _read("saved_posts.json"))
        z.writestr("a/saved_collections.json", json.dumps([]))
    async with scope(owner) as s:
        out = await svc.import_export(s, owner, [("instagram.zip", buf.getvalue())])
        assert (out.total, out.created) == (3, 3)
        with pytest.raises(ig.InvalidExportError):
            await svc.import_export(s, owner, [("notes.txt", b"hi")])


async def test_roles_and_isolation(scope, owner, stranger):
    viewer = Actor(workspace_id=owner.workspace_id, user_id="u-v", role=Role.VIEWER)
    async with scope(owner) as s:
        await svc.save_link(s, owner, None, url="https://www.instagram.com/p/AAAAA11111/")
    async with scope(viewer) as s:
        with pytest.raises(ForbiddenError):
            await svc.save_link(s, viewer, None, url="https://www.instagram.com/p/AAAAA11111/")
        with pytest.raises(ForbiddenError):
            await svc.import_export(s, viewer, [("saved_posts.json", _read("saved_posts.json"))])
    async with scope(stranger) as s:
        # the same link in another workspace is its own reference
        out = await svc.save_link(s, stranger, None, url="https://www.instagram.com/p/AAAAA11111/")
        assert out.created
