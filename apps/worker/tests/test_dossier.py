# SPDX-License-Identifier: AGPL-3.0-or-later
"""The client dossier PDF (spec §9.4): the job end to end with the real renderer, the allow-list,
the private mark on every page, and the renderer's refusal to fetch anything."""

import asyncio
from datetime import date
import io
import os
import shutil

import httpx
import pytest
from sqlalchemy import select, text

from lightwake_domain import dossier, exchange
from lightwake_domain.errors import ForbiddenError, ValidationError
from lightwake_domain.persistence.models import Asset, Export, Frame, Person, Reference
from lightwake_domain.services import dossier as svc
from lightwake_domain.services.common import get_project, get_shot_by_code
from lightwake_worker import pdf
from lightwake_worker.handlers import HANDLERS
from lightwake_worker.runner import process_one

SENTINEL = "ZQX-INTERNAL"


@pytest.fixture(scope="module", autouse=True)
def _pango():
    """WeasyPrint needs Pango. Locally a missing one skips this module; under CI it is a failure,
    never a skip (the workflow installs the libraries)."""
    try:
        from weasyprint import HTML

        HTML(string="<p>x</p>").write_pdf()
    except (OSError, ImportError) as exc:
        if os.environ.get("CI"):
            pytest.fail(f"CI is set but Pango/WeasyPrint is unusable: {exc}", pytrace=False)
        pytest.skip(f"WeasyPrint is unusable here: {exc}")


def _png(width: int = 1600, height: int = 900) -> bytes:
    from PIL import Image

    im = Image.new("RGB", (width, height), (40, 90, 120))
    for x in range(0, width, 40):
        for y in range(0, height, 40):
            im.putpixel((x, y), (250, 200, 60))
    out = io.BytesIO()
    im.save(out, "PNG")
    return out.getvalue()


async def _project(scope, owner, example_v0, *, public: bool, title: str = "Dossier test"):
    async with scope(owner) as s:
        project = await exchange.import_v0(s, owner, {**example_v0, "proyecto": title})
        project.privacy = "public" if public else "private"
        project.shoot_from = date(2026, 11, 25)
        project.shoot_to = date(2026, 11, 26)
        project.angle = "A harbour that wakes before the town does."
        project.contrasts = ["Calm water against loud work"]
        return project.slug


async def _asset(s, owner, storage, project_id, data: bytes, kind: str, storage_kind="object"):
    key, sha = await storage.put(owner.workspace_id, data, ".png")
    asset = Asset(
        workspace_id=owner.workspace_id,
        project_id=project_id,
        kind=kind,
        key=key if storage_kind == "object" else "https://example.test/ref.jpg",
        storage=storage_kind,
        sha256=sha,
        mime="image/png",
    )
    s.add(asset)
    await s.flush()
    return asset


async def _frame(scope, owner, storage, slug: str, code: str) -> None:
    async with scope(owner) as s:
        project = await get_project(s, owner, slug)
        shot = await get_shot_by_code(s, project, code)
        asset = await _asset(s, owner, storage, project.id, _png(), "frame")
        s.add(
            Frame(
                workspace_id=owner.workspace_id,
                shot_id=shot.id,
                version=1,
                asset_id=asset.id,
                active=True,
            )
        )


async def _run(owner_factory, app_factory, storage):
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(500))) as h:
        n = 0
        while await process_one(owner_factory, app_factory, storage, h, HANDLERS):
            n += 1
            assert n < 10


def _page_texts(html: str) -> list[list[str]]:
    """Text of every page of the laid-out document, margin boxes included."""
    from weasyprint import HTML

    def walk(box, out):
        if getattr(box, "text", None):
            out.append(box.text)
        for child in getattr(box, "children", None) or []:
            walk(child, out)

    pages = []
    for page in HTML(string=html).render().pages:
        out: list[str] = []
        walk(page._page_box, out)
        pages.append(out)
    return pages


async def _html(scope, owner, slug, **kw) -> str:
    async with scope(owner) as s:
        doc = await svc.collect(s, owner, slug, **kw)
    return dossier.render_dossier(dossier.build_dossier_data(doc, today=date(2026, 11, 22)))


# ── The job, end to end ──────────────────────────────────────────────────────


async def test_generate_dossier_produces_a_pdf_with_frames_references_and_sun(
    scope, owner, example_v0, owner_factory, app_factory, storage
):
    slug = await _project(scope, owner, example_v0, public=True)
    await _frame(scope, owner, storage, slug, "1.1")
    async with scope(owner) as s:
        project = await get_project(s, owner, slug)
        await s.execute(
            text("UPDATE locations SET lat = 43.761, lon = -3.81 WHERE project_id = :p"),
            {"p": project.id},
        )
        s.add(
            Person(
                workspace_id=owner.workspace_id,
                project_id=project.id,
                name="Ana Boat",
                role="character",
                contact=SENTINEL,
            )
        )
        ref_asset = await _asset(s, owner, storage, None, _png(900, 600), "reference")
        hot_asset = await _asset(s, owner, storage, None, b"", "reference", "external")
        wanted = Reference(
            workspace_id=owner.workspace_id,
            asset_id=ref_asset.id,
            title="Blue hour harbour",
            source="Somebody's photo",
        )
        hotlink = Reference(
            workspace_id=owner.workspace_id,
            asset_id=hot_asset.id,
            title="Hotlinked one",
            source="https://example.test/page",
        )
        unpicked = Reference(
            workspace_id=owner.workspace_id, asset_id=ref_asset.id, title="Never picked", source="x"
        )
        s.add_all([wanted, hotlink, unpicked])
        await s.flush()
        export, _ = await svc.request_dossier(s, owner, slug, references=[wanted.id, hotlink.id])
        export_id = export.id

    await _run(owner_factory, app_factory, storage)

    async with scope(owner) as s:
        export = await s.get(Export, export_id)
        assert export is not None and export.kind == "dossier_pdf" and export.status == "done"
        asset = await s.get(Asset, export.asset_id)
        assert asset is not None and asset.mime == "application/pdf"
        got = await svc.get_dossier_asset(s, owner, slug, export_id)
        assert got.id == asset.id
    data = await storage.get(asset.key)
    assert data.startswith(b"%PDF") and b"/Image" in data
    assert len(data) < 3_000_000  # 1600x900 frames are shrunk, not embedded as raw PNGs

    if shutil.which("pdftotext"):
        proc = await asyncio.create_subprocess_exec(
            "pdftotext",
            "-layout",
            "-",
            "-",
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
        )
        out = (await proc.communicate(data))[0].decode()
        pages = out.split("\f")
        assert (
            "Dossier test" in pages[0] and "".join(out.lower().split()).count("soloreferencia") >= 2
        )
        assert "Blue hour harbour" in out and "Hotlinked one" in out and "Never picked" not in out
        assert "Ana Boat" in out and SENTINEL not in out
        assert "privado" not in out.lower()
        squeezed = "".join(out.lower().split())
        assert "horadorada" in squeezed and "43.76100" in out  # coordinates and sun windows


async def test_captured_links_and_heic_stay_text_and_never_break_the_dossier(
    scope, owner, example_v0, owner_factory, app_factory, storage
):
    """ADR-044: a captured link is a small text asset and a phone photo may be a HEIC original;
    neither is a picture the PDF can draw, so both appear by title and source only."""
    from lightwake_domain.services import captures

    slug = await _project(scope, owner, example_v0, public=True)
    heic = b"\x00\x00\x00\x18ftypheic" + b"\x00" * 64
    async with scope(owner) as s:
        link = await captures.capture(
            s,
            owner,
            storage,
            captures.CaptureIn(url="https://example.test/moody", title="Captured moody page"),
        )
        phone = await captures.capture(
            s, owner, storage, captures.CaptureIn(image=heic, title="Phone HEIC")
        )
        photo = await captures.capture(
            s, owner, storage, captures.CaptureIn(image=_png(900, 600), title="Captured PNG")
        )
        ids = [link.reference.id, phone.reference.id, photo.reference.id]
        doc = await svc.collect(s, owner, slug, reference_ids=ids)
        assert [r["asset"] is None for r in doc["references"]] == [True, True, False]
        export, _ = await svc.request_dossier(s, owner, slug, references=ids)
        export_id = export.id
    await _run(owner_factory, app_factory, storage)
    async with scope(owner) as s:
        assert (await s.get(Export, export_id)).status == "done"


async def test_dossier_is_in_the_project_language(scope, owner, example_v0):
    slug = await _project(scope, owner, example_v0, public=True)
    async with scope(owner) as s:
        (await get_project(s, owner, slug)).language = "en"
    html = await _html(scope, owner, slug)
    assert (
        "Parts and shots" in html and "Places and light" in html and "Partes y planos" not in html
    )


# ── Private projects ─────────────────────────────────────────────────────────


async def test_private_dossier_says_private_on_every_page_and_is_owner_only(
    scope, owner, example_v0, engines
):
    slug = await _project(scope, owner, example_v0, public=False)
    html = await _html(scope, owner, slug)
    pages = _page_texts(html)
    assert len(pages) >= 3
    for i, page in enumerate(pages):
        assert "PRIVADO" in page, f"page {i + 1} has no private mark"

    from lightwake_domain.enums import Role
    from lightwake_domain.testing import add_member

    editor = await add_member(engines[0], owner.workspace_id, "ed", Role.EDITOR)  # sees the project
    async with scope(editor) as s:
        with pytest.raises(ForbiddenError):
            await svc.request_dossier(s, editor, slug)
    async with scope(owner) as s:
        await svc.request_dossier(s, owner, slug)  # the owner may


async def test_public_dossier_has_no_private_mark(scope, owner, example_v0):
    slug = await _project(scope, owner, example_v0, public=True)
    pages = _page_texts(await _html(scope, owner, slug))
    assert all("PRIVADO" not in page for page in pages)


# ── What never goes in ───────────────────────────────────────────────────────


async def test_dossier_carries_no_internal_notes_contacts_or_prompts(
    scope, owner, example_v0, owner_factory
):
    slug = await _project(scope, owner, example_v0, public=True)
    async with scope(owner) as s:
        project = await get_project(s, owner, slug)
        project.note = f"{SENTINEL}-note"
        project.frame_style = f"{SENTINEL}-style"
        pid = project.id
        s.add(
            Person(
                workspace_id=owner.workspace_id,
                project_id=pid,
                name="Crew Person",
                role="crew",
                contact=f"{SENTINEL}-phone",
                notes=f"{SENTINEL}-pn",
            )
        )
        await s.execute(
            text(
                "UPDATE shots SET why = :s, reality_note = :s, frame_prompt = :s WHERE project_id = :p"
            ),
            {"s": f"{SENTINEL}-shot", "p": pid},
        )
        await s.execute(
            text(
                "UPDATE locations SET notes = :s, access = :s, map_query = :s WHERE project_id = :p"
            ),
            {"s": f"{SENTINEL}-place", "p": pid},
        )
        await s.execute(
            text("UPDATE permits SET contact = :s, notes = :s WHERE project_id = :p"),
            {"s": f"{SENTINEL}-permit", "p": pid},
        )
        s.add(
            Person(
                workspace_id=owner.workspace_id,
                project_id=None,
                name="Other Job Client",
                role="client",
            )
        )
    html = await _html(scope, owner, slug)
    assert SENTINEL not in html
    assert "Other Job Client" not in html  # workspace-level people belong to other jobs too
    assert "Crew Person" in html and "Dossier test" in html
    assert "ENAIRE" in html  # a permit's entity is shown, only its contact is not


async def test_references_are_explicit_and_scoped_to_the_workspace(
    scope, owner, stranger, example_v0, storage
):
    slug = await _project(scope, owner, example_v0, public=True)
    async with scope(stranger) as s:
        foreign_asset = await _asset(s, stranger, storage, None, _png(100, 100), "reference")
        foreign = Reference(
            workspace_id=stranger.workspace_id, asset_id=foreign_asset.id, title="Not yours"
        )
        s.add(foreign)
        await s.flush()
        foreign_id = foreign.id
    async with scope(owner) as s:
        with pytest.raises(ValidationError):
            await svc.request_dossier(s, owner, slug, references=[foreign_id])


# ── The renderer ─────────────────────────────────────────────────────────────


def test_theme_overrides_are_filtered():
    theme = dossier.safe_theme(
        {
            "accent": "#123456",
            "ink": "url(http://evil.test/x)",
            "serif": "Lora, serif",
            "sans": "x; background:url(file:///etc/passwd)",
            "night": 12,
        }
    )
    assert theme["accent"] == "#123456" and theme["serif"].startswith("Lora, serif")
    assert "url(" not in "".join(theme.values()) and ";" not in "".join(theme.values())
    assert theme["ink"] == "#111111" and theme["night"] == "#13232A"


def test_the_renderer_refuses_everything_but_data_uris():
    for url in ("file:///etc/hosts", "http://169.254.169.254/latest", "https://example.test/a.css"):
        with pytest.raises(ValueError):
            pdf._fetcher().fetch(url)
    assert pdf._fetcher().fetch("data:text/plain;base64,aGk=") is not None


async def test_a_hostile_stylesheet_in_the_document_cannot_reach_files(tmp_path):
    secret = tmp_path / "secret.txt"
    secret.write_text("TOPSECRET")
    html = (
        f'<html><head><style>@import url("file://{secret}");'
        f'body{{background:url("file://{secret}")}}</style></head>'
        f'<body><img src="file://{secret}"><p>hello</p></body></html>'
    )
    out = await pdf.render_pdf(html)  # renders (the resources are skipped), never reads them
    assert out.startswith(b"%PDF") and b"TOPSECRET" not in out


def test_shrink_image_scales_big_frames_and_leaves_unreadable_bytes_alone():
    big = _png(3840, 2160)
    small, mime = pdf.shrink_image(big, "image/png")
    assert mime == "image/jpeg" and len(small) < len(big)
    junk = b"not an image"
    assert pdf.shrink_image(junk, "image/png") == (junk, "image/png")


async def test_a_failing_render_marks_the_export_failed(
    scope, owner, example_v0, owner_factory, app_factory, storage, monkeypatch
):
    slug = await _project(scope, owner, example_v0, public=True)
    async with scope(owner) as s:
        export, _ = await svc.request_dossier(s, owner, slug)
        export_id = export.id

    async def boom(html: str) -> bytes:
        raise RuntimeError("no pango")

    monkeypatch.setattr(pdf, "render_pdf", boom)
    from datetime import UTC, datetime, timedelta

    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(500))) as h:
        now = datetime.now(UTC)
        for i in range(6):
            now += timedelta(days=1 + i)
            await process_one(owner_factory, app_factory, storage, h, HANDLERS, now)
    async with scope(owner) as s:
        e = (await s.execute(select(Export).where(Export.id == export_id))).scalar_one()
        assert e.status == "failed" and "no pango" in (e.error or "")


# ── The cover page ───────────────────────────────────────────────────────────


async def test_the_cover_page_shows_the_project_cover_only_when_it_is_set(
    scope, owner, example_v0, owner_factory, app_factory, storage
):
    slug = await _project(scope, owner, example_v0, public=True, title="Dossier cover")
    await _frame(scope, owner, storage, slug, "1.1")
    html = await _html(scope, owner, slug)
    assert 'class="bg"' not in html
    async with scope(owner) as s:
        project = await get_project(s, owner, slug)
        shot = await get_shot_by_code(s, project, "1.1")
        frame = (await s.execute(select(Frame).where(Frame.shot_id == shot.id))).scalar_one()
        project.cover_asset_id = frame.asset_id
        doc = await svc.collect(s, owner, slug)
        assert doc["cover_asset"] == str(frame.asset_id)
    covered = dossier.render_dossier(
        dossier.build_dossier_data(doc, cover_image=(_png(), "image/png"), today=date(2026, 11, 22))
    )
    assert 'class="bg" src="data:image/png;base64,' in covered
    async with scope(owner) as s:
        export, _ = await svc.request_dossier(s, owner, slug)
        export_id = export.id
    await _run(owner_factory, app_factory, storage)  # the handler loads the cover bytes
    async with scope(owner) as s:
        assert (await s.get(Export, export_id)).status == "done"
