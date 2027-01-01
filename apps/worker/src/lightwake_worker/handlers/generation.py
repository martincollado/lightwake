# SPDX-License-Identifier: AGPL-3.0-or-later
"""Downloads the result of an already approved generation (provider URLs expire).

Only fetches a URL: it never calls a provider API, so it can never spend (ADR-013).
"""

import asyncio
from collections.abc import Sequence
import ipaddress
import mimetypes
import socket
from typing import Any
from urllib.parse import urljoin
import uuid

import httpx
from sqlalchemy import func, select

from lightwake_domain import live
from lightwake_domain.persistence.models import Asset, Frame, Generation, Project
from lightwake_domain.services import audio
from lightwake_domain.services.common import get_shot_by_code
from lightwake_domain.services.media import normalize_mime
from lightwake_worker.runner import Context

MAX_BYTES = 50 * 1024 * 1024
TIMEOUT_S = 60.0  # per read; the total is bounded by DEADLINE_S
DEADLINE_S = 180.0
MAX_REDIRECTS = 3
KIND_TO_ASSET = {"image": "frame", "voice": "voice", "music": "music", "sfx": "sfx"}
_REDIRECTS = (301, 302, 303, 307, 308)


class DownloadRefusedError(ValueError):
    """The URL is not one the instance may fetch (SSRF guard)."""


async def _resolve(host: str, port: int) -> list[str]:
    """Addresses of `host`. A seam so tests never touch DNS."""
    loop = asyncio.get_running_loop()
    infos = await loop.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return [str(info[4][0]) for info in infos]


def _host_allowed(host: str, allowed: Sequence[str]) -> bool:
    host = host.lower().rstrip(".")
    for entry in allowed:
        entry = entry.lower().strip()
        if entry.startswith("*."):
            if host.endswith(entry[1:]) and host != entry[2:]:
                return True
        elif host == entry:
            return True
    return False


def _public(address: str) -> bool:
    ip = ipaddress.ip_address(address.split("%", 1)[0])
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    # is_global is False for private, loopback, link-local (cloud metadata), CGNAT, reserved...
    return ip.is_global


async def _vet(url: str, allowed: Sequence[str]) -> tuple[httpx.URL, str]:
    """Checks scheme, host allowlist and DNS answer. Returns the URL pinned to the vetted IP
    and the original host, so the connection cannot be redirected by a second DNS answer."""
    parsed = httpx.URL(url)
    if parsed.scheme != "https":
        raise DownloadRefusedError("only https URLs can be downloaded")
    host = parsed.host
    if not host or not _host_allowed(host, allowed):
        raise DownloadRefusedError(f"host {host!r} is not allowed for this provider")
    try:
        addresses = [str(ipaddress.ip_address(host))]
    except ValueError:
        addresses = await _resolve(host, parsed.port or 443)
    if not addresses or not all(_public(a) for a in addresses):
        raise DownloadRefusedError(f"host {host!r} resolves to a non-public address")
    return parsed.copy_with(host=addresses[0]), host


async def _fetch(ctx: Context, url: str, allowed_hosts: Sequence[str]) -> tuple[bytes, str]:
    """GET with the SSRF guards: allowlisted hosts, public addresses only, redirects followed by
    hand (each hop vetted again), a Content-Type whitelist, a size cap and a total deadline."""
    try:
        async with asyncio.timeout(DEADLINE_S):
            return await _fetch_guarded(ctx, url, allowed_hosts)
    except TimeoutError as exc:
        raise DownloadRefusedError(f"download exceeded {DEADLINE_S:.0f}s") from exc


async def _fetch_guarded(ctx: Context, url: str, allowed_hosts: Sequence[str]) -> tuple[bytes, str]:
    for _hop in range(MAX_REDIRECTS + 1):
        pinned, host = await _vet(url, allowed_hosts)
        async with ctx.http.stream(
            "GET",
            pinned,
            headers={"Host": host},
            extensions={"sni_hostname": host},
            timeout=TIMEOUT_S,
            follow_redirects=False,
        ) as resp:
            if resp.status_code in _REDIRECTS:
                location = resp.headers.get("location")
                if not location:
                    raise DownloadRefusedError("redirect without a Location header")
                url = urljoin(url, location)
                continue
            resp.raise_for_status()
            mime = normalize_mime(resp.headers.get("content-type"))
            declared = resp.headers.get("content-length")
            if declared and declared.isdigit() and int(declared) > MAX_BYTES:
                raise ValueError(f"download too large ({declared} bytes, max {MAX_BYTES})")
            chunks: list[bytes] = []
            size = 0
            async for chunk in resp.aiter_bytes():
                size += len(chunk)
                if size > MAX_BYTES:
                    raise ValueError(f"download too large (more than {MAX_BYTES} bytes)")
                chunks.append(chunk)
            return b"".join(chunks), mime
    raise DownloadRefusedError(f"more than {MAX_REDIRECTS} redirects")


async def download_generation(ctx: Context) -> dict[str, Any]:
    """payload: {generation_id, url}. target {"shot": "1.2"} adds a new frame version."""
    gen = await ctx.session.get(Generation, uuid.UUID(str(ctx.payload["generation_id"])))
    if gen is None:
        raise LookupError("generation not found")
    if gen.deleted_project_title is not None:
        return {"skipped": "the project was deleted"}  # its files must not come back
    # per-provider allowlist; a provider without entries cannot be downloaded from at all
    data, mime = await _fetch(ctx, ctx.payload["url"], ctx.download_hosts.get(gen.provider, ()))
    suffix = mimetypes.guess_extension(mime) or ""
    key, sha = await ctx.storage.put(ctx.actor.workspace_id, data, suffix)
    asset = Asset(
        workspace_id=ctx.actor.workspace_id,
        project_id=gen.project_id,
        kind=KIND_TO_ASSET.get(gen.kind, "file"),
        key=key,
        sha256=sha,
        mime=mime,
        bytes=len(data),
        origin="generated",
        generation_id=gen.id,
    )
    ctx.session.add(asset)
    await ctx.session.flush()

    result: dict[str, Any] = {"asset_id": str(asset.id), "bytes": len(data)}
    result.update(await audio.link_generated(ctx.session, ctx.actor, gen, asset))
    shot_code = (gen.target or {}).get("shot")
    if shot_code and gen.project_id and gen.kind == "image":
        project = await ctx.session.get(Project, gen.project_id)
        assert project is not None
        shot = await get_shot_by_code(ctx.session, project, str(shot_code))
        last = (
            await ctx.session.execute(
                select(func.max(Frame.version)).where(Frame.shot_id == shot.id)
            )
        ).scalar()
        frame = Frame(
            workspace_id=ctx.actor.workspace_id,
            shot_id=shot.id,
            version=(last or 0) + 1,
            asset_id=asset.id,
            shot_prompt=str((gen.params or {}).get("prompt", "")),
            active=last is None,  # only the first version is active by itself
            generation_id=gen.id,
        )
        ctx.session.add(frame)
        await ctx.session.flush()
        result.update(frame_id=str(frame.id), version=frame.version, active=frame.active)
        await live.emit(ctx.session, gen.project_id, live.FRAMES, [frame.id], ctx.actor)
    if gen.status in ("approved", "running"):
        gen.status = "completed"
    if gen.project_id:
        await live.emit(ctx.session, gen.project_id, live.GENERATIONS, [gen.id], ctx.actor)
    return result
