# SPDX-License-Identifier: AGPL-3.0-or-later
"""Remote reference search and save through the MCP (ADR-026), with a fake transport: no request
ever leaves the test. Same service as the web app's routes; here only the tool wiring is checked.

Run against its own database:
    TEST_OWNER_DATABASE_URL=postgresql+asyncpg://lightwake:lightwake@localhost:5440/lightwake_test_mcp
    TEST_DATABASE_URL=postgresql+asyncpg://lightwake_app:lightwake_app@localhost:5440/lightwake_test_mcp
"""

from fastmcp.exceptions import ToolError
import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_domain.ai.transport import HttpRequest, HttpResponse
from lightwake_domain.byok import BYOK_TERMS_VERSION
from lightwake_domain.persistence.models import Job
from lightwake_domain.services import provider_keys

from .conftest import API_KEY, SECRETS_KEY
from .test_coverage_tools import _owner_session
from .test_music_tools import _seed, call

PNG = b"\x89PNG\r\n\x1a\n" + b"1" * 64


def _page(pid: str, title: str, licence: str, licence_url: str, w: int, h: int, index: int) -> dict:
    return {
        "title": f"File:{title}.jpg",
        "index": index,
        "imageinfo": [
            {
                "thumburl": f"https://upload.wikimedia.org/thumb/{pid}/640px-{title}.jpg",
                "url": f"https://upload.wikimedia.org/{pid}/{title}.jpg",
                "descriptionurl": f"https://commons.wikimedia.org/wiki/File:{title}.jpg",
                "width": w,
                "height": h,
                "extmetadata": {
                    "LicenseShortName": {"value": licence},
                    "LicenseUrl": {"value": licence_url},
                    "Artist": {"value": '<a href="//x">Ana P&eacute;rez</a>'},
                },
            }
        ],
    }


BY_SA = ("CC BY-SA 4.0", "https://creativecommons.org/licenses/by-sa/4.0")
BY_NC = ("CC BY-NC 4.0", "https://creativecommons.org/licenses/by-nc/4.0")
WM_API = "https://commons.wikimedia.org/w/api.php?"
WM_ID = "File:Harbour_at_dusk.jpg"


def _wikimedia_search() -> dict:
    return {
        "continue": {"gsroffset": 20, "continue": "gsroffset||"},
        "query": {
            "pages": {
                "1": _page("1", "Harbour_at_dusk", *BY_SA, 3000, 2000, 1),
                "2": _page("2", "Harbour_at_noon", *BY_NC, 3000, 2000, 2),
            }
        },
    }


def _wikimedia_get() -> dict:
    page = _page("1", "Harbour_at_dusk", *BY_SA, 3000, 2000, 1)
    page["imageinfo"][0]["thumburl"] = "https://upload.wikimedia.org/thumb/1/1600px-Harbour.jpg"
    return {"query": {"pages": {"1": page}}}


UNSPLASH_PHOTO = {
    "id": "us1",
    "width": 5000,
    "height": 3000,
    "color": "#112233",
    "description": "Fog over pines",
    "urls": {
        "regular": "https://images.unsplash.com/photo-us1?w=1080",
        "small": "https://images.unsplash.com/photo-us1?w=400",
    },
    "links": {
        "html": "https://unsplash.com/photos/us1",
        "download_location": "https://api.unsplash.com/photos/us1/download?ixid=abc",
    },
    "user": {"name": "Kai Berg", "links": {"html": "https://unsplash.com/@kai"}},
}


class FakeNet:
    """URL prefix (longest wins) to answer; records every request; unknown URLs fail the test."""

    def __init__(self) -> None:
        self.routes: dict[str, HttpResponse] = {}
        self.requests: list[HttpRequest] = []

    def json(self, prefix: str, data: object, status: int = 200) -> None:
        self.routes[prefix] = HttpResponse.of_json(data, status)

    async def __call__(self, request: HttpRequest) -> HttpResponse:
        self.requests.append(request)
        for prefix in sorted(self.routes, key=len, reverse=True):
            if request.url.startswith(prefix):
                return self.routes[prefix]
        raise AssertionError(f"unexpected request {request.url}")


@pytest.fixture
def references_network() -> bool:
    return True


@pytest.fixture
def net() -> FakeNet:
    return FakeNet()


@pytest.fixture
def references_transport(net: FakeNet) -> FakeNet:
    return net


async def _store_key(engines, slug: str, provider: str) -> None:
    s, actor = await _owner_session(engines, slug)
    async with s:
        # terms_accepted_by is a FK to the user who accepted
        await s.execute(
            text(
                'INSERT INTO "user" (id, name, email, "emailVerified") '
                "VALUES (:u, :u, :e, true) ON CONFLICT DO NOTHING"
            ),
            {"u": actor.user_id, "e": f"{actor.user_id}@example.org"},
        )
        await provider_keys.set_key(
            s,
            actor,
            provider,
            f"{provider}-key-123456",
            secrets_key=SECRETS_KEY,
            accepted_terms_version=BYOK_TERMS_VERSION,
        )
        await s.commit()


async def test_providers_report_the_switch_and_the_keys(connect, engines):
    async with connect(API_KEY) as c:
        slug = await _seed(c)
        before = {p["provider"]: p["status"] for p in await call(c, "reference_providers")}
        assert before["library"] == "ok" and before["wikimedia"] == "ok"
        assert "openverse" not in before
        assert before["pexels"] == "needs_key" and before["unsplash"] == "needs_key"
        await _store_key(engines, slug, "unsplash")
        after = {p["provider"]: p["status"] for p in await call(c, "reference_providers")}
        assert after["unsplash"] == "ok" and after["pexels"] == "needs_key"


async def test_remote_search_returns_licence_and_restricted_flag(connect, net):
    net.json(WM_API, _wikimedia_search())
    async with connect(API_KEY) as c:
        found = await call(
            c, "search_references", q="harbour", provider="wikimedia", orientation="landscape"
        )
        assert found["status"] == "ok" and found["has_more"]
        first, second = found["items"]
        assert first["license"]["code"] == "cc-by-sa" and first["restricted"] is False
        assert second["license"]["code"] == "cc-by-nc" and second["restricted"] is True
        assert first["author"] == "Ana Pérez" and "CC BY-SA 4.0" in first["attribution"]
        assert first["store_policy"] == "copy"
        assert "User-Agent" in net.requests[0].headers
        with pytest.raises(ToolError, match="empty query"):
            await call(c, "search_references", q="  ", provider="wikimedia")
        with pytest.raises(ToolError):
            await call(c, "search_references", q="x", provider="wikimedia", orientation="diagonal")
        # Openverse was removed (25 nov 2026): a plain unknown provider
        with pytest.raises(ToolError, match="unknown provider"):
            await call(c, "search_references", q="harbour", provider="openverse")


async def test_keyed_provider_without_a_key_is_refused_and_the_key_is_sent(connect, engines, net):
    net.json(
        "https://api.unsplash.com/search/photos?",
        {"total": 1, "total_pages": 1, "results": [UNSPLASH_PHOTO]},
    )
    async with connect(API_KEY) as c:
        slug = await _seed(c)
        with pytest.raises(ToolError, match="no key stored"):
            await call(c, "search_references", q="fog", provider="unsplash")
        assert net.requests == []
        await _store_key(engines, slug, "unsplash")
        found = await call(c, "search_references", q="fog", provider="unsplash")
        assert found["items"][0]["store_policy"] == "link"
        assert net.requests[0].headers["Authorization"] == "Client-ID unsplash-key-123456"


async def test_provider_rate_limit_is_a_tool_error(connect, net):
    net.json(WM_API, {"detail": "slow"}, status=429)
    async with connect(API_KEY) as c:
        with pytest.raises(ToolError, match="rate_limited"):
            await call(c, "search_references", q="x", provider="wikimedia")


async def test_save_copies_stores_the_licence_and_is_idempotent(connect, engines, net):
    net.routes["https://upload.wikimedia.org/thumb/1/1600px-Harbour.jpg"] = HttpResponse(200, PNG)
    net.json(WM_API, _wikimedia_get())
    async with connect(API_KEY) as c:
        slug = await _seed(c)
        out = await call(c, "save_reference_result", provider="wikimedia", id=WM_ID, tags=["Dusk"])
        assert out["stored"] == "copy" and out["created"] is True
        ref = out["reference"]
        assert ref["source"] == "https://commons.wikimedia.org/wiki/File:Harbour_at_dusk.jpg"
        assert set(ref["tags"]) == {"wikimedia", "dusk"} and "CC BY-SA 4.0" in ref["note"]
        assert "CC BY-SA 4.0" in out["license"]

        again = await call(
            c, "save_reference_result", provider="wikimedia", id=WM_ID, shot="1.1", project=slug
        )
        assert again["created"] is False and again["stored"] == "existing"
        assert again["reference"]["id"] == ref["id"]
        assert {"shot:1.1", f"project:{slug}"} <= set(again["reference"]["tags"])
        assert [r["id"] for r in await call(c, "list_references", tag="shot:1.1")] == [ref["id"]]
        # it is now in the library, so the library search finds it
        lib = await call(c, "search_references", q="harbour")
        assert [i["id"] for i in lib["items"]] == [ref["id"]]
        with pytest.raises(ToolError):
            await call(
                c,
                "save_reference_result",
                provider="wikimedia",
                id=WM_ID,
                shot="9.9",
                project=slug,
            )

    async with AsyncSession(engines) as s:
        jobs = (await s.execute(select(Job).where(Job.kind == "derive_asset"))).scalars().all()
    assert [j.payload["asset_id"] for j in jobs] == [out["asset"]]


async def test_save_unsplash_keeps_the_link_and_pings_download(connect, engines, net):
    net.json("https://api.unsplash.com/photos/us1/download", {"url": "x"})
    net.json("https://api.unsplash.com/photos/us1", UNSPLASH_PHOTO)
    async with connect(API_KEY) as c:
        slug = await _seed(c)
        await _store_key(engines, slug, "unsplash")
        out = await call(c, "save_reference_result", provider="unsplash", id="us1")
        assert out["stored"] == "link" and out["created"] is True
        assert "Unsplash" in out["license"]
        assert any("/photos/us1/download" in r.url for r in net.requests)


async def test_a_canary_key_never_comes_back_through_the_tools_or_the_logs(
    connect, engines, net, capsys, caplog
):
    """MCP half of the canary check: the key is stored, the tools list and use it against a
    provider that refuses it and echoes it; neither it nor its first eight characters show up in
    any tool answer, error, log line or in what the process printed."""
    import logging

    import structlog

    canary = "sk-ant-api03-ZQ7K2WX9PL4MN8RT5VB1cd34"
    net.json(
        "https://api.unsplash.com/search/photos?",
        {"errors": [f"Invalid access token {canary}"]},
        status=401,
    )
    seen: list[str] = []
    with caplog.at_level(logging.INFO):
        async with connect(API_KEY) as c:
            slug = await _seed(c)
            s, actor = await _owner_session(engines, slug)
            async with s:
                await provider_keys.set_key(
                    s,
                    actor,
                    "unsplash",
                    canary,
                    secrets_key=SECRETS_KEY,
                    accepted_terms_version=BYOK_TERMS_VERSION,
                )
                await s.commit()
            seen.append(str(await call(c, "reference_providers")))
            try:
                seen.append(str(await call(c, "search_references", q="fog", provider="unsplash")))
            except ToolError as exc:
                seen.append(str(exc))
            structlog.get_logger().info(
                "probe", url=f"https://h.test/v1?apikey={canary}", api_key=canary
            )
            logging.getLogger("httpx").warning("GET https://h.test/?key=%s", canary)
    out = capsys.readouterr()
    everything = "\n".join([*seen, out.out, out.err, caplog.text])
    assert net.requests, "the provider was really called with the key"
    assert canary not in everything and canary[:8] not in everything
