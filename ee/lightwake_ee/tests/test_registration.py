# SPDX-License-Identifier: LicenseRef-Lightwake-Commercial
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
import uuid

import pytest

from lightwake_domain.extensions import get_extensions

WORKSPACE = uuid.uuid4()


def test_entry_point_is_declared() -> None:
    from importlib.metadata import entry_points

    [ep] = [e for e in entry_points(group="lightwake.extensions") if e.name == "enterprise"]
    assert ep.value == "lightwake_ee"


def test_without_license_the_instance_is_community() -> None:
    ext = get_extensions()
    assert "entry-point:enterprise" in ext.loaded  # registered, but it changed nothing
    assert ext.edition.name == "community"
    assert ext.edition.editor_seats == 5
    assert ext.edition.max_workspaces == 1
    assert "saml" not in ext.auth_providers.methods()


@pytest.mark.usefixtures("embedded_key")
def test_expired_license_is_community(
    make_token: Callable[..., str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(
        "LIGHTWAKE_LICENSE", make_token(expires_at=datetime.now(UTC) - timedelta(seconds=1))
    )
    assert get_extensions().edition.name == "community"


@pytest.mark.usefixtures("embedded_key")
async def test_valid_license_registers_enterprise(
    make_token: Callable[..., str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LIGHTWAKE_LICENSE", make_token(editor_seats=12))
    ext = get_extensions()
    assert "entry-point:enterprise" in ext.loaded
    assert ext.edition.name == "enterprise"
    assert ext.edition.editor_seats == 12
    assert ext.edition.max_workspaces is None
    assert await ext.entitlements.editor_seat_limit(WORKSPACE) == 12
    assert await ext.entitlements.allows(WORKSPACE, "saml")
    assert not await ext.entitlements.allows(WORKSPACE, "nope")
    assert {"saml", "scim", "google", "oidc"} <= ext.auth_providers.methods()


@pytest.mark.usefixtures("embedded_key")
def test_features_gate_everything(
    make_token: Callable[..., str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LIGHTWAKE_LICENSE", make_token(features=[]))
    ext = get_extensions()
    assert ext.edition.name == "enterprise"
    assert "saml" not in ext.auth_providers.methods()
    assert "scim" not in ext.auth_providers.methods()
