# SPDX-License-Identifier: AGPL-3.0-or-later
"""The trail of every write (ADR-038 «rastro»): each service call that tells the other viewers
(`live.emit`) leaves ONE allowlisted audit entry, so the feed and «RECONECTADO · N CAMBIOS NUEVOS»
see it. Real PostgreSQL, RLS on."""

import ast
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import func, select

from lightwake_domain import exchange, live
from lightwake_domain.enums import NodeKind, Role
from lightwake_domain.persistence.models import AuditEntry
from lightwake_domain.schemas import (
    ChangeIn,
    LocationIn,
    NodeIn,
    PartIn,
    PermitIn,
    ProjectIn,
    ProposalIn,
)
from lightwake_domain.services import activity, canvas, proposals, snapshots
from lightwake_domain.services import projects as svc

SRC = Path(__file__).resolve().parents[1] / "src" / "lightwake_domain"
LONG_AGO = datetime(2020, 1, 1, tzinfo=UTC)

#: functions that emit but whose entry is written by the function they sit behind, or that
#: deliberately leave none (the project is gone, a notification is per person).
NO_OWN_ENTRY = {
    "_announce",  # generations and references: the caller writes the entry
    "load_document",  # snapshots.restore writes `snapshot.restored`
    "_load_document",
    "emit_notification",
    "emit_access_revoked",
    "delete_project",  # `project.deleted`: nobody can read the feed of a deleted project
}
#: audit actions that are written next to an emit and are on purpose not in the feed or `/changes`.
NOT_ALLOWLISTED = {"project.deleted", "snapshot.pruned"}


def _calls(fn: ast.AST):
    for node in ast.walk(fn):
        if isinstance(node, ast.Call):
            yield node


def test_hidden_actions_are_a_subset_of_the_allowlist():
    assert set(activity.ACTION_TYPE) >= activity.FEED_HIDDEN
    assert set(activity.FEED_ACTIONS) | activity.FEED_HIDDEN == set(activity.ACTION_TYPE)
    assert not set(activity.FEED_ACTIONS) & activity.FEED_HIDDEN
    # noisy things count for a reconnecting page: every hidden action carries a live kind
    assert all(activity.ACTION_KINDS[a] for a in activity.FEED_HIDDEN)
    assert {"canvas.nodes_moved", "canvas.edges_added"} <= activity.FEED_HIDDEN


def test_every_service_that_emits_leaves_an_allowlisted_entry():
    """Static guard: a new `live.emit` without an `audit(...)`/`record(...)` next to it (or an
    entry that is not on the allowlist) fails here, which is how the gap this lane closed opened."""
    missing: list[str] = []
    for path in sorted((SRC).rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for fn in ast.walk(tree):
            if not isinstance(fn, ast.AsyncFunctionDef | ast.FunctionDef):
                continue
            emits = [
                c
                for c in _calls(fn)
                if isinstance(c.func, ast.Attribute)
                and c.func.attr == "emit"
                and isinstance(c.func.value, ast.Name)
                and c.func.value.id == "live"
            ]
            if not emits or fn.name in NO_OWN_ENTRY:
                continue
            actions = [
                c.args[2].value
                for c in _calls(fn)
                if isinstance(c.func, ast.Name)
                and c.func.id in ("audit", "record")
                and len(c.args) > 2
                and isinstance(c.args[2], ast.Constant)
            ]
            where = f"{path.relative_to(SRC)}::{fn.name}"
            if not actions and not any(
                isinstance(c.func, ast.Name) and c.func.id in ("audit", "record")
                for c in _calls(fn)
            ):
                missing.append(f"{where}: emits and writes no entry")
            for action in actions:
                if action in NOT_ALLOWLISTED:
                    continue
                if action not in activity.ACTION_KINDS:
                    missing.append(f"{where}: {action} is not on the allowlist")
    assert not missing, "\n".join(missing)


async def _count(s, action: str) -> int:
    return (
        await s.execute(
            select(func.count()).select_from(AuditEntry).where(AuditEntry.action == action)
        )
    ).scalar_one()


async def _entries(s, action: str) -> list[AuditEntry]:
    return list((await s.execute(select(AuditEntry).where(AuditEntry.action == action))).scalars())


async def test_canvas_writes_leave_one_entry_per_call(scope, owner, example_v0):
    async with scope(owner) as s:
        p = await exchange.import_v0(s, owner, example_v0)
        a, b, c = await canvas.place_nodes(
            s,
            owner,
            p.slug,
            [
                NodeIn(kind=NodeKind.SHOT, ref="1.1"),
                NodeIn(kind=NodeKind.SHOT, ref="1.2"),
                NodeIn(kind=NodeKind.VOICE_BLOCK, ref="V1"),
            ],
        )
        [placed] = await _entries(s, "canvas.nodes_added")
        assert placed.target == p.slug and placed.detail["count"] == "3"

        await canvas.move_nodes(s, owner, [(a.id, 5, 6), (b.id, 7, 8), (c.id, 9, 10)])
        [moved] = await _entries(s, "canvas.nodes_moved")
        assert moved.target == p.slug and moved.detail["count"] == "3"
        assert "resized" not in moved.detail

        # the undo of a layout moves with the old size: still one entry per call
        await canvas.move_nodes(s, owner, [(a.id, 1, 2, 100, 50), (b.id, 3, 4, 100, 50)])
        again = await _entries(s, "canvas.nodes_moved")
        assert len(again) == 2
        assert {e.detail["count"] for e in again} == {"3", "2"}
        assert any(e.detail.get("resized") == "2" for e in again)

        await canvas.remove_node(s, owner, c.id)
        [removed] = await _entries(s, "canvas.node_removed")
        assert removed.target == p.slug and removed.detail["count"] == "1"

        await canvas.layout_by_parts(s, owner, p.slug)
        [laid] = await _entries(s, "canvas.laid_out")
        assert laid.target == p.slug and laid.detail["mode"] == "parts"
        assert await _count(s, "canvas.edges_added") == 0


async def test_batch_writes_leave_one_entry_with_a_count(scope, owner):
    async with scope(owner) as s:
        slug = (await svc.create_project(s, owner, ProjectIn(title="Faro"))).slug
        await svc.upsert_parts(
            s, owner, slug, [PartIn(order=i, name=f"Parte {i}") for i in (1, 2, 3)]
        )
        await svc.upsert_locations(
            s, owner, slug, [LocationIn(name="Faro"), LocationIn(name="Puerto")]
        )
        await svc.upsert_permits(s, owner, slug, [PermitIn(entity="Capitanía")])
        for action, count in (
            ("parts.upserted", "3"),
            ("locations.upserted", "2"),
            ("permits.upserted", "1"),
        ):
            [row] = await _entries(s, action)
            assert row.target == slug and row.detail["count"] == count, action
            assert action in activity.ACTION_KINDS


async def test_a_proposal_leaves_one_entry_and_accepting_it_no_burst(scope, owner, example_v0):
    async with scope(owner) as s:
        p = await exchange.import_v0(s, owner, example_v0)
        before = {
            a: await _count(s, a)
            for a in (
                "parts.upserted",
                "locations.upserted",
                "checklist.items_added",
                "shots.moved",
            )
        }
        prop = await proposals.propose(
            s,
            owner,
            p.slug,
            ProposalIn(
                request="Plan B",
                summary="x",
                criteria=[],
                changes=[
                    ChangeIn(op="add_checklist_item", data={"list": "sounds", "text": "Pitido"}),
                    ChangeIn(op="create_part", data={"order": 9, "name": "Epílogo"}),
                ],
            ),
        )
        [created] = await _entries(s, "proposal.created")
        assert created.target == p.slug and created.detail["changes"] == "2"
        assert await _count(s, "canvas.nodes_added") == 0  # the ghosts belong to the proposal

        await proposals.accept(s, owner, p.slug, prop.id)
        assert [await _count(s, a) for a in before] == list(before.values())
        assert await _count(s, "proposal.accepted") == 1

        other = await proposals.propose(
            s,
            owner,
            p.slug,
            ProposalIn(
                request="Otra",
                summary="y",
                criteria=[],
                changes=[
                    ChangeIn(op="add_checklist_item", data={"list": "sounds", "text": "Otro"})
                ],
            ),
        )
        await proposals.discard(s, owner, p.slug, other.id)
        assert await _count(s, "proposal.discarded") == 1


async def test_restoring_a_snapshot_is_one_entry_not_a_burst(scope, owner, example_v0):
    async with scope(owner) as s:
        p = await exchange.import_v0(s, owner, example_v0)
        snap = await snapshots.take(s, owner, p.slug, "inicio")
        before = await _count(s, "parts.upserted")
        await snapshots.restore(s, owner, p.slug, snap.id)
        assert await _count(s, "parts.upserted") == before
        assert await _count(s, "snapshot.restored") == 1


async def _ask(scope, who, slug, since=LONG_AGO):
    async with scope(who) as s:
        return await activity.changes_since(s, who, slug, since)


async def test_reconnect_counts_a_canvas_move_and_a_proposal_but_the_feed_hides_the_move(
    scope, owner, member_of
):
    boss = await member_of(owner, Role.OWNER, "boss", projects=[])
    async with scope(boss) as s:
        slug = (await svc.create_project(s, boss, ProjectIn(title="Faro"))).slug
        await svc.upsert_parts(s, boss, slug, [PartIn(order=1, name="Uno")])
        [node] = await canvas.place_nodes(s, boss, slug, [NodeIn(kind=NodeKind.PART, ref="1")])
    ed = await member_of(owner, Role.EDITOR, "ed", projects=[slug])
    t0 = (await _ask(scope, boss, slug))["until"]

    async with scope(ed) as s:
        await canvas.move_nodes(s, ed, [(node.id, 40, 50)])
    seen = await _ask(scope, boss, slug, datetime.fromisoformat(t0))
    assert seen["count"] == 1 and seen["kinds"] == [live.CANVAS]
    assert [p["name"] for p in seen["by"]] == ["ed"]

    async with scope(ed) as s:
        await proposals.propose(
            s,
            ed,
            slug,
            ProposalIn(
                request="r",
                summary="s",
                criteria=[],
                changes=[ChangeIn(op="add_checklist_item", data={"list": "sounds", "text": "t"})],
            ),
        )
    seen = await _ask(scope, boss, slug, datetime.fromisoformat(t0))
    assert seen["count"] == 2 and seen["kinds"] == [live.CANVAS, live.PROPOSALS]

    # your own web edits stay out, as before
    own = await _ask(scope, ed, slug, datetime.fromisoformat(t0))
    assert own["count"] == 0

    async with scope(boss) as s:
        feed = await activity.list_activity(s, boss, slug)
    actions = {i["action"] for i in feed["items"]}
    assert "proposal.created" in actions and "canvas.nodes_moved" not in actions
    assert "canvas.nodes_added" in actions  # visible: someone placed a card on purpose
    # hidden actions are not in the chip counts either
    shown = sum(1 for _ in feed["items"])
    assert feed["counts"]["all"] == shown
    assert feed["counts"]["propuesta"] == 1
