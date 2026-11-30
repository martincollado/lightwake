# SPDX-License-Identifier: AGPL-3.0-or-later
"""Corpus maintenance CLI (ADR-030), run where the worker runs (host or `kubectl exec`).

    python -m lightwake_worker.cine_corpus fetch-model     # E5 files -> CINE_MODEL_DIR, sha256-checked
    python -m lightwake_worker.cine_corpus load [--only KEY] [--workspace ID] [--manifest PATH]

`load` reads `apps/worker/src/lightwake_worker/cine_manifest.toml`, fetches each wiki page's plain text from the MediaWiki
API (TextExtracts) with the revision id, its date and the wiki's own licence (siteinfo
rightsinfo), plus the official sources (EUR-Lex via CELLAR, BOE open data, AESA/EASA pages; see
`cine_sources_official`), upserts it into `cine_sources` as the OWNER role and enqueues one
`ingest_cine_source` job per source in the given workspace; the worker chunks and embeds. Only the
list is in the repository, never the texts. Requests are sequential with a pause and a generic
User-Agent, and a 429 is honoured. Nothing here costs money.
"""

import argparse
import asyncio
from dataclasses import dataclass, field
from datetime import date
import io
import os
from pathlib import Path
import sys
import tomllib
from typing import Any
from urllib.parse import quote, urlsplit
import uuid
import xml.etree.ElementTree as ET
import zipfile

import httpx
from sqlalchemy import select

from lightwake_domain.auth import system_actor
from lightwake_domain.cine import embedding
from lightwake_domain.db import make_engine, make_sessionmaker, owner_scope, workspace_scope
from lightwake_domain.errors import ValidationError
from lightwake_domain.persistence.models import Workspace
from lightwake_domain.services import cine, jobs
from lightwake_worker import cine_sources_official as official
from lightwake_worker.settings import Settings

USER_AGENT = "lightwake-corpus/0.1 (open-source shoot planner)"
PAUSE_S = 1.0
DEFAULT_MANIFEST = Path(__file__).with_name("cine_manifest.toml")  # ships inside the package
HF_URL = "https://huggingface.co/{model}/resolve/{revision}/{name}"
# EUR-Lex legal notice (read 2026-11-23): reuse under Decision 2011/833/EU, and the consolidated
# texts are licensed CC BY 4.0, "provided you acknowledge the source and indicate any changes".
EURLEX_LICENCE = (
    "CC BY 4.0 (EUR-Lex, texto consolidado; Decisión 2011/833/UE). Cambios: convertido a texto "
    "y troceado por artículos. Sin valor jurídico; solo el DOUE es auténtico"
)
EURLEX_LICENCE_URL = "https://eur-lex.europa.eu/content/legal-notice/legal-notice.html"
BOE_LICENCE = (
    "Reutilización con cita de la fuente; texto consolidado informativo, sin valor jurídico "
    "(condiciones de reutilización de boe.es)"
)
BOE_LICENCE_URL = "https://www.boe.es/informacion/aviso_legal/index.php"
CONTRIBUTORS = {"es": "Colaboradores de {site}", "en": "{site} contributors"}


@dataclass(frozen=True)
class WikiEntry:
    site: str  # es.wikipedia.org
    title: str
    topics: list[str]

    @property
    def key(self) -> str:
        return f"{self.site.removesuffix('.org')}:{self.title}"

    @property
    def language(self) -> str:
        return self.site.split(".", 1)[0]

    @property
    def kind(self) -> str:
        return self.site.split(".")[1]  # wikipedia, wikibooks, wikisource


@dataclass(frozen=True)
class EurlexEntry:
    celex: str
    title: str
    topics: list[str]

    @property
    def key(self) -> str:
        return f"eurlex:{self.celex}"


@dataclass(frozen=True)
class BoeEntry:
    id: str
    topics: list[str]
    title: str | None = None  # the official BOE title runs to hundreds of characters

    @property
    def key(self) -> str:
        return f"boe:{self.id}"


@dataclass(frozen=True)
class WebEntry:
    url: str
    title: str | None
    author: str
    license: str
    license_url: str | None
    language: str
    kind: str
    topics: list[str]

    @property
    def key(self) -> str:
        u = urlsplit(self.url)
        return f"web:{u.netloc}{u.path}"


@dataclass(frozen=True)
class EarEntry:
    """EASA Easy Access Rules, machine-readable XML export (zip with one XML file)."""

    download: str  # the "(XML)" link on the publication page
    page: str  # the publication page, used as the citation link
    title: str
    topics: list[str]

    @property
    def key(self) -> str:
        return f"easa-ear:{self.page.rstrip('/').rsplit('/', 1)[-1]}"


@dataclass(frozen=True)
class Manifest:
    wiki: list[WikiEntry]
    notes: list[dict[str, Any]]
    eurlex: list[EurlexEntry]
    boe: list[BoeEntry]
    web: list[WebEntry]
    ear: list[EarEntry] = field(default_factory=list)


def read_manifest(path: Path) -> Manifest:
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    wiki = [
        WikiEntry(group["site"], title, list(group.get("topics", [])))
        for group in data.get("wiki", [])
        for title in group["titles"]
    ]
    eurlex = [
        EurlexEntry(item["celex"], item["title"], list(item.get("topics", [])))
        for item in data.get("eurlex", [])
    ]
    boe = [
        BoeEntry(item["id"], list(item.get("topics", [])), item.get("title"))
        for item in data.get("boe", [])
    ]
    web: list[WebEntry] = []
    for group in data.get("web", []):
        base = group.get("base", "").rstrip("/")
        for page in group["pages"]:
            spec = {"path": page} if isinstance(page, str) else page
            web.append(
                WebEntry(
                    url=base + spec["path"] if "path" in spec else spec["url"],
                    title=spec.get("title"),
                    author=group["author"],
                    license=group["license"],
                    license_url=group.get("license_url"),
                    language=group["language"],
                    kind=group["kind"],
                    topics=list(spec.get("topics", group.get("topics", []))),
                )
            )
    ear = [
        EarEntry(item["download"], item["page"], item["title"], list(item.get("topics", [])))
        for item in data.get("easa_ear", [])
    ]
    return Manifest(wiki, list(data.get("notes", [])), eurlex, boe, web, ear)


async def _fetch(
    http: httpx.AsyncClient,
    url: str,
    params: dict[str, str] | None = None,
    headers: dict[str, str] | None = None,
) -> httpx.Response:
    """GET with the 429 back-off shared by every loader; the caller reads .json()/.text/.content."""
    for attempt in range(5):
        r = await http.get(url, params=params, headers=headers)
        if r.status_code == 429:
            await asyncio.sleep(float(r.headers.get("retry-after", 5 * (attempt + 1))))
            continue
        r.raise_for_status()
        return r
    raise RuntimeError(f"{url}: still rate-limited after 5 attempts")


async def _get(http: httpx.AsyncClient, url: str, params: dict[str, str]) -> dict[str, Any]:
    return (await _fetch(http, url, params)).json()


async def fetch_wiki(
    http: httpx.AsyncClient, entry: WikiEntry, rights: dict[str, dict[str, str]]
) -> cine.SourceIn:
    api = f"https://{entry.site}/w/api.php"
    if entry.site not in rights:
        info = await _get(
            http,
            api,
            {
                "action": "query",
                "meta": "siteinfo",
                "siprop": "rightsinfo|general",
                "format": "json",
                "formatversion": "2",
            },
        )
        rights[entry.site] = {
            **info["query"]["rightsinfo"],
            "sitename": info["query"]["general"]["sitename"],
        }
    q = await _get(
        http,
        api,
        {
            "action": "query",
            "prop": "extracts|revisions|pageprops",
            "ppprop": "disambiguation",
            "explaintext": "1",
            "exsectionformat": "wiki",
            "rvprop": "ids|timestamp",
            "titles": entry.title,
            "redirects": "1",
            "format": "json",
            "formatversion": "2",
        },
    )
    page = q["query"]["pages"][0]
    if page.get("missing") or not page.get("extract"):
        raise LookupError(f"{entry.key}: page missing or without text")
    if "disambiguation" in page.get("pageprops", {}):
        raise LookupError(f"{entry.key}: a disambiguation page, not knowledge")
    rev = page["revisions"][0]
    title = page["title"]
    lic = rights[entry.site]
    site = lic["sitename"]
    return cine.SourceIn(
        key=entry.key,
        kind=entry.kind,
        title=title,
        author=CONTRIBUTORS[entry.language].format(site=site),
        license=_short_licence(lic.get("text", "")),
        license_url=lic.get("url") or None,
        url=f"https://{entry.site}/w/index.php?title={quote(title.replace(' ', '_'))}&oldid={rev['revid']}",
        language=entry.language,
        published=date.fromisoformat(rev["timestamp"][:10]),
        topics=entry.topics,
        content=page["extract"],
    )


def _clip(text: str | None, limit: int) -> str | None:
    """Cut at a word boundary with an ellipsis: titles are labels, the permalink has the rest."""
    if not text or len(text) <= limit:
        return text
    return text[: limit - 1].rsplit(" ", 1)[0] + "…"


def _short_licence(text: str) -> str:
    """'Creative Commons Attribution-Share Alike 4.0' -> 'CC BY-SA 4.0'; anything else verbatim."""
    t = text.strip()
    if t.lower().startswith("creative commons attribution-share alike"):
        return "CC BY-SA " + t.rsplit(" ", 1)[-1]
    return t or "unknown"


def read_note(base: Path, note: dict[str, Any]) -> cine.SourceIn:
    published = note.get("published")
    return cine.SourceIn(
        key=note["key"],
        kind="notes",
        title=note["title"],
        author=note.get("author"),
        license=note["license"],
        license_url=note.get("license_url"),
        url=note["url"],
        language=note["language"],
        published=date.fromisoformat(str(published)) if published else None,
        topics=list(note.get("topics", [])),
        content=(base / note["file"]).read_text(encoding="utf-8"),
    )


async def fetch_eurlex(http: httpx.AsyncClient, entry: EurlexEntry) -> cine.SourceIn:
    r = await _fetch(
        http,
        official.eurlex_url(entry.celex),
        headers={"Accept": official.EURLEX_ACCEPT, "Accept-Language": official.EURLEX_LANG},
    )
    content = official.require_min_text(entry.key, official.eurlex_to_text(r.text))
    return cine.SourceIn(
        key=entry.key,
        kind="eurlex",
        title=entry.title,
        author="Unión Europea",
        license=EURLEX_LICENCE,
        license_url=EURLEX_LICENCE_URL,
        url=official.eurlex_permalink(entry.celex),
        language="es",
        published=official.eurlex_published(entry.celex),
        topics=entry.topics,
        content=content,
    )


async def fetch_boe(http: httpx.AsyncClient, entry: BoeEntry) -> cine.SourceIn:
    meta = await _fetch(
        http,
        official.BOE_API.format(id=entry.id, part="metadatos"),
        headers={"Accept": "application/xml"},
    )
    title, published = official.boe_metadata(meta.text)
    await asyncio.sleep(PAUSE_S)
    body = await _fetch(
        http,
        official.BOE_API.format(id=entry.id, part="texto"),
        headers={"Accept": "application/xml"},
    )
    content = official.require_min_text(entry.key, official.boe_to_text(body.text))
    return cine.SourceIn(
        key=entry.key,
        kind="boe",
        title=entry.title or _clip(title, 300) or entry.id,
        author="Agencia Estatal Boletín Oficial del Estado",
        license=BOE_LICENCE,
        license_url=BOE_LICENCE_URL,
        url=official.boe_permalink(entry.id),
        language="es",
        published=published,
        topics=entry.topics,
        content=content,
    )


async def fetch_web(http: httpx.AsyncClient, entry: WebEntry) -> cine.SourceIn:
    r = await _fetch(http, entry.url, headers={"Accept-Language": entry.language})
    page = official.web_to_page(r.text)
    content = official.require_min_text(entry.key, page.text)
    title = entry.title or page.h1
    if not title:
        raise LookupError(f"{entry.key}: no title in the manifest nor an h1 in the page")
    return cine.SourceIn(
        key=entry.key,
        kind=entry.kind,
        title=title,
        author=entry.author,
        license=entry.license,
        license_url=entry.license_url,
        url=entry.url,
        language=entry.language,
        published=page.published,
        topics=entry.topics,
        content=content,
    )


EASA_LICENSE = "Reproduction authorised provided the source is acknowledged (EASA copyright notice)"
EASA_LICENSE_URL = "https://www.easa.europa.eu/copyright-disclaimer"


async def fetch_ear(http: httpx.AsyncClient, entry: EarEntry) -> cine.SourceIn:
    r = await _fetch(http, entry.download)
    with zipfile.ZipFile(io.BytesIO(r.content)) as z:
        members = [i for i in z.infolist() if i.filename.lower().endswith(".xml")]
        if len(members) != 1 or members[0].file_size > official.EAR_MAX_XML_BYTES:
            raise LookupError(f"{entry.key}: expected one XML file of sane size in the zip")
        xml = z.read(members[0])
    content = official.require_min_text(entry.key, official.ear_to_text(xml))
    return cine.SourceIn(
        key=entry.key,
        kind="easa",
        title=entry.title,
        author="EASA — European Union Aviation Safety Agency",
        license=EASA_LICENSE,
        license_url=EASA_LICENSE_URL,
        url=entry.page,
        language="en",
        published=official.ear_published(xml),
        topics=entry.topics,
        content=content,
    )


async def load(manifest: Path, only: set[str], workspace: str | None) -> int:
    settings = Settings()
    owner_engine = make_engine(settings.owner_database_url, pool_size=2)
    app_engine = make_engine(settings.database_url, pool_size=2)
    owner, app = make_sessionmaker(owner_engine), make_sessionmaker(app_engine)
    try:
        async with owner_scope(owner) as s:
            ids = list((await s.execute(select(Workspace.id))).scalars())
        if workspace:
            ws = uuid.UUID(workspace)
        elif len(ids) == 1:
            ws = ids[0]
        else:
            print(f"{len(ids)} workspaces: pass --workspace <id> for the jobs", file=sys.stderr)
            return 2
        mf = read_manifest(manifest)
        sources: list[cine.SourceIn] = [
            read_note(manifest.parent, n) for n in mf.notes if not only or n["key"] in only
        ]
        failed = 0
        rights: dict[str, dict[str, str]] = {}
        async with httpx.AsyncClient(
            headers={"User-Agent": USER_AGENT}, timeout=60, follow_redirects=True
        ) as http:
            jobs_: list[tuple[str, Any]] = [
                *((e.key, lambda e=e: fetch_wiki(http, e, rights)) for e in mf.wiki),
                *((e.key, lambda e=e: fetch_eurlex(http, e)) for e in mf.eurlex),
                *((e.key, lambda e=e: fetch_boe(http, e)) for e in mf.boe),
                *((e.key, lambda e=e: fetch_web(http, e)) for e in mf.web),
                *((e.key, lambda e=e: fetch_ear(http, e)) for e in mf.ear),
            ]
            for key, fetch in jobs_:
                if only and key not in only:
                    continue
                try:
                    sources.append(await fetch())
                except (
                    LookupError,
                    httpx.HTTPError,
                    KeyError,
                    ET.ParseError,
                    ValidationError,
                ) as exc:
                    failed += 1
                    print(f"skip {key}: {exc}", file=sys.stderr)
                await asyncio.sleep(PAUSE_S)
        for src in sources:
            async with owner_scope(owner) as s:
                sid = await cine.upsert_source(s, src)
            async with workspace_scope(app, ws) as s:
                await jobs.enqueue(
                    s, system_actor(ws), "ingest_cine_source", {"source_id": str(sid)}, priority=200
                )
            print(f"queued {src.key} ({src.license}, {len(src.content)} chars)")
        print(f"{len(sources)} sources queued, {failed} skipped")
        return 1 if failed else 0
    finally:
        await owner_engine.dispose()
        await app_engine.dispose()


def fetch_model() -> int:
    target = embedding.model_dir()
    target.mkdir(parents=True, exist_ok=True)
    with httpx.Client(headers={"User-Agent": USER_AGENT}, follow_redirects=True, timeout=120) as h:
        for name, digest in embedding.MODEL_FILES.items():
            path = target / name
            if path.is_file() and embedding.sha256_file(path) == digest:
                print(f"ok {name}")
                continue
            part = path.with_suffix(path.suffix + ".part")
            url = HF_URL.format(
                model=embedding.MODEL_NAME, revision=embedding.MODEL_REVISION, name=name
            )
            with h.stream("GET", url) as r, part.open("wb") as f:
                r.raise_for_status()
                for block in r.iter_bytes(1 << 20):
                    f.write(block)
            if embedding.sha256_file(part) != digest:
                part.unlink()
                print(f"{name}: sha256 mismatch, refused", file=sys.stderr)
                return 1
            os.replace(part, path)
            print(f"fetched {name}")
    print(f"model ready in {target}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m lightwake_worker.cine_corpus")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("fetch-model", help="download the E5 model files (sha256-checked)")
    p = sub.add_parser("load", help="fetch the manifest's sources and queue their indexing")
    p.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    p.add_argument("--only", action="append", default=[], help="source key (repeatable)")
    p.add_argument("--workspace", help="workspace id for the jobs (default: the only one)")
    args = parser.parse_args(argv)
    if args.cmd == "fetch-model":
        return fetch_model()
    return asyncio.run(load(args.manifest, set(args.only), args.workspace))


if __name__ == "__main__":
    raise SystemExit(main())
