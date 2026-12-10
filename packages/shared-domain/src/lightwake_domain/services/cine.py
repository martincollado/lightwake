# SPDX-License-Identifier: AGPL-3.0-or-later
"""Cinematography knowledge: hybrid search with citations, and indexing (ADR-030).

Search (any reader, app role): two legs fused with Reciprocal Rank Fusion (k = 60, the value of
the original paper, as Aerset uses):

- lexical: the query's Spanish AND English lexemes joined with OR (`websearch_to_tsquery` would
  AND every word, so a whole question would match nothing) against the generated `tsv` (GIN);
- semantic: E5 "query:" embedding against the chunks' "passage:" embeddings (HNSW, cosine).

Without the model files the search still answers from the lexical leg and says so (`mode`
"lexical"), never pretending. Every hit carries its source's title, author, licence and permalink.

Indexing (`index_source`) runs as the OWNER role in the worker: the app role cannot write these
tables (SELECT-only RLS). It is idempotent: a source whose text, model and chunker are unchanged is
skipped; otherwise its chunks are replaced in one transaction.
"""

import asyncio
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from functools import lru_cache
import hashlib
from typing import Any, Protocol
import uuid

import numpy as np
from sqlalchemy import delete, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
import structlog

from lightwake_domain.auth import Actor
from lightwake_domain.cine import chunking, crosslingual
from lightwake_domain.cine.embedding import (
    MODEL_NAME,
    MODEL_REVISION,
    EmbeddingModelMissingError,
    default_embedder,
)
from lightwake_domain.errors import NotFoundError, ValidationError
from lightwake_domain.persistence.cine_models import CineChunk, CineSource

log = structlog.get_logger()

RRF_K = 60
MIN_QUERY = 2
MAX_QUERY = 300
MAX_LIMIT = 20
MAX_PER_SOURCE = 3
MAX_PER_SECTION = (
    1  # one long section (a 200-line legal provision) must not fill the list (ADR-032)
)
LANGUAGES = ("es", "en")
#: Text search configuration per language. `ts_config` is TEXT checked against these two values
#: and mapped back to regconfig in the generated `tsv` (migration 0064): a new one needs both.
TS_CONFIG = {"es": "spanish", "en": "english"}
EMBED_BATCH = 16


class TextEmbedder(Protocol):
    name: str

    def embed(self, texts: Sequence[str], *, kind: str) -> list[np.ndarray]: ...


def indexed_with(embedder: TextEmbedder) -> str:
    return f"{embedder.name}/chunker-v{chunking.CHUNKER_VERSION}"


@lru_cache(maxsize=1)
def query_embedder() -> TextEmbedder | None:
    """The process-wide model, or None when its files are absent (lexical-only search).

    Decided once per process: installing the model means a restart, like any other config."""
    try:
        return default_embedder()
    except EmbeddingModelMissingError as exc:
        log.warning("cine.embedder_missing", error=str(exc))
        return None


def sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _vector_literal(vec: np.ndarray) -> str:
    return "[" + ",".join(f"{x:.7f}" for x in vec.tolist()) + "]"


# ── Search ───────────────────────────────────────────────────────────────────

#: What a search reads: the open corpus plus the actor's own private notes (RLS keeps the notes to
#: the workspace; `:uid` keeps them to their author). Each branch keeps its own HNSW/GIN index.
_POOL = """
pool AS (
    SELECT c.id, c.tsv, c.embedding, c.language FROM cine_chunks c
    UNION ALL
    SELECT n.id, n.tsv, n.embedding, n.language FROM cine_note_chunks n WHERE n.user_id = :uid
)"""


def _lexical(name: str, query_param: str, configs_param: str) -> str:
    """A keyword leg: the query's lexemes under each config, joined with OR (websearch_to_tsquery
    would AND every word and a whole question would match nothing), ranked with ts_rank_cd."""
    return f"""
{name}_q AS (
    SELECT to_tsquery('simple', string_agg(quote_literal(l), ' | ')) AS q
    FROM (
        SELECT DISTINCT unnest(tsvector_to_array(to_tsvector(cfg::regconfig, :{query_param}))) AS l
        FROM unnest(CAST(:{configs_param} AS text[])) AS cfg
    ) lexemes
),
{name} AS (
    SELECT p.id, row_number() OVER (ORDER BY ts_rank_cd(p.tsv, {name}_q.q) DESC, p.id) AS rank
    FROM pool p, {name}_q
    WHERE {name}_q.q IS NOT NULL AND p.tsv @@ {name}_q.q
      AND (CAST(:lang AS text) IS NULL OR p.language = CAST(:lang AS text))
    ORDER BY ts_rank_cd(p.tsv, {name}_q.q) DESC, p.id
    LIMIT :k
)"""


def _semantic(name: str, vector_param: str) -> str:
    return f"""
{name} AS (
    SELECT p.id, row_number() OVER (ORDER BY p.embedding <=> CAST(:{vector_param} AS vector), p.id)
           AS rank
    FROM pool p
    WHERE p.embedding IS NOT NULL
      AND (CAST(:lang AS text) IS NULL OR p.language = CAST(:lang AS text))
    ORDER BY p.embedding <=> CAST(:{vector_param} AS vector), p.id
    LIMIT :k
)"""


_FUSED = """
fused AS (
    SELECT id, sum(1.0 / (:rrf_k + rank)) AS score, array_agg(DISTINCT leg) AS legs
    FROM ({legs}) legs
    GROUP BY id
)
SELECT f.score, f.legs,
       coalesce(c.id, nc.id) AS chunk_id,
       coalesce(c.section, nc.section) AS section,
       coalesce(c.body, nc.body) AS body,
       s.id AS source_id, s.title, s.author, s.license, s.license_url, s.url,
       coalesce(s.language, n.language) AS language, s.published, s.kind,
       n.id AS note_id, n.title AS note_title
FROM fused f
LEFT JOIN cine_chunks c ON c.id = f.id
LEFT JOIN cine_sources s ON s.id = c.source_id
LEFT JOIN cine_note_chunks nc ON nc.id = f.id
LEFT JOIN cine_notes n ON n.id = nc.note_id
ORDER BY f.score DESC, coalesce(c.id, nc.id)
"""

#: Leg name -> what it says in `matched` (the English legs count as their kind too).
_LEG_KIND = {"lex": "lexical", "vec": "semantic", "lex_en": "lexical", "vec_en": "semantic"}


def _source_out(r: Any) -> dict[str, Any]:
    if r["note_id"] is not None:
        return {
            "id": str(r["note_id"]),
            "kind": "note",
            "title": r["note_title"],
            "author": None,
            "license": None,
            "license_url": None,
            "url": None,
            "language": r["language"],
            "published": None,
        }
    return {
        "id": str(r["source_id"]),
        "kind": r["kind"],
        "title": r["title"],
        "author": r["author"],
        "license": r["license"],
        "license_url": r["license_url"],
        "url": r["url"],
        "language": r["language"],
        "published": r["published"].isoformat() if r["published"] else None,
    }


async def search(
    session: AsyncSession,
    actor: Actor,
    query: str,
    *,
    limit: int = 8,
    lang: str | None = None,
    embedder: TextEmbedder | None = None,
) -> dict[str, Any]:
    """Hybrid search over the corpus and the actor's own notes. `embedder` None = lexical only.

    A Spanish query is also translated to English with the glossary (`crosslingual`) and searched
    again, lexically and semantically: the small E5 model alone leans to the query's language, and
    most of the drone regulation guidance and much of the craft corpus is in English."""
    actor.read()
    q = " ".join(query.split())
    if not MIN_QUERY <= len(q) <= MAX_QUERY:
        raise ValidationError(
            f"the query must have {MIN_QUERY} to {MAX_QUERY} characters", field="q"
        )
    if lang is not None and lang not in LANGUAGES:
        raise ValidationError(f"lang must be one of {', '.join(LANGUAGES)}", field="lang")
    limit = max(1, min(limit, MAX_LIMIT))
    k = max(limit * 4, 20)
    configs = [TS_CONFIG[lang]] if lang else list(TS_CONFIG.values())
    translated = None if lang == "es" else crosslingual.to_english(q)
    params: dict[str, Any] = {
        "q": q,
        "configs": configs,
        "lang": lang,
        "k": k,
        "rrf_k": RRF_K,
        "uid": actor.user_id,
    }
    ctes = [_POOL, _lexical("lex", "q", "configs")]
    legs = ["lex"]
    if translated:
        params |= {"q_en": translated, "configs_en": ["english"]}
        ctes.append(_lexical("lex_en", "q_en", "configs_en"))
        legs.append("lex_en")
    if embedder is not None:
        texts = [q, translated] if translated else [q]
        vecs = await asyncio.to_thread(embedder.embed, texts, kind="query")
        params["v"] = _vector_literal(vecs[0])
        ctes.append(_semantic("vec", "v"))
        legs.append("vec")
        if translated:
            params["v_en"] = _vector_literal(vecs[1])
            ctes.append(_semantic("vec_en", "v_en"))
            legs.append("vec_en")
    union = " UNION ALL ".join(f"SELECT id, rank, '{leg}' AS leg FROM {leg}" for leg in legs)
    sql = "WITH " + ",".join(ctes) + "," + _FUSED.format(legs=union)
    rows = (await session.execute(text(sql), params)).mappings().all()

    per_source: dict[Any, int] = {}
    per_section: dict[tuple[Any, str | None], int] = {}
    results: list[dict[str, Any]] = []
    for r in rows:
        key = r["source_id"] or r["note_id"]
        seen, in_section = per_source.get(key, 0), per_section.get((key, r["section"]), 0)
        if seen >= MAX_PER_SOURCE or in_section >= MAX_PER_SECTION:
            continue
        per_source[key] = seen + 1
        per_section[key, r["section"]] = in_section + 1
        results.append(
            {
                "chunk_id": str(r["chunk_id"]),
                "section": r["section"],
                "text": r["body"],
                "score": round(float(r["score"]), 6),
                "matched": sorted({_LEG_KIND[leg] for leg in r["legs"]}),
                "source": _source_out(r),
            }
        )
        if len(results) >= limit:
            break
    return {
        "query": q,
        "translated": translated,
        "mode": "hybrid" if embedder else "lexical",
        "results": results,
    }


async def list_sources(session: AsyncSession, actor: Actor) -> list[dict[str, Any]]:
    actor.read()
    counts = text("SELECT source_id, count(*) AS n FROM cine_chunks GROUP BY source_id")
    n = {r.source_id: r.n for r in (await session.execute(counts))}
    sources = (await session.execute(select(CineSource).order_by(CineSource.title))).scalars()
    return [
        {
            "id": str(s.id),
            "key": s.key,
            "kind": s.kind,
            "title": s.title,
            "author": s.author,
            "license": s.license,
            "license_url": s.license_url,
            "url": s.url,
            "language": s.language,
            "published": s.published.isoformat() if s.published else None,
            "topics": list(s.topics or []),
            "chunks": n.get(s.id, 0),
            "indexed_at": s.indexed_at.isoformat() if s.indexed_at else None,
        }
        for s in sources
    ]


# ── Loading and indexing (owner role only) ───────────────────────────────────


@dataclass(frozen=True)
class SourceIn:
    key: str
    kind: str
    title: str
    license: str
    url: str
    language: str
    content: str
    author: str | None = None
    license_url: str | None = None
    published: date | None = None
    topics: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        if self.language not in LANGUAGES:
            raise ValidationError(f"language must be one of {', '.join(LANGUAGES)}")
        if not self.content.strip():
            raise ValidationError("a source needs text", key=self.key)
        if not self.license.strip() or not self.url.strip():
            raise ValidationError("a source needs its licence and URL", key=self.key)
        for name, limit in (("key", 300), ("title", 300), ("license", 300), ("url", 1000)):
            if len(getattr(self, name)) > limit:
                raise ValidationError(f"{name} is longer than {limit} characters", key=self.key)
        if len(self.author or "") > 300 or len(self.license_url or "") > 500:
            raise ValidationError("author or licence URL too long", key=self.key)


async def upsert_source(owner: AsyncSession, src: SourceIn) -> uuid.UUID:
    """Owner session. Inserts or refreshes by `key`; indexing is the worker's job."""
    values = {
        "key": src.key,
        "kind": src.kind,
        "title": src.title,
        "author": src.author,
        "license": src.license,
        "license_url": src.license_url,
        "url": src.url,
        "language": src.language,
        "published": src.published,
        "topics": src.topics,
        "content": src.content,
        "content_sha256": sha256_text(src.content),
    }
    stmt = insert(CineSource).values(id=uuid.uuid4(), **values)
    stmt = stmt.on_conflict_do_update(
        index_elements=[CineSource.key],
        set_={**values, "updated_at": text("now()")},
    ).returning(CineSource.id)
    return (await owner.execute(stmt)).scalar_one()


async def index_source(
    owner: AsyncSession, source_id: uuid.UUID, embedder: TextEmbedder
) -> dict[str, Any]:
    """Owner session. Chunks and embeds one source; skipped when nothing changed."""
    src = (
        await owner.execute(select(CineSource).where(CineSource.id == source_id).with_for_update())
    ).scalar_one_or_none()
    if src is None:
        raise NotFoundError("cine source not found", source_id=str(source_id))
    version = indexed_with(embedder)
    digest = sha256_text(src.content)
    if src.indexed_sha256 == digest and src.indexed_with == version:
        return {"status": "unchanged", "source": src.key}
    chunks = chunking.chunk_text(src.content)
    vectors: list[np.ndarray] = []
    for i in range(0, len(chunks), EMBED_BATCH):
        batch = [c.embedding_text(src.title) for c in chunks[i : i + EMBED_BATCH]]
        vectors += await asyncio.to_thread(embedder.embed, batch, kind="passage")
    tokens = getattr(embedder, "token_count", None)
    await owner.execute(delete(CineChunk).where(CineChunk.source_id == src.id))
    if chunks:
        await owner.execute(
            insert(CineChunk),
            [
                {
                    "id": uuid.uuid4(),
                    "source_id": src.id,
                    "ordinal": c.ordinal,
                    "section": c.section[:300] if c.section else None,
                    "body": c.body,
                    "token_count": tokens(c.embedding_text(src.title)) if tokens else 0,
                    "language": src.language,
                    "ts_config": TS_CONFIG[src.language],
                    "embedding": v.tolist(),
                }
                for c, v in zip(chunks, vectors, strict=True)
            ],
        )
    src.indexed_sha256 = digest
    src.content_sha256 = digest
    src.indexed_with = version
    src.indexed_at = datetime.now(UTC)
    await owner.flush()
    return {"status": "indexed", "source": src.key, "chunks": len(chunks)}


__all__ = [
    "MODEL_NAME",
    "MODEL_REVISION",
    "SourceIn",
    "TextEmbedder",
    "index_source",
    "list_sources",
    "query_embedder",
    "search",
    "upsert_source",
]
