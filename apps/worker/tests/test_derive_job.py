# SPDX-License-Identifier: AGPL-3.0-or-later
"""`derive_asset` plumbing (ADR-028) with a fake processor: originals untouched, idempotent."""

from sqlalchemy import select

from lightwake_domain import exchange
from lightwake_domain.enums import AssetKind
from lightwake_domain.persistence.models import Asset, AssetDerivative, Job
from lightwake_domain.services import jobs, media
from lightwake_worker.handlers import HANDLERS, derive
from lightwake_worker.runner import process_one

PNG = b"\x89PNG\r\n\x1a\n" + b"1" * 32


async def _store(scope, owner, example_v0, storage):
    async with scope(owner) as s:
        project = await exchange.import_v0(s, owner, example_v0)
        asset = await media.store_asset(
            s, owner, storage, PNG, kind=AssetKind.FRAME, mime="image/png", project=project,
            original_name="1.1.png",
        )  # fmt: skip
        return asset


async def _drain(owner_factory, app_factory, storage, make_http):
    async with make_http(lambda r: None) as http:
        while await process_one(owner_factory, app_factory, storage, http, HANDLERS):
            pass


async def test_renditions_are_stored_and_recorded_once(
    scope, owner, example_v0, owner_factory, app_factory, storage, make_http, monkeypatch
):
    calls = []

    def fake(data, profiles):
        calls.append(len(profiles))
        assert data == PNG  # the processor gets the original bytes
        return [(p, f"{p.name}".encode(), p.width, 100, {"ssim2": 85.0}) for p in profiles]

    monkeypatch.setitem(derive.PROCESSORS, "image", fake)
    original = await _store(scope, owner, example_v0, storage)
    await _drain(owner_factory, app_factory, storage, make_http)
    async with scope(owner) as s:
        job = (await s.execute(select(Job).where(Job.kind == "derive_asset"))).scalar_one()
        assert job.status == "done", job.error
        rows = (await s.execute(select(AssetDerivative))).scalars().all()
        derived = (await s.execute(select(Asset).where(Asset.origin == "derived"))).scalars().all()
        assert len(rows) == len(derived) == calls[0] > 0
        assert all(a.project_id == original.project_id and a.kind == "frame" for a in derived)
        assert await storage.get(original.key) == PNG  # the original is never touched
        # a second job finds everything made and does nothing
        await jobs.enqueue(s, owner, "derive_asset", {"asset_id": str(original.id)})
    await _drain(owner_factory, app_factory, storage, make_http)
    assert calls == [calls[0]]
    async with scope(owner) as s:
        assert len((await s.execute(select(AssetDerivative))).scalars().all()) == calls[0]


async def test_a_family_without_processor_is_skipped(
    scope, owner, example_v0, owner_factory, app_factory, storage, make_http, monkeypatch
):
    monkeypatch.delitem(derive.PROCESSORS, "image", raising=False)
    await _store(scope, owner, example_v0, storage)
    await _drain(owner_factory, app_factory, storage, make_http)
    async with scope(owner) as s:
        job = (await s.execute(select(Job).where(Job.kind == "derive_asset"))).scalar_one()
        assert job.status == "done" and "no processor" in job.result["skipped"]


async def test_a_gear_photo_without_project_gets_real_w320_and_w640_renditions(
    scope, owner, owner_factory, app_factory, storage, make_http
):
    import io

    from PIL import Image

    from lightwake_domain.schemas import GearItemIn
    from lightwake_domain.services import gear as gear_svc
    from lightwake_domain.services import gear_photo

    out = io.BytesIO()
    Image.new("RGB", (900, 600), (40, 120, 200)).save(out, "PNG")
    original = out.getvalue()
    async with scope(owner) as s:
        item = await gear_svc.create_item(s, owner, GearItemIn(category="lens", name="Zoom"))
        await s.flush()
        done = await gear_photo.store_photo(
            s, owner, storage, item.id, original, mime="image/png", original_name="zoom.png"
        )
        photo_id = done.photo_asset_id
    await _drain(owner_factory, app_factory, storage, make_http)
    async with scope(owner) as s:
        job = (await s.execute(select(Job).where(Job.kind == "derive_asset"))).scalar_one()
        assert job.status == "done", job.error
        names = {r.profile for r in (await s.execute(select(AssetDerivative))).scalars()}
        assert {"img.avif.w320", "img.avif.w640", "img.webp.w320", "img.webp.w640"} <= names
        derived = (await s.execute(select(Asset).where(Asset.origin == "derived"))).scalars().all()
        assert derived and all(a.project_id is None and a.kind == "gear_photo" for a in derived)
        assert await storage.get((await s.get(Asset, photo_id)).key) == original


async def test_a_heic_capture_gets_real_renditions_and_keeps_its_original(
    scope, owner, example_v0, owner_factory, app_factory, storage, make_http
):
    """ADR-044: a HEIC upload is stored intact and the worker derives AVIF/WebP from it."""
    from pathlib import Path

    heic = (Path(__file__).parent / "fixtures" / "sample.heic").read_bytes()
    async with scope(owner) as s:
        project = await exchange.import_v0(s, owner, example_v0)
        original = await media.store_asset(
            s, owner, storage, heic, kind=AssetKind.FRAME, mime="image/heic", project=project,
            original_name="IMG_0001.HEIC",
        )  # fmt: skip
    await _drain(owner_factory, app_factory, storage, make_http)
    async with scope(owner) as s:
        job = (await s.execute(select(Job).where(Job.kind == "derive_asset"))).scalar_one()
        assert job.status == "done", job.error
        assert "skipped" not in (job.result or {})
        names = {r.profile for r in (await s.execute(select(AssetDerivative))).scalars()}
        assert {"img.avif.w320", "img.webp.w320"} <= names
        assert await storage.get(original.key) == heic  # the original is never touched
