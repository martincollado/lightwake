# SPDX-License-Identifier: AGPL-3.0-or-later
"""`ingest_cine_source`: chunks and embeds one corpus source (ADR-030).

payload: {source_id}. The text is already in `cine_sources` (the loader put it there as the owner
role); the payload carries only the id, since job rows are kept. The corpus is instance-level and
read-only for the app role, so this handler writes with the owner session. Idempotent: a source
whose text, model and chunker are unchanged is reported `unchanged` and left alone.

The embedding model is local (multilingual-e5-small with NumPy, no network, no spend). It is loaded
once per worker process, on the first job that needs it.
"""

from collections.abc import Callable
from typing import Any
import uuid

from lightwake_domain.cine.embedding import default_embedder
from lightwake_domain.db import owner_scope
from lightwake_domain.services import cine, cine_notes
from lightwake_worker.runner import Context

#: Replaced in tests with a deterministic fake; the worker never builds one anywhere else.
EMBEDDER_FACTORY: Callable[[], cine.TextEmbedder] = default_embedder


async def ingest_cine_source(ctx: Context) -> dict[str, Any]:
    ctx.actor.admin()
    if ctx.owner is None:
        raise RuntimeError("ingest_cine_source needs the owner session")
    source_id = uuid.UUID(str(ctx.payload["source_id"]))
    embedder = EMBEDDER_FACTORY()
    async with owner_scope(ctx.owner) as s:
        return await cine.index_source(s, source_id, embedder)


async def index_cine_note(ctx: Context) -> dict[str, Any]:
    """payload: {note_id}. A member's private note (ADR-032): workspace data, so it is indexed in
    the job's workspace scope with the app role, not with the owner session."""
    note_id = uuid.UUID(str(ctx.payload["note_id"]))
    return await cine_notes.index_note(ctx.session, note_id, EMBEDDER_FACTORY())
