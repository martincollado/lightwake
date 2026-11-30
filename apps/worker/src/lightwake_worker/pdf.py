# SPDX-License-Identifier: AGPL-3.0-or-later
"""HTML to PDF for the client dossier, with WeasyPrint (BSD-3-Clause).

WeasyPrint needs Pango and its fonts at run time, so the import stays inside `render_pdf` (the API
image has neither) and the worker image installs them (see apps/worker/Dockerfile). The renderer
is pinned `>=70,<71` in apps/worker/pyproject.toml.

The input is HTML the dossier module built from allow-listed data, with every image as a `data:`
URI. A fetcher that refuses everything else is the second line of defence: no stylesheet, font or
image can make the worker read a local file or call out, whatever ended up in the document.
"""

import asyncio
import io
from typing import Any

from lightwake_worker import isolation

MAX_IMAGE_EDGE = 1400  # px: plenty for a 58 mm card or a full-page frame at print resolution


def _fetcher() -> Any:
    """WeasyPrint's own fetcher restricted to `data:` URIs: anything else raises ValueError, which
    WeasyPrint catches and logs, so the resource is skipped and the render goes on."""
    from weasyprint.urls import URLFetcher

    return URLFetcher(allowed_protocols=["data"])


def _render_sync(html: str) -> bytes:
    from weasyprint import HTML

    return HTML(string=html, url_fetcher=_fetcher()).write_pdf()


async def render_pdf(html: str) -> bytes:
    """Renders off the event loop: laying out a long dossier takes seconds of CPU."""
    if isolation.enabled():
        return await asyncio.to_thread(
            isolation.run_isolated, _render_sync, html, name="dossier-pdf"
        )
    return await asyncio.to_thread(_render_sync, html)


def shrink_image(data: bytes, mime: str) -> tuple[bytes, str]:
    """Frames can be 4K PNGs: a 40-shot dossier would weigh hundreds of MB. Scale to a print-sized
    JPEG; anything Pillow cannot read comes back untouched."""
    try:
        from PIL import Image

        with Image.open(io.BytesIO(data)) as im:
            im.load()
            if max(im.size) <= MAX_IMAGE_EDGE and mime == "image/jpeg":
                return data, mime
            im.thumbnail((MAX_IMAGE_EDGE, MAX_IMAGE_EDGE))
            out = io.BytesIO()
            im.convert("RGB").save(out, "JPEG", quality=82, optimize=True)
            return out.getvalue(), "image/jpeg"
    except Exception:
        return data, mime
