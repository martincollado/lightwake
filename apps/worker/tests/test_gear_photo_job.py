# SPDX-License-Identifier: AGPL-3.0-or-later
"""`fetch_gear_photo`: a pasted link becomes the photo of a piece, behind the SSRF guard.

A fake DNS (`_resolve`) and an httpx MockTransport stand in for the network: nothing here opens a
socket. Refusals finish the job with a reason (no retry); the happy path stores our own asset and
queues the renditions through the existing `derive_asset` job."""

import io
import uuid

import httpx
from PIL import Image
import pytest
from sqlalchemy import select

from lightwake_domain.persistence.models import Asset, AuditEntry, GearItem, Job
from lightwake_domain.schemas import GearItemIn
from lightwake_domain.services import gear as gear_svc
from lightwake_domain.services import gear_photo
from lightwake_worker.handlers import HANDLERS, generation
from lightwake_worker.handlers import gear_photo as handler
from lightwake_worker.runner import process_one

URL = "https://cdn.example.test/lens.png"


def _image(fmt: str = "PNG", size: tuple[int, int] = (120, 90)) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, (30, 90, 160)).save(out, fmt)
    return out.getvalue()


@pytest.fixture(autouse=True)
def _network(monkeypatch):
    async def resolve(host, port):
        return {"private.test": ["10.0.0.5"], "loopback6.test": ["::1"]}.get(
            host, ["93.184.216.34"]
        )

    monkeypatch.setattr(handler, "_resolve", resolve)
    monkeypatch.setattr(handler, "network_enabled", lambda: True)


async def _queue(scope, owner, url=URL) -> str:
    async with scope(owner) as s:
        item = await gear_svc.create_item(s, owner, GearItemIn(category="lens", name="Zoom"))
        await s.flush()
        await gear_photo.request_from_url(s, owner, item.id, url, network_enabled=True)
        return str(item.id)


async def _run(owner_factory, app_factory, storage, make_http, handle):
    async with make_http(handle) as http:
        await process_one(owner_factory, app_factory, storage, http, HANDLERS)


async def _outcome(scope, owner, item_id):
    async with scope(owner) as s:
        job = (await s.execute(select(Job).where(Job.kind == "fetch_gear_photo"))).scalar_one()
        item = await s.get(GearItem, uuid.UUID(item_id))
        return job, item.photo_asset_id


async def _refused(scope, owner, owner_factory, app_factory, storage, make_http, url, handle):
    item_id = await _queue(scope, owner, url)
    await _run(owner_factory, app_factory, storage, make_http, handle)
    job, photo = await _outcome(scope, owner, item_id)
    assert job.status == "done" and job.attempts == 1  # a refusal is final, not retried
    assert photo is None
    assert (job.result or {}).get("refused")
    return job.result["refused"]


def _never(request):
    raise AssertionError(f"a request left the worker: {request.url}")


async def test_happy_path_stores_our_own_asset_and_queues_the_renditions(
    scope, owner, owner_factory, app_factory, storage, make_http
):
    png = _image()
    item_id = await _queue(scope, owner)
    seen = []

    def handle(request):
        seen.append(request)
        # the content type lies: only the bytes count
        return httpx.Response(200, content=png, headers={"content-type": "text/html"})

    await _run(owner_factory, app_factory, storage, make_http, handle)
    job, photo = await _outcome(scope, owner, item_id)
    assert job.status == "done", job.error
    assert job.result["mime"] == "image/png" and job.result["width"] == 120
    assert seen[0].url.host == "93.184.216.34"  # pinned to the vetted address
    assert seen[0].headers["host"] == "cdn.example.test"
    async with scope(owner) as s:
        asset = await s.get(Asset, photo)
        assert (
            asset.kind == "gear_photo" and asset.project_id is None and asset.origin == "uploaded"
        )
        assert asset.original_name == "https://cdn.example.test/lens.png"  # the attribution
        assert await storage.get(asset.key) == png  # the original, untouched
        derive = (await s.execute(select(Job).where(Job.kind == "derive_asset"))).scalar_one()
        assert derive.payload["asset_id"] == str(photo)
        audit = (
            await s.execute(select(AuditEntry).where(AuditEntry.action == "gear.photo_source"))
        ).scalar_one()
        assert audit.detail["url"] == URL


@pytest.mark.parametrize(
    "url",
    [
        "http://private.test/a.png",
        "http://169.254.169.254/latest/meta-data/",
        "http://127.0.0.1:8000/a.png",
        "http://[::1]/a.png",
        "http://loopback6.test/a.png",
        "http://[::ffff:10.0.0.1]/a.png",
        "http://10.1.2.3/a.png",
        "http://192.168.0.9/a.png",
    ],
)
async def test_a_non_public_address_is_refused_before_any_request(
    scope, owner, owner_factory, app_factory, storage, make_http, url
):
    reason = await _refused(
        scope, owner, owner_factory, app_factory, storage, make_http, url, _never
    )
    assert "non-public" in reason


async def test_a_redirect_to_a_private_address_is_refused(
    scope, owner, owner_factory, app_factory, storage, make_http
):
    def handle(request):
        return httpx.Response(302, headers={"location": "http://169.254.169.254/x.png"})

    reason = await _refused(
        scope, owner, owner_factory, app_factory, storage, make_http, URL, handle
    )
    assert "non-public" in reason


async def test_more_than_three_redirects_are_refused(
    scope, owner, owner_factory, app_factory, storage, make_http
):
    def handle(request):
        return httpx.Response(302, headers={"location": "/again.png"})

    reason = await _refused(
        scope, owner, owner_factory, app_factory, storage, make_http, URL, handle
    )
    assert "redirects" in reason


@pytest.mark.parametrize(
    "body",
    [
        b"<html>not an image</html>",
        b'<svg xmlns="http://www.w3.org/2000/svg" width="200" height="200"/>',
        _image("PNG")[:60],  # truncated
        _image("GIF"),  # a real image, but not one we keep
        _image("PNG", (20, 20)),  # too small
    ],
    ids=["html", "svg", "truncated", "gif", "tiny"],
)
async def test_bytes_that_are_not_a_usable_image_are_refused(
    scope, owner, owner_factory, app_factory, storage, make_http, body
):
    def handle(request):
        # even a lying image/png header does not help
        return httpx.Response(200, content=body, headers={"content-type": "image/png"})

    await _refused(scope, owner, owner_factory, app_factory, storage, make_http, URL, handle)


async def test_a_download_over_the_size_cap_is_refused_while_streaming(
    scope, owner, owner_factory, app_factory, storage, make_http, monkeypatch
):
    monkeypatch.setattr(handler, "MAX_UPLOAD", 1000)

    async def chunks():
        yield b"x" * 600
        yield b"x" * 600

    def handle(request):  # no Content-Length to trust: the stream is what is counted
        return httpx.Response(200, content=chunks())

    reason = await _refused(
        scope, owner, owner_factory, app_factory, storage, make_http, URL, handle
    )
    assert "too large" in reason


async def test_the_switch_off_refuses_even_a_queued_job(
    scope, owner, owner_factory, app_factory, storage, make_http, monkeypatch
):
    monkeypatch.setattr(handler, "network_enabled", lambda: False)
    reason = await _refused(
        scope, owner, owner_factory, app_factory, storage, make_http, URL, _never
    )
    assert "turned off" in reason


def test_the_resolver_seam_is_the_one_the_generation_guard_uses():
    assert handler._public("93.184.216.34") and not handler._public("fe80::1")
    assert generation._public is handler._public
