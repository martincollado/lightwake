# SPDX-License-Identifier: AGPL-3.0-or-later
"""The integrations registry and its per-workspace state (ADR-047), against real PostgreSQL + RLS."""

import pytest
from sqlalchemy import text

from lightwake_domain import integrations as reg
from lightwake_domain.auth import Actor
from lightwake_domain.byok import BYOK_TERMS_VERSION
from lightwake_domain.enums import Role
from lightwake_domain.errors import (
    ConflictError,
    ForbiddenError,
    NotFoundError,
    ValidationError,
    VertexManagedError,
)
from lightwake_domain.integrations import (
    Category,
    CredentialField,
    FieldKind,
    Integration,
    Network,
    Origin,
)
from lightwake_domain.services import integrations as svc
from lightwake_domain.services import provider_keys as pk

SECRET = "instance-secret-for-tests"
KEY = "xi-abcdefghijklmnopqrstuvw-1234"


def _by_id(states):
    return {s.id: s for s in states}


def test_registry_is_declarative_and_aerset_needs_the_owners_switch():
    assert {"elevenlabs", "gemini", "anthropic", "pexels", "unsplash", "aerset"} <= set(
        reg.REGISTRY
    )
    assert [i.id for i in reg.providers_of("tts")] == ["elevenlabs"]
    aerset = reg.REGISTRY["aerset"]
    assert aerset.capabilities == {"drones.briefing"} and aerset.category is Category.DRONES
    assert aerset.available and not aerset.on_by_default
    assert aerset.network is Network.DRONES  # its own instance switch, never NONE
    assert not aerset.config_fields  # the base URL is instance config, never a workspace field
    assert "drones.briefing" in reg.all_capabilities()
    assert set(pk.PROVIDERS) == {i.id for i in reg.REGISTRY.values() if i.secret_field}
    for forecast in ("metno", "openmeteo"):
        f = reg.REGISTRY[forecast]
        assert f.category is Category.WEATHER and f.network is Network.WEATHER
        assert f.capabilities == {"weather.forecast"} and not f.fields  # keyless
        assert f.origins == {Origin.INSTANCE}
        assert forecast not in pk.PROVIDERS  # nothing stored in provider_keys


async def test_owner_switches_and_the_key_survives_switching_off(scope, owner):
    async with scope(owner) as s:
        before = _by_id(await svc.list_integrations(s, owner))["elevenlabs"]
        assert not before.enabled and not before.configured and not before.active
        st = await svc.set_credential(
            s,
            owner,
            "elevenlabs",
            KEY,
            secrets_key=SECRET,
            accepted_terms_version=BYOK_TERMS_VERSION,
        )
        assert st.configured and st.enabled and st.active and st.last4 == "1234"  # key = on
        assert KEY not in repr(st)
        off = await svc.set_enabled(s, owner, "elevenlabs", False)
        assert not off.enabled and off.configured and not off.active
        assert (
            await pk.load_for_adapter(
                s, owner, "elevenlabs", secrets_key=SECRET, honour_switch=False
            )
            == KEY
        )
        assert await svc.is_switched_off(s, owner, "elevenlabs")
        on = await svc.set_enabled(s, owner, "elevenlabs", True)
        assert on.active
        gone = await svc.delete_credential(s, owner, "elevenlabs")
        assert gone.enabled and not gone.configured and not gone.active  # switch stays
        raw = (await s.execute(text("select count(*) from provider_keys"))).scalar_one()
        assert raw == 0


async def test_capabilities_not_provider_names(scope, owner):
    ai = {Network.AI, Network.REFERENCES, Network.DRONES}  # the forecast's own switch stays off
    async with scope(owner) as s:
        assert await svc.active_capabilities(s, owner, networks=ai) == frozenset()
        with pytest.raises(ConflictError):
            await svc.require_capability(s, owner, "tts")
        await svc.set_credential(
            s,
            owner,
            "elevenlabs",
            KEY,
            secrets_key=SECRET,
            accepted_terms_version=BYOK_TERMS_VERSION,
        )
        assert await svc.active_capabilities(s, owner, networks=ai) == {"tts", "sfx", "music"}
        await svc.require_capability(s, owner, "tts")
        # the instance-wide network switch silences it
        assert await svc.active_capabilities(s, owner, networks={Network.REFERENCES}) == set()
        assert await svc.active_capabilities(s, owner, networks={Network.AI}) == {
            "tts",
            "sfx",
            "music",
        }
        await svc.set_enabled(s, owner, "elevenlabs", False)
        assert await svc.active_capabilities(s, owner, networks=ai) == frozenset()


async def test_instance_served_gemini_needs_no_key_and_extends_capabilities(scope, owner):
    async with scope(owner) as s:
        g = _by_id(await svc.list_integrations(s, owner, managed={"gemini"}))["gemini"]
        assert g.origin == "instance" and g.configured and g.enabled and g.active
        caps = await svc.active_capabilities(s, owner, managed={"gemini"})
        assert {"llm", "image", "music"} <= caps  # Lyria only comes with the instance
        with pytest.raises(ConflictError):  # not the workspace's to switch off
            await svc.set_enabled(s, owner, "gemini", False, managed={"gemini"})
        with pytest.raises(VertexManagedError):
            await svc.set_credential(
                s,
                owner,
                "gemini",
                KEY,
                secrets_key=SECRET,
                managed={"gemini"},
                accepted_terms_version=BYOK_TERMS_VERSION,
            )
        await svc.set_credential(
            s, owner, "gemini", KEY, secrets_key=SECRET, accepted_terms_version=BYOK_TERMS_VERSION
        )  # own key
        own = _by_id(await svc.list_integrations(s, owner))["gemini"]
        assert own.origin == "workspace" and own.active
        assert "music" not in await svc.active_capabilities(s, owner)


async def test_aerset_stays_off_with_a_key_until_the_owner_switches_it_on(scope, owner):
    async with scope(owner) as s:
        await svc.set_credential(
            s,
            owner,
            "aerset",
            "aek_abcdefghijklmnopqrs",
            secrets_key=SECRET,
            accepted_terms_version=BYOK_TERMS_VERSION,
        )
        a = _by_id(await svc.list_integrations(s, owner))["aerset"]
        assert a.configured and not a.enabled and not a.active and a.available
        assert "drones.briefing" not in await svc.active_capabilities(s, owner)
        on = await svc.set_enabled(s, owner, "aerset", True)
        assert on.active
        assert "drones.briefing" in await svc.active_capabilities(s, owner)
        # the instance switch silences it
        assert "drones.briefing" not in await svc.active_capabilities(
            s, owner, networks={Network.AI, Network.REFERENCES}
        )
        assert "drones.briefing" in await svc.active_capabilities(
            s, owner, networks={Network.DRONES}
        )
        await svc.set_enabled(s, owner, "aerset", False)
        assert "drones.briefing" not in await svc.active_capabilities(s, owner)


async def test_an_unavailable_integration_cannot_be_switched_on(scope, owner):
    custom = {
        "later": Integration(
            "later",
            Category.DRONES,
            frozenset({"later.thing"}),
            (CredentialField("api_key", FieldKind.SECRET),),
            Network.NONE,
            available=False,
            on_by_default=False,
        )
    }
    async with scope(owner) as s:
        with pytest.raises(ConflictError):
            await svc.set_enabled(s, owner, "later", True, registry=custom)
        await svc.set_enabled(s, owner, "later", False, registry=custom)  # off is always allowed
        st = _by_id(await svc.list_integrations(s, owner, registry=custom))["later"]
        assert not st.available and not st.active


async def test_only_the_owner_changes_things_and_members_never_see_the_key_ending(
    scope, owner, member_of
):
    editor = await member_of(owner, Role.EDITOR, "e")
    viewer = Actor(workspace_id=owner.workspace_id, user_id="v", role=Role.VIEWER)
    async with scope(owner) as s:
        await svc.set_credential(
            s, owner, "pexels", KEY, secrets_key=SECRET, accepted_terms_version=BYOK_TERMS_VERSION
        )
    async with scope(editor) as s:
        got = _by_id(await svc.list_integrations(s, editor))["pexels"]
        assert got.active and got.last4 is None
        for call in (
            svc.set_enabled(s, editor, "pexels", False),
            svc.set_config(s, editor, "pexels", {}),
            svc.set_credential(
                s,
                editor,
                "pexels",
                KEY,
                secrets_key=SECRET,
                accepted_terms_version=BYOK_TERMS_VERSION,
            ),
            svc.delete_credential(s, editor, "pexels"),
        ):
            with pytest.raises(ForbiddenError):
                await call
    async with scope(viewer) as s:
        assert _by_id(await svc.list_integrations(s, viewer))["pexels"].last4 is None
    async with scope(owner) as s:
        assert _by_id(await svc.list_integrations(s, owner))["pexels"].last4 == "1234"


async def test_non_secret_config_is_validated_and_never_flips_the_switch(scope, owner):
    custom = {
        "demo": Integration(
            "demo",
            Category.DRONES,
            frozenset({"drones.briefing"}),
            (
                CredentialField("token", FieldKind.SECRET),
                CredentialField("base_url", FieldKind.URL, required=True),
                CredentialField("note", FieldKind.TEXT, required=False),
            ),
            Network.NONE,
        )
    }
    async with scope(owner) as s:
        with pytest.raises(NotFoundError):
            await svc.set_config(s, owner, "nope", {})
        with pytest.raises(ValidationError):
            await svc.set_config(s, owner, "demo", {"other": "x"}, registry=custom)
        with pytest.raises(ValidationError):
            await svc.set_config(s, owner, "demo", {"base_url": "ftp://x"}, registry=custom)
        with pytest.raises(ValidationError):
            await svc.set_config(s, owner, "demo", {"note": 3}, registry=custom)
        st = await svc.set_config(
            s, owner, "demo", {"base_url": " https://api.example.org ", "note": ""}, registry=custom
        )
        assert st.config == {"base_url": "https://api.example.org"}
        assert not st.enabled  # touching the settings of an integration never switches it on
        # required setting present but no secret yet: not configured
        assert not st.configured
        assert not (await pk.list_keys(s, owner))


async def test_touching_settings_of_a_working_key_keeps_it_on(scope, owner):
    async with scope(owner) as s:
        await svc.set_credential(
            s, owner, "unsplash", KEY, secrets_key=SECRET, accepted_terms_version=BYOK_TERMS_VERSION
        )
        st = await svc.set_config(s, owner, "unsplash", {})
        assert st.enabled and st.active


async def test_workspaces_are_isolated_by_rls(scope, owner, stranger):
    async with scope(owner) as s:
        await svc.set_credential(
            s,
            owner,
            "elevenlabs",
            KEY,
            secrets_key=SECRET,
            accepted_terms_version=BYOK_TERMS_VERSION,
        )
        await svc.set_enabled(s, owner, "pexels", True)
    async with scope(stranger) as s:
        states = _by_id(await svc.list_integrations(s, stranger))
        assert not states["elevenlabs"].configured and not states["pexels"].enabled
        assert (
            await s.execute(text("select count(*) from workspace_integrations"))
        ).scalar_one() == 0
    async with scope(owner) as s:  # the row is really there, only hidden from the stranger
        assert (
            await s.execute(text("select count(*) from workspace_integrations"))
        ).scalar_one() == 1


async def test_rls_blocks_writing_a_row_for_another_workspace(scope, owner, stranger):
    from sqlalchemy.exc import DBAPIError

    from lightwake_domain.persistence.models import WorkspaceIntegration

    with pytest.raises(DBAPIError):  # WITH CHECK: the policy rejects a foreign workspace_id
        async with scope(owner) as s:
            s.add(
                WorkspaceIntegration(
                    workspace_id=stranger.workspace_id, integration_id="pexels", enabled=True
                )
            )
            await s.flush()


async def test_a_key_stored_after_touching_the_settings_still_counts_as_on(scope, owner):
    """Touching settings before any key exists makes no choice: the old key route still works."""
    async with scope(owner) as s:
        await svc.set_config(s, owner, "pexels", {})
        await pk.set_key(
            s, owner, "pexels", KEY, secrets_key=SECRET, accepted_terms_version=BYOK_TERMS_VERSION
        )  # the old route
        st = _by_id(await svc.list_integrations(s, owner))["pexels"]
        assert st.enabled and st.active
        assert await pk.load_for_adapter(s, owner, "pexels", secrets_key=SECRET) == KEY


async def test_the_switch_is_enforced_where_keys_are_read_not_per_call_site(scope, owner):
    """Every adapter path goes through `configured_providers` / `load_for_adapter`."""
    editor = Actor(workspace_id=owner.workspace_id, user_id="e", role=Role.EDITOR)
    async with scope(owner) as s:
        await svc.set_credential(
            s,
            owner,
            "anthropic",
            KEY,
            secrets_key=SECRET,
            accepted_terms_version=BYOK_TERMS_VERSION,
        )
        await svc.set_credential(
            s, owner, "pexels", KEY, secrets_key=SECRET, accepted_terms_version=BYOK_TERMS_VERSION
        )
        assert await pk.configured_providers(s, owner) == ["anthropic", "pexels"]
        await svc.set_enabled(s, owner, "anthropic", False)
        assert await pk.configured_providers(s, editor) == ["pexels"]
        assert await pk.providers_with_keys(s, editor) == ["anthropic", "pexels"]  # still stored
        with pytest.raises(ConflictError):
            await pk.load_for_adapter(s, editor, "anthropic", secrets_key=SECRET)
        # the owner's connection test may still read it
        assert (
            await pk.load_for_adapter(
                s, owner, "anthropic", secrets_key=SECRET, honour_switch=False
            )
            == KEY
        )
        await svc.set_enabled(s, owner, "anthropic", True)
        assert await pk.load_for_adapter(s, editor, "anthropic", secrets_key=SECRET) == KEY


async def test_recording_a_test_never_switches_a_key_off_and_a_new_key_forgets_it(scope, owner):
    """A key stored before ADR-047 has no row; the row a test creates makes no choice, so the key
    keeps working everywhere (`is_switched_off` and the adapter's `switched_off` agree)."""
    async with scope(owner) as s:
        await pk.set_key(
            s,
            owner,
            "elevenlabs",
            KEY,
            secrets_key=SECRET,
            accepted_terms_version=BYOK_TERMS_VERSION,
        )
        st = await svc.record_test(s, owner, "elevenlabs", "invalid", 401)
        assert st.enabled and st.active
        assert st.last_test_result == "invalid" and st.last_test_status == 401
        assert st.last_tested_at is not None
        assert not await svc.is_switched_off(s, owner, "elevenlabs")
        assert "elevenlabs" not in await pk.switched_off(s, owner)
        st = await svc.set_credential(
            s,
            owner,
            "elevenlabs",
            "xi-new-key-0123456789-5678",
            secrets_key=SECRET,
            accepted_terms_version=BYOK_TERMS_VERSION,
        )
        assert st.last_test_result is None and st.last_tested_at is None


async def test_instance_served_gemini_lists_its_instance_capabilities(scope, owner):
    async with scope(owner) as s:
        st = await svc.get_integration(s, owner, "gemini", managed={"gemini"})
        assert "music" in st.capabilities
        mine = await svc.get_integration(s, owner, "gemini")
        assert "music" not in mine.capabilities


async def test_open_meteo_is_instance_only_keyless_and_cannot_be_switched(scope, owner):
    async with scope(owner) as s:
        om = _by_id(await svc.list_integrations(s, owner))["openmeteo"]  # no `managed` needed
        assert om.origin == "instance" and om.enabled and om.configured and om.active
        assert om.network == "weather" and om.last4 is None
        assert "weather.forecast" in await svc.active_capabilities(s, owner)
        assert "weather.forecast" in await svc.active_capabilities(
            s, owner, networks={Network.WEATHER}
        )
        assert "weather.forecast" not in await svc.active_capabilities(
            s, owner, networks={Network.AI}
        )
        with pytest.raises(ConflictError):
            await svc.set_enabled(s, owner, "openmeteo", False)
        with pytest.raises(ValidationError):  # it takes no credential at all
            await svc.set_credential(
                s,
                owner,
                "openmeteo",
                KEY,
                secrets_key=SECRET,
                accepted_terms_version=BYOK_TERMS_VERSION,
            )


@pytest.mark.parametrize(("used", "idle"), [("metno", "openmeteo"), ("openmeteo", "metno")])
async def test_only_the_forecast_the_instance_asks_is_in_use(scope, owner, used, idle):
    async with scope(owner) as s:
        states = _by_id(await svc.list_integrations(s, owner, idle={idle}))
        assert states[used].in_use and states[used].active
        assert not states[idle].in_use and not states[idle].active and not states[idle].enabled
        assert states[idle].origin == "instance"  # still listed, so the screen can say «No se usa»
        one = await svc.get_integration(s, owner, idle, idle={idle})
        assert not one.in_use
        assert "weather.forecast" in await svc.active_capabilities(s, owner, idle={idle})
        both = await svc.active_capabilities(s, owner, idle={"metno", "openmeteo"})
        assert "weather.forecast" not in both
