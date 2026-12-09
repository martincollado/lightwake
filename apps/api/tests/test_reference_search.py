# SPDX-License-Identifier: AGPL-3.0-or-later
"""Reference search routes (ADR-026) with fake transports.

Run against its own database:
    TEST_OWNER_DATABASE_URL=postgresql+asyncpg://lightwake:lightwake@localhost:5440/lightwake_test_refsearch
    TEST_DATABASE_URL=postgresql+asyncpg://lightwake_app:lightwake_app@localhost:5440/lightwake_test_refsearch
"""

import copy
from urllib.parse import parse_qs, urlsplit

import pytest

from lightwake_domain.ai.transport import HttpResponse

from .conftest import ACCEPT
from .reference_fixtures import (
    JPEG,
    PEXELS_PHOTO,
    PEXELS_SEARCH,
    PNG,
    UNSPLASH_PHOTO,
    UNSPLASH_SEARCH,
    WIKIMEDIA_GET,
    WIKIMEDIA_SEARCH,
    FakeNet,
)


@pytest.fixture(scope="module")
def app(client):
    from lightwake_api.main import app

    return app


@pytest.fixture
def net(app):
    from lightwake_api.providers import get_transport

    fake = FakeNet()
    app.dependency_overrides[get_transport] = lambda: fake
    app.state.settings.references_network_enabled = True
    yield fake
    app.dependency_overrides.pop(get_transport, None)
    app.state.settings.references_network_enabled = False


@pytest.fixture(autouse=True)
def _forget_blocked():
    from lightwake_domain.references import service

    service._blocked_until.clear()
    yield
    service._blocked_until.clear()


@pytest.fixture(scope="module")
async def viewer(make_member):
    return await make_member("viewer")


async def store_key(client, provider: str) -> None:
    r = await client.put(
        f"/v1/settings/provider-keys/{provider}",
        json={**ACCEPT, "api_key": f"{provider}-key-123456"},
    )
    assert r.status_code in (200, 201), r.text


async def derive_jobs_for(asset_id: str) -> list:
    from sqlalchemy import select
    from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

    from lightwake_domain.persistence.models import Job

    from . import conftest

    engine = create_async_engine(conftest.OWNER)
    async with AsyncSession(engine) as s:
        rows = (await s.execute(select(Job).where(Job.kind == "derive_asset"))).scalars().all()
    await engine.dispose()
    return [j for j in rows if (j.payload or {}).get("asset_id") == asset_id]


async def add_rendition(app, original: str, profile: str, width: int, data: bytes) -> None:
    """A stored rendition of `original`, as the worker would have recorded it."""
    import uuid

    from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

    from lightwake_domain.persistence.models import Asset, AssetDerivative

    from . import conftest

    engine = create_async_engine(conftest.OWNER)
    async with AsyncSession(engine) as s, s.begin():
        src = await s.get(Asset, uuid.UUID(original))
        key, sha = await app.state.storage.put(src.workspace_id, data, ".avif")
        derived = Asset(
            workspace_id=src.workspace_id, kind="reference", key=key, sha256=sha,
            mime="image/avif", bytes=len(data), width=width, origin="derived",
        )  # fmt: skip
        s.add(derived)
        await s.flush()
        s.add(
            AssetDerivative(
                workspace_id=src.workspace_id,
                original_asset_id=src.id,
                profile=profile,
                profile_version=1,
                asset_id=derived.id,
                metrics={},
            )
        )
    await engine.dispose()


async def test_offline_by_default_makes_no_request(client, app):
    assert app.state.settings.references_network_enabled is False
    r = await client.get("/v1/references/search", params={"q": "harbour", "provider": "wikimedia"})
    assert r.status_code == 200
    assert r.json()["status"] == "offline" and r.json()["items"] == []
    status = {
        p["provider"]: p["status"]
        for p in (await client.get("/v1/references/search/providers")).json()
    }
    assert status["library"] == "ok" and status["wikimedia"] == "offline"
    assert "openverse" not in status


async def test_wikimedia_search_html_stripped_and_orientation_filtered(client, net):
    net.json("https://commons.wikimedia.org/w/api.php?", WIKIMEDIA_SEARCH)
    r = await client.get("/v1/references/search", params={"q": "bay", "provider": "wikimedia"})
    items = r.json()["items"]
    assert [i["id"] for i in items] == ["File:Golden_hour_over_the_bay.jpg", "File:Tall_tower.png"]
    assert items[0]["author"] == "Luis & Co" and items[0]["license"]["code"] == "cc-by-sa"
    assert items[1]["license"]["code"] == "pdm"
    assert r.json()["has_more"] is True
    r = await client.get(
        "/v1/references/search",
        params={"q": "bay", "provider": "wikimedia", "orientation": "portrait"},
    )
    assert [i["title"] for i in r.json()["items"]] == ["Tall tower"]
    assert net.requests[0].headers["User-Agent"].startswith("lightwake/")


async def test_keyed_providers_need_a_stored_key(client, net):
    r = await client.get("/v1/references/search", params={"q": "x", "provider": "pexels"})
    assert r.status_code == 422 and r.headers["content-type"].startswith("application/problem+json")
    status = {
        p["provider"]: p["status"]
        for p in (await client.get("/v1/references/search/providers")).json()
    }
    assert status["pexels"] == "needs_key" and status["wikimedia"] == "ok"
    assert net.requests == []

    await store_key(client, "pexels")
    net.json("https://api.pexels.com/v1/search?", PEXELS_SEARCH)
    r = await client.get(
        "/v1/references/search",
        params={"q": "street", "provider": "pexels", "orientation": "portrait", "color": "teal"},
    )
    assert r.status_code == 200
    req = net.requests[0]
    assert req.headers["Authorization"] == "pexels-key-123456"
    q = parse_qs(urlsplit(req.url).query)
    assert q["orientation"] == ["portrait"] and q["color"] == ["turquoise"]
    item = r.json()["items"][0]
    assert item["license"]["code"] == "pexels" and item["color"] == "#3A4B5C"


async def test_unsplash_search_attribution_has_utm(client, net):
    await store_key(client, "unsplash")
    net.json("https://api.unsplash.com/search/photos?", UNSPLASH_SEARCH)
    r = await client.get("/v1/references/search", params={"q": "fog", "provider": "unsplash"})
    item = r.json()["items"][0]
    assert item["store_policy"] == "link"
    assert "utm_source=lightwake" in item["source_url"]
    assert "utm_medium=referral" in item["author_url"]
    assert net.requests[0].headers["Authorization"] == "Client-ID unsplash-key-123456"


async def test_rate_limit_is_a_429_problem(client, net):
    net.json("https://commons.wikimedia.org/w/api.php?", {"detail": "slow"}, status=429)
    r = await client.get("/v1/references/search", params={"q": "x", "provider": "wikimedia"})
    assert r.status_code == 429
    assert r.json()["code"] == "rate_limited"


CF_PAGE = (
    b"<!DOCTYPE html><html><head><title>Just a moment...</title></head>"
    b'<body><script src="/cdn-cgi/challenge-platform/x"></script></body></html>'
)
CF_HEADERS = {"server": "cloudflare", "cf-ray": "8abc-FRA", "cf-mitigated": "challenge"}


async def test_blocked_provider_is_a_200_with_status_blocked_and_is_remembered(client, net):
    net.on("https://commons.wikimedia.org/w/api.php?", HttpResponse(403, CF_PAGE, CF_HEADERS))
    r = await client.get("/v1/references/search", params={"q": "harbour", "provider": "wikimedia"})
    assert r.status_code == 200
    assert r.json()["status"] == "blocked" and r.json()["items"] == []
    status = {
        p["provider"]: p["status"]
        for p in (await client.get("/v1/references/search/providers")).json()
    }
    assert status["wikimedia"] == "blocked" and status["library"] == "ok"
    # a later successful search clears the memory
    net.json("https://commons.wikimedia.org/w/api.php?", copy.deepcopy(WIKIMEDIA_SEARCH))
    ok = await client.get("/v1/references/search", params={"q": "harbour", "provider": "wikimedia"})
    assert ok.json()["status"] == "ok"
    status = {
        p["provider"]: p["status"]
        for p in (await client.get("/v1/references/search/providers")).json()
    }
    assert status["wikimedia"] == "ok"


async def test_blocked_memory_expires(client, net, monkeypatch):
    from lightwake_domain.references import service

    net.on("https://commons.wikimedia.org/w/api.php?", HttpResponse(403, CF_PAGE, CF_HEADERS))
    await client.get("/v1/references/search", params={"q": "x", "provider": "wikimedia"})
    assert service.is_recently_blocked("wikimedia")
    now = service.time.monotonic()
    monkeypatch.setattr(service.time, "monotonic", lambda: now + service.BLOCKED_TTL_S + 1)
    assert not service.is_recently_blocked("wikimedia")


async def test_json_403_from_a_keyed_provider_is_still_a_provider_error(client, net):
    await store_key(client, "pexels")
    net.json("https://api.pexels.com/v1/search", {"error": "bad key"}, status=403)
    r = await client.get("/v1/references/search", params={"q": "x", "provider": "pexels"})
    assert r.status_code == 502 and r.json()["code"] == "provider_error"


async def test_save_from_a_blocked_provider_says_so(client, net):
    net.on("https://commons.wikimedia.org/w/api.php", HttpResponse(403, CF_PAGE, CF_HEADERS))
    r = await client.post(
        "/v1/references/search/save",
        json={"provider": "wikimedia", "id": "File:Golden_hour_over_the_bay.jpg"},
    )
    assert r.status_code == 502 and r.json()["code"] == "provider_blocked"


async def test_bad_filters_and_unknown_provider(client, net):
    for params in (
        {"q": "x", "provider": "nope"},
        {"q": "x", "provider": "openverse"},  # removed on 25 nov 2026: a normal unknown provider
        {"q": "x", "provider": "wikimedia", "orientation": "diagonal"},
        {"q": "x", "provider": "wikimedia", "color": "ultraviolet"},
        {"q": "  ", "provider": "wikimedia"},
    ):
        assert (await client.get("/v1/references/search", params=params)).status_code == 422


async def test_viewer_cannot_search_or_save(client, viewer, net):
    assert (
        await client.get("/v1/references/search", params={"q": "x"}, headers=viewer)
    ).status_code == 403
    r = await client.post(
        "/v1/references/search/save",
        json={"provider": "wikimedia", "id": "File:Golden_hour_over_the_bay.jpg"},
        headers=viewer,
    )
    assert r.status_code == 403


async def test_save_wikimedia_uses_large_thumbnail_host_allowlist(client, net):
    net.json("https://commons.wikimedia.org/w/api.php?", WIKIMEDIA_GET)
    net.on("https://upload.wikimedia.org/thumb/9/1600px-Golden.jpg", HttpResponse(200, JPEG))
    r = await client.post(
        "/v1/references/search/save",
        json={"provider": "wikimedia", "id": "File:Golden_hour_over_the_bay.jpg"},
    )
    assert r.status_code == 201, r.text
    assert r.json()["stored"] == "copy"
    assert "iiurlwidth=1600" in net.requests[0].url


async def test_save_wikimedia_accepts_the_thumb_host(client, net):
    # Commons moved scaled thumbnails to thumb.wikimedia.org in 2026
    moved = copy.deepcopy(WIKIMEDIA_GET)
    for page in moved["query"]["pages"].values():
        page["title"] = "File:Golden_hour_thumb_host.jpg"  # not saved by an earlier test
        for info in page["imageinfo"]:
            info["thumburl"] = info["thumburl"].replace("upload.", "thumb.")
            info["descriptionurl"] = "https://commons.wikimedia.org/wiki/File:Golden_thumb_host.jpg"
    net.json("https://commons.wikimedia.org/w/api.php?", moved)
    net.on("https://thumb.wikimedia.org/thumb/9/1600px-Golden.jpg", HttpResponse(200, JPEG))
    r = await client.post(
        "/v1/references/search/save",
        json={"provider": "wikimedia", "id": "File:Golden_hour_thumb_host.jpg"},
    )
    assert r.status_code == 201, r.text
    assert r.json()["stored"] == "copy"


async def test_save_rejects_non_image_and_foreign_hosts(client, net):
    net.json("https://api.pexels.com/v1/photos/555", PEXELS_PHOTO)
    await store_key(client, "pexels")
    net.on(
        "https://images.pexels.com/photos/555/large2x.jpg", HttpResponse(200, b"<html>no</html>")
    )
    r = await client.post("/v1/references/search/save", json={"provider": "pexels", "id": "555"})
    assert r.status_code == 422
    # a redirect to a host outside the list is refused
    net.on(
        "https://images.pexels.com/photos/555/large2x.jpg",
        HttpResponse(302, b"", {"Location": "https://evil.example/x.png"}),
    )
    r = await client.post("/v1/references/search/save", json={"provider": "pexels", "id": "555"})
    assert r.status_code == 422
    assert all("evil.example" not in q.url for q in net.requests)


async def test_save_pexels_with_shot_tag_and_follows_allowed_redirect(client, net):
    net.json("https://api.pexels.com/v1/photos/555", PEXELS_PHOTO)
    net.on(
        "https://images.pexels.com/photos/555/large2x.jpg",
        HttpResponse(301, b"", {"location": "https://images.pexels.com/photos/555/final.jpg"}),
    )
    net.on("https://images.pexels.com/photos/555/final.jpg", HttpResponse(200, PNG))
    pr = await client.post("/v1/projects", json={"title": "Refs project"})
    slug = pr.json()["slug"]
    r = await client.post(
        "/v1/references/search/save",
        json={"provider": "pexels", "id": "555", "shot": "9.9", "project": slug},
    )
    assert r.status_code == 404  # no such shot: nothing is saved
    assert (await client.get("/v1/references", params={"tag": "pexels"})).json() == []
    r = await client.post("/v1/references/search/save", json={"provider": "pexels", "id": "555"})
    assert r.status_code == 201 and r.json()["stored"] == "copy"


async def test_save_unsplash_keeps_link_only_and_pings_download(client, net):
    await store_key(client, "unsplash")
    net.json("https://api.unsplash.com/photos/us1/download", {"url": "x"})
    net.json("https://api.unsplash.com/photos/us1", UNSPLASH_PHOTO)
    r = await client.post("/v1/references/search/save", json={"provider": "unsplash", "id": "us1"})
    assert r.status_code == 201, r.text
    assert r.json()["stored"] == "link"
    assert await derive_jobs_for(r.json()["reference"]["asset"]) == []  # hotlinked: nothing to make
    urls = [q.url for q in net.requests]
    assert any("/photos/us1/download" in u for u in urls)
    assert not any("images.unsplash.com" in u for u in urls)  # nothing downloaded
    asset = r.json()["reference"]["asset"]
    img = await client.get(f"/v1/assets/{asset}", follow_redirects=False)
    assert img.status_code == 307 and img.headers["location"].startswith(
        "https://images.unsplash.com/"
    )


async def test_library_search_and_tagging(client, net):
    r = await client.post(
        "/v1/references/upload",
        files={"file": ("a.png", PNG, "image/png")},
        data={"title": "Warm window light", "tags": "light"},
    )
    ref_id = r.json()["id"]
    found = (
        await client.get("/v1/references/search", params={"q": "window", "provider": "library"})
    ).json()
    assert [i["id"] for i in found["items"]] == [ref_id] and found["items"][0]["asset_id"]
    by_tag = (
        await client.get("/v1/references/search", params={"q": "light", "provider": "library"})
    ).json()
    assert ref_id in [i["id"] for i in by_tag["items"]]
    t = await client.post(
        "/v1/references/search/save", json={"provider": "library", "id": ref_id, "shot": "2.1"}
    )
    assert "shot:2.1" in t.json()["reference"]["tags"] and t.json()["stored"] == "existing"
    assert net.requests == []


async def test_save_while_offline_is_refused_without_requests(client, app):
    assert app.state.settings.references_network_enabled is False
    r = await client.post(
        "/v1/references/search/save",
        json={"provider": "wikimedia", "id": "File:Golden_hour_over_the_bay.jpg"},
    )
    assert r.status_code == 422 and r.json()["code"] == "references_offline"


async def test_unsplash_ping_failure_does_not_lose_the_save(client, net):
    await store_key(client, "unsplash")
    photo = {
        **UNSPLASH_PHOTO,
        "id": "us2",
        "links": {
            "html": "https://unsplash.com/photos/us2",
            "download_location": "https://api.unsplash.com/photos/us2/download?ixid=z",
        },
    }
    net.json("https://api.unsplash.com/photos/us2/download", {}, status=500)
    net.json("https://api.unsplash.com/photos/us2", photo)
    r = await client.post("/v1/references/search/save", json={"provider": "unsplash", "id": "us2"})
    assert r.status_code == 201 and r.json()["stored"] == "link"


async def test_saved_reference_queues_renditions_and_w_picks_the_narrowest_wide_enough(
    client, app, net
):
    fresh = copy.deepcopy(WIKIMEDIA_GET)  # a page no earlier test has saved
    for page in fresh["query"]["pages"].values():
        page["title"] = "File:Renditions_probe.jpg"
        for info in page["imageinfo"]:
            info["thumburl"] = "https://upload.wikimedia.org/thumb/9/1600px-Probe.jpg"
            info["descriptionurl"] = "https://commons.wikimedia.org/wiki/File:Renditions_probe.jpg"
    net.json("https://commons.wikimedia.org/w/api.php?", fresh)
    net.on("https://upload.wikimedia.org/thumb/9/1600px-Probe.jpg", HttpResponse(200, JPEG))
    r = await client.post(
        "/v1/references/search/save",
        json={"provider": "wikimedia", "id": "File:Renditions_probe.jpg"},
    )
    assert r.status_code == 201, r.text
    asset = r.json()["reference"]["asset"]
    assert len(await derive_jobs_for(asset)) == 1  # queued with the save, for the worker

    accept = {"accept": "image/avif,image/webp,*/*"}
    # not made yet: the original, with a short cache so a browser does not keep it for a day
    early = await client.get(f"/v1/assets/{asset}?w=640", headers=accept)
    assert early.content == JPEG and early.headers["content-type"] == "image/jpeg"
    assert early.headers["cache-control"] == "private, max-age=60"

    await add_rendition(app, asset, "img.avif.w320", 320, b"a" * 10)
    await add_rendition(app, asset, "img.avif.w640", 640, b"b" * 20)
    await add_rendition(app, asset, "img.avif.w1920", 1920, b"c" * 30)
    for w, want in ((640, b"b" * 20), (300, b"a" * 10), (641, b"c" * 30), (None, b"c" * 30)):
        got = await client.get(f"/v1/assets/{asset}" + (f"?w={w}" if w else ""), headers=accept)
        assert got.content == want and got.headers["content-type"] == "image/avif"
        assert got.headers["cache-control"] == "private, max-age=86400"
        assert "Accept" in got.headers["vary"]
    # a client without AVIF/WebP, or asking for the original, still gets the file as fetched
    for url, hdr in ((f"/v1/assets/{asset}?w=640", {"accept": "image/png"}),
                     (f"/v1/assets/{asset}?w=640&original=true", accept)):  # fmt: skip
        got = await client.get(url, headers=hdr)
        assert got.content == JPEG


async def test_removed_provider_is_an_unknown_provider_everywhere(client, net):
    r = await client.get("/v1/references/search", params={"q": "x", "provider": "openverse"})
    assert r.status_code == 422 and r.json()["code"] == "validation_error"
    r = await client.post(
        "/v1/references/search/save", json={"provider": "openverse", "id": "ov-1"}
    )
    assert r.status_code == 422
    names = [p["provider"] for p in (await client.get("/v1/references/search/providers")).json()]
    assert names == ["library", "wikimedia", "pexels", "unsplash"]
    assert net.requests == []


async def test_reference_saved_from_openverse_still_lists_with_its_attribution(client, net):
    up = await client.post(
        "/v1/references/upload",
        files={"file": ("ov.png", PNG, "image/png")},
        data={"title": "Legacy harbour"},
    )
    saved = await client.post(
        "/v1/references",
        json={
            "asset_id": up.json()["asset"],
            "title": "Legacy harbour",
            "source": "https://www.flickr.com/photos/ana/1",
            "tags": ["openverse", "legacyov"],
            "note": '"Harbour" by Ana Pérez (CC BY-SA 4.0 — https://creativecommons.org/licenses/by-sa/4.0/) via Openverse',
        },
    )
    assert saved.status_code == 201, saved.text
    listed = (await client.get("/v1/references", params={"tag": "openverse"})).json()
    assert [x["id"] for x in listed] == [saved.json()["id"]]
    assert "CC BY-SA 4.0" in listed[0]["note"] and listed[0]["source"].startswith(
        "https://www.flickr"
    )
    found = (
        await client.get("/v1/references/search", params={"q": "legacyov", "provider": "library"})
    ).json()
    item = found["items"][0]
    assert item["provider"] == "library" and "openverse" in item["tags"]
    assert "Openverse" in item["attribution"] and item["source_url"].startswith(
        "https://www.flickr"
    )
    assert net.requests == []
