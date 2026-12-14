# SPDX-License-Identifier: AGPL-3.0-or-later
"""Test support shared by every package's DB fixtures (not imported by production code).

One place decides which database a suite uses and how it gets a pristine schema:

- `database_urls(package, module=None)`: `lightwake_test_<package>` or, for a module that wants its
  own isolation, `lightwake_test_<package>_<module>`, on the host `TEST_DB_HOST` (default
  `localhost:5440`; CI sets `localhost:5432`). `TEST_OWNER_DATABASE_URL` / `TEST_DATABASE_URL` still
  win when set (an isolated run against one database; never set both suites in parallel on it).
  `scripts/test_dbs.sh` provisions those names, locally and in CI.
- Locally every checkout/worktree gets its own databases: `database_name` appends `_<suffix>`
  (`db_suffix()`: `TEST_DB_SUFFIX` if set, else `w` + 8 hex of the repo root path), so parallel
  agents never drop each other's schema. No suffix under `CI`, nor when `TEST_DATABASE_URL` /
  `TEST_OWNER_DATABASE_URL` are set. `python -m lightwake_domain.testing suffix [root]` prints it
  (the shell scripts use it); `task test-dbs-prune` drops the databases of vanished worktrees.
- `reset_schema(owner_url)`: as the owner, `DROP SCHEMA public CASCADE` and rebuild everything.
  `Base.metadata.drop_all` is not enough: it cannot drop a table created by a newer schema (another
  worktree, another branch) that hangs off ours with a foreign key, and it leaves strays behind.
"""

import hashlib
import os
from pathlib import Path
import re
import sys

import asyncpg
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from lightwake_domain.extensions.community import UnlimitedEntitlements
from lightwake_domain.persistence import models, rls  # noqa: F401  (models register the tables)
from lightwake_domain.persistence.base import Base

# Where the test Postgres listens: the docker compose one locally, the service container in CI
# (`TEST_DB_HOST=localhost:5432`). Each package/module has its own database on it, so suites can
# run in parallel without wiping each other (every suite does DROP SCHEMA public CASCADE).
DB_HOST = os.environ.get("TEST_DB_HOST", "localhost:5440")
OWNER_USER = "lightwake"
APP_USER = rls.APP_ROLE

# Connection problems only: a broken schema must still fail loudly.
DB_DOWN = (
    OSError,
    asyncpg.exceptions.PostgresConnectionError,
    asyncpg.exceptions.InvalidCatalogNameError,
    asyncpg.exceptions.InvalidAuthorizationSpecificationError,
)


#: Postgres truncates identifiers longer than this many BYTES, silently merging distinct names.
MAX_DB_NAME_BYTES = 63
_SUFFIX_RE = re.compile(r"[a-z0-9_]{1,20}")


def _repo_root() -> Path:
    here = Path(__file__).resolve()
    for parent in here.parents:
        if (parent / ".git").exists():  # a directory in a clone, a file in a worktree
            return parent
    return here.parents[4]  # packages/shared-domain/src/lightwake_domain/testing.py -> root


def checkout_suffix(root: Path | str) -> str:
    """Stable per checkout: `w` + 8 hex of the real path of the repository root."""
    return "w" + hashlib.sha256(str(Path(root).resolve()).encode()).hexdigest()[:8]


def db_suffix() -> str:
    """Suffix that keeps this checkout's databases apart from every other worktree's ("" = none).

    Empty under CI and whenever `TEST_DATABASE_URL` / `TEST_OWNER_DATABASE_URL` choose the database.
    Otherwise `TEST_DB_SUFFIX` (when set) or the hash of the repository root.
    """
    if os.environ.get("CI") or os.environ.get("TEST_DATABASE_URL"):
        return ""
    if os.environ.get("TEST_OWNER_DATABASE_URL"):
        return ""
    explicit = os.environ.get("TEST_DB_SUFFIX")
    if explicit is not None:
        if explicit and not _SUFFIX_RE.fullmatch(explicit):
            raise ValueError("TEST_DB_SUFFIX must match [a-z0-9_]{1,20}")
        return explicit
    return checkout_suffix(_repo_root())


def database_name(package: str, module: str | None = None) -> str:
    base = f"lightwake_test_{package.replace('-', '_')}"
    name = f"{base}_{module}" if module else base
    suffix = db_suffix()
    if suffix:
        name = f"{name}_{suffix}"
    if len(name.encode()) > MAX_DB_NAME_BYTES:
        raise ValueError(
            f"test database name too long for Postgres ({MAX_DB_NAME_BYTES} bytes): {name}"
        )
    return name


def database_urls(package: str, module: str | None = None) -> tuple[str, str]:
    """(owner, app) URLs: `TEST_*` env vars win, otherwise the local database for the package."""
    name = database_name(package, module)
    return (
        os.environ.get(
            "TEST_OWNER_DATABASE_URL",
            f"postgresql+asyncpg://{OWNER_USER}:{OWNER_USER}@{DB_HOST}/{name}",
        ),
        os.environ.get(
            "TEST_DATABASE_URL",
            f"postgresql+asyncpg://{APP_USER}:{APP_USER}@{DB_HOST}/{name}",
        ),
    )


def db_unavailable(message: str) -> None:
    """Skip locally without a database; under CI a missing database is a failure, never a skip."""
    if os.environ.get("CI"):
        pytest.fail(f"CI is set but the test database is unreachable: {message}", pytrace=False)
    pytest.skip(message)


async def reset_schema(owner_url: str) -> None:
    """Pristine schema + RLS + grants, whatever a previous run or a newer branch left behind.

    Raises the `DB_DOWN` errors untouched so the caller can turn them into a skip.
    """
    engine = create_async_engine(owner_url)
    try:
        async with engine.begin() as conn:
            await conn.execute(text("DROP SCHEMA IF EXISTS public CASCADE"))
            await conn.execute(text("CREATE SCHEMA public AUTHORIZATION CURRENT_USER"))
            # The schema drop takes the extension with it; the test owner is a superuser.
            await conn.execute(text(rls.REQUIRE_VECTOR))
            await conn.run_sync(Base.metadata.create_all)
            for stmt in [
                *rls.enable_statements(),
                *rls.read_only_statements(),
                *rls.owner_only_statements(),
                *rls.insert_only_statements(),
                *rls.grant_statements(),
            ]:
                await conn.execute(text(stmt))
    finally:
        await engine.dispose()


#: ADR-038 made a project visible only to its members. The API, MCP and worker suites that are about
#: something else (a viewer reads, an editor writes, ...) keep their meaning with this TEST-ONLY
#: trigger: whoever is a member sees every project, as before 0043 (the migration's backfill does
#: the same for real data). The suites about access (`test_project_access_walk`, the asset ACL, the
#: teams tests) run without it. Never installed outside tests.
LEGACY_ACCESS_SQL = [
    """
    CREATE OR REPLACE FUNCTION test_legacy_access_for_project() RETURNS trigger
    LANGUAGE plpgsql AS $$
    BEGIN
        INSERT INTO project_members (id, workspace_id, project_id, member_id, role)
        SELECT gen_random_uuid(), NEW.workspace_id, NEW.id, m.id,
               CASE m.role WHEN 'editor' THEN 'editor' WHEN 'viewer' THEN 'viewer'
                           ELSE 'client' END
        FROM members m WHERE m.workspace_id = NEW.workspace_id AND m.role <> 'owner';
        RETURN NEW;
    END $$
    """,
    "CREATE TRIGGER test_legacy_access_project AFTER INSERT ON projects "
    "FOR EACH ROW EXECUTE FUNCTION test_legacy_access_for_project()",
    """
    CREATE OR REPLACE FUNCTION test_legacy_access_for_member() RETURNS trigger
    LANGUAGE plpgsql AS $$
    BEGIN
        IF NEW.role <> 'owner' THEN
            INSERT INTO project_members (id, workspace_id, project_id, member_id, role)
            SELECT gen_random_uuid(), NEW.workspace_id, p.id, NEW.id,
                   CASE NEW.role WHEN 'editor' THEN 'editor' WHEN 'viewer' THEN 'viewer'
                                 ELSE 'client' END
            FROM projects p WHERE p.workspace_id = NEW.workspace_id;
        END IF;
        RETURN NEW;
    END $$
    """,
    "CREATE TRIGGER test_legacy_access_member AFTER INSERT ON members "
    "FOR EACH ROW EXECUTE FUNCTION test_legacy_access_for_member()",
]


async def install_legacy_access(owner_url: str) -> None:
    """After `reset_schema`: see `LEGACY_ACCESS_SQL`."""
    engine = create_async_engine(owner_url)
    try:
        async with engine.begin() as conn:
            for stmt in LEGACY_ACCESS_SQL:
                await conn.execute(text(stmt))
    finally:
        await engine.dispose()


async def add_member(
    owner_engine,
    workspace_id,
    user_id: str,
    role,
    *,
    projects: str | list = "all",
    project_role=None,
):
    """A workspace member (and their `user` row) made as the owner role, plus their access to
    projects (ADR-038): `"all"` (default: what the 0043 backfill gave every member, so a test about
    something else keeps seeing the project), `[]` (a member who sees nothing yet) or a list of
    project slugs or ids. Returns the `Actor` for them. The workspace owner needs no project rows."""
    from sqlalchemy import select
    from sqlalchemy.ext.asyncio import AsyncSession

    from lightwake_domain.auth import Actor
    from lightwake_domain.enums import Role
    from lightwake_domain.persistence.models import AuthUser, Member, Project, ProjectMember

    role = Role(role)
    async with AsyncSession(owner_engine) as s, s.begin():
        if await s.get(AuthUser, user_id) is None:
            s.add(
                AuthUser(
                    id=user_id, email=f"{user_id}@example.org", name=user_id, emailVerified=True
                )
            )
            await s.flush()
        member = Member(
            workspace_id=workspace_id, user_id=user_id, email=f"{user_id}@example.org", role=role
        )
        s.add(member)
        await s.flush()
        if role != Role.OWNER:
            stmt = select(Project).where(Project.workspace_id == workspace_id)
            found = list((await s.execute(stmt)).scalars())
            if projects != "all":
                wanted = {str(p) for p in projects}
                found = [p for p in found if p.slug in wanted or str(p.id) in wanted]
            granted = project_role or (role if role != Role.CLIENT else Role.CLIENT)
            for project in found:
                s.add(
                    ProjectMember(
                        workspace_id=workspace_id,
                        project_id=project.id,
                        member_id=member.id,
                        role=Role(granted).value,
                    )
                )
    return Actor(workspace_id=workspace_id, user_id=user_id, role=role)


async def grant_project(session, owner, ref, who, role=None) -> None:
    """Inside an open scope of the owner: puts the member `who` (an Actor made by `add_member`) on
    the project `ref` through the real service, with `role` (default: their workspace role)."""
    from sqlalchemy import select

    from lightwake_domain.persistence.models import Member
    from lightwake_domain.services import teams

    member_id = (
        await session.execute(
            select(Member.id).where(
                Member.workspace_id == who.workspace_id, Member.user_id == who.user_id
            )
        )
    ).scalar_one()
    await teams.add_project_member(session, owner, str(ref), role or who.role, member_id=member_id)


class HashEmbedder:
    """Deterministic stand-in for the E5 model in tests (no model files, no NumPy maths to wait on).

    Bag of words hashed into the 384 dimensions and L2-normalised: texts sharing words are close,
    so the semantic leg of the search behaves plausibly. Prefix-free, like E5's "query:"/"passage:"
    pair it replaces. Never used outside tests.
    """

    name = "test-hash-embedder"

    def embed(self, texts, *, kind: str):
        import hashlib

        import numpy as np

        from lightwake_domain.cine.embedding import DIMENSIONS

        out = []
        for t in texts:
            v = np.zeros(DIMENSIONS, dtype=np.float32)
            for word in t.lower().split():
                word = word.strip(".,;:!?¿¡«»()\"'")
                if len(word) > 2:
                    v[int(hashlib.sha256(word.encode()).hexdigest(), 16) % DIMENSIONS] += 1.0
            norm = np.linalg.norm(v)
            out.append(v / norm if norm else v)
        return out


class _NoSeatLimit(UnlimitedEntitlements):
    """Entitlements for suites that are not about seats and make more than five editors."""

    async def account_deletion_blockers(self, session, user_id, owned_workspace_ids) -> tuple:
        return ()

    async def editor_seat_limit(self, workspace_id) -> None:
        return None

    async def allows(self, workspace_id, feature: str) -> bool:
        return False


def lift_seat_limit() -> None:
    """Drops the Community editor-seat limit (ADR-046) for the registry in this process; pair it
    with `lightwake_domain.extensions.reset_extensions()` on teardown."""
    from lightwake_domain.extensions import get_extensions

    get_extensions().entitlements = _NoSeatLimit()


class _Unlimited:
    """An edition that holds as many workspaces as asked, as Enterprise or Cloud would register."""

    name = "test-multi"
    max_workspaces: int | None = None
    editor_seats: int | None = None
    features: frozenset[str] = frozenset()


def lift_workspace_limit() -> None:
    """Lets the registry in this process hold several workspaces (what `ee/` and Cloud do through
    `WorkspaceProvisioning`); pair it with `reset_extensions()` on teardown."""
    from lightwake_domain.extensions import get_extensions
    from lightwake_domain.extensions.community import SingleWorkspaceProvisioning

    get_extensions().provisioning = SingleWorkspaceProvisioning(_Unlimited())


if __name__ == "__main__":  # used by scripts/test_dbs.sh and scripts/test_dbs_prune.sh
    if len(sys.argv) >= 2 and sys.argv[1] == "suffix":
        # With a path: that checkout's hash (what prune compares). Without: this process's suffix.
        print(checkout_suffix(sys.argv[2]) if len(sys.argv) > 2 else db_suffix())
    else:
        sys.exit("usage: python -m lightwake_domain.testing suffix [root]")
