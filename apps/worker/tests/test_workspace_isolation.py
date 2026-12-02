# SPDX-License-Identifier: AGPL-3.0-or-later
"""The worker serves every workspace of the instance, one job at a time, inside that job's own
workspace (ADR-002 phase B, issue #43): the queue is shared, the RLS context is not.

`process_one` claims with the OWNER role (any workspace) and runs the handler on a session bound to
`job.workspace_id` as the APP role, with the system actor of that workspace.
"""

from sqlalchemy import delete, select, text, update
from sqlalchemy.exc import DBAPIError

from lightwake_domain.persistence.models import Project
from lightwake_domain.schemas import ProjectIn
from lightwake_domain.services import jobs
from lightwake_domain.services import projects as svc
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


async def test_a_job_cannot_write_into_another_workspace(
    scope, owner, stranger, owner_factory, app_factory, storage, make_http
):
    """A handler running for workspace A neither updates, deletes nor inserts rows of B: RLS hides
    B's rows from UPDATE/DELETE (0 rows) and its WITH CHECK refuses an INSERT that names B."""
    async with scope(stranger) as s:
        theirs = (await svc.create_project(s, stranger, ProjectIn(title="Theirs"))).id
    tried: dict[str, object] = {}

    async def intruder(ctx):
        upd = await ctx.session.execute(
            update(Project).where(Project.id == theirs).values(title="Hijacked")
        )
        tried["updated"] = upd.rowcount
        gone = await ctx.session.execute(delete(Project).where(Project.id == theirs))
        tried["deleted"] = gone.rowcount
        try:
            async with ctx.session.begin_nested():
                ctx.session.add(
                    Project(workspace_id=stranger.workspace_id, title="Planted", slug="planted")
                )
                await ctx.session.flush()
            tried["inserted"] = True
        except DBAPIError as exc:
            tried["inserted"] = False
            tried["error"] = str(exc.orig)
        return {"ok": True}

    async with scope(owner) as s:
        await jobs.enqueue(s, owner, "intruder", {})
    http = make_http(lambda request: None)
    assert await process_one(owner_factory, app_factory, storage, http, {"intruder": intruder})

    assert tried["updated"] == 0
    assert tried["deleted"] == 0
    assert tried["inserted"] is False
    assert "row-level security" in str(tried["error"])
    async with owner_factory() as s:
        rows = (await s.execute(select(Project.workspace_id, Project.title))).all()
    assert rows == [(stranger.workspace_id, "Theirs")]
