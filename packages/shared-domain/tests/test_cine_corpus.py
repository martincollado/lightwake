# SPDX-License-Identifier: AGPL-3.0-or-later
"""Corpus tables: read-only RLS for the app role, idempotent indexing, hybrid search with citations."""

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_domain.auth import Actor
from lightwake_domain.enums import Role
from lightwake_domain.errors import ForbiddenError, ValidationError
from lightwake_domain.persistence import rls
from lightwake_domain.services import cine
from lightwake_domain.testing import HashEmbedder
from tests.cine_fixtures import ALL, AXIS, GOLDEN


async def _load(engines, sources=ALL, embedder=None):
    owner, _ = engines
    embedder = embedder or HashEmbedder()
    ids = []
    async with AsyncSession(owner) as s, s.begin():
        for src in sources:
            sid = await cine.upsert_source(s, src)
            ids.append(sid)
            await cine.index_source(s, sid, embedder)
    return ids


async def test_index_is_idempotent_and_reindexes_when_the_text_changes(engines):
    owner, _ = engines
    [sid] = await _load(engines, [GOLDEN])
    async with AsyncSession(owner) as s, s.begin():
        again = await cine.index_source(s, sid, HashEmbedder())
        assert again["status"] == "unchanged"
        changed = GOLDEN.__class__(**{**GOLDEN.__dict__, "content": GOLDEN.content + "\nOtra."})
        assert await cine.upsert_source(s, changed) == sid  # same key, same row
        redo = await cine.index_source(s, sid, HashEmbedder())
        assert redo == {"status": "indexed", "source": GOLDEN.key, "chunks": 3}
        n = (await s.execute(text("SELECT count(*) FROM cine_chunks"))).scalar_one()
        assert n == 3


async def test_app_role_reads_but_cannot_write_even_after_a_fresh_grant(engines, scope, owner):
    await _load(engines, [AXIS])
    owner_engine, _ = engines
    async with owner_engine.begin() as conn:  # what every later migration runs
        for stmt in rls.grant_statements():
            await conn.execute(text(stmt))
    async with scope(owner) as s:
        assert (await s.execute(text("SELECT count(*) FROM cine_sources"))).scalar_one() == 1
    for sql in (
        "INSERT INTO cine_sources (id, key, kind, title, license, url, language, topics, content,"
        " content_sha256) VALUES (gen_random_uuid(), 'x', 'notes', 't', 'l', 'u', 'es', '{}',"
        " 'c', 'h')",
        "UPDATE cine_chunks SET body = 'poisoned'",
        "DELETE FROM cine_sources",
    ):
        if sql.startswith("INSERT"):
            with pytest.raises(DBAPIError, match="row-level security"):
                async with scope(owner) as s:
                    await s.execute(text(sql))
        else:  # no policy for UPDATE/DELETE: zero rows visible to change
            async with scope(owner) as s:
                assert (await s.execute(text(sql))).rowcount == 0  # ty: ignore[unresolved-attribute]
    async with scope(owner) as s:
        assert (await s.execute(text("SELECT count(*) FROM cine_sources"))).scalar_one() == 1


async def test_hybrid_search_cites_the_source_and_both_legs_contribute(engines, scope, owner):
    await _load(engines)
    async with scope(owner) as s:
        out = await cine.search(
            s, owner, "¿Cuándo es la hora dorada para rodar exteriores?", embedder=HashEmbedder()
        )
    assert out["mode"] == "hybrid"
    top = out["results"][0]
    assert top["section"] == "Hora dorada"
    assert set(top["matched"]) == {"lexical", "semantic"}
    assert top["source"]["license"] == "CC0 1.0"
    assert top["source"]["url"] == "https://example.org/luz-de-tarde"
    assert top["source"]["title"] == "Luz de tarde"


async def test_a_question_matches_lexically_with_or_not_and(engines, scope, owner):
    """websearch_to_tsquery would AND every word and find nothing for a whole question."""
    await _load(engines)
    async with scope(owner) as s:
        out = await cine.search(s, owner, "qué pasa si la cámara cruza el eje entre dos personajes")
    assert out["mode"] == "lexical"
    assert out["results"][0]["source"]["title"] == "El eje de acción"
    assert out["results"][0]["matched"] == ["lexical"]


async def test_lang_filter_and_english_stemming(engines, scope, owner):
    await _load(engines)
    async with scope(owner) as s:
        en = await cine.search(s, owner, "portrait lens", lang="en")
        es = await cine.search(s, owner, "portrait lens", lang="es")
    assert en["results"][0]["section"] == "Portraits"  # "portrait" stems to match "Portraits"
    assert all(r["source"]["language"] == "es" for r in es["results"])


async def test_search_validates_and_needs_a_reader(engines, scope, owner):
    async with scope(owner) as s:
        with pytest.raises(ValidationError):
            await cine.search(s, owner, " a ")
        with pytest.raises(ValidationError):
            await cine.search(s, owner, "hora", lang="fr")
    client = Actor(workspace_id=owner.workspace_id, user_id="c", role=Role.CLIENT)
    async with scope(owner) as s:
        with pytest.raises(ForbiddenError):
            await cine.search(s, client, "hora dorada")


async def test_list_sources_counts_chunks(engines, scope, owner):
    await _load(engines)
    async with scope(owner) as s:
        sources = {x["key"]: x for x in await cine.list_sources(s, owner)}
    assert sources[GOLDEN.key]["chunks"] == 3
    assert sources[GOLDEN.key]["license"] == "CC0 1.0"


ROOM_TONE = GOLDEN.__class__(
    key="test:en:room-tone",
    kind="notes",
    title="Presence test",
    license="CC0 1.0",
    url="https://example.org/presence",
    language="en",
    content="## Room tone\nRecord a minute of presence on every set so the editor can fill gaps.",
)


async def test_glossary_leg_reaches_an_english_only_source(engines, scope, owner):
    await _load(engines, [GOLDEN, AXIS, ROOM_TONE])
    async with scope(owner) as s:
        out = await cine.search(s, owner, "¿cómo grabo el tono de sala?", embedder=HashEmbedder())
        plain = await cine.search(s, owner, "¿cómo grabo el tono de sala?", lang="es")
    assert out["translated"] == "room tone presence"
    assert out["results"][0]["source"]["title"] == "Presence test"
    assert plain["translated"] is None  # lang=es: no English leg


async def test_one_hit_per_section_lets_other_sections_in(engines, scope, owner):
    long_section = GOLDEN.__class__(
        key="test:es:largo",
        kind="notes",
        title="Seguro de prueba",
        license="CC0 1.0",
        url="https://example.org/largo",
        language="es",
        content="== Disposición larga ==\n"
        + "\n\n".join(
            f"El seguro obligatorio cubre el caso {i} de la demostración." * 8 for i in range(6)
        )
        + "\n\n== Artículo 8. Obligaciones de seguro ==\nEl operador tendrá un seguro de responsabilidad civil.",
    )
    await _load(engines, [long_section])
    async with scope(owner) as s:
        out = await cine.search(s, owner, "seguro obligatorio de responsabilidad civil", limit=3)
    sections = [r["section"] for r in out["results"]]
    assert sections.count("Disposición larga") == 1
    assert "Artículo 8. Obligaciones de seguro" in sections
