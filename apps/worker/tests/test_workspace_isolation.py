# SPDX-License-Identifier: AGPL-3.0-or-later
"""The worker serves every workspace of the instance, one job at a time, inside that job's own
workspace (ADR-002 phase B, issue #43): the queue is shared, the RLS context is not.

`process_one` claims with the OWNER role (any workspace) and runs the handler on a session bound to
`job.workspace_id` as the APP role, with the system actor of that workspace.
"""

from sqlalchemy import text

from lightwake_domain.services import jobs
from lightwake_worker.runner import process_one


async def test_each_job_runs_inside_its_own_workspace(
    scope, owner, stranger, owner_factory, app_factory, storage, make_http
):
    seen: list[dict] = []

    async def probe(ctx):
        bound = (await ctx.session.execute(text("select app_current_workspace()"))).scalar_one()
        visible = (await ctx.session.execute(text("select id from workspaces"))).scalars().all()
        jobs_visible = (await ctx.session.execute(text("select count(*) from jobs"))).scalar_one()
        seen.append(
            {
                "actor": ctx.actor.workspace_id,
                "bound": bound,
                "visible": visible,
                "jobs": jobs_visible,
                "tag": ctx.payload["tag"],
            }
        )
        return {"ok": True}

    for actor, tag in ((owner, "a"), (stranger, "b")):
        async with scope(actor) as s:
            await jobs.enqueue(s, actor, "probe", {"tag": tag})
    http = make_http(lambda request: None)
    for _ in range(2):
        assert await process_one(owner_factory, app_factory, storage, http, {"probe": probe})
    assert not await process_one(owner_factory, app_factory, storage, http, {"probe": probe})

    by_tag = {row["tag"]: row for row in seen}
    assert set(by_tag) == {"a", "b"}
    for tag, actor in (("a", owner), ("b", stranger)):
        row = by_tag[tag]
        assert row["actor"] == row["bound"] == actor.workspace_id
        assert row["visible"] == [actor.workspace_id]  # the other workspace does not exist here
        assert row["jobs"] <= 1  # at most its own running job; never the other workspace's
