# SPDX-License-Identifier: LicenseRef-Lightwake-Commercial
"""SCIM 2.0 (RFC 7644 subset) against a real Postgres with RLS: auth, the licence gate, filters,
create / replace / patch / delete, the editor seat limit, and the deprovisioning invariants
(the last owner is never removed). Database `lightwake_test_ee` (or the TEST_* env vars)."""

from collections.abc import Callable
import uuid

import pytest
from sqlalchemy import func, select, text

from lightwake_domain.db import workspace_scope
from lightwake_domain.enums import Role
from lightwake_domain.persistence.models import (
    AuditEntry,
    Invitation,
    Member,
    ScimToken,
    ScimUser,
)
from lightwake_domain.testing import add_member

from .conftest import ScimWorld

BOSS = {"X-Actor": "boss:owner"}
USER = "urn:ietf:params:scim:schemas:core:2.0:User"
PATCH = "urn:ietf:params:scim:api:messages:2.0:PatchOp"
BASE = "/v1/scim/v2"


async def _token(world: ScimWorld, role: str = "viewer", name: str = "okta") -> dict[str, str]:
    async with world.owner_factory() as s, s.begin():  # one live token at a time keeps the cap out
        await s.execute(text("DELETE FROM scim_tokens"))
    r = await world.client.post(
        "/v1/scim/tokens", json={"name": name, "default_role": role}, headers=BOSS
    )
    assert r.status_code == 201, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


@pytest.fixture
async def auth(world: ScimWorld, licensed: Callable[..., None]) -> dict[str, str]:
    licensed()
    return await _token(world)


def _user(email: str, **extra: object) -> dict:
    return {"schemas": [USER], "userName": email, **extra}


async def _count_members(world: ScimWorld) -> int:
    async with workspace_scope(world.app_factory, world.workspace_id) as s:
        return (await s.execute(select(func.count()).select_from(Member))).scalar_one()


async def _member(world: ScimWorld, email: str) -> Member | None:
    async with workspace_scope(world.app_factory, world.workspace_id) as s:
        return (
            await s.execute(select(Member).where(func.lower(Member.email) == email))
        ).scalar_one_or_none()


async def _actions(world: ScimWorld) -> list[str]:
    async with workspace_scope(world.app_factory, world.workspace_id) as s:
        return [a for (a,) in (await s.execute(select(AuditEntry.action))).all()]


# ── authentication and the licence gate ──────────────────────────────────────


async def test_no_token_is_401_in_scim_format(world: ScimWorld, licensed) -> None:
    licensed()
    r = await world.client.get(f"{BASE}/Users")
    assert r.status_code == 401
    assert r.headers["content-type"].startswith("application/scim+json")
    assert r.json()["schemas"] == ["urn:ietf:params:scim:api:messages:2.0:Error"]
    assert r.json()["status"] == "401"
    assert r.headers["www-authenticate"] == "Bearer"


@pytest.mark.parametrize("token", ["nope", "scim_abcd1234_wrong", "rdj_abcd1234_x", "scim__"])
async def test_bad_tokens_are_401(world: ScimWorld, licensed, token: str) -> None:
    licensed()
    r = await world.client.get(f"{BASE}/Users", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 401


async def test_token_is_stored_hashed_and_shown_once(world: ScimWorld, licensed) -> None:
    licensed()
    created = await world.client.post("/v1/scim/tokens", json={"name": "entra"}, headers=BOSS)
    clear = created.json()["token"]
    assert clear.startswith("scim_")
    listed = (await world.client.get("/v1/scim/tokens", headers=BOSS)).json()
    assert all("token" not in t for t in listed)
    async with world.owner_factory() as s:
        row = (
            await s.execute(select(ScimToken).where(ScimToken.prefix == created.json()["prefix"]))
        ).scalar_one()
    assert clear not in (row.token_hash, row.salt) and len(row.token_hash) == 64
    assert row.default_role == "viewer"


async def test_revoked_token_stops_working(world: ScimWorld, licensed) -> None:
    licensed()
    r = await world.client.post("/v1/scim/tokens", json={"name": "tmp"}, headers=BOSS)
    headers = {"Authorization": f"Bearer {r.json()['token']}"}
    assert (await world.client.get(f"{BASE}/Users", headers=headers)).status_code == 200
    gone = await world.client.delete(f"/v1/scim/tokens/{r.json()['id']}", headers=BOSS)
    assert gone.status_code == 204
    assert (await world.client.get(f"{BASE}/Users", headers=headers)).status_code == 401


async def test_only_an_owner_manages_tokens(world: ScimWorld, licensed) -> None:
    licensed()
    r = await world.client.post(
        "/v1/scim/tokens", json={"name": "x"}, headers={"X-Actor": "ed:editor"}
    )
    assert r.status_code == 403  # Actor.admin() refuses a non-owner


async def test_a_token_never_defaults_to_owner(world: ScimWorld, licensed) -> None:
    licensed()
    r = await world.client.post(
        "/v1/scim/tokens", json={"name": "x", "default_role": "owner"}, headers=BOSS
    )
    assert r.status_code == 422  # the API's answer for a ValidationError


async def test_gate_off_without_license(world: ScimWorld, licensed, monkeypatch) -> None:
    licensed()
    headers = await _token(world)
    monkeypatch.delenv("LIGHTWAKE_LICENSE")  # the licence goes away: Community again
    reset = __import__("lightwake_domain.extensions", fromlist=["x"]).reset_extensions
    reset()
    r = await world.client.get(f"{BASE}/Users", headers=headers)
    assert r.status_code == 404
    assert r.json()["schemas"] == ["urn:ietf:params:scim:api:messages:2.0:Error"]
    tokens = await world.client.get("/v1/scim/tokens", headers=BOSS)
    assert tokens.status_code == 402  # the product API answers its own way: feature_unavailable
    assert tokens.json()["code"] == "feature_unavailable"


async def test_gate_off_when_licence_lacks_the_feature(world: ScimWorld, licensed) -> None:
    licensed(features=["saml"])
    # a token cannot even be made...
    r = await world.client.post("/v1/scim/tokens", json={"name": "x"}, headers=BOSS)
    assert r.status_code == 402
    # ...and a token from when the feature was licensed is refused too
    licensed()
    headers = await _token(world)
    licensed(features=["audit_export"])
    assert (await world.client.get(f"{BASE}/Users", headers=headers)).status_code == 404


async def test_register_mounts_the_router_only_with_the_feature(
    licensed, make_token, monkeypatch
) -> None:
    from lightwake_domain.extensions import get_extensions, reset_extensions

    assert get_extensions().api_routers == []  # Community
    licensed(features=["saml"])
    assert get_extensions().api_routers == []
    licensed()
    assert [b.__name__ for b in get_extensions().api_routers] == ["build_router"]
    reset_extensions()


async def test_a_suspended_workspace_is_refused_to_the_identity_provider(
    world: ScimWorld, auth
) -> None:
    """ADR-054: no provisioning into a suspended workspace; reactivated, the same token works."""
    assert (
        await world.client.get(f"{BASE}/ServiceProviderConfig", headers=auth)
    ).status_code == 200
    async with world.owner_factory() as s, s.begin():
        await s.execute(
            text("UPDATE workspaces SET suspended_at = now() WHERE id = :i"),
            {"i": world.workspace_id},
        )
    try:
        r = await world.client.get(f"{BASE}/Users", headers=auth)
        assert r.status_code == 403
    finally:
        async with world.owner_factory() as s, s.begin():
            await s.execute(
                text("UPDATE workspaces SET suspended_at = NULL WHERE id = :i"),
                {"i": world.workspace_id},
            )
    assert (await world.client.get(f"{BASE}/Users", headers=auth)).status_code == 200


# ── discovery ────────────────────────────────────────────────────────────────


async def test_discovery_documents(world: ScimWorld, auth) -> None:
    cfg = (await world.client.get(f"{BASE}/ServiceProviderConfig", headers=auth)).json()
    assert cfg["patch"]["supported"] is True and cfg["bulk"]["supported"] is False
    assert cfg["authenticationSchemes"][0]["type"] == "oauthbearertoken"
    types = (await world.client.get(f"{BASE}/ResourceTypes", headers=auth)).json()
    assert types["totalResults"] == 1 and types["Resources"][0]["endpoint"] == "/Users"
    schemas = (await world.client.get(f"{BASE}/Schemas", headers=auth)).json()
    assert schemas["Resources"][0]["id"] == USER
    one = await world.client.get(f"{BASE}/Schemas/{USER}", headers=auth)
    assert one.status_code == 200
    assert (await world.client.get(f"{BASE}/Schemas/nope", headers=auth)).status_code == 404
    # the external base URL (gateway `/api/v1`) is what locations use
    assert cfg["meta"]["location"].startswith("https://lw.example.test/api/v1/scim/v2/")


# ── create, get, list, filter ────────────────────────────────────────────────


async def test_create_without_login_sends_an_invitation(world: ScimWorld, auth) -> None:
    r = await world.client.post(
        f"{BASE}/Users",
        json=_user(
            "Ana@Example.org",
            externalId="00u1",
            displayName="Ana B",
            name={"givenName": "Ana", "familyName": "B"},
        ),
        headers=auth,
    )
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["userName"] == "ana@example.org"
    assert body["externalId"] == "00u1" and body["active"] is True
    assert body["roles"] == [{"value": "viewer", "primary": True}]  # the token's default
    assert body["meta"]["location"] == r.headers["location"]
    assert body["meta"]["location"].endswith(f"/api/v1/scim/v2/Users/{body['id']}")
    async with workspace_scope(world.app_factory, world.workspace_id) as s:
        inv = (
            await s.execute(select(Invitation).where(Invitation.email == "ana@example.org"))
        ).scalar_one()
    assert inv.role == "viewer" and inv.accepted_at is None
    got = await world.client.get(f"{BASE}/Users/{body['id']}", headers=auth)
    assert got.status_code == 200 and got.json()["id"] == body["id"]


async def test_a_person_with_a_verified_login_still_gets_an_invitation(
    world: ScimWorld, auth
) -> None:
    from lightwake_domain.persistence.models import AuthUser

    async with world.owner_factory() as s, s.begin():
        s.add(AuthUser(id="u-bea", email="bea@example.org", name="Bea", emailVerified=True))
    r = await world.client.post(
        f"{BASE}/Users", json=_user("bea@example.org", roles=[{"value": "client"}]), headers=auth
    )
    assert r.status_code == 201
    assert await _member(world, "bea@example.org") is None  # no joining without consent
    async with workspace_scope(world.app_factory, world.workspace_id) as s:
        inv = (
            await s.execute(select(Invitation).where(Invitation.email == "bea@example.org"))
        ).scalar_one()
    assert inv.role == "client"


async def test_create_adopts_an_existing_member_and_keeps_their_role(
    world: ScimWorld, auth
) -> None:
    await add_member(world.owner_engine, world.workspace_id, "carl", Role.EDITOR)
    r = await world.client.post(f"{BASE}/Users", json=_user("carl@example.org"), headers=auth)
    assert r.status_code == 201
    assert r.json()["roles"][0]["value"] == "editor"  # theirs, not the token's default
    assert (await _member(world, "carl@example.org")).role == "editor"


async def test_duplicate_user_is_409_uniqueness(world: ScimWorld, auth) -> None:
    first = await world.client.post(f"{BASE}/Users", json=_user("dup@example.org"), headers=auth)
    assert first.status_code == 201
    again = await world.client.post(f"{BASE}/Users", json=_user("DUP@example.org"), headers=auth)
    assert again.status_code == 409
    assert again.json()["scimType"] == "uniqueness"


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"userName": "not-an-email"},
        {"userName": 7},
        {"userName": "x@example.org", "active": "yes"},
        {"userName": "x@example.org", "roles": [{"value": "owner"}]},
        {"userName": "x@example.org", "roles": [{"value": "wizard"}]},
        {"userName": "x@example.org", "roles": "editor please"},
    ],
)
async def test_invalid_create_is_400(world: ScimWorld, auth, payload: dict) -> None:
    r = await world.client.post(f"{BASE}/Users", json=payload, headers=auth)
    assert r.status_code == 400, r.text
    assert r.json()["schemas"] == ["urn:ietf:params:scim:api:messages:2.0:Error"]


async def test_body_must_be_json_object(world: ScimWorld, auth) -> None:
    r = await world.client.post(f"{BASE}/Users", content=b"{nope", headers=auth)
    assert r.status_code == 400 and r.json()["scimType"] == "invalidSyntax"
    r = await world.client.post(f"{BASE}/Users", json=[1], headers=auth)
    assert r.status_code == 400


async def test_get_unknown_and_malformed_id_are_404(world: ScimWorld, auth) -> None:
    assert (await world.client.get(f"{BASE}/Users/{uuid.uuid4()}", headers=auth)).status_code == 404
    assert (await world.client.get(f"{BASE}/Users/not-a-uuid", headers=auth)).status_code == 404


async def test_list_filter_paging(world: ScimWorld, auth) -> None:
    for n in range(5):
        await world.client.post(
            f"{BASE}/Users", json=_user(f"page{n}@example.org", externalId=f"ext-{n}"), headers=auth
        )
    full = await world.client.get(f'{BASE}/Users?filter=userName sw "page"', headers=auth)
    assert full.status_code == 400 and full.json()["scimType"] == "invalidFilter"

    by_name = await world.client.get(
        f'{BASE}/Users?filter=userName eq "PAGE3@example.org"', headers=auth
    )
    assert by_name.json()["totalResults"] == 1
    assert by_name.json()["Resources"][0]["userName"] == "page3@example.org"

    by_ext = await world.client.get(f'{BASE}/Users?filter=externalId eq "ext-4"', headers=auth)
    assert [u["userName"] for u in by_ext.json()["Resources"]] == ["page4@example.org"]

    none = await world.client.get(
        f'{BASE}/Users?filter=userName eq "ghost@example.org"', headers=auth
    )
    assert none.status_code == 200
    assert none.json()["totalResults"] == 0 and none.json()["Resources"] == []

    page = (await world.client.get(f"{BASE}/Users?startIndex=2&count=2", headers=auth)).json()
    assert page["startIndex"] == 2 and page["itemsPerPage"] == 2 and page["totalResults"] >= 5
    zero = (await world.client.get(f"{BASE}/Users?count=0", headers=auth)).json()
    assert zero["Resources"] == [] and zero["totalResults"] >= 5
    # startIndex below 1 is treated as 1 (RFC 7644 3.4.2)
    assert (await world.client.get(f"{BASE}/Users?startIndex=0", headers=auth)).json()[
        "startIndex"
    ] == 1
    bad = await world.client.get(f"{BASE}/Users?count=abc", headers=auth)
    assert bad.status_code == 400

    by_id = await world.client.get(
        f'{BASE}/Users?filter=id eq "{by_name.json()["Resources"][0]["id"]}"', headers=auth
    )
    assert by_id.json()["totalResults"] == 1
    inactive = await world.client.get(f"{BASE}/Users?filter=active eq false", headers=auth)
    assert inactive.status_code == 200


# ── workspace isolation ──────────────────────────────────────────────────────


async def test_tokens_cannot_see_another_workspaces_users(world: ScimWorld, auth) -> None:
    from lightwake_domain.persistence.models import Workspace

    async with world.owner_factory() as s, s.begin():
        other = Workspace(name="Other")
        s.add(other)
        await s.flush()
        s.add(
            ScimUser(
                workspace_id=other.id, user_name="theirs@other.org", role="viewer", active=True
            )
        )
        other_id = other.id
        row_id = (
            await s.execute(select(ScimUser.id).where(ScimUser.workspace_id == other.id))
        ).scalar_one()
    listing = (await world.client.get(f"{BASE}/Users", headers=auth)).json()
    assert "theirs@other.org" not in [u["userName"] for u in listing["Resources"]]
    assert (await world.client.get(f"{BASE}/Users/{row_id}", headers=auth)).status_code == 404
    assert (await world.client.delete(f"{BASE}/Users/{row_id}", headers=auth)).status_code == 404
    async with world.owner_factory() as s, s.begin():
        await s.execute(text("DELETE FROM workspaces WHERE id = :i"), {"i": other_id})


# ── deprovisioning ───────────────────────────────────────────────────────────


async def test_patch_active_false_removes_the_member_and_keeps_the_id(
    world: ScimWorld, auth
) -> None:
    await add_member(world.owner_engine, world.workspace_id, "dina", Role.EDITOR)
    made = (
        await world.client.post(f"{BASE}/Users", json=_user("dina@example.org"), headers=auth)
    ).json()
    assert await _member(world, "dina@example.org") is not None
    r = await world.client.patch(
        f"{BASE}/Users/{made['id']}",
        json={"schemas": [PATCH], "Operations": [{"op": "Replace", "value": {"active": False}}]},
        headers=auth,
    )
    assert r.status_code == 200 and r.json()["active"] is False and r.json()["id"] == made["id"]
    assert await _member(world, "dina@example.org") is None
    assert "member.removed" in await _actions(world)
    again = (await world.client.get(f"{BASE}/Users/{made['id']}", headers=auth)).json()
    assert again["active"] is False
    off = (await world.client.get(f"{BASE}/Users?filter=active eq false", headers=auth)).json()
    assert made["id"] in [u["id"] for u in off["Resources"]]

    # reactivation (the path + string spelling Entra uses) puts the same person back
    r = await world.client.patch(
        f"{BASE}/Users/{made['id']}",
        json={
            "schemas": [PATCH],
            "Operations": [{"op": "replace", "path": "active", "value": "True"}],
        },
        headers=auth,
    )
    assert r.json()["active"] is True and r.json()["id"] == made["id"]
    assert await _member(world, "dina@example.org") is None  # back by invitation, with consent
    async with workspace_scope(world.app_factory, world.workspace_id) as s:
        assert (
            await s.execute(
                select(func.count())
                .select_from(Invitation)
                .where(Invitation.email == "dina@example.org")
            )
        ).scalar_one() == 1


async def test_deprovisioning_revokes_a_pending_invitation(world: ScimWorld, auth) -> None:
    made = (
        await world.client.post(f"{BASE}/Users", json=_user("eli@example.org"), headers=auth)
    ).json()
    await world.client.patch(
        f"{BASE}/Users/{made['id']}",
        json={
            "schemas": [PATCH],
            "Operations": [{"op": "replace", "path": "active", "value": False}],
        },
        headers=auth,
    )
    async with workspace_scope(world.app_factory, world.workspace_id) as s:
        left = (
            await s.execute(
                select(func.count())
                .select_from(Invitation)
                .where(Invitation.email == "eli@example.org")
            )
        ).scalar_one()
    assert left == 0


async def test_delete_removes_member_and_identity(world: ScimWorld, auth) -> None:
    await add_member(world.owner_engine, world.workspace_id, "fay", Role.VIEWER)
    made = (
        await world.client.post(f"{BASE}/Users", json=_user("fay@example.org"), headers=auth)
    ).json()
    r = await world.client.delete(f"{BASE}/Users/{made['id']}", headers=auth)
    assert r.status_code == 204 and r.content == b""
    assert await _member(world, "fay@example.org") is None
    assert (await world.client.get(f"{BASE}/Users/{made['id']}", headers=auth)).status_code == 404
    assert "scim.user_deleted" in await _actions(world)


async def test_the_last_owner_is_never_removed(world: ScimWorld, auth) -> None:
    """`boss` is the only owner: adopting them and deprovisioning them in every way must fail and
    change nothing."""
    made = (
        await world.client.post(f"{BASE}/Users", json=_user("boss@example.org"), headers=auth)
    ).json()
    assert made["roles"][0]["value"] == "owner"  # reported as theirs, never assigned by SCIM
    before = await _count_members(world)

    patched = await world.client.patch(
        f"{BASE}/Users/{made['id']}",
        json={"schemas": [PATCH], "Operations": [{"op": "replace", "value": {"active": False}}]},
        headers=auth,
    )
    assert patched.status_code == 409, patched.text
    assert "last owner" in patched.json()["detail"]
    put = await world.client.put(
        f"{BASE}/Users/{made['id']}", json=_user("boss@example.org", active=False), headers=auth
    )
    assert put.status_code == 409
    deleted = await world.client.delete(f"{BASE}/Users/{made['id']}", headers=auth)
    assert deleted.status_code == 409

    assert await _count_members(world) == before
    boss = await _member(world, "boss@example.org")
    assert boss is not None and boss.role == "owner"
    still = (await world.client.get(f"{BASE}/Users/{made['id']}", headers=auth)).json()
    assert still["active"] is True  # the refusal rolled the whole request back


async def test_a_non_last_owner_can_be_deprovisioned(world: ScimWorld, auth) -> None:
    await add_member(world.owner_engine, world.workspace_id, "gus", Role.OWNER)
    made = (
        await world.client.post(f"{BASE}/Users", json=_user("gus@example.org"), headers=auth)
    ).json()
    r = await world.client.patch(
        f"{BASE}/Users/{made['id']}",
        json={"schemas": [PATCH], "Operations": [{"op": "replace", "value": {"active": False}}]},
        headers=auth,
    )
    assert r.status_code == 200
    assert await _member(world, "gus@example.org") is None
    assert (await _member(world, "boss@example.org")).role == "owner"


# ── replace, patch, roles ────────────────────────────────────────────────────


async def test_put_replaces_attributes_and_clears_the_missing_ones(world: ScimWorld, auth) -> None:
    made = (
        await world.client.post(
            f"{BASE}/Users",
            json=_user(
                "hana@example.org", externalId="x1", displayName="Hana", name={"givenName": "H"}
            ),
            headers=auth,
        )
    ).json()
    r = await world.client.put(
        f"{BASE}/Users/{made['id']}",
        json=_user(
            "hana@example.org", externalId="x2", name={"givenName": "Hana", "familyName": "Q"}
        ),
        headers=auth,
    )
    body = r.json()
    assert r.status_code == 200 and body["externalId"] == "x2"
    assert "displayName" not in body  # left out of a PUT: cleared
    assert body["name"]["formatted"] == "Hana Q"
    assert body["active"] is True


async def test_username_is_immutable_and_required_on_put(world: ScimWorld, auth) -> None:
    made = (
        await world.client.post(f"{BASE}/Users", json=_user("ivo@example.org"), headers=auth)
    ).json()
    moved = await world.client.put(
        f"{BASE}/Users/{made['id']}", json=_user("someone-else@example.org"), headers=auth
    )
    assert moved.status_code == 400 and moved.json()["scimType"] == "mutability"
    missing = await world.client.put(
        f"{BASE}/Users/{made['id']}", json={"active": True}, headers=auth
    )
    assert missing.status_code == 400


async def test_patch_variants(world: ScimWorld, auth) -> None:
    made = (
        await world.client.post(f"{BASE}/Users", json=_user("jo@example.org"), headers=auth)
    ).json()
    url = f"{BASE}/Users/{made['id']}"

    def ops(*operations: dict) -> dict:
        return {"schemas": [PATCH], "Operations": list(operations)}

    r = await world.client.patch(
        url,
        json=ops(
            {"op": "ADD", "path": "name.givenName", "value": "Jo"},
            {"op": "replace", "path": "displayName", "value": "Jo Q"},
            {"op": "replace", "path": 'emails[type eq "work"].value', "value": "ignored@x.org"},
            {"op": "replace", "value": {"name.familyName": "Q", "title": "ignored"}},
        ),
        headers=auth,
    )
    assert r.status_code == 200, r.text
    assert r.json()["name"] == {"givenName": "Jo", "familyName": "Q", "formatted": "Jo Q"}
    assert r.json()["displayName"] == "Jo Q"
    assert r.json()["userName"] == "jo@example.org"

    removed = await world.client.patch(
        url, json=ops({"op": "remove", "path": "displayName"}), headers=auth
    )
    assert "displayName" not in removed.json()

    for bad in (
        {"schemas": [PATCH]},
        {"schemas": [PATCH], "Operations": []},
        {"Operations": [{"op": "replace", "value": {"active": False}}]},
        ops({"op": "explode", "path": "active"}),
        ops({"op": "replace", "path": "active", "value": "maybe"}),
        ops({"op": "remove", "path": "active"}),
        ops({"op": "remove"}),
        ops({"op": "replace", "value": "scalar without path"}),
        ops({"op": "replace", "path": "roles", "value": [{"value": "owner"}]}),
    ):
        r = await world.client.patch(url, json=bad, headers=auth)
        assert r.status_code == 400, (bad, r.text)


async def test_role_change_goes_through_set_role_and_its_seat_check(
    world: ScimWorld, licensed, monkeypatch
) -> None:
    await add_member(world.owner_engine, world.workspace_id, "kim", Role.VIEWER)
    await add_member(world.owner_engine, world.workspace_id, "lee", Role.VIEWER)
    licensed(editor_seats=await _seats(world) + 1)  # exactly one free seat
    auth = await _token(world, name="seats")
    kim = (
        await world.client.post(f"{BASE}/Users", json=_user("kim@example.org"), headers=auth)
    ).json()
    lee = (
        await world.client.post(f"{BASE}/Users", json=_user("lee@example.org"), headers=auth)
    ).json()

    def promote(user_id: str):
        return world.client.patch(
            f"{BASE}/Users/{user_id}",
            json={
                "schemas": [PATCH],
                "Operations": [{"op": "replace", "path": "roles", "value": [{"value": "editor"}]}],
            },
            headers=auth,
        )

    # one seat is free: the first promotion fits, the next one is refused as 409
    ok = await promote(kim["id"])
    assert ok.status_code == 200 and ok.json()["roles"][0]["value"] == "editor"
    refused = await promote(lee["id"])
    assert refused.status_code == 409 and refused.json()["scimType"] == "tooMany"
    assert (await _member(world, "lee@example.org")).role == "viewer"


async def _seats(world: ScimWorld) -> int:
    async with workspace_scope(world.app_factory, world.workspace_id) as s:
        return (
            await s.execute(
                select(func.count()).select_from(Member).where(Member.role.in_(["owner", "editor"]))
            )
        ).scalar_one()


async def test_create_over_the_seat_limit_is_refused_and_leaves_nothing(
    world: ScimWorld, licensed
) -> None:
    seats = await _seats(world)
    licensed(editor_seats=seats)  # every seat taken
    auth = await _token(world, role="editor", name="full")
    r = await world.client.post(f"{BASE}/Users", json=_user("late@example.org"), headers=auth)
    assert r.status_code == 409 and r.json()["scimType"] == "tooMany"
    assert (
        await world.client.get(f'{BASE}/Users?filter=userName eq "late@example.org"', headers=auth)
    ).json()["totalResults"] == 0
    async with workspace_scope(world.app_factory, world.workspace_id) as s:
        assert (
            await s.execute(
                select(func.count())
                .select_from(Invitation)
                .where(Invitation.email == "late@example.org")
            )
        ).scalar_one() == 0
    # a viewer takes no seat and still gets in
    viewer = await world.client.post(
        f"{BASE}/Users", json=_user("late@example.org", roles=[{"value": "viewer"}]), headers=auth
    )
    assert viewer.status_code == 201


async def test_audit_trail_names_the_token(world: ScimWorld, auth) -> None:
    await world.client.post(f"{BASE}/Users", json=_user("zoe@example.org"), headers=auth)
    async with workspace_scope(world.app_factory, world.workspace_id) as s:
        actors = [
            a
            for (a,) in (
                await s.execute(
                    select(AuditEntry.actor).where(AuditEntry.action == "scim.user_created")
                )
            ).all()
        ]
    assert actors and all(a.startswith("scim:scim_") for a in actors)


# ── invariants the base enforces, kept by SCIM too ───────────────────────────


async def test_an_unverified_login_gets_an_invitation_not_a_membership(
    world: ScimWorld, auth
) -> None:
    from lightwake_domain.persistence.models import AuthUser

    async with world.owner_factory() as s, s.begin():
        s.add(AuthUser(id="u-unv", email="unv@example.org", name="Unv", emailVerified=False))
    r = await world.client.post(f"{BASE}/Users", json=_user("unv@example.org"), headers=auth)
    assert r.status_code == 201
    assert await _member(world, "unv@example.org") is None
    async with workspace_scope(world.app_factory, world.workspace_id) as s:
        found = (
            await s.execute(
                select(func.count())
                .select_from(Invitation)
                .where(Invitation.email == "unv@example.org")
            )
        ).scalar_one()
    assert found == 1


async def test_promoting_a_pending_invitation_respects_the_seats(
    world: ScimWorld, licensed
) -> None:
    licensed(editor_seats=await _seats(world))  # every seat taken
    auth = await _token(world, name="inv-seats")
    made = (
        await world.client.post(f"{BASE}/Users", json=_user("pend@example.org"), headers=auth)
    ).json()  # a viewer invitation takes no seat
    r = await world.client.patch(
        f"{BASE}/Users/{made['id']}",
        json={
            "schemas": [PATCH],
            "Operations": [{"op": "replace", "path": "roles", "value": [{"value": "editor"}]}],
        },
        headers=auth,
    )
    assert r.status_code == 409 and r.json()["scimType"] == "tooMany"
    async with workspace_scope(world.app_factory, world.workspace_id) as s:
        role = (
            await s.execute(select(Invitation.role).where(Invitation.email == "pend@example.org"))
        ).scalar_one()
    assert role == "viewer"


class _Sink:
    def __init__(self) -> None:
        self.actions: list[str] = []

    def emit(self, record) -> None:
        self.actions.append(record.action)


async def test_a_refused_change_never_reaches_the_audit_sink(world: ScimWorld, auth) -> None:
    from lightwake_domain.extensions import get_extensions

    await world.client.post(f"{BASE}/Users", json=_user("boss@example.org"), headers=auth)
    found = await world.client.get(
        f'{BASE}/Users?filter=userName eq "boss@example.org"', headers=auth
    )
    made = found.json()["Resources"][0]
    sink = _Sink()
    get_extensions().audit = sink  # what audit_export would be
    r = await world.client.patch(
        f"{BASE}/Users/{made['id']}",
        json={"schemas": [PATCH], "Operations": [{"op": "replace", "value": {"active": False}}]},
        headers=auth,
    )
    assert r.status_code == 409
    assert not any(a.startswith("scim.") for a in sink.actions), sink.actions


async def test_two_concurrent_creates_of_one_user_are_409_not_500(world: ScimWorld, auth) -> None:
    import asyncio

    results = await asyncio.gather(
        *[
            world.client.post(f"{BASE}/Users", json=_user("race@example.org"), headers=auth)
            for _ in range(2)
        ]
    )
    assert sorted(r.status_code for r in results) == [201, 409]


async def test_put_without_active_keeps_the_current_value(world: ScimWorld, auth) -> None:
    made = (
        await world.client.post(
            f"{BASE}/Users", json=_user("keep@example.org", active=False), headers=auth
        )
    ).json()
    r = await world.client.put(
        f"{BASE}/Users/{made['id']}", json=_user("keep@example.org"), headers=auth
    )
    assert r.status_code == 200 and r.json()["active"] is False


async def test_an_owner_role_is_not_overwritten_by_scim(world: ScimWorld, auth) -> None:
    await add_member(world.owner_engine, world.workspace_id, "olga", Role.OWNER)
    made = (
        await world.client.post(f"{BASE}/Users", json=_user("olga@example.org"), headers=auth)
    ).json()
    r = await world.client.patch(
        f"{BASE}/Users/{made['id']}",
        json={
            "schemas": [PATCH],
            "Operations": [{"op": "replace", "path": "roles", "value": [{"value": "viewer"}]}],
        },
        headers=auth,
    )
    assert r.status_code == 200 and r.json()["roles"][0]["value"] == "owner"
    async with workspace_scope(world.app_factory, world.workspace_id) as s:
        stored = (
            await s.execute(select(ScimUser.role).where(ScimUser.user_name == "olga@example.org"))
        ).scalar_one()
    assert stored == "viewer"  # the creation default; the ignored change was not written


async def test_a_cached_owner_who_is_no_longer_one_cannot_mint_a_token(
    world: ScimWorld, licensed
) -> None:
    licensed()
    await add_member(world.owner_engine, world.workspace_id, "demoted", Role.EDITOR)
    # the (cached) actor still says owner; the membership row says editor
    r = await world.client.post(
        "/v1/scim/tokens", json={"name": "late"}, headers={"X-Actor": "demoted:owner"}
    )
    assert r.status_code == 403


async def test_an_identity_provider_can_never_make_an_owner(world: ScimWorld) -> None:
    from lightwake_domain.auth import Actor
    from lightwake_domain.errors import ForbiddenError
    from lightwake_domain.services import workspaces

    actor = Actor(world.workspace_id, "scim_x", Role.OWNER, via="scim")
    async with workspace_scope(world.app_factory, world.workspace_id) as s:
        with pytest.raises(ForbiddenError):
            await workspaces.invite(s, actor, "o@example.org", Role.OWNER)
        member = (await s.execute(select(Member).limit(1))).scalar_one()
        with pytest.raises(ForbiddenError):
            await workspaces.set_role(s, actor, member.id, Role.OWNER)
