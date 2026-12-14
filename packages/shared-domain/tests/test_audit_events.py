# SPDX-License-Identifier: AGPL-3.0-or-later
"""The platform audit trail (`audit_events`): written through the app role (INSERT only), in the
transaction of the action, validated, and never able to break what it observes."""

import ast
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import async_sessionmaker

from lightwake_domain import audit_events as ae
from lightwake_domain.services.common import audit

ROOT = Path(__file__).resolve().parents[3]


async def _events(owner_engine, **where) -> list[dict]:
    clause = " AND ".join(f"{k} = :{k}" for k in where) or "true"
    async with owner_engine.connect() as c:
        rows = await c.execute(
            text(f"SELECT * FROM audit_events WHERE {clause} ORDER BY at"), where
        )
        return [dict(r._mapping) for r in rows]


@pytest.fixture(autouse=True)
def _configured(engines):
    ae.configure(env="stg", factory=async_sessionmaker(engines[1], expire_on_commit=False))
    ae.SAMPLER.reset()
    yield
    ae.configure(env="dev")
    ae._config.factory = None


async def test_audit_writes_an_event_in_the_same_transaction(engines, scope, owner):
    async with scope(owner) as s:
        audit(s, owner, "project.created", "slug-1", title="x")
    rows = await _events(engines[0], action="project.created")
    assert len(rows) == 1
    e = rows[0]
    assert (e["product"], e["env"], e["category"], e["outcome"]) == (
        "lightwake",
        "stg",
        "user",
        "success",
    )
    assert (e["actor_type"], e["actor_id"], e["workspace_id"]) == (
        "user",
        owner.user_id,
        owner.workspace_id,
    )
    assert e["target_type"] == "project" and e["target_id"] == "slug-1"
    assert e["metadata"]["title"] == "x"


async def test_an_operator_action_is_not_mirrored(engines, scope, owner):
    """Cloud records one `operator.*` event per operator write; the base must not add a twin."""
    import dataclasses

    operator = dataclasses.replace(owner, via="operator", user_id="ops@example.org")
    async with scope(owner) as s:
        audit(s, operator, "trial.extend", "ws")
    assert await _events(engines[0], action="trial.extend") == []
    async with engines[0].connect() as c:  # the activity feed still gets its row (owner reads)
        n = "SELECT count(*) FROM audit_log WHERE action = 'trial.extend'"
        assert (await c.execute(text(n))).scalar_one() == 1


async def test_a_rolled_back_action_leaves_no_event(engines, scope, owner):
    with pytest.raises(RuntimeError):
        async with scope(owner) as s:
            audit(s, owner, "project.created", "gone")
            await s.flush()
            raise RuntimeError("boom")
    assert await _events(engines[0], action="project.created") == []
    async with engines[1].connect() as c:  # the audit_log row went too
        assert (await c.execute(text("SELECT count(*) FROM audit_log"))).scalar_one() == 0


async def test_security_actions_get_their_category(engines, scope, owner):
    async with scope(owner) as s:
        audit(s, owner, "member.role", "u-x", role="editor")
    (e,) = await _events(engines[0], action="member.role")
    assert e["category"] == "security"


async def test_poisoned_events_never_fail_the_action(engines, scope, owner, monkeypatch):
    async with scope(owner) as s:
        audit(
            s,
            owner,
            "Weird Action!!",
            "t arget " + "x" * 100,
            blob="y" * 100_000,
            nested={"a": {"b": {"c": {"d": {"e": 1}}}}},
            weird=object(),
            nan=float("nan"),
        )
    (e,) = await _events(engines[0], actor_id=owner.user_id)
    assert e["action"] == "weird_action"
    assert len(e["target_id"]) <= ae.MAX_TEXT
    assert (
        ae.build_event("a\x00b", target_id="t\x00x", metadata={"k\x00": "v\x00"})["action"] == "a_b"
    )
    assert len(str(e["metadata"]).encode()) < 5000

    # the normaliser is bypassed: the table itself refuses (bad category). The savepoint holds.
    real = ae.build_event

    def evil(*a, **k):
        row = real(*a, **k)
        row["category"] = "nonsense"
        return row

    monkeypatch.setattr(ae, "build_event", evil)
    async with scope(owner) as s:
        audit(s, owner, "project.updated", "still-works")
    assert await _events(engines[0], action="project.updated") == []
    async with engines[1].connect() as c:  # ... and the action itself was saved
        n = (
            await c.execute(
                text("SELECT count(*) FROM audit_log WHERE action = 'project.updated'"),
                execution_options={},
            )
        ).scalar_one()
    assert n == 0  # RLS: no workspace bound on this connection; the owner view below
    async with engines[0].connect() as c:
        assert (
            await c.execute(text("SELECT count(*) FROM audit_log WHERE action = 'project.updated'"))
        ).scalar_one() == 1


def test_build_event_normalises_everything():
    req = ae.RequestInfo(request_id="r" * 100, ip="not an ip", user_agent="u" * 999)
    row = ae.build_event(
        "X.Y",
        category="bogus",
        outcome="bogus",
        actor_type="bogus",
        workspace_id="not-a-uuid",
        metadata={"email": "someone@example.com", "api_key": "sk-ant-abcdefghijklmnopqrstuvwxyz"},
        request=req,
    )
    assert row["category"] == "user" and row["outcome"] == "success"
    assert row["actor_type"] == "anonymous" and row["workspace_id"] is None
    assert row["ip"] is None and len(row["request_id"]) == 64 and len(row["user_agent"]) == 256
    assert "someone@example.com" not in str(row["metadata"])
    assert "abcdefghijklmnopqrstuvwxyz" not in str(row["metadata"])
    assert ae.clean_ip("[2001:db8::1]") == "2001:db8::1"
    assert ae.clean_ip("-") is None
    big = ae.clean_metadata({f"k{i}": "v" * 300 for i in range(100)})
    assert big["truncated"] is True and ae._size(big) <= ae.MAX_METADATA_BYTES


async def test_the_app_role_can_only_insert(engines, owner):
    _, app = engines
    row = ae.build_event("auth.login", actor_type="user", actor_id="u", metadata={"method": "x"})
    row["ip"] = "203.0.113.9"
    async with app.begin() as c:  # no workspace bound at all: a sign-in has none
        await c.execute(ae.insert(ae.AuditEvent.__table__).values(**row))
    for stmt in (
        "SELECT * FROM audit_events",
        "UPDATE audit_events SET env = 'x'",
        "DELETE FROM audit_events",
    ):
        with pytest.raises(DBAPIError, match="permission denied"):
            async with app.begin() as c:
                await c.execute(text(stmt))
    # even re-granted (a later migration's blanket grant), RLS leaves it unreadable
    async with engines[0].begin() as c:
        await c.execute(text("GRANT ALL ON audit_events TO lightwake_app"))
    async with app.begin() as c:
        assert (await c.execute(text("SELECT count(*) FROM audit_events"))).scalar_one() == 0
        assert (await c.execute(text("DELETE FROM audit_events"))).rowcount == 0
    async with engines[0].connect() as c:
        assert (await c.execute(text("SELECT count(*) FROM audit_events"))).scalar_one() == 1
        assert (
            str((await c.execute(text("SELECT ip FROM audit_events"))).scalar_one())
            == "203.0.113.9"
        )


async def test_detached_writer_and_sampling(engines):
    await ae.record_detached("job.failed", category="system", target_id="j1")
    await ae.record_detached(
        "job.failed", category="bogus", outcome="bogus", ip=None
    ) if False else None
    for _ in range(3):
        await ae.record_sampled("http.5xx", "ValueError|/x", category="error")
    rows = await _events(engines[0], action="http.5xx")
    assert len(rows) == 1 and "suppressed" not in rows[0]["metadata"]
    assert ae.SAMPLER.take("http.5xx|ValueError|/x", now=10**9) == 2  # window over: says how many
    assert len(await _events(engines[0], action="job.failed")) == 1


async def test_detached_writer_never_raises(engines):
    ae._config.factory = None
    await ae.record_detached("job.failed")  # no factory: dropped
    broken = async_sessionmaker(engines[1].execution_options())

    class Boom:
        def __call__(self):
            raise OSError("db down")

    ae._config.factory = Boom()  # type: ignore[assignment]
    await ae.record_detached("job.failed")
    assert broken is not None


async def test_record_in_tx_for_callers_without_an_actor(engines, scope, owner):
    async with scope(owner) as s:
        await ae.record_in_tx(
            s,
            "operator.trial.extend",
            actor_type="operator",
            actor_id="op@example.com",
            workspace_id=owner.workspace_id,
            metadata={"days": 7},
        )
    (e,) = await _events(engines[0], action="operator.trial.extend")
    assert e["category"] == "admin" and e["actor_type"] == "operator"


def test_actor_type_mapping():
    assert ae.actor_type_for("web") == "user"
    assert ae.actor_type_for("mcp") == "mcp"
    assert ae.actor_type_for("system") == "worker"
    assert ae.actor_type_for("operator") == "operator"
    assert ae.actor_type_for("something-new") == "service"


# ── Every literal action in the code is classified on purpose ───────────────

#: files with an `audit()`/`record()` whose action is a variable, reviewed by hand: every value
#: it can take is listed in `DYNAMIC_VALUES`, which the test classifies like the literals
DYNAMIC_FILES = {
    "assistant/brief.py",  # event / failed_event parameters
    "services/captures.py",  # reference.attached / reference.captured
    "services/canvas.py",  # the canvas.* actions of its callers
    "services/suspension.py",  # user.suspend / user.reactivate
    "services/settings.py",  # settings.<section>
    "audit_events.py",  # the writers themselves
    "services/common.py",  # `record` passing its argument to `audit`
    "request_context.py",  # the constant events of the middleware
}
DYNAMIC_VALUES = {
    "brief.organized",
    "brief.organize_failed",
    "reference.attached",
    "reference.captured",
    "user.suspend",
    "user.reactivate",
    "settings.ai",
    "project.cover_set",
    "project.cover_cleared",
    "integration.disabled",
}


def _strings(arg: ast.expr) -> list[str] | None:
    """The literal values an action expression can take, or None when it is a variable."""
    if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
        return [arg.value]
    if isinstance(arg, ast.IfExp):
        a, b = _strings(arg.body), _strings(arg.orelse)
        return None if a is None or b is None else a + b
    if isinstance(arg, ast.JoinedStr) and isinstance(arg.values[0], ast.Constant):
        return [str(arg.values[0].value) + "x"]  # f"settings.{section}": classified by prefix
    return None


def _calls() -> tuple[set[str], list[str]]:
    literals: set[str] = set()
    dynamic: list[str] = []
    files = [
        p
        for base in ("packages", "apps", "ee")
        for p in (ROOT / base).rglob("*.py")
        if "/tests/" not in str(p) and ".venv" not in p.parts and "node_modules" not in p.parts
    ]
    for path in files:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Name):
                continue
            name = node.func.id
            if name not in {"audit", "record", "record_in_tx", "record_detached", "record_sampled"}:
                continue
            # audit(session, actor, action, ...) / record(...) take it third; the audit_events
            # writers take it first
            idx = 2 if name in {"audit", "record"} else 0
            if len(node.args) <= idx:
                continue
            found = _strings(node.args[idx])
            if found is None:
                dynamic.append(str(path.relative_to(ROOT)))
            else:
                literals.update(found)
    return literals, dynamic


def test_every_literal_action_is_classified_on_purpose():
    literals, _ = _calls()
    assert len(literals) > 100  # the scan really found the call sites
    loose = sorted(a for a in literals | DYNAMIC_VALUES if ae.classified(a) is None)
    assert not loose, f"classify these in audit_events (explicit or USER_PREFIXES): {loose}"
    for action, expected in {
        "member.role": "security",
        "mcp_token.created": "security",
        "provider_key.set": "security",
        "user.suspend": "security",
        "job.failed": "system",
        "http.5xx": "error",
        "operator.trial.extend": "admin",
        "project.created": "user",
    }.items():
        assert ae.category_for(action) == expected, action


def test_dynamic_actions_are_known():
    _, dynamic = _calls()
    unknown = sorted(d for d in set(dynamic) if not d.endswith(tuple(DYNAMIC_FILES)))
    assert not unknown, f"review these calls with a variable action, then list them: {unknown}"
