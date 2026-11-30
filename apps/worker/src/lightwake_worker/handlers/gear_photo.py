# SPDX-License-Identifier: AGPL-3.0-or-later
"""`fetch_gear_photo`: a link pasted for a gear piece becomes its photo, as our own asset.

The link is user-supplied, so every hop is vetted before a socket opens (SSRF): http or https,
a host that resolves only to public addresses (never loopback, private, link-local or the
cloud metadata address, IPv4-mapped IPv6 included), the connection pinned to the vetted address,
redirects followed by hand (3 at most, each one vetted again), a total deadline and a size cap
enforced while streaming. What arrives is trusted by its bytes, never by the Content-Type: it
must decode as PNG, JPEG or WebP (SVG and anything else is refused) with sane dimensions. It
then goes through the same path as an upload (`gear_photo.store_photo`), so the original is
stored untouched and `derive_asset` makes the renditions (which carry no EXIF or GPS). A refusal
is a finished job with the reason, not a retry; only network trouble is retried. No AI is called.
"""

import asyncio
import io
import ipaddress
from typing import Any
from urllib.parse import urljoin
import uuid

import httpx
from PIL import Image, ImageFile, UnidentifiedImageError

from lightwake_domain.services import gear_photo
from lightwake_domain.services.media import MAX_UPLOAD
from lightwake_worker.handlers.generation import (
    _REDIRECTS,
    DEADLINE_S,
    MAX_REDIRECTS,
    TIMEOUT_S,
    DownloadRefusedError,
    _public,
    _resolve,
)
from lightwake_worker.runner import Context
from lightwake_worker.settings import Settings

MIN_SIDE = 64
MAX_PIXELS = 100_000_000
FORMATS = {"PNG": "image/png", "JPEG": "image/jpeg", "WEBP": "image/webp"}


def network_enabled() -> bool:
    """A seam: tests replace it."""
    return Settings().gear_photo_network_enabled


async def _vet(url: str) -> tuple[httpx.URL, str]:
    """Scheme, host and DNS answer; the URL comes back pinned to the vetted address."""
    parsed = httpx.URL(url)
    if parsed.scheme not in ("http", "https") or not parsed.host:
        raise DownloadRefusedError("only http and https links can be downloaded")
    host = parsed.host
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    try:
        addresses = [str(ipaddress.ip_address(host))]
    except ValueError:
        addresses = await _resolve(host, port)
    if not addresses or not all(_public(a) for a in addresses):
        raise DownloadRefusedError("the link points to a non-public address")
    return parsed.copy_with(host=addresses[0]), host


async def _fetch(ctx: Context, url: str) -> bytes:
    try:
        async with asyncio.timeout(DEADLINE_S):
            return await _fetch_guarded(ctx, url)
    except TimeoutError as exc:
        raise DownloadRefusedError("the download took too long") from exc


async def _fetch_guarded(ctx: Context, url: str) -> bytes:
    for _hop in range(MAX_REDIRECTS + 1):
        pinned, host = await _vet(url)
        async with ctx.http.stream(
            "GET",
            pinned,
            headers={"Host": host, "Accept": "image/png,image/jpeg,image/webp,image/*;q=0.5"},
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
            if resp.status_code >= 400:
                raise DownloadRefusedError(f"the server answered {resp.status_code}")
            declared = resp.headers.get("content-length")
            if declared and declared.isdigit() and int(declared) > MAX_UPLOAD:
                raise DownloadRefusedError("the image is too large")
            chunks: list[bytes] = []
            size = 0
            async for chunk in resp.aiter_bytes():
                size += len(chunk)
                if size > MAX_UPLOAD:
                    raise DownloadRefusedError("the image is too large")
                chunks.append(chunk)
            return b"".join(chunks)
    raise DownloadRefusedError(f"more than {MAX_REDIRECTS} redirects")


def analyse(data: bytes) -> tuple[str, int, int]:
    """(mime, width, height) of bytes that really decode as PNG, JPEG or WebP, else a refusal.
    The whole image is decoded, so a truncated or hostile file does not get through."""
    if not data:
        raise DownloadRefusedError("the link returned nothing")
    # WeasyPrint (imported by the dossier job in this same process) turns truncated-image
    # tolerance on globally; a half-downloaded photo must still be refused here.
    tolerant = ImageFile.LOAD_TRUNCATED_IMAGES
    ImageFile.LOAD_TRUNCATED_IMAGES = False
    try:
        with Image.open(io.BytesIO(data)) as img:
            fmt, (width, height) = img.format or "", img.size
            if fmt not in FORMATS:
                raise DownloadRefusedError("the link is not a PNG, JPEG or WebP image")
            if width * height > MAX_PIXELS:
                raise DownloadRefusedError("the image has too many pixels")
            if min(width, height) < MIN_SIDE:
                raise DownloadRefusedError(f"the image is smaller than {MIN_SIDE} px")
            img.load()
    except UnidentifiedImageError, OSError, SyntaxError, ValueError, Image.DecompressionBombError:
        raise DownloadRefusedError("the link does not return a readable image") from None
    finally:
        ImageFile.LOAD_TRUNCATED_IMAGES = tolerant
    return FORMATS[fmt], width, height


async def fetch_gear_photo(ctx: Context) -> dict[str, Any]:
    """payload: {item_id, url}"""
    if not network_enabled():
        return {"refused": "downloading photos from a link is turned off on this instance"}
    url = gear_photo.clean_url(str(ctx.payload["url"]))
    try:
        data = await _fetch(ctx, url)
        mime, width, height = await asyncio.to_thread(analyse, data)
    except DownloadRefusedError as exc:
        return {"refused": str(exc)}
    item = await gear_photo.store_photo(
        ctx.session,
        ctx.actor,
        ctx.storage,
        uuid.UUID(str(ctx.payload["item_id"])),
        data,
        mime=mime,
        original_name=gear_photo.source_name(url),
        source_url=url,
    )
    return {
        "asset_id": str(item.photo_asset_id),
        "mime": mime,
        "width": width,
        "height": height,
        "bytes": len(data),
    }
