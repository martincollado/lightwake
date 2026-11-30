# SPDX-License-Identifier: AGPL-3.0-or-later
"""`download_asset`: a URL registered with register_asset becomes an asset of the project."""

import httpx
import pytest
from sqlalchemy import delete, select

from lightwake_domain import exchange
from lightwake_domain.enums import AssetKind
from lightwake_domain.persistence.models import Asset, Job
from lightwake_domain.services import assets as assets_svc
from lightwake_worker.handlers import HANDLERS, generation
from lightwake_worker.runner import process_one

PNG = b"\x89PNG\r\n\x1a\n" + b"x" * 20
URL = "https://cdn.example.test/a.png"


@pytest.fixture(autouse=True)
def _dns(monkeypatch):
    async def resolve(host, port):
        return ["93.184.216.34"]

    monkeypatch.setattr(generation, "_resolve", resolve)


async def _run(scope, owner, example_v0, owner_factory, app_factory, storage, make_http, hosts):
    async with scope(owner) as s:
        project = await exchange.import_v0(s, owner, example_v0)
        _, job = await assets_svc.register_asset(
            s, owner, storage, project.slug, AssetKind.REFERENCE, url=URL, original_name="a.png"
        )
        assert job is not None
        slug = project.slug

    def handler(request):
        return httpx.Response(200, content=PNG, headers={"content-type": "image/png"})

    async with make_http(handler) as http:
        await process_one(owner_factory, app_factory, storage, http, HANDLERS, download_hosts=hosts)
    return slug


async def test_download_asset_stores_and_registering_again_returns_it(
    scope, owner, example_v0, owner_factory, app_factory, storage, make_http
):
    slug = await _run(
        scope, owner, example_v0, owner_factory, app_factory, storage, make_http,
        {"asset": ["cdn.example.test"]},
    )  # fmt: skip
    async with scope(owner) as s:
        job = (await s.execute(select(Job))).scalar_one()
        assert job.status == "done", job.error
        asset = (await s.execute(select(Asset))).scalar_one()
        assert asset.kind == "reference" and asset.original_name == "a.png"
        assert await storage.exists(asset.key)
        again, queued = await assets_svc.register_asset(
            s, owner, storage, slug, AssetKind.REFERENCE, url=URL
        )
        assert queued is None and again is not None and again.id == asset.id
        await s.execute(delete(Job))


async def test_download_asset_refuses_hosts_not_listed(
    scope, owner, example_v0, owner_factory, app_factory, storage, make_http
):
    await _run(scope, owner, example_v0, owner_factory, app_factory, storage, make_http, {})
    async with scope(owner) as s:
        job = (await s.execute(select(Job))).scalar_one()
        assert "DownloadRefused" in (job.error or "")
        assert not (await s.execute(select(Asset))).scalars().all()
        await s.execute(delete(Job))
