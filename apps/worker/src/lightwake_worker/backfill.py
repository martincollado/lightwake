# SPDX-License-Identifier: AGPL-3.0-or-later
"""`python -m lightwake_worker.backfill [--dry-run] [--kind reference ...]`: queue renditions for originals stored before
ADR-028 (or whose profiles changed version). Idempotent: an original whose current renditions all
exist is skipped, and a pending derive job for it is not queued twice.

The owner role only lists, across workspaces, what is missing (maintenance, as the worker's stale
requeue does); each job is queued as the system actor inside its own workspace scope (RLS).
"""

import argparse
import asyncio
from collections import defaultdict
from collections.abc import Sequence
import uuid

from sqlalchemy import select

from lightwake_domain import derivatives
from lightwake_domain.auth import Actor
from lightwake_domain.db import make_engine, make_sessionmaker, owner_scope, workspace_scope
from lightwake_domain.enums import Role
from lightwake_domain.persistence.models import Asset, AssetDerivative, Job
from lightwake_domain.services import jobs
from lightwake_domain.services.derivatives import JOB_KIND
from lightwake_worker.settings import Settings


async def missing(owner_factory, kinds: Sequence[str] = ()) -> dict[uuid.UUID, list[uuid.UUID]]:
    """workspace -> originals that lack at least one current rendition and have no pending job.
    `kinds` limits it to those asset kinds (all when empty)."""
    current = {p.name: p.version for p in derivatives.ALL_PROFILES}
    async with owner_scope(owner_factory) as s:
        assets = (
            await s.execute(
                select(Asset).where(Asset.storage == "object", Asset.origin != "derived")
            )
        ).scalars()
        made: dict[uuid.UUID, set[str]] = defaultdict(set)
        for row in (await s.execute(select(AssetDerivative))).scalars():
            if current.get(row.profile) == row.profile_version:
                made[row.original_asset_id].add(row.profile)
        queued = {
            str((j.payload or {}).get("asset_id"))
            for j in (
                await s.execute(
                    select(Job).where(Job.kind == JOB_KIND, Job.status.in_(["pending", "running"]))
                )
            ).scalars()
        }
        out: dict[uuid.UUID, list[uuid.UUID]] = defaultdict(list)
        for a in assets:
            wanted = {
                p.name for p in derivatives.profiles_for(a.kind, a.mime or "", a.origin or "")
            }
            if kinds and a.kind not in kinds:
                continue
            if wanted and not wanted <= made[a.id] and str(a.id) not in queued:
                out[a.workspace_id].append(a.id)
        return out


async def queue(app_factory, todo: dict[uuid.UUID, list[uuid.UUID]]) -> int:
    """Queues one derive job per original, as the system actor inside its workspace (RLS)."""
    count = 0
    for workspace_id, ids in todo.items():
        actor = Actor(workspace_id=workspace_id, user_id="system", role=Role.OWNER, via="system")
        async with workspace_scope(app_factory, workspace_id) as s:
            for asset_id in ids:
                await jobs.enqueue(s, actor, JOB_KIND, {"asset_id": str(asset_id)}, priority=300)
                count += 1
    return count


async def main(dry_run: bool, kinds: Sequence[str] = ()) -> None:
    st = Settings()
    owner_engine = make_engine(st.owner_database_url, pool_size=1)
    app_engine = make_engine(st.database_url, pool_size=1)
    try:
        todo = await missing(make_sessionmaker(owner_engine), kinds)
        total = sum(len(v) for v in todo.values())
        print(f"originals needing renditions: {total} in {len(todo)} workspace(s)")
        if dry_run:
            return
        await queue(make_sessionmaker(app_engine), todo)
        print(f"queued {total} {JOB_KIND} job(s)")
    finally:
        await owner_engine.dispose()
        await app_engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dry-run", action="store_true", help="only count, queue nothing")
    parser.add_argument(
        "--kind",
        action="append",
        default=[],
        help="only this asset kind (repeatable), e.g. reference",
    )
    args = parser.parse_args()
    asyncio.run(main(args.dry_run, args.kind))
