# SPDX-License-Identifier: LicenseRef-Lightwake-Commercial
"""The SCIM 2.0 HTTP surface (RFC 7644) and the owner's token management.

Mounted under `/v1/scim/v2` (the public gateway forwards `/api/v1/...` to the API, so an IdP is
given `<origin>/api/v1/scim/v2`). Every SCIM call carries a per-workspace bearer token and is
refused with 404 unless the licence (or plan) grants the `scim` feature to that workspace. Errors
use the SCIM error schema and `application/scim+json`, not the API's problem+json.
"""

from collections.abc import Awaitable, Callable
from datetime import datetime
import os
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request, Response
from fastapi.routing import APIRoute
from pydantic import BaseModel
from starlette.responses import JSONResponse

from lightwake_domain.auth import Actor
from lightwake_domain.db import owner_scope, workspace_scope
from lightwake_domain.enums import Role
from lightwake_domain.errors import (
    ConflictError,
    DomainError,
    EntitlementDeniedError,
    ForbiddenError,
    NotFoundError,
    ValidationError,
)
from lightwake_domain.extensions import get_extensions
from lightwake_domain.persistence.models import ScimToken, ScimUser
from lightwake_domain.services import suspension
from lightwake_ee.license import FEATURE_SCIM
from lightwake_ee.scim import service, tokens
from lightwake_ee.scim.errors import ScimError
from lightwake_ee.scim.filters import parse_filter

MEDIA_TYPE = "application/scim+json"
USER_SCHEMA = "urn:ietf:params:scim:schemas:core:2.0:User"
LIST_SCHEMA = "urn:ietf:params:scim:api:messages:2.0:ListResponse"
PATCH_SCHEMA = "urn:ietf:params:scim:api:messages:2.0:PatchOp"
CONFIG_SCHEMA = "urn:ietf:params:scim:schemas:core:2.0:ServiceProviderConfig"
RESOURCE_TYPE_SCHEMA = "urn:ietf:params:scim:schemas:core:2.0:ResourceType"
SCHEMA_SCHEMA = "urn:ietf:params:scim:schemas:core:2.0:Schema"
ENV_BASE_URL = "LIGHTWAKE_SCIM_BASE_URL"
SCIM_PATH = "/v1/scim/v2"

_STATUS = {
    NotFoundError: 404,
    ForbiddenError: 403,
    EntitlementDeniedError: 402,
    ConflictError: 409,
    ValidationError: 400,
}


class _ScimRoute(APIRoute):
    """Turns every failure of a SCIM route (our own, the domain's, FastAPI's) into the SCIM error
    body, since the app-level handlers speak problem+json."""

    def get_route_handler(self) -> Callable[[Request], Awaitable[Response]]:  # ty: ignore[incompatible-method-override]
        original = super().get_route_handler()

        async def handler(request: Request) -> Response:
            try:
                return await original(request)
            except ScimError as exc:
                return _error(exc)
            except DomainError as exc:
                status = next((v for k, v in _STATUS.items() if isinstance(exc, k)), 400)
                return _error(ScimError(status, str(exc)))
            except Exception as exc:
                # request validation (bad query value) and HTTP errors raised by FastAPI itself
                status = getattr(exc, "status_code", None)
                if isinstance(status, int):
                    return _error(ScimError(status, str(getattr(exc, "detail", exc))))
                if type(exc).__name__ == "RequestValidationError":
                    return _error(ScimError(400, "invalid request", "invalidValue"))
                raise

        return handler


def _error(exc: ScimError) -> JSONResponse:
    return JSONResponse(
        exc.body(), status_code=exc.status, media_type=MEDIA_TYPE, headers=exc.headers
    )


def _scim(content: Any, status: int = 200, headers: dict[str, str] | None = None) -> JSONResponse:
    return JSONResponse(content, status_code=status, media_type=MEDIA_TYPE, headers=headers)


def _iso(value: datetime) -> str:
    return value.isoformat()


def _base(request: Request, public_origin: Callable[[Request], str]) -> str:
    override = os.environ.get(ENV_BASE_URL)
    if override:
        return override.rstrip("/")
    return f"{public_origin(request).rstrip('/')}/api{SCIM_PATH}"


def _resource(row: ScimUser, role: Role, base: str) -> dict[str, Any]:
    full = " ".join(p for p in (row.given_name, row.family_name) if p)
    out: dict[str, Any] = {
        "schemas": [USER_SCHEMA],
        "id": str(row.id),
        "userName": row.user_name,
        "name": {
            k: v
            for k, v in {
                "givenName": row.given_name,
                "familyName": row.family_name,
                "formatted": full or None,
            }.items()
            if v
        },
        "emails": [{"value": row.user_name, "type": "work", "primary": True}],
        "active": row.active,
        "roles": [{"value": role.value, "primary": True}],
        "meta": {
            "resourceType": "User",
            "created": _iso(row.created_at),
            "lastModified": _iso(row.updated_at),
            "location": f"{base}/Users/{row.id}",
        },
    }
    if row.external_id:
        out["externalId"] = row.external_id
    if row.display_name:
        out["displayName"] = row.display_name
    return out


# ── PATCH / PUT flattening ───────────────────────────────────────────────────


def _bool(value: object) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str) and value.strip().lower() in ("true", "false"):
        return value.strip().lower() == "true"
    raise ScimError(400, "active must be true or false", "invalidValue")


class _Change:
    """What a PUT or PATCH asks for, once the IdP-specific spellings are normalised."""

    def __init__(self) -> None:
        self.values: dict[str, Any] = {}
        self.active: bool | None = None
        self.role: Role | None = None

    def set(self, path: str, value: object) -> None:
        key = path.strip()
        low = key.lower()
        if low == "active":
            self.active = _bool(value)
        elif low == "username":
            self.values["userName"] = value
        elif low == "externalid":
            self.values["externalId"] = value
        elif low == "displayname":
            self.values["displayName"] = value
        elif low == "name":
            if value is None:
                self.values["name.givenName"] = self.values["name.familyName"] = None
            elif isinstance(value, dict):
                for k, v in value.items():
                    self.set(f"name.{k}", v)
        elif low == "name.givenname":
            self.values["name.givenName"] = value
        elif low == "name.familyname":
            self.values["name.familyName"] = value
        elif low.startswith("roles"):
            self.role = self._role(value)
        # anything else (emails, phoneNumbers, title, enterprise extension...) is accepted and
        # ignored: IdPs send them on every sync and none maps onto a workspace member

    @staticmethod
    def _role(value: object) -> Role | None:
        if value is None:
            return None
        items = value if isinstance(value, list) else [value]
        if not items:
            return None
        first = items[0]
        first = first.get("value") if isinstance(first, dict) else first
        try:
            return tokens.parse_role(first)
        except ValidationError as exc:
            raise ScimError(400, str(exc), "invalidValue") from exc


def _from_patch(body: dict[str, Any]) -> _Change:
    if PATCH_SCHEMA not in (body.get("schemas") or []):
        raise ScimError(400, "not a PatchOp request", "invalidSyntax")
    operations = body.get("Operations")
    if not isinstance(operations, list) or not operations:
        raise ScimError(400, "Operations must be a non-empty list", "invalidSyntax")
    change = _Change()
    for op in operations:
        if not isinstance(op, dict):
            raise ScimError(400, "an operation must be an object", "invalidSyntax")
        name = str(op.get("op", "")).strip().lower()  # Entra sends "Replace", Okta "replace"
        if name not in ("add", "replace", "remove"):
            raise ScimError(400, f"unknown operation {op.get('op')!r}", "invalidSyntax")
        path, value = op.get("path"), op.get("value")
        if name == "remove":
            if not path:
                raise ScimError(400, "remove needs a path", "noTarget")
            if str(path).strip().lower() == "active":
                raise ScimError(400, "active cannot be removed", "mutability")
            change.set(str(path), None)
        elif path:
            change.set(str(path), value)
        elif isinstance(value, dict):
            for k, v in value.items():
                change.set(k, v)
        else:
            raise ScimError(
                400, "an operation without a path needs an object value", "invalidValue"
            )
    return change


def _from_put(body: dict[str, Any]) -> _Change:
    """A PUT replaces the resource: attributes it leaves out are cleared (role excepted)."""
    change = _Change()
    for key in ("userName", "externalId", "displayName", "name.givenName", "name.familyName"):
        change.values[key] = None
    for key in ("userName", "externalId", "displayName", "name", "roles"):
        if key in body:
            change.set(key, body[key])
    change.active = _bool(body["active"]) if "active" in body else None  # absent: keep it
    if change.values.get("userName") is None:
        raise ScimError(400, "userName is required", "invalidValue")
    return change


async def _json(request: Request) -> dict[str, Any]:
    try:
        body = await request.json()
    except ValueError:
        raise ScimError(400, "the body is not valid JSON", "invalidSyntax") from None
    if not isinstance(body, dict):
        raise ScimError(400, "the body must be a JSON object", "invalidSyntax")
    return body


# ── Router ───────────────────────────────────────────────────────────────────


def build_router(ctx: Any) -> APIRouter:
    """`ctx` is the API's `ApiContext` (see `lightwake_api.extensions`)."""
    router = APIRouter()
    scim = APIRouter(prefix=SCIM_PATH, route_class=_ScimRoute, tags=["scim"])

    async def authenticate(request: Request) -> ScimToken:
        header = request.headers.get("authorization", "")
        scheme, _, credential = header.partition(" ")
        unauthorized = ScimError(
            401, "a valid SCIM bearer token is required", headers={"WWW-Authenticate": "Bearer"}
        )
        if scheme.lower() != "bearer" or not credential:
            raise unauthorized
        async with owner_scope(ctx.owner_factory(request)) as session:
            token = await tokens.verify(session, credential.strip())
            suspended = token is not None and await suspension.workspace_suspended(
                session, token.workspace_id
            )
        if token is None:
            raise unauthorized
        if suspended:  # ADR-054: the identity provider cannot provision into a suspended space
            raise ScimError(403, "this workspace is suspended")
        if not await get_extensions().entitlements.allows(token.workspace_id, FEATURE_SCIM):
            raise ScimError(404, "SCIM is not available for this workspace")
        return token

    authed = Annotated[ScimToken, Depends(authenticate)]

    def scope(request: Request, token: ScimToken):
        return workspace_scope(ctx.app_factory(request), token.workspace_id)

    def base_of(request: Request) -> str:
        return _base(request, ctx.public_origin)

    @scim.get("/ServiceProviderConfig")
    async def service_provider_config(request: Request, token: authed) -> JSONResponse:
        return _scim(
            {
                "schemas": [CONFIG_SCHEMA],
                "documentationUri": "https://github.com/martincollado/lightwake/blob/develop/ee/README.md",
                "patch": {"supported": True},
                "bulk": {"supported": False, "maxOperations": 0, "maxPayloadSize": 0},
                "filter": {"supported": True, "maxResults": service.MAX_PAGE},
                "changePassword": {"supported": False},
                "sort": {"supported": False},
                "etag": {"supported": False},
                "authenticationSchemes": [
                    {
                        "type": "oauthbearertoken",
                        "name": "Bearer token",
                        "description": "A per-workspace SCIM token created by a workspace owner",
                        "primary": True,
                    }
                ],
                "meta": {
                    "resourceType": "ServiceProviderConfig",
                    "location": f"{base_of(request)}/ServiceProviderConfig",
                },
            }
        )

    @scim.get("/ResourceTypes")
    async def resource_types(request: Request, token: authed) -> JSONResponse:
        return _scim(_list([_resource_type(base_of(request))]))

    @scim.get("/ResourceTypes/User")
    async def resource_type(request: Request, token: authed) -> JSONResponse:
        return _scim(_resource_type(base_of(request)))

    @scim.get("/Schemas")
    async def schemas(request: Request, token: authed) -> JSONResponse:
        return _scim(_list([_user_schema(base_of(request))]))

    @scim.get("/Schemas/{schema_id}")
    async def schema(schema_id: str, request: Request, token: authed) -> JSONResponse:
        if schema_id != USER_SCHEMA:
            raise ScimError(404, "schema not found")
        return _scim(_user_schema(base_of(request)))

    @scim.get("/Users")
    async def list_users(
        request: Request,
        token: authed,
        filter: str | None = None,
        startIndex: int = 1,  # noqa: N803
        count: int = service.MAX_PAGE,
    ) -> JSONResponse:
        flt = parse_filter(filter) if filter else None
        async with scope(request, token) as session:
            rows, total = await service.list_users(
                session, token.workspace_id, flt, max(startIndex, 1), max(count, 0)
            )
            resources = [
                _resource(
                    r, await service.access_state(session, token.workspace_id, r), base_of(request)
                )
                for r in rows
            ]
        return _scim(
            {
                "schemas": [LIST_SCHEMA],
                "totalResults": total,
                "startIndex": max(startIndex, 1),
                "itemsPerPage": len(resources),
                "Resources": resources,
            }
        )

    @scim.get("/Users/{scim_id}")
    async def get_user(scim_id: str, request: Request, token: authed) -> JSONResponse:
        async with scope(request, token) as session:
            row = await service.get(session, token.workspace_id, scim_id)
            role = await service.access_state(session, token.workspace_id, row)
            return _scim(_resource(row, role, base_of(request)))

    @scim.post("/Users")
    async def create_user(request: Request, token: authed) -> JSONResponse:
        body = await _json(request)
        async with scope(request, token) as session:
            row = await service.create(session, token, body)
            role = await service.access_state(session, token.workspace_id, row)
            out = _resource(row, role, base_of(request))
        return _scim(out, 201, {"Location": out["meta"]["location"]})

    async def _change(
        request: Request, token: ScimToken, scim_id: str, change: _Change
    ) -> JSONResponse:
        async with scope(request, token) as session:
            row = await service.get(session, token.workspace_id, scim_id)
            await service.update(
                session, token, row, values=change.values, active=change.active, role=change.role
            )
            await session.flush()
            role = await service.access_state(session, token.workspace_id, row)
            return _scim(_resource(row, role, base_of(request)))

    @scim.put("/Users/{scim_id}")
    async def replace_user(scim_id: str, request: Request, token: authed) -> JSONResponse:
        return await _change(request, token, scim_id, _from_put(await _json(request)))

    @scim.patch("/Users/{scim_id}")
    async def patch_user(scim_id: str, request: Request, token: authed) -> JSONResponse:
        return await _change(request, token, scim_id, _from_patch(await _json(request)))

    @scim.delete("/Users/{scim_id}", status_code=204)
    async def delete_user(scim_id: str, request: Request, token: authed) -> Response:
        async with scope(request, token) as session:
            row = await service.get(session, token.workspace_id, scim_id)
            await service.delete_user(session, token, row)
        return Response(status_code=204)

    router.include_router(scim)
    router.include_router(_token_router(ctx))
    return router


def _list(resources: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "schemas": [LIST_SCHEMA],
        "totalResults": len(resources),
        "startIndex": 1,
        "itemsPerPage": len(resources),
        "Resources": resources,
    }


def _resource_type(base: str) -> dict[str, Any]:
    return {
        "schemas": [RESOURCE_TYPE_SCHEMA],
        "id": "User",
        "name": "User",
        "endpoint": "/Users",
        "description": "A person in the workspace",
        "schema": USER_SCHEMA,
        "meta": {"resourceType": "ResourceType", "location": f"{base}/ResourceTypes/User"},
    }


def _attribute(name: str, **extra: Any) -> dict[str, Any]:
    return {
        "name": name,
        "type": "string",
        "multiValued": False,
        "required": False,
        "caseExact": False,
        "mutability": "readWrite",
        "returned": "default",
        "uniqueness": "none",
        **extra,
    }


def _user_schema(base: str) -> dict[str, Any]:
    return {
        "schemas": [SCHEMA_SCHEMA],
        "id": USER_SCHEMA,
        "name": "User",
        "description": "A person in the workspace (the subset Lightwake maps)",
        "attributes": [
            _attribute("userName", required=True, mutability="immutable", uniqueness="server"),
            _attribute("externalId", caseExact=True),
            _attribute("displayName"),
            _attribute(
                "name",
                type="complex",
                subAttributes=[_attribute("givenName"), _attribute("familyName")],
            ),
            _attribute("active", type="boolean"),
            _attribute("emails", type="complex", multiValued=True, mutability="readOnly"),
            _attribute(
                "roles",
                type="complex",
                multiValued=True,
                description="editor, viewer or client; owner is never assigned by SCIM",
            ),
        ],
        "meta": {"resourceType": "Schema", "location": f"{base}/Schemas/{USER_SCHEMA}"},
    }


# ── Token management (an owner, signed in) ───────────────────────────────────


class TokenIn(BaseModel):
    name: str
    default_role: str = "viewer"


def _token_router(ctx: Any) -> APIRouter:
    router = APIRouter(prefix="/v1/scim/tokens", tags=["scim"])
    current = Annotated[Actor, Depends(ctx.current_actor)]
    session_dep = Annotated[Any, Depends(ctx.db)]

    async def gate(actor: Actor) -> None:
        if not await get_extensions().entitlements.allows(actor.workspace_id, FEATURE_SCIM):
            raise EntitlementDeniedError(
                "SCIM is not part of this edition or plan", code="feature_unavailable"
            )

    def out(row: ScimToken, token: str | None = None) -> dict[str, Any]:
        data: dict[str, Any] = {
            "id": str(row.id),
            "name": row.name,
            "prefix": row.prefix,
            "default_role": row.default_role,
            "created_at": row.created_at.isoformat(),
            "last_used_at": row.last_used_at.isoformat() if row.last_used_at else None,
        }
        if token is not None:
            data["token"] = token  # shown once
        return data

    @router.post("", status_code=201)
    async def create(data: TokenIn, actor: current, db: session_dep) -> dict[str, Any]:
        await gate(actor)
        row, token = await tokens.create(db, actor, data.name, data.default_role)
        return out(row, token)

    @router.get("")
    async def list_all(actor: current, db: session_dep) -> list[dict[str, Any]]:
        await gate(actor)
        return [out(r) for r in await tokens.list_tokens(db, actor)]

    @router.delete("/{token_id}", status_code=204)
    async def revoke(token_id: str, actor: current, db: session_dep) -> None:
        await gate(actor)
        import uuid

        try:
            key = uuid.UUID(token_id)
        except ValueError:
            raise NotFoundError("token not found") from None
        await tokens.revoke(db, actor, key)

    return router
