# SPDX-License-Identifier: AGPL-3.0-or-later
"""Who is acting, and what they may do. Every service receives an Actor (ADR-002)."""

from dataclasses import dataclass
import uuid

from lightwake_domain.enums import Role
from lightwake_domain.errors import ForbiddenError

_RANK = {Role.CLIENT: 0, Role.VIEWER: 1, Role.EDITOR: 2, Role.OWNER: 3}


def min_role(a: Role, b: Role) -> Role:
    """The lower of two roles: the effective role in a project is min(workspace, project)."""
    return a if _RANK[a] <= _RANK[b] else b


def rank(role: Role) -> int:
    return _RANK[role]


@dataclass(frozen=True)
class Actor:
    workspace_id: uuid.UUID
    user_id: str
    role: Role
    via: str = "web"  # web, mcp, worker, system
    #: the person is the workspace owner. `role` can be lowered for one call (an MCP token without
    #: the admin scope acts as an editor or a viewer) but who they are does not change, and the
    #: owner sees every project (ADR-038). Defaults to `role == OWNER` when not given.
    owner: bool | None = None

    def __post_init__(self) -> None:
        if self.owner is None:
            object.__setattr__(self, "owner", self.role == Role.OWNER)

    def can(self, needed: Role) -> bool:
        return _RANK[self.role] >= _RANK[needed]

    def require(self, needed: Role) -> None:
        if not self.can(needed):
            raise ForbiddenError(f"role {self.role} cannot do what needs {needed}")

    def read(self) -> None:
        self.require(Role.VIEWER)

    def write(self) -> None:
        self.require(Role.EDITOR)

    def admin(self) -> None:
        self.require(Role.OWNER)


def system_actor(workspace_id: uuid.UUID) -> Actor:
    """For the worker and maintenance scripts, never for a request."""
    return Actor(workspace_id=workspace_id, user_id="system", role=Role.OWNER, via="system")
