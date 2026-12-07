# SPDX-License-Identifier: AGPL-3.0-or-later
"""Audit regressions: SSRF guards on result downloads and a malformed export id."""

import asyncio

import httpx
import pytest
from sqlalchemy import delete, select, update

from lightwake_domain import exchange
from lightwake_domain.persistence.models import Asset, Generation, Job
from lightwake_domain.services import jobs
from lightwake_worker.handlers import HANDLERS, generation
from lightwake_worker.runner import process_one

PNG = b"\x89PNG\r\n\x1a\n" + b"x" * 20
HOSTS = {"gemini": ["cdn.example.test", "*.files.example.test"]}
URL = "https://cdn.example.test/a.png"


@pytest.fixture
def dns(monkeypatch):
    """host -> addresses; default is a public address. Tests never touch real DNS."""
    table: dict[str, list[str]] = {}

    async def resolve(host, port):
        return table.get(host, ["93.184.216.34"])

    monkeypatch.setattr(generation, "_resolve", resolve)
    return table


@pytest.fixture
def download(scope, owner, example_v0, owner_factory, app_factory, storage, make_http):
    """download(url, handler) -> (job, assets) after one worker pass."""

    async def run(url, handler):
        async with scope(owner) as s:
            project = await exchange.import_v0(s, owner, example_v0)
            gen = Generation(
                workspace_id=owner.workspace_id,
                project_id=project.id,
                provider="gemini",
                kind="image",
                target={},
                params={},
                status="approved",
            )
            s.add(gen)
            await s.flush()
            await jobs.enqueue(
                s, owner, "download_generation", {"generation_id": str(gen.id), "url": url}
            )
        async with make_http(handler) as http:
            await process_one(
                owner_factory, app_factory, storage, http, HANDLERS, download_hosts=HOSTS
            )
        async with scope(owner) as s:
            job = (await s.execute(select(Job))).scalar_one()
            assets = list((await s.execute(select(Asset))).scalars())
            await s.execute(delete(Job))
        return job, assets

    return run


def ok(request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, content=PNG, headers={"content-type": "image/png"})


@pytest.mark.parametrize(
    "url",
    [
        "https://evil.example.org/a.png",  # host not on the allowlist
        "http://cdn.example.test/a.png",  # not https
        "https://169.254.169.254/latest/meta-data",  # metadata IP literal
        "https://cdn.example.test.evil.org/a.png",  # suffix trick
    ],
)
async def test_urls_outside_the_allowlist_are_refused(url, dns, download):
    called = []

    def handler(request):
        called.append(request)
        return ok(request)

    job, assets = await download(url, handler)
    assert not called and not assets
    assert "DownloadRefused" in (job.error or "")


@pytest.mark.parametrize(
    "address", ["127.0.0.1", "10.0.0.5", "169.254.169.254", "192.168.1.1", "::1", "fd00::1"]
)
async def test_allowlisted_host_resolving_to_a_private_address_is_refused(address, dns, download):
    dns["cdn.example.test"] = [address]
    job, assets = await download(URL, ok)
    assert not assets and "non-public" in (job.error or "")


async def test_connection_is_pinned_to_the_vetted_address(dns, download):
    seen = []

    def handler(request):
        seen.append((request.url.host, request.headers["host"]))
        return ok(request)

    job, assets = await download(URL, handler)
    assert seen == [("93.184.216.34", "cdn.example.test")] and len(assets) == 1


async def test_each_redirect_hop_is_vetted_again(dns, download):
    hit = []

    def handler(request):
        hit.append(request.headers["host"])
        return httpx.Response(302, headers={"location": "https://evil.example.org/x.png"})

    job, assets = await download(URL, handler)
    assert hit == ["cdn.example.test"] and not assets
    assert "not allowed" in (job.error or "")


async def test_redirects_are_capped_at_three(dns, download):
    n = 0

    def handler(request):
        nonlocal n
        n += 1
        return httpx.Response(302, headers={"location": f"https://a{n}.files.example.test/x"})

    job, _ = await download(URL, handler)
    assert n == 4 and "redirects" in (job.error or "")


async def test_redirect_to_an_allowed_host_is_followed(dns, download):
    def handler(request):
        if request.headers["host"] == "cdn.example.test":
            return httpx.Response(301, headers={"location": "https://a.files.example.test/p"})
        return ok(request)

    job, assets = await download(URL, handler)
    assert job.status == "done" and len(assets) == 1


async def test_remote_content_type_is_whitelisted(dns, download):
    def html(request):
        return httpx.Response(
            200, content=b"<script>1</script>", headers={"content-type": "text/html"}
        )

    job, assets = await download(URL, html)
    assert not assets and "not allowed" in (job.error or "")


async def test_total_deadline_bounds_a_slow_body(dns, monkeypatch, download):
    monkeypatch.setattr(generation, "DEADLINE_S", 0.3)

    class Slow(httpx.AsyncByteStream):
        async def __aiter__(self):
            for _ in range(100):  # a trickle that never trips a per-read timeout
                await asyncio.sleep(0.1)
                yield b"x"

    def handler(request):
        return httpx.Response(200, stream=Slow(), headers={"content-type": "image/png"})

    job, assets = await download(URL, handler)
    assert not assets and "exceeded" in (job.error or "")


async def test_malformed_export_id_does_not_kill_the_loop(
    scope, owner, owner_factory, app_factory, storage, make_http
):
    async with scope(owner) as s:
        job = await jobs.enqueue(s, owner, "no_such_kind", {"export_id": "not-a-uuid"})
        job_id = job.id
    async with owner_factory() as s, s.begin():
        await s.execute(update(Job).where(Job.id == job_id).values(attempts=jobs.MAX_ATTEMPTS - 1))
    async with make_http(lambda r: httpx.Response(500)) as http:
        assert await process_one(owner_factory, app_factory, storage, http, HANDLERS) is True
    async with scope(owner) as s:
        assert (await s.execute(select(Job.status))).scalar_one() == "failed"


def test_download_hosts_setting_accepts_empty_and_json(monkeypatch):
    from lightwake_worker.settings import Settings

    monkeypatch.setenv("DOWNLOAD_ALLOWED_HOSTS", "")
    assert Settings().download_allowed_hosts == {}
    monkeypatch.setenv("DOWNLOAD_ALLOWED_HOSTS", '{"gemini": ["a.example"]}')
    assert Settings().download_allowed_hosts == {"gemini": ["a.example"]}


def test_litellm_backend_needs_a_gateway_key_and_project():
    from lightwake_worker.settings import Settings

    base = {"ai_backend": "litellm", "vertex_project": "gw-project", "vertex_location": "eu"}
    with pytest.raises(ValueError, match="LITELLM_BASE_URL and LITELLM_API_KEY"):
        Settings(**base, litellm_base_url="http://gw:4000")
    with pytest.raises(ValueError, match="VERTEX_PROJECT"):
        Settings(ai_backend="litellm", litellm_base_url="http://gw:4000", litellm_api_key="k")
    s = Settings(**base, litellm_base_url="http://gw:4000", litellm_api_key="sk-secret")
    assert s.managed_providers == {"gemini"} and s.vertex.gateway.base_url == "http://gw:4000"
    assert s.managed_providers.kinds == frozenset()
    assert "sk-secret" not in repr(s)
    voice = Settings(
        **base,
        litellm_base_url="http://gw:4000",
        litellm_api_key="k",
        litellm_elevenlabs_voice=True,
    )
    assert voice.managed_providers.kinds == {("elevenlabs", "voice")}


def test_an_unknown_weather_provider_stops_the_worker_at_startup(monkeypatch):
    """Same rule as the API: a typo is an error at startup, not a failing job later."""
    from lightwake_worker.settings import Settings

    monkeypatch.setenv("WEATHER_PROVIDER", "yr")
    with pytest.raises(ValueError, match="unknown weather provider"):
        Settings()
    monkeypatch.setenv("WEATHER_PROVIDER", "")  # compose passes an unset variable as empty
    assert Settings().weather_provider is None
    monkeypatch.setenv("WEATHER_PROVIDER", "metno")
    assert Settings().weather_provider == "metno"
