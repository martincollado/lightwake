# SPDX-License-Identifier: AGPL-3.0-or-later
"""SECRETS_KEY rotation: the command re-encrypts every workspace as the app role (RLS applies),
twice is the same as once, and a start-up with a weak key outside development is refused."""

from pydantic import SecretStr
import pytest

from lightwake_api.scripts import rotate_secrets_key as cli
from lightwake_api.settings import Settings
from lightwake_domain.auth import Actor
from lightwake_domain.byok import BYOK_TERMS_VERSION
from lightwake_domain.db import make_engine, make_sessionmaker, owner_scope, workspace_scope
from lightwake_domain.enums import Role
from lightwake_domain.errors import ValidationError
from lightwake_domain.persistence.models import Workspace
from lightwake_domain.services import provider_keys as pk
from lightwake_domain.testing import DB_DOWN, DB_HOST, database_urls, db_unavailable, reset_schema

OWNER, APP = database_urls("api", "import")
OLD = "old-secret-" + "o" * 30
NEW = "new-secret-" + "n" * 30
KEY = "sk-ant-api03-ZQ7K2WX9PL4MN8RT5VB1cd34"


@pytest.fixture
async def factories():
    try:
        await reset_schema(OWNER)
    except DB_DOWN:
        db_unavailable(f"no PostgreSQL on {DB_HOST}")
    owner_engine, app_engine = make_engine(OWNER, pool_size=1), make_engine(APP, pool_size=2)
    yield make_sessionmaker(owner_engine), make_sessionmaker(app_engine)
    await owner_engine.dispose()
    await app_engine.dispose()


async def test_the_command_rotates_every_workspace_and_is_idempotent(factories):
    owner_f, app_f = factories
    actors = []
    for name in ("A", "B"):
        async with owner_scope(owner_f) as s:
            ws = Workspace(name=name)
            s.add(ws)
            await s.flush()
            actors.append(Actor(workspace_id=ws.id, user_id=f"u-{name}", role=Role.OWNER))
    for actor in actors:
        async with workspace_scope(app_f, actor.workspace_id) as s:
            await pk.set_key(
                s,
                actor,
                "anthropic",
                KEY,
                secrets_key=OLD,
                accepted_terms_version=BYOK_TERMS_VERSION,
            )

    ring = pk.Keyring(NEW, OLD)
    first = await cli.rotate_all(owner_f, app_f, ring)
    assert (first.rotated, first.already_current, first.failed) == (2, 0, 0)
    second = await cli.rotate_all(owner_f, app_f, ring)
    assert (second.rotated, second.already_current, second.failed) == (0, 2, 0)
    for actor in actors:
        async with workspace_scope(app_f, actor.workspace_id) as s:
            assert await pk.load_for_adapter(s, actor, "anthropic", secrets_key=NEW) == KEY
            with pytest.raises(ValidationError):
                await pk.load_for_adapter(s, actor, "anthropic", secrets_key=OLD)


def test_the_command_needs_the_previous_key():
    settings = Settings(_env_file=None, secrets_key=SecretStr(NEW))
    assert cli.main([], settings) == 1


@pytest.mark.parametrize("environment", ["pro", "stg", "production"])
@pytest.mark.parametrize("bad", ["", "short", "dev-secrets-key-change-me"])
def test_a_weak_key_stops_the_start_up_outside_development(environment, bad):
    with pytest.raises(ValueError, match="SECRETS_KEY"):
        Settings(_env_file=None, environment=environment, secrets_key=SecretStr(bad))


def test_development_only_warns_and_a_real_key_starts_anywhere(caplog):
    for environment in ("", "dev", "local", "test"):
        Settings(_env_file=None, environment=environment, secrets_key=SecretStr("short"))
    assert "shorter than 32" in caplog.text
    settings = Settings(
        _env_file=None,
        environment="pro",
        secrets_key=SecretStr(NEW),
        secrets_key_previous=SecretStr(OLD),
    )
    assert settings.keyring.current == NEW and settings.keyring.previous == OLD
    assert (
        NEW not in repr(settings)
        and OLD not in repr(settings)
        and NEW not in repr(settings.keyring)
    )
