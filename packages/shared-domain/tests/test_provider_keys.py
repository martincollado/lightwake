# SPDX-License-Identifier: AGPL-3.0-or-later
import pytest
from sqlalchemy import select, text

from lightwake_domain.auth import Actor
from lightwake_domain.byok import BYOK_TERMS_VERSION
from lightwake_domain.enums import Role
from lightwake_domain.errors import (
    ByokTermsRequiredError,
    ForbiddenError,
    NotFoundError,
    ValidationError,
)
from lightwake_domain.persistence.models import AuditEntry, ProviderKey
from lightwake_domain.services import provider_keys as pk

SECRET = "instance-secret-for-tests"
KEY = "sk-ant-api03-abcdefgh1234"


async def test_store_list_and_load_never_expose_the_key(scope, owner):
    async with scope(owner) as s:
        info = await pk.set_key(
            s,
            owner,
            "anthropic",
            KEY,
            secrets_key=SECRET,
            accepted_terms_version=BYOK_TERMS_VERSION,
        )
        assert info.last4 == "1234"
        assert KEY not in repr(await pk.list_keys(s, owner))
        assert await pk.load_for_adapter(s, owner, "anthropic", secrets_key=SECRET) == KEY
        raw = (await s.execute(text("select ciphertext from provider_keys"))).scalar_one()
        assert KEY.encode() not in bytes(raw)
        await pk.set_key(
            s,
            owner,
            "anthropic",
            KEY + "9999",
            secrets_key=SECRET,
            accepted_terms_version=BYOK_TERMS_VERSION,
        )
        assert [k.last4 for k in await pk.list_keys(s, owner)] == ["9999"]
        await pk.delete_key(s, owner, "anthropic")
        with pytest.raises(NotFoundError):
            await pk.load_for_adapter(s, owner, "anthropic", secrets_key=SECRET)


async def test_only_the_owner_manages_keys(scope, owner):
    editor = Actor(workspace_id=owner.workspace_id, user_id="e", role=Role.EDITOR)
    async with scope(owner) as s:
        await pk.set_key(
            s, owner, "gemini", KEY, secrets_key=SECRET, accepted_terms_version=BYOK_TERMS_VERSION
        )
    async with scope(editor) as s:
        with pytest.raises(ForbiddenError):
            await pk.set_key(
                s,
                editor,
                "gemini",
                KEY,
                secrets_key=SECRET,
                accepted_terms_version=BYOK_TERMS_VERSION,
            )
        with pytest.raises(ForbiddenError):
            await pk.list_keys(s, editor)
        with pytest.raises(ForbiddenError):
            await pk.delete_key(s, editor, "gemini")
        assert await pk.configured_providers(s, editor) == ["gemini"]


async def test_wrong_secret_unknown_provider_and_isolation(scope, owner, stranger):
    async with scope(owner) as s:
        await pk.set_key(
            s,
            owner,
            "elevenlabs",
            KEY,
            secrets_key=SECRET,
            accepted_terms_version=BYOK_TERMS_VERSION,
        )
        with pytest.raises(ValidationError):
            await pk.load_for_adapter(s, owner, "elevenlabs", secrets_key="other")
        with pytest.raises(ValidationError):
            await pk.set_key(
                s, owner, "nope", KEY, secrets_key=SECRET, accepted_terms_version=BYOK_TERMS_VERSION
            )
    async with scope(stranger) as s:
        assert await pk.list_keys(s, stranger) == []


def test_ciphertext_is_bound_to_the_workspace(owner, stranger):
    blob = pk.encrypt(SECRET, owner.workspace_id, KEY)
    with pytest.raises(ValidationError):
        pk.decrypt(SECRET, stranger.workspace_id, blob)


@pytest.mark.parametrize("version", [None, "", "byok-2020-01-01"])
async def test_a_key_without_the_current_notice_is_refused_and_nothing_is_stored(
    scope, owner, version
):
    async with scope(owner) as s:
        with pytest.raises(ByokTermsRequiredError) as caught:
            await pk.set_key(
                s, owner, "gemini", KEY, secrets_key=SECRET, accepted_terms_version=version
            )
        assert caught.value.code == "byok_terms_required"
        assert await pk.list_keys(s, owner) == []
        assert (await s.execute(select(AuditEntry))).scalars().all() == []


async def test_the_acceptance_is_kept_with_the_key_and_in_the_audit(scope, owner, stranger):
    async with scope(owner) as s:
        info = await pk.set_key(
            s, owner, "gemini", KEY, secrets_key=SECRET, accepted_terms_version=BYOK_TERMS_VERSION
        )
        assert info.terms_version == BYOK_TERMS_VERSION and info.terms_accepted_at is not None
        row = (await s.execute(select(ProviderKey))).scalar_one()
        assert row.terms_version == BYOK_TERMS_VERSION
        assert row.terms_accepted_by == owner.user_id and row.terms_accepted_at is not None
        entry = (await s.execute(select(AuditEntry))).scalar_one()
        assert entry.action == "provider_key.set" and entry.actor.endswith(owner.user_id)
        assert entry.detail["terms_version"] == BYOK_TERMS_VERSION
        assert KEY not in str(entry.detail)
    async with scope(stranger) as s:  # another workspace sees neither the key nor its acceptance
        assert await pk.list_keys(s, stranger) == []
        assert (await s.execute(select(ProviderKey))).scalars().all() == []
        assert (await s.execute(select(AuditEntry))).scalars().all() == []


async def test_an_actor_without_a_login_row_still_stores_and_leaves_who_empty(scope, owner):
    ghost = Actor(workspace_id=owner.workspace_id, user_id="mcp-key-not-a-user", role=Role.OWNER)
    async with scope(ghost) as s:
        await pk.set_key(
            s, ghost, "gemini", KEY, secrets_key=SECRET, accepted_terms_version=BYOK_TERMS_VERSION
        )
        row = (await s.execute(select(ProviderKey))).scalar_one()
        assert row.terms_accepted_by is None and row.terms_version == BYOK_TERMS_VERSION
        entry = (await s.execute(select(AuditEntry))).scalar_one()
        assert entry.actor.endswith("mcp-key-not-a-user")
