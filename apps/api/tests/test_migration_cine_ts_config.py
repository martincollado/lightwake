# SPDX-License-Identifier: AGPL-3.0-or-later
"""Migration 0064 (`ts_config` regconfig -> text, so pg_upgrade can move the database) run for
real on a scratch database: upgrade from 0063 with English and Spanish chunks of the corpus and of
a note in it, then check that every row keeps the very same tsvector, that keyword searches in both
languages return the same rows in the same order with the same rank, that the GIN indexes are back,
that no user column of a reg* type is left, and that a configuration other than the two the corpus
uses is refused. Then downgrade (regconfig again, same tsvectors) and upgrade again.

The ORM-built schema of the other suites never runs a migration, so this is the only test that does.
It makes its own database next to the test one and drops it afterwards.
"""

import asyncio
import os
from pathlib import Path
import uuid

from alembic import command
from alembic.config import Config
import asyncpg
import pytest
from sqlalchemy.engine import make_url

from lightwake_domain.testing import database_urls

OWNER, _ = database_urls("api")
INI = Path(__file__).resolve().parents[1] / "alembic.ini"

TABLES = ("cine_chunks", "cine_note_chunks")

#: (config, section, body): accents, a NULL section, words that stem differently per language.
CHUNKS = [
    ("spanish", "Hora dorada", "La luz cálida del atardecer alarga las sombras y suaviza la piel."),
    ("spanish", None, "Grabar el tono de sala antes de recoger: treinta segundos de silencio."),
    (
        "spanish",
        "Eje de acción",
        "Si la cámara cruza el eje, los personajes parecen cambiar de lado.",
    ),
    ("english", "Golden hour", "The warm light of sunset lengthens shadows and softens skin."),
    ("english", None, "Record room tone before wrapping: thirty seconds of silence."),
    ("english", "180-degree rule", "Crossing the line makes the characters swap sides on screen."),
]

#: Keyword queries as the search builds them: the query's lexemes under a config, ORed.
QUERIES = [
    ("spanish", "luz cálida de las sombras"),
    ("spanish", "grabando tonos de salas"),
    ("spanish", "cruzar el eje con la cámara"),
    ("english", "warm lights and shadows"),
    ("english", "recording the room tones"),
    ("english", "crossed lines swapping sides"),
]

RANKED = """
WITH q AS (
    SELECT to_tsquery('simple', string_agg(quote_literal(l), ' | ')) AS q
    FROM (SELECT DISTINCT unnest(tsvector_to_array(to_tsvector($1::regconfig, $2))) AS l) lexemes
)
SELECT t.id, ts_rank_cd(t.tsv, q.q) AS rank
FROM {table} t, q
WHERE t.tsv @@ q.q
ORDER BY rank DESC, t.id
"""

REG_COLUMNS = """
SELECT n.nspname, c.relname, a.attname, t.typname
FROM pg_attribute a
JOIN pg_class c ON c.oid = a.attrelid
JOIN pg_namespace n ON n.oid = c.relnamespace
JOIN pg_type t ON t.oid = a.atttypid
WHERE t.typname LIKE 'reg%' AND a.attnum > 0 AND NOT a.attisdropped
  AND c.relkind IN ('r', 'm', 'p')
  AND n.nspname NOT IN ('pg_catalog', 'information_schema') AND n.nspname NOT LIKE 'pg_toast%'
"""


def _dsn(url: str, database: str | None = None) -> str:
    u = make_url(url).set(drivername="postgresql")
    if database:
        u = u.set(database=database)
    return u.render_as_string(hide_password=False)


def _run(coro):
    return asyncio.run(coro)


@pytest.fixture
def scratch(monkeypatch):
    name = f"{make_url(OWNER).database}_mig"

    async def admin(sql: str) -> None:
        conn = await asyncpg.connect(_dsn(OWNER, "postgres"))
        try:
            await conn.execute(sql)
        finally:
            await conn.close()

    try:
        _run(admin(f'DROP DATABASE IF EXISTS "{name}"'))
        _run(admin(f'CREATE DATABASE "{name}"'))
    except (OSError, asyncpg.PostgresError) as exc:  # no database: skip, as the other suites do
        if os.environ.get("CI"):
            raise
        pytest.skip(f"no PostgreSQL to migrate on: {exc}")
    url = make_url(OWNER).set(database=name).render_as_string(hide_password=False)
    monkeypatch.setenv("OWNER_DATABASE_URL", url)
    yield _dsn(OWNER, name)
    _run(admin(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))


def _cfg() -> Config:
    cfg = Config(str(INI))
    cfg.set_main_option("script_location", str(INI.parent / "alembic"))
    return cfg


async def _fetch(dsn: str, sql: str, *args):
    conn = await asyncpg.connect(dsn)
    try:
        return await conn.fetch(sql, *args)
    finally:
        await conn.close()


async def _exec(dsn: str, sql: str, *args):
    conn = await asyncpg.connect(dsn)
    try:
        await conn.execute(sql, *args)
    finally:
        await conn.close()


async def _seed(dsn: str) -> None:
    ws, src, note = (uuid.uuid4() for _ in range(3))
    conn = await asyncpg.connect(dsn)
    try:
        await conn.execute(
            "INSERT INTO workspaces (id, name, default_language, settings) VALUES ($1, 'W', 'es', '{}'::jsonb)",
            ws,
        )
        await conn.execute(
            "INSERT INTO cine_sources (id, key, kind, title, license, url, language, topics, "
            "content, content_sha256) VALUES ($1, 'test:src', 'docs', 'S', 'CC BY-SA 4.0', "
            "'https://example.org/s', 'es', '{}', '', '')",
            src,
        )
        await conn.execute(
            "INSERT INTO cine_notes (id, workspace_id, user_id, title, body, language, topics) "
            "VALUES ($1, $2, 'u1', 'N', '', 'es', '{}')",
            note,
            ws,
        )
        for i, (cfg, section, body) in enumerate(CHUNKS):
            lang = "es" if cfg == "spanish" else "en"
            await conn.execute(
                "INSERT INTO cine_chunks (id, source_id, ordinal, section, body, token_count, "
                "language, ts_config) VALUES ($1, $2, $3, $4, $5, 0, $6, $7::regconfig)",
                uuid.uuid4(),
                src,
                i,
                section,
                body,
                lang,
                cfg,
            )
            await conn.execute(
                "INSERT INTO cine_note_chunks (id, workspace_id, note_id, user_id, ordinal, "
                "section, body, token_count, language, ts_config) "
                "VALUES ($1, $2, $3, 'u1', $4, $5, $6, 0, $7, $8::regconfig)",
                uuid.uuid4(),
                ws,
                note,
                i,
                section,
                body,
                lang,
                cfg,
            )
    finally:
        await conn.close()


def _snapshot(dsn: str) -> dict:
    """Every row's tsvector and config, and every query's ranked hits, per table."""
    out: dict = {}
    for table in TABLES:
        rows = _run(
            _fetch(dsn, f"SELECT id, ts_config::text AS cfg, tsv::text AS tsv FROM {table}")
        )
        out[table, "rows"] = {r["id"]: (r["cfg"], r["tsv"]) for r in rows}
        for cfg, q in QUERIES:
            hits = _run(_fetch(dsn, RANKED.format(table=table), cfg, q))
            out[table, cfg, q] = [(h["id"], h["rank"]) for h in hits]
    return out


def _column(dsn: str, table: str, column: str):
    return _run(
        _fetch(
            dsn,
            "SELECT format_type(a.atttypid, a.atttypmod) AS type, a.attgenerated::text AS gen "
            "FROM pg_attribute a WHERE a.attrelid = $1::regclass AND a.attname = $2",
            table,
            column,
        )
    )[0]


def _gin_indexes(dsn: str) -> set[str]:
    rows = _run(
        _fetch(
            dsn,
            "SELECT indexname FROM pg_indexes WHERE indexdef LIKE '%USING gin (tsv)%' "
            "AND tablename = ANY($1::text[])",
            list(TABLES),
        )
    )
    return {r["indexname"] for r in rows}


def test_ts_config_becomes_text_and_search_does_not_change(scratch):
    cfg = _cfg()
    command.upgrade(cfg, "0063")
    _run(_seed(scratch))
    before = _snapshot(scratch)
    for table in TABLES:  # the fixture really exercises both languages and real hits
        assert {c for c, _ in before[table, "rows"].values()} == {"spanish", "english"}
        for c, q in QUERIES:
            assert before[table, c, q], (table, c, q)
    assert {(r["relname"], r["attname"]) for r in _run(_fetch(scratch, REG_COLUMNS))} == {
        ("cine_chunks", "ts_config"),
        ("cine_note_chunks", "ts_config"),
    }

    command.upgrade(cfg, "0064")
    assert _snapshot(scratch) == before  # same tsvectors, same hits, same order, same rank
    assert _run(_fetch(scratch, REG_COLUMNS)) == []  # nothing left for pg_upgrade to refuse
    for table in TABLES:
        assert _column(scratch, table, "ts_config")["type"] == "text"
        assert _column(scratch, table, "tsv")["gen"] == "s"  # still generated and stored
        with pytest.raises(asyncpg.CheckViolationError):
            _run(_exec(scratch, f"UPDATE {table} SET ts_config = 'french'"))
    assert _gin_indexes(scratch) == {"ix_cine_chunks_tsv", "ix_cine_note_chunks_tsv"}

    # A row written after the migration is stemmed by its own config, not by the CASE's ELSE.
    _run(
        _exec(
            scratch,
            "UPDATE cine_chunks SET body = 'grabaciones luminosas' "
            "WHERE ts_config = 'spanish' AND section IS NULL",
        )
    )
    same = _run(
        _fetch(
            scratch,
            "SELECT tsv = setweight(to_tsvector('spanish', body), 'B') AS es, "
            "tsv = setweight(to_tsvector('english', body), 'B') AS en "
            "FROM cine_chunks WHERE body = 'grabaciones luminosas'",
        )
    )
    assert (same[0]["es"], same[0]["en"]) == (True, False)

    command.downgrade(cfg, "-1")
    assert _column(scratch, "cine_chunks", "ts_config")["type"] == "regconfig"
    assert _gin_indexes(scratch) == {"ix_cine_chunks_tsv", "ix_cine_note_chunks_tsv"}
    command.upgrade(cfg, "0064")  # and it goes up again
    assert _run(_fetch(scratch, REG_COLUMNS)) == []
