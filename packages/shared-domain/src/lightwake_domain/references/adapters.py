# SPDX-License-Identifier: AGPL-3.0-or-later
"""One adapter per provider behind the same interface. Network only through the Transport."""

from dataclasses import dataclass
import html
import re
from typing import Any, Protocol
from urllib.parse import quote

from lightwake_domain.ai.transport import ProviderError, Transport
from lightwake_domain.references import http, licences
from lightwake_domain.references.models import License, ReferenceResult, SearchPage

PER_PAGE = 20
UTM = "utm_source=lightwake&utm_medium=referral"
_TAGS = re.compile(r"<[^>]+>")


def _text(value: str | None) -> str:
    """Commons returns HTML fragments; keep the text."""
    return html.unescape(_TAGS.sub("", value or "")).strip()


def attribution(title: str, author: str, lic: License, source_url: str, provider: str) -> str:
    parts = [f"«{title}»" if title else "Image"]
    if author:
        parts.append(f"by {author}")
    parts.append(f"({lic.name}{' — ' + lic.url if lic.url else ''})")
    parts.append(f"via {provider}: {source_url}")
    return " ".join(parts)


class Adapter(Protocol):
    name: str
    needs_key: bool
    # Hosts the saved copy may come from.
    hosts: frozenset[str]

    async def search(
        self, q: str, *, page: int, orientation: str | None, color: str | None
    ) -> SearchPage: ...

    async def get(self, result_id: str) -> ReferenceResult: ...


@dataclass
class Wikimedia:
    transport: Transport
    user_agent: str = http.USER_AGENT
    name: str = "wikimedia"
    needs_key: bool = False
    # Commons serves originals from upload.* and, since 2026, scaled thumbnails from thumb.*
    hosts: frozenset[str] = frozenset({"upload.wikimedia.org", "thumb.wikimedia.org"})
    api: str = "https://commons.wikimedia.org/w/api.php"
    thumb_width: int = 640
    save_width: int = 1600
    _filter = "LicenseShortName|LicenseUrl|Artist|ImageDescription"

    def _map(self, page: dict[str, Any]) -> ReferenceResult | None:
        infos = page.get("imageinfo") or []
        if not infos:
            return None
        info = infos[0]
        meta = info.get("extmetadata") or {}

        def m(key: str) -> str:
            return _text((meta.get(key) or {}).get("value"))

        title = page.get("title", "")
        lic = licences.from_commons(m("LicenseShortName"), m("LicenseUrl") or None)
        author = m("Artist")
        source = info.get("descriptionurl") or ""
        thumb = info.get("thumburl") or info.get("url")
        return ReferenceResult(
            provider=self.name,
            id=title,
            title=title.removeprefix("File:").rsplit(".", 1)[0].replace("_", " "),
            thumb_url=thumb,
            preview_url=thumb,
            width=info.get("width"),
            height=info.get("height"),
            author=author,
            author_url=None,
            license=lic,
            source_url=source,
            attribution=attribution(
                title.removeprefix("File:"), author, lic, source, "Wikimedia Commons"
            ),
            store_policy="copy",
            download_url=thumb,
        )

    def _query(self, **extra: Any) -> str:
        return http.url(
            self.api,
            {
                "action": "query",
                "format": "json",
                "prop": "imageinfo",
                "iiprop": "url|size|mime|extmetadata",
                "iiextmetadatafilter": self._filter,
                **extra,
            },
        )

    @staticmethod
    def _shape_ok(item: ReferenceResult, orientation: str | None) -> bool:
        if not orientation or not item.width or not item.height:
            return True
        ratio = item.width / item.height
        return {
            "landscape": ratio > 1.15,
            "portrait": ratio < 0.87,
            "square": 0.87 <= ratio <= 1.15,
        }.get(orientation, True)

    async def search(
        self, q: str, *, page: int, orientation: str | None, color: str | None
    ) -> SearchPage:
        u = self._query(
            generator="search",
            gsrsearch=f"{q} filetype:bitmap",
            gsrnamespace=6,
            gsrlimit=PER_PAGE,
            gsroffset=(page - 1) * PER_PAGE,
            iiurlwidth=self.thumb_width,
        )
        data = await http.get_json(self.transport, self.name, u, user_agent=self.user_agent)
        pages = sorted(
            (data.get("query") or {}).get("pages", {}).values(), key=lambda p: p.get("index", 0)
        )
        items = [i for p in pages if (i := self._map(p)) and self._shape_ok(i, orientation)]
        ignored = ["color"] if color else []
        return SearchPage(
            self.name, "ok", items, page=page, has_more="continue" in data, ignored_filters=ignored
        )

    async def get(self, result_id: str) -> ReferenceResult:
        u = self._query(titles=result_id, iiurlwidth=self.save_width)
        data = await http.get_json(self.transport, self.name, u, user_agent=self.user_agent)
        pages = list((data.get("query") or {}).get("pages", {}).values())
        item = self._map(pages[0]) if pages else None
        if item is None:
            raise ProviderError("result not found", provider=self.name, id=result_id)
        return item


_PEXELS_COLORS = {
    "red": "red", "orange": "orange", "yellow": "yellow", "green": "green", "teal": "turquoise",
    "blue": "blue", "purple": "violet", "pink": "pink", "brown": "brown", "black": "black",
    "white": "white", "gray": "gray",
}  # fmt: skip


@dataclass
class Pexels:
    transport: Transport
    api_key: str
    user_agent: str = http.USER_AGENT
    name: str = "pexels"
    needs_key: bool = True
    hosts: frozenset[str] = frozenset({"images.pexels.com"})
    base: str = "https://api.pexels.com/v1/"

    def _map(self, d: dict[str, Any]) -> ReferenceResult:
        src = d.get("src") or {}
        title = d.get("alt") or ""
        author = d.get("photographer") or ""
        source = d.get("url") or ""
        lic = licences.PEXELS
        return ReferenceResult(
            provider=self.name,
            id=str(d["id"]),
            title=title,
            thumb_url=src.get("medium"),
            preview_url=src.get("large") or src.get("medium"),
            width=d.get("width"),
            height=d.get("height"),
            author=author,
            author_url=d.get("photographer_url"),
            license=lic,
            source_url=source,
            attribution=f"Photo by {author} on Pexels ({source})",
            color=d.get("avg_color"),
            store_policy="copy",
            download_url=src.get("large2x") or src.get("large"),
        )

    async def search(
        self, q: str, *, page: int, orientation: str | None, color: str | None
    ) -> SearchPage:
        u = http.url(
            f"{self.base}search",
            {
                "query": q,
                "page": page,
                "per_page": PER_PAGE,
                "orientation": orientation,
                "color": _PEXELS_COLORS.get(color or ""),
            },
        )
        data = await http.get_json(
            self.transport, self.name, u, {"Authorization": self.api_key}, self.user_agent
        )
        return SearchPage(
            self.name,
            "ok",
            [self._map(p) for p in data.get("photos", [])],
            page=page,
            has_more=bool(data.get("next_page")),
            total=data.get("total_results"),
        )

    async def get(self, result_id: str) -> ReferenceResult:
        data = await http.get_json(
            self.transport,
            self.name,
            f"{self.base}photos/{quote(result_id, safe='')}",
            {"Authorization": self.api_key},
            self.user_agent,
        )
        return self._map(data)


_UNSPLASH_COLORS = {
    "red": "red", "orange": "orange", "yellow": "yellow", "green": "green", "teal": "teal",
    "blue": "blue", "purple": "purple", "pink": "magenta", "black": "black", "white": "white",
}  # fmt: skip


@dataclass
class Unsplash:
    """Link-only (guidelines require their hotlinked URLs); `download_url` is the URL kept."""

    transport: Transport
    api_key: str
    user_agent: str = http.USER_AGENT
    name: str = "unsplash"
    needs_key: bool = True
    hosts: frozenset[str] = frozenset({"api.unsplash.com"})
    base: str = "https://api.unsplash.com/"

    @property
    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Client-ID {self.api_key}", "Accept-Version": "v1"}

    def _map(self, d: dict[str, Any]) -> ReferenceResult:
        urls = d.get("urls") or {}
        user = d.get("user") or {}
        author = user.get("name") or ""
        author_url = (user.get("links") or {}).get("html")
        page_url = (d.get("links") or {}).get("html") or ""
        if author_url:
            author_url = f"{author_url}?{UTM}"
        if page_url:
            page_url = f"{page_url}?{UTM}"
        title = d.get("description") or d.get("alt_description") or ""
        return ReferenceResult(
            provider=self.name,
            id=str(d["id"]),
            title=title,
            thumb_url=urls.get("small"),
            preview_url=urls.get("regular") or urls.get("small"),
            width=d.get("width"),
            height=d.get("height"),
            author=author,
            author_url=author_url,
            license=licences.UNSPLASH,
            source_url=page_url,
            attribution=f"Photo by {author} on Unsplash ({page_url})",
            color=d.get("color"),
            store_policy="link",
            download_url=urls.get("regular"),
            track_url=(d.get("links") or {}).get("download_location"),
        )

    async def search(
        self, q: str, *, page: int, orientation: str | None, color: str | None
    ) -> SearchPage:
        u = http.url(
            f"{self.base}search/photos",
            {
                "query": q,
                "page": page,
                "per_page": PER_PAGE,
                "orientation": "squarish" if orientation == "square" else orientation,
                "color": _UNSPLASH_COLORS.get(color or ""),
            },
        )
        data = await http.get_json(self.transport, self.name, u, self._headers, self.user_agent)
        total_pages = int(data.get("total_pages") or 0)
        ignored = ["color"] if color and color not in _UNSPLASH_COLORS else []
        return SearchPage(
            self.name,
            "ok",
            [self._map(p) for p in data.get("results", [])],
            page=page,
            has_more=page < total_pages,
            total=data.get("total"),
            ignored_filters=ignored,
        )

    async def get(self, result_id: str) -> ReferenceResult:
        data = await http.get_json(
            self.transport,
            self.name,
            f"{self.base}photos/{quote(result_id, safe='')}",
            self._headers,
            self.user_agent,
        )
        return self._map(data)

    async def track_download(self, download_location: str) -> None:
        """Guidelines: ping `download_location` when the photo is used."""
        if download_location.startswith(self.base):
            await http.get_json(
                self.transport, self.name, download_location, self._headers, self.user_agent
            )
