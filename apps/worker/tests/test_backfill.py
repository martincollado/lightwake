# SPDX-License-Identifier: AGPL-3.0-or-later
"""Backfill of renditions (ADR-028): only originals missing current renditions, never twice."""

from lightwake_domain import derivatives, exchange
from lightwake_domain.persistence.models import Asset
from lightwake_domain.services import derivatives as svc
from lightwake_domain.services import jobs
from lightwake_worker import backfill


async def test_backfill_lists_only_what_is_missing(scope, owner, example_v0, owner_factory):
    async with scope(owner) as s:
        project = await exchange.import_v0(s, owner, example_v0)

        def asset(kind: str, mime: str, origin: str = "uploaded") -> Asset:
            return Asset(
                workspace_id=owner.workspace_id, project_id=project.id, kind=kind, key=kind + mime,
                mime=mime, origin=origin,
            )  # fmt: skip

        done, missing, queued, voice, rendition = (
            asset("frame", "image/png"),
            asset("frame", "image/png"),
            asset("reference", "image/jpeg"),
            asset("voice", "audio/wav"),
            asset("frame", "image/avif", "derived"),
        )
        s.add_all([done, missing, queued, voice, rendition])
        await s.flush()
        for p in derivatives.IMAGE_PROFILES:
            await svc.record(s, owner, done, p, rendition, {})
        await jobs.enqueue(s, owner, svc.JOB_KIND, {"asset_id": str(queued.id)})
    todo = await backfill.missing(owner_factory)
    assert set(todo) == {owner.workspace_id}
    assert set(todo[owner.workspace_id]) == {missing.id, voice.id}  # audio gets renditions too


async def test_backfill_of_references_is_idempotent_and_can_be_limited_by_kind(
    scope, owner, example_v0, owner_factory, app_factory
):
    async with scope(owner) as s:
        project = await exchange.import_v0(s, owner, example_v0)
        ref = Asset(workspace_id=owner.workspace_id, kind="reference", key="r", mime="image/jpeg")
        frame = Asset(
            workspace_id=owner.workspace_id, project_id=project.id, kind="frame", key="f",
            mime="image/png",
        )  # fmt: skip
        link = Asset(  # a hotlinked Unsplash reference is never ours to encode
            workspace_id=owner.workspace_id, kind="reference", key="https://images.unsplash.com/x",
            mime="image/jpeg", storage="external",
        )  # fmt: skip
        s.add_all([ref, frame, link])
        await s.flush()
    only_refs = await backfill.missing(owner_factory, ["reference"])
    assert only_refs[owner.workspace_id] == [ref.id]
    assert await backfill.queue(app_factory, only_refs) == 1
    assert await backfill.missing(owner_factory, ["reference"]) == {}  # already queued: no repeat
    rest = await backfill.missing(owner_factory)
    assert rest[owner.workspace_id] == [frame.id]
