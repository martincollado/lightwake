# SPDX-License-Identifier: AGPL-3.0-or-later
"""Extension registry (ADR-046). See docs/extension-points.md for the contract and how `ee/`
and `lightwake-cloud` register.

The base calls `get_extensions()`; the first call builds the Community set and then lets plugins
replace any of the seven points (and add API routes). Plugins are found in two ways, both calling
`register(extensions: Extensions) -> None`:

- the `lightwake.extensions` entry-point group (each entry point is that callable, or a module with
  a `register` function), for installed packages such as `lightwake_ee`;
- the `LIGHTWAKE_EXTENSIONS` environment variable: comma-separated importable module names, each
  with a module-level `register` function.

Loading is lazy (first `get_extensions()`). A plugin that fails to import or register raises there
on purpose: running with half of the edition you paid for is worse than a loud failure. A plugin that has no valid licence should call
nothing and leave Community in place.
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from importlib import import_module
from importlib.metadata import entry_points
import os
from typing import Any

from lightwake_domain.extensions.community import (
    CommunityAuthProviders,
    CommunityEdition,
    CommunityEntitlements,
    CommunityUsageMetering,
    NoSupportDesk,
    SingleWorkspaceProvisioning,
    StructlogAuditSink,
)
from lightwake_domain.extensions.protocols import (
    AuditRecord,
    AuditSink,
    AuthProviders,
    DeletionBlocker,
    Edition,
    Entitlements,
    SupportContext,
    SupportDesk,
    SupportMessage,
    SupportThread,
    SupportTicket,
    UsageMetering,
    WorkspaceProvisioning,
)

ENTRY_POINT_GROUP = "lightwake.extensions"
ENV_VAR = "LIGHTWAKE_EXTENSIONS"

__all__ = [
    "AuditRecord",
    "AuditSink",
    "AuthProviders",
    "DeletionBlocker",
    "Edition",
    "Entitlements",
    "Extensions",
    "SupportContext",
    "SupportDesk",
    "SupportMessage",
    "SupportThread",
    "SupportTicket",
    "UsageMetering",
    "WorkspaceProvisioning",
    "get_extensions",
    "reset_extensions",
]


def _community() -> Extensions:
    edition = CommunityEdition()
    return Extensions(
        edition=edition,
        entitlements=CommunityEntitlements(edition),
        auth_providers=CommunityAuthProviders(),
        audit=StructlogAuditSink(),
        provisioning=SingleWorkspaceProvisioning(edition),
    )


@dataclass
class Extensions:
    """The extension points. A plugin assigns the ones it replaces. Note that `entitlements` and
    `provisioning` of Community hold the Community `edition`: replacing `edition` alone does not
    change them, a plugin that changes the limits replaces `entitlements` too."""

    edition: Edition
    entitlements: Entitlements
    auth_providers: AuthProviders
    audit: AuditSink
    provisioning: WorkspaceProvisioning
    metering: UsageMetering = field(default_factory=CommunityUsageMetering)
    #: Support tickets (the base has the screens, the desk the storage and who answers).
    #: Community has none: the web shows its `CONTACT_EMAIL` instead.
    support: SupportDesk = field(default_factory=NoSupportDesk)
    #: HTTP routes a plugin adds to the API: each entry takes the API's `ApiContext`
    #: (`lightwake_api.extensions`) and returns a FastAPI `APIRouter`. Typed loosely on purpose: the
    #: domain package does not depend on FastAPI. Community adds none. A router must check its own
    #: entitlement per request (the registry is built lazily and licences can differ per workspace).
    api_routers: list[Callable[[Any], Any]] = field(default_factory=list)
    loaded: list[str] = field(default_factory=list)  # plugin names applied, for diagnostics


def _plugins() -> list[tuple[str, Callable[[Extensions], None]]]:
    found: list[tuple[str, Callable[[Extensions], None]]] = []
    for ep in sorted(entry_points(group=ENTRY_POINT_GROUP), key=lambda e: e.name):
        obj = ep.load()
        found.append((f"entry-point:{ep.name}", getattr(obj, "register", obj)))
    for name in (n.strip() for n in os.environ.get(ENV_VAR, "").split(",")):
        if name:
            found.append((f"module:{name}", import_module(name).register))
    return found


_current: Extensions | None = None


def get_extensions() -> Extensions:
    """The registry, built on first use. Not thread-safe to *mutate* after startup."""
    global _current
    if _current is None:
        ext = _community()
        for label, register in _plugins():
            register(ext)
            ext.loaded.append(label)
        _current = ext
    return _current


def reset_extensions() -> None:
    """Forgets the registry so the next `get_extensions()` rebuilds it (tests, hot reload)."""
    global _current
    _current = None
