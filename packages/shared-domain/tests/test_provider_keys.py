# SPDX-License-Identifier: AGPL-3.0-or-later
from pydantic import SecretStr
import pytest
from sqlalchemy import select, text, update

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
KEY = "sk-ant-api03-abcdefgh1234"  # 26 characters: its ending may be shown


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


async def test_a_short_key_is_refused_and_a_medium_one_shows_no_ending(scope, owner):
    async with scope(owner) as s:
        with pytest.raises(ValidationError):
            await pk.set_key(
                s,
                owner,
                "pexels",
                "a" * (pk.MIN_KEY_LENGTH - 1),
                secrets_key=SECRET,
                accepted_terms_version=BYOK_TERMS_VERSION,
            )
        info = await pk.set_key(
            s,
            owner,
            "pexels",
            "b" * pk.MIN_KEY_LENGTH,
            secrets_key=SECRET,
            accepted_terms_version=BYOK_TERMS_VERSION,
        )
        assert (
            info.last4 == "****"
        )  # under 20 characters: none of its characters is kept in the clear
        info = await pk.set_key(
            s,
            owner,
            "pexels",
            "c" * 19 + "wxyz",
            secrets_key=SECRET,
            accepted_terms_version=BYOK_TERMS_VERSION,
        )
        assert info.last4 == "wxyz"


def test_rotation_reads_with_either_key_and_always_writes_with_the_current_one(owner):
    old, new = "old-secret-" + "o" * 30, "new-secret-" + "n" * 30
    blob = pk.encrypt(old, owner.workspace_id, KEY)
    ring = pk.Keyring(new, old)
    assert pk.decrypt(ring, owner.workspace_id, blob) == KEY  # old ciphertext still opens
    fresh = pk.encrypt(ring, owner.workspace_id, KEY)
    assert pk.decrypt(new, owner.workspace_id, fresh) == KEY  # new ones need only the new key
    with pytest.raises(ValidationError):
        pk.decrypt(old, owner.workspace_id, fresh)
    with pytest.raises(ValidationError):
        pk.decrypt(new, owner.workspace_id, blob)  # no previous: the old ones are unreadable
    assert "o" * 30 not in repr(ring) and "n" * 30 not in repr(ring)


def test_reencrypt_is_idempotent_and_refuses_what_neither_key_opens(owner):
    old, new = "old-secret-" + "o" * 30, "new-secret-" + "n" * 30
    ring = pk.Keyring(new, old)
    moved = pk.reencrypt(ring, owner.workspace_id, pk.encrypt(old, owner.workspace_id, KEY))
    assert moved is not None and pk.decrypt(new, owner.workspace_id, moved) == KEY
    assert pk.reencrypt(ring, owner.workspace_id, moved) is None  # already current
    with pytest.raises(ValidationError):
        pk.reencrypt(
            ring, owner.workspace_id, pk.encrypt("third-" + "t" * 30, owner.workspace_id, KEY)
        )


async def test_rotate_workspace_rewrites_only_what_is_old_and_keeps_what_it_cannot_open(
    scope, owner
):
    old, new = "old-secret-" + "o" * 30, "new-secret-" + "n" * 30
    async with scope(owner) as s:
        await pk.set_key(
            s, owner, "anthropic", KEY, secrets_key=old, accepted_terms_version=BYOK_TERMS_VERSION
        )
        await pk.set_key(
            s,
            owner,
            "gemini",
            KEY + "gem",
            secrets_key=new,
            accepted_terms_version=BYOK_TERMS_VERSION,
        )  # already current
        await pk.set_key(
            s,
            owner,
            "pexels",
            KEY + "pex",
            secrets_key="third-" + "t" * 30,
            accepted_terms_version=BYOK_TERMS_VERSION,
        )
        report = await pk.rotate_workspace(s, owner.workspace_id, pk.Keyring(new, old))
        assert (report.rotated, report.already_current, report.failed) == (1, 1, 1)
        again = await pk.rotate_workspace(s, owner.workspace_id, pk.Keyring(new, old))
        assert (again.rotated, again.already_current, again.failed) == (0, 2, 1)
        assert await pk.load_for_adapter(s, owner, "anthropic", secrets_key=new) == KEY
        assert await pk.load_for_adapter(s, owner, "gemini", secrets_key=new) == KEY + "gem"
        assert await pk.load_for_adapter(s, owner, "anthropic", secrets_key=SecretStr(new)) == KEY
        # the one neither key opens was not deleted or damaged
        assert (
            await pk.load_for_adapter(s, owner, "pexels", secrets_key="third-" + "t" * 30)
            == KEY + "pex"
        )


async def test_rotation_keeps_the_date_the_owner_pasted_the_key(scope, owner):
    old, new = "old-secret-" + "o" * 30, "new-secret-" + "n" * 30
    async with scope(owner) as s:
        await pk.set_key(
            s, owner, "anthropic", KEY, secrets_key=old, accepted_terms_version=BYOK_TERMS_VERSION
        )
        await s.execute(text("update provider_keys set updated_at = '2026-01-02 03:04:05+00'"))
        await pk.rotate_workspace(s, owner.workspace_id, pk.Keyring(new, old))
        (info,) = await pk.list_keys(s, owner)
        assert info.updated_at is not None and info.updated_at.year == 2026
        assert (info.updated_at.month, info.updated_at.day) == (1, 2)


async def test_rotation_does_not_overwrite_a_key_replaced_while_it_ran(scope, owner, monkeypatch):
    old, new = "old-secret-" + "o" * 30, "new-secret-" + "n" * 30
    pasted = KEY + "-pasted"
    async with scope(owner) as s:
        await pk.set_key(
            s, owner, "anthropic", KEY, secrets_key=old, accepted_terms_version=BYOK_TERMS_VERSION
        )
        real_execute = s.execute
        replaced = False

        async def execute(statement, *args, **kwargs):
            nonlocal replaced
            if not replaced and str(statement).startswith("UPDATE provider_keys"):
                replaced = (
                    True  # the owner's new key lands after the read, before the rotation writes
                )
                await real_execute(
                    update(ProviderKey).values(
                        ciphertext=pk.encrypt(new, owner.workspace_id, pasted)
                    )
                )
            return await real_execute(statement, *args, **kwargs)

        monkeypatch.setattr(s, "execute", execute)
        report = await pk.rotate_workspace(s, owner.workspace_id, pk.Keyring(new, old))
        assert report.rotated == 0  # skipped, not overwritten
        assert await pk.load_for_adapter(s, owner, "anthropic", secrets_key=new) == pasted


async def test_nothing_a_caller_submits_joins_the_process_wide_registry(scope, owner):
    """The registry is shared by every tenant: a submitted string must never rewrite other text,
    and only a key that came out of `decrypt` is found by value."""
    from lightwake_domain import logsafe

    logsafe.forget_secrets()
    try:
        garbage = "ProviderError: provider unreachable"  # >= the minimum key length
        async with scope(owner) as s:
            await pk.set_key(
                s,
                owner,
                "pexels",
                garbage,
                secrets_key=SECRET,
                accepted_terms_version=BYOK_TERMS_VERSION,
            )
            assert logsafe.redact(f"1: {garbage}") == f"1: {garbage}"  # stored, not registered
            # decrypted too (the adapter is built): a sentence is not key-shaped, so not registered
            assert await pk.load_for_adapter(s, owner, "pexels", secrets_key=SECRET) == garbage
            assert logsafe.redact(f"1: {garbage}") == f"1: {garbage}"
            hexkey = "0123456789abcdef0123456789abcdef"
            await pk.set_key(
                s,
                owner,
                "elevenlabs",
                hexkey,
                secrets_key=SECRET,
                accepted_terms_version=BYOK_TERMS_VERSION,
            )
            assert logsafe.redact(f"2: {hexkey}") == f"2: {hexkey}"
            assert await pk.load_for_adapter(s, owner, "elevenlabs", secrets_key=SECRET) == hexkey
            assert hexkey not in logsafe.redact(f"2: {hexkey}")  # decrypted: now masked by value
            assert logsafe.redact(f"1: {garbage}") == f"1: {garbage}"  # and nothing else changed
            assert logsafe.redact("unrelated text") == "unrelated text"
            # many submissions cannot push the decrypted key out
            for i in range(600):
                await pk.set_key(
                    s,
                    owner,
                    "pexels",
                    f"flood-{i:06d}-0123456789abcdef",
                    secrets_key=SECRET,
                    accepted_terms_version=BYOK_TERMS_VERSION,
                )
            assert hexkey not in logsafe.redact(f"3: {hexkey}")
    finally:
        logsafe.forget_secrets()
