# SPDX-License-Identifier: AGPL-3.0-or-later
"""Instagram links as references: URL normalising and the data-export parser (issue #10).

Pure and synchronous. Nothing here reaches Instagram: a link is kept as a link, the post is only
ever shown through Instagram's own embed code, and the saved items come from the file the person
downloads from «Download your information» (JSON). No API, no key, no scraping, no media copy.

Export shapes (Instagram changed them over the years, so the reader is deliberately tolerant):

- `saved_posts.json` (older exports: `saved/saved_posts.json`; newer: `your_instagram_activity/
  saved/saved_posts.json`): `{"saved_saved_media": [{"title": "<handle>", "string_map_data":
  {"Saved on": {"href": "<post url>", "timestamp": 1700000000}}}]}`. Newer files may use
  `label_values` entries (`{"label": "URL", "value"|"href": ...}`, the owner under `"dict"`) or a
  top-level list; all of them are found by looking for Instagram post links, not by key names.
- `saved_collections.json`: `{"saved_saved_collections": [...]}` as a flat list in file order: an
  entry with a collection name and no post link opens a collection, the entries with a post link
  that follow belong to it. A collection that nests its items is read too.
"""

from dataclasses import dataclass, field
import io
import json
import re
from typing import Any
from urllib.parse import urlsplit
import zipfile

from lightwake_domain.errors import ValidationError

SOURCE = "instagram"
TAG = "instagram"
AUTHOR_PREFIX = "author:"
COLLECTION_PREFIX = "collection:"

HOSTS = frozenset({"instagram.com", "www.instagram.com", "m.instagram.com", "instagr.am"})
# `/reels/<code>` is an old alias of `/reel/<code>`
_KINDS = {"p": "p", "reel": "reel", "reels": "reel", "tv": "tv"}
_CODE = re.compile(r"^[A-Za-z0-9_-]{5,40}$")
_HANDLE = re.compile(r"^[A-Za-z0-9._]{1,30}$")
# path segments that are never an account name (`/explore/p/...` is not a post by «explore»)
_RESERVED = frozenset(
    {"p", "reel", "reels", "tv", "explore", "accounts", "stories", "direct", "web", "about", "s"}
)

MAX_FILE_BYTES = 10 * 1024 * 1024  # one JSON file, uncompressed
MAX_UPLOAD_BYTES = 25 * 1024 * 1024  # what the request may carry in total
MAX_ITEMS = 20_000
MAX_COLLECTION_NAME = 80
EXPORT_FILES = ("saved_posts.json", "saved_collections.json")


class InvalidInstagramUrlError(ValidationError):
    code = "invalid_instagram_url"


class InvalidExportError(ValidationError):
    code = "invalid_instagram_export"


class ExportTooLargeError(ValidationError):
    """The upload, a file inside it or the number of items is over the limit (HTTP 413)."""

    code = "import_too_large"


@dataclass(frozen=True)
class InstagramLink:
    shortcode: str
    kind: str  # p | reel | tv
    author: str | None = None  # only when the URL itself carried `/<handle>/p/...`

    @property
    def url(self) -> str:
        return f"https://www.instagram.com/{self.kind}/{self.shortcode}/"

    @property
    def variants(self) -> list[str]:
        """The same post answers under `/p/`, `/reel/` and `/tv/`: every URL a copy may be kept as."""
        return [f"https://www.instagram.com/{k}/{self.shortcode}/" for k in ("p", "reel", "tv")]


def clean_handle(value: object) -> str | None:
    """`@Some.Name` -> `some.name`; anything that is not an Instagram handle -> None."""
    if not isinstance(value, str):
        return None
    handle = fix_text(value).strip().lstrip("@").lower()
    if _HANDLE.match(handle) and not handle.endswith("."):
        return handle
    return None


def parse_url(raw: str) -> InstagramLink:
    """A post, reel or IGTV link in any of its usual spellings -> the normalised link.

    Raises `InvalidInstagramUrlError` for anything else (a profile, a story, another site)."""
    text = (raw or "").strip()
    if not text:
        raise InvalidInstagramUrlError("empty link")
    if "://" not in text:
        text = "https://" + text
    try:
        parts = urlsplit(text)
        host = (parts.hostname or "").lower()
    except ValueError as exc:
        raise InvalidInstagramUrlError("not a valid link") from exc
    if parts.scheme not in ("http", "https") or host not in HOSTS:
        raise InvalidInstagramUrlError("not an Instagram link", url=raw[:200])
    segments = [s for s in parts.path.split("/") if s]
    author: str | None = None
    if len(segments) == 3 and segments[0].lower() not in _RESERVED:
        author = clean_handle(segments[0])
        segments = segments[1:]
    if len(segments) != 2 or segments[0].lower() not in _KINDS or not _CODE.match(segments[1]):
        raise InvalidInstagramUrlError("not a post, reel or IGTV link", url=raw[:200])
    return InstagramLink(segments[1], _KINDS[segments[0].lower()], author)


def default_title(link: InstagramLink, author: str | None) -> str:
    return f"@{author}" if author else f"instagram.com/{link.kind}/{link.shortcode}"


def fix_text(value: str) -> str:
    """Instagram's JSON export stores UTF-8 text as if it were Latin-1 («Ã©» for «é»)."""
    if value.isascii():
        return value
    try:
        return value.encode("latin-1").decode("utf-8")
    except UnicodeEncodeError, UnicodeDecodeError:
        return value


def collection_tag(name: str) -> str | None:
    clean = " ".join(fix_text(name).split())[:MAX_COLLECTION_NAME].strip().lower()
    return f"{COLLECTION_PREFIX}{clean}" if clean else None


# ── the export ──────────────────────────────────────────────────────────────


@dataclass
class SavedItem:
    link: InstagramLink
    author: str | None = None
    collections: list[str] = field(default_factory=list)  # display names, first seen first


@dataclass
class ParsedExport:
    items: list[SavedItem]
    # entries that looked like saved posts but carried no usable post link (stories, accounts...)
    skipped: int = 0
    files: list[str] = field(default_factory=list)


def read_files(uploads: list[tuple[str, bytes]]) -> dict[str, bytes]:
    """The uploaded parts -> {`saved_posts.json`|`saved_collections.json`: bytes}.

    Each part is one of the two JSON files (by name) or a zip that contains them anywhere inside
    (only those two members are read, the rest of a big export is never decompressed)."""
    total = sum(len(data) for _, data in uploads)
    if total > MAX_UPLOAD_BYTES:
        raise ExportTooLargeError("upload too large", max_bytes=MAX_UPLOAD_BYTES)
    found: dict[str, bytes] = {}
    for name, data in uploads:
        if data[:4] == b"PK\x03\x04":
            found.update(_from_zip(data))
            continue
        base = (name or "").replace("\\", "/").rsplit("/", 1)[-1].lower()
        if base not in EXPORT_FILES:
            raise InvalidExportError(
                "expected saved_posts.json, saved_collections.json or a zip with them",
                file=(name or "")[:120],
            )
        if len(data) > MAX_FILE_BYTES:
            raise ExportTooLargeError("file too large", file=base, max_bytes=MAX_FILE_BYTES)
        found[base] = data
    if not found:
        raise InvalidExportError("no saved_posts.json or saved_collections.json found")
    return found


def _from_zip(data: bytes) -> dict[str, bytes]:
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise InvalidExportError("the zip file is damaged") from exc
    out: dict[str, bytes] = {}
    with archive:
        for info in archive.infolist():
            base = info.filename.replace("\\", "/").rsplit("/", 1)[-1].lower()
            if info.is_dir() or base not in EXPORT_FILES:
                continue
            if info.file_size > MAX_FILE_BYTES:
                raise ExportTooLargeError("file too large", file=base, max_bytes=MAX_FILE_BYTES)
            with archive.open(info) as fh:
                body = fh.read(MAX_FILE_BYTES + 1)  # the header size can lie
            if len(body) > MAX_FILE_BYTES:
                raise ExportTooLargeError("file too large", file=base, max_bytes=MAX_FILE_BYTES)
            # several copies (an export split in parts): the first one wins
            out.setdefault(base, body)
    return out


def _load(name: str, data: bytes) -> Any:
    try:
        return json.loads(data.decode("utf-8-sig"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise InvalidExportError("not valid JSON (download the export as JSON)", file=name) from exc


def parse_export(files: dict[str, bytes]) -> ParsedExport:
    """`read_files` output -> one item per distinct post, with the collections it is in."""
    items: dict[str, SavedItem] = {}
    skipped = 0

    def take(link: InstagramLink, author: str | None) -> SavedItem:
        item = items.get(link.shortcode)
        if item is None:
            item = items[link.shortcode] = SavedItem(link)
        item.author = item.author or author or link.author
        if len(items) > MAX_ITEMS:
            raise ExportTooLargeError("too many saved items", max_items=MAX_ITEMS)
        return item

    posts = files.get("saved_posts.json")
    if posts is not None:
        for entry in _entries(_load("saved_posts.json", posts), "saved_saved_media"):
            link = _first_link(entry)
            if link is None:
                skipped += 1
                continue
            take(link, _author_of(entry))

    colls = files.get("saved_collections.json")
    if colls is not None:
        skipped += _read_collections(
            _entries(_load("saved_collections.json", colls), "saved_saved_collections"), take
        )
    return ParsedExport(list(items.values()), skipped, sorted(files))


def _entries(root: Any, key: str) -> list[Any]:
    """The list of entries, whatever the wrapping: the known key, any list value, or a bare list."""
    if isinstance(root, list):
        return root
    if isinstance(root, dict):
        if isinstance(root.get(key), list):
            return root[key]
        for value in root.values():
            if isinstance(value, list):
                return value
        if not root:
            return []
    raise InvalidExportError("unrecognised export layout")


_LINK_KEYS = ("href", "url", "value")
_CONTAINERS = ("string_map_data", "label_values", "media_map_data", "string_list_data")


def _scalars(node: Any, depth: int = 0) -> list[tuple[str, str]]:
    """(key, string) pairs of an entry's own fields, looking through the known containers but not
    into nested entry lists (those are other posts)."""
    out: list[tuple[str, str]] = []
    if depth > 6:
        return out
    if isinstance(node, dict):
        for key, value in node.items():
            if isinstance(value, str):
                out.append((key, value))
            elif isinstance(value, dict) or (
                isinstance(value, list) and (key in _CONTAINERS or depth > 0)
            ):
                out.extend(_scalars(value, depth + 1))
    elif isinstance(node, list):
        for value in node:
            out.extend(_scalars(value, depth + 1))
    return out


def _try_link(value: str) -> InstagramLink | None:
    try:
        return parse_url(value)
    except ValidationError:
        return None


def _first_link(entry: Any) -> InstagramLink | None:
    for key, value in _scalars(entry):
        if key in _LINK_KEYS and (link := _try_link(value)):
            return link
    return None


def _author_of(entry: Any) -> str | None:
    if isinstance(entry, dict) and (handle := clean_handle(entry.get("title"))):
        return handle
    # collection members (and the older `string_list_data`): the handle is the `value` of the
    # cell that carries the link
    for cell in _cells(entry):
        if cell.get("href") and (handle := clean_handle(cell.get("value"))):
            return handle
    # newer layouts: {"label": "Username"|"Owner", "value": "<handle>"}
    pairs = _label_pairs(entry)
    for label in ("username", "owner", "author"):
        if (handle := clean_handle(pairs.get(label))) is not None:
            return handle
    return None


def _cells(entry: Any) -> list[dict[str, Any]]:
    """The `{href, value, timestamp}` cells of a classic entry (`string_map_data` values and
    `string_list_data` items), whatever their (localised) keys."""
    if not isinstance(entry, dict):
        return []
    out: list[dict[str, Any]] = []
    smd = entry.get("string_map_data")
    if isinstance(smd, dict):
        out += [c for c in smd.values() if isinstance(c, dict)]
    sld = entry.get("string_list_data")
    if isinstance(sld, list):
        out += [c for c in sld if isinstance(c, dict)]
    return out


def _has_href(entry: Any) -> bool:
    return any(isinstance(k, str) and k == "href" and v for k, v in _scalars(entry))


def _label_pairs(node: Any, depth: int = 0) -> dict[str, str]:
    out: dict[str, str] = {}
    if depth > 6:
        return out
    if isinstance(node, dict):
        label, value = node.get("label"), node.get("value")
        if isinstance(label, str) and isinstance(value, str):
            out.setdefault(label.strip().lower(), value)
        for child in node.values():
            if isinstance(child, dict | list):
                for k, v in _label_pairs(child, depth + 1).items():
                    out.setdefault(k, v)
    elif isinstance(node, list):
        for child in node:
            for k, v in _label_pairs(child, depth + 1).items():
                out.setdefault(k, v)
    return out


_GENERIC_NAMES = frozenset({"collection", "collections", "name", "saved", "all posts", ""})


def _entry_name(entry: Any) -> str | None:
    """The collection name an entry announces: `Name.value`, else a meaningful `title`."""
    if not isinstance(entry, dict):
        return None
    smd = entry.get("string_map_data")
    if isinstance(smd, dict):
        for key in ("Name", "name", "Collection name", "Title"):
            cell = smd.get(key)
            if (
                isinstance(cell, dict)
                and isinstance(cell.get("value"), str)
                and cell["value"].strip()
            ):
                return fix_text(cell["value"]).strip()
    for cell in _cells(entry):  # the keys are localised: any cell with a text value will do
        if isinstance(cell.get("value"), str) and cell["value"].strip():
            return fix_text(cell["value"]).strip()
    pairs = _label_pairs(entry)
    for label in ("name", "collection name", "title"):
        value = pairs.get(label)
        if value and value.strip():
            return fix_text(value).strip()
    title = entry.get("title")
    if isinstance(title, str) and fix_text(title).strip().lower() not in _GENERIC_NAMES:
        return fix_text(title).strip()
    return None


def _nested(entry: Any) -> list[Any]:
    if not isinstance(entry, dict):
        return []
    return [
        child
        for key, value in entry.items()
        if key not in _CONTAINERS and isinstance(value, list)
        for child in value
        if isinstance(child, dict)
    ]


def _read_collections(entries: list[Any], take: Any, current: str | None = None) -> int:
    skipped = 0
    for entry in entries:
        link = _first_link(entry)
        children = _nested(entry)
        if link is not None:
            item = take(link, _author_of(entry))
            name = _own_collection(entry) or current
            if name and name not in item.collections:
                item.collections.append(name)
        elif children:
            skipped += _read_collections(children, take, _entry_name(entry) or current)
        elif _has_href(entry):
            skipped += 1  # a link that is not a post (a profile, a story): never a header
        else:
            name = _entry_name(entry)
            if name:
                current = name  # a header: the post entries after it belong to it
            else:
                skipped += 1
    return skipped


def _own_collection(entry: Any) -> str | None:
    """A post entry that names its collection itself (`Collection` / `Collection name`)."""
    pairs = _label_pairs(entry)
    for label in ("collection", "collection name"):
        value = pairs.get(label)
        if value and value.strip():
            return fix_text(value).strip()
    smd = entry.get("string_map_data") if isinstance(entry, dict) else None
    if isinstance(smd, dict):
        for key in ("Collection", "Collection name"):
            cell = smd.get(key)
            if isinstance(cell, dict) and isinstance(cell.get("value"), str) and cell["value"]:
                return fix_text(cell["value"]).strip()
    return None
