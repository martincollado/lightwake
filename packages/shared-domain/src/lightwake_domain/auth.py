# SPDX-License-Identifier: AGPL-3.0-or-later
"""Who is acting, and what they may do. Every service receives an Actor (ADR-002)."""

from dataclasses import dataclass
from typing import Literal
import uuid

from lightwake_domain.enums import Role
from lightwake_domain.errors import ForbiddenError

_RANK = {Role.CLIENT: 0, Role.VIEWER: 1, Role.EDITOR: 2, Role.OWNER: 3}


def min_role(a: Role, b: Role) -> Role:
    """The lower of two roles: the effective role in a project is min(workspace, project)."""
    return a if _RANK[a] <= _RANK[b] else b


def rank(role: Role) -> int:
    return _RANK[role]


MAX_AGENT_CLIENT_CHARS = 40
MAX_AGENT_SESSION_CHARS = 24  # the MCP session id is a client header: kept short
MAX_AGENT_PEER_CHARS = 80  # "agent:" + a uuid + ":" + a session, with room
AgentKind = Literal["mcp", "assistant", "worker"]


def clean_label(value: str, limit: int = MAX_AGENT_CLIENT_CHARS) -> str:
    """A name a CLIENT chose for itself, made safe to show: no control characters, no angle
    brackets, trimmed. It is shown as text, never as HTML (ADR-052)."""
    kept = "".join(ch for ch in value if ch.isprintable() and ch not in "<>")
    return kept.strip()[:limit].strip()


@dataclass(frozen=True)
class AgentRef:
    """Which agent acts for the person (ADR-052): an MCP client, the assistant or the worker.

    `client` is the name the client declared («Claude»), `grant_id` or `token_id` says which
    credential it came in with, `session` is the MCP session when the client sent one."""

    kind: AgentKind
    client: str
    grant_id: str | None = None
    token_id: str | None = None
    session: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "client", clean_label(self.client) or "API")

    @property
    def peer_id(self) -> str:
        """The presence peer id: `agent:<grant or token>:<session or na>`. Two Claude of one person
        are two peers; one Claude does not duplicate between calls."""
        credential = self.grant_id or self.token_id or "api"
        return (
            f"agent:{credential}:{clean_label(self.session or '', MAX_AGENT_SESSION_CHARS) or 'na'}"
        )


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
    #: the agent acting for the person, when one does (ADR-052). None for people and everything else.
    agent: AgentRef | None = None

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
