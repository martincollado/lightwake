# SPDX-License-Identifier: AGPL-3.0-or-later
"""A throwaway test login on a STAGING instance, for agents and people who check a change by eye.

Runs INSIDE the api pod, fed on stdin by `scripts/stg_test_login.sh` (so any deployed image works,
with no copy of this file in it):

    create EMAIL   the login and its own workspace ("Pruebas"), owner of it. Idempotent.
    link EMAIL     a one-time sign-in link (Better Auth magic link: 5 minutes, consumed on first use).
                   Printed as the token only; the wrapper builds the URL.
    delete EMAIL   the account and its workspace, through the same path as a person deleting theirs.

Only addresses under a reserved test domain (RFC 2606/6761: .test, .invalid, .example) are
accepted, so this can never mint a link for a real person. It touches nobody else's workspace: the
test login is a member of its own workspace only, and `link` refuses if it is in one with anybody
else. Owner database role, as on sign-in; `create` writes the rows itself, on purpose, so the test
workspace does not count against or wait on the sign-up flow. One operator at a time: it is a
staging tool, not a concurrent service.
"""

import asyncio
from datetime import UTC, datetime, timedelta
import json
import secrets
import string
import sys

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_api.settings import get_settings
from lightwake_domain.db import make_engine, make_sessionmaker, owner_scope
from lightwake_domain.enums import Role
from lightwake_domain.persistence.models import AuthUser, AuthVerification, Member, Workspace
from lightwake_domain.services.accounts import delete_account

TEST_SUFFIXES = (".test", ".invalid", ".example")
WORKSPACE_NAME = "Pruebas"
LINK_SECONDS = 300


def _check(email: str) -> str:
    email = email.strip().lower()
    if "@" not in email or not email.endswith(TEST_SUFFIXES):
        sys.exit(f"refused: {email!r} is not under a reserved test domain {TEST_SUFFIXES}")
    return email


async def _user(session: AsyncSession, email: str) -> AuthUser | None:
    return (
        await session.execute(select(AuthUser).where(AuthUser.email == email))
    ).scalar_one_or_none()


async def create(session: AsyncSession, email: str) -> str:
    user = await _user(session, email)
    if user is None:
        user = AuthUser(
            id=secrets.token_hex(16), name="Pruebas (agentes)", email=email, emailVerified=True
        )
        session.add(user)
        await session.flush()
    member = (
        (await session.execute(select(Member).where(Member.user_id == user.id))).scalars().first()
    )
    if member is None:
        ws = Workspace(name=WORKSPACE_NAME)
        session.add(ws)
        await session.flush()
        session.add(
            Member(
                workspace_id=ws.id,
                user_id=user.id,
                email=email,
                name=user.name,
                role=Role.OWNER,
                last_used_at=datetime.now(UTC),
            )
        )
        await session.flush()
        return f"created {email} with its own workspace {ws.id}"
    return f"exists {email} (workspace {member.workspace_id})"


async def link(session: AsyncSession, email: str) -> str:
    user = await _user(session, email)
    if user is None:
        sys.exit(f"no login {email}: run create first")
    # Only ever a login into its own workspace: if anyone added it to a shared one, mint nothing.
    mine = select(Member.workspace_id).where(Member.user_id == user.id)
    shared = (
        await session.execute(
            select(Member.workspace_id)
            .where(Member.workspace_id.in_(mine), Member.user_id != user.id)
            .limit(1)
        )
    ).scalar_one_or_none()
    if shared is not None:
        sys.exit(f"refused: {email} belongs to workspace {shared} with other people")
    token = "".join(secrets.choice(string.ascii_letters) for _ in range(32))
    session.add(
        AuthVerification(
            id=secrets.token_hex(16),
            identifier=f"magic-link:{token}",
            value=json.dumps({"type": "magic-link", "email": email}),
            expiresAt=datetime.now(UTC) + timedelta(seconds=LINK_SECONDS),
        )
    )
    return token


async def delete(session: AsyncSession, email: str) -> str:
    user = await _user(session, email)
    if user is None:
        return f"no login {email}: nothing to delete"
    await delete_account(session, user.id, email)
    return f"deleted {email} and its workspace"


async def main(action: str, email: str) -> None:
    email = _check(email)
    engine = make_engine(get_settings().owner_database_url, pool_size=1)
    try:
        async with owner_scope(make_sessionmaker(engine)) as session:
            out = await {"create": create, "link": link, "delete": delete}[action](session, email)
    finally:
        await engine.dispose()
    print(out)


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] not in {"create", "link", "delete"}:
        sys.exit("usage: python - create|link|delete EMAIL < scripts/test_login_pod.py")
    asyncio.run(main(sys.argv[1], sys.argv[2]))
