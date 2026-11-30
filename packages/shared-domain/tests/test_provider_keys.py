# SPDX-License-Identifier: AGPL-3.0-or-later
import pytest
from sqlalchemy import text

from lightwake_domain.auth import Actor
from lightwake_domain.enums import Role
from lightwake_domain.errors import ForbiddenError, NotFoundError, ValidationError
from lightwake_domain.services import provider_keys as pk

SECRET = "instance-secret-for-tests"
KEY = "sk-ant-api03-abcdefgh1234"


async def test_store_list_and_load_never_expose_the_key(scope, owner):
    async with scope(owner) as s:
        info = await pk.set_key(s, owner, "anthropic", KEY, secrets_key=SECRET)
        assert info.last4 == "1234"
        assert KEY not in repr(await pk.list_keys(s, owner))
        assert await pk.load_for_adapter(s, owner, "anthropic", secrets_key=SECRET) == KEY
        raw = (await s.execute(text("select ciphertext from provider_keys"))).scalar_one()
        assert KEY.encode() not in bytes(raw)
        await pk.set_key(s, owner, "anthropic", KEY + "9999", secrets_key=SECRET)
        assert [k.last4 for k in await pk.list_keys(s, owner)] == ["9999"]
        await pk.delete_key(s, owner, "anthropic")
        with pytest.raises(NotFoundError):
            await pk.load_for_adapter(s, owner, "anthropic", secrets_key=SECRET)


async def test_only_the_owner_manages_keys(scope, owner):
    editor = Actor(workspace_id=owner.workspace_id, user_id="e", role=Role.EDITOR)
    async with scope(owner) as s:
        await pk.set_key(s, owner, "gemini", KEY, secrets_key=SECRET)
    async with scope(editor) as s:
        with pytest.raises(ForbiddenError):
            await pk.set_key(s, editor, "gemini", KEY, secrets_key=SECRET)
        with pytest.raises(ForbiddenError):
            await pk.list_keys(s, editor)
        with pytest.raises(ForbiddenError):
            await pk.delete_key(s, editor, "gemini")
        assert await pk.configured_providers(s, editor) == ["gemini"]


async def test_wrong_secret_unknown_provider_and_isolation(scope, owner, stranger):
    async with scope(owner) as s:
        await pk.set_key(s, owner, "elevenlabs", KEY, secrets_key=SECRET)
        with pytest.raises(ValidationError):
            await pk.load_for_adapter(s, owner, "elevenlabs", secrets_key="other")
        with pytest.raises(ValidationError):
            await pk.set_key(s, owner, "nope", KEY, secrets_key=SECRET)
    async with scope(stranger) as s:
        assert await pk.list_keys(s, stranger) == []


def test_ciphertext_is_bound_to_the_workspace(owner, stranger):
    blob = pk.encrypt(SECRET, owner.workspace_id, KEY)
    with pytest.raises(ValidationError):
        pk.decrypt(SECRET, stranger.workspace_id, blob)
