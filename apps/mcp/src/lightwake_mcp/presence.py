# SPDX-License-Identifier: AGPL-3.0-or-later
"""Agent presence for the MCP (ADR-052): a `working` beacon before each project tool and an `idle`
one after it, so the people looking at the project see what the agent is doing.

Only tools scoped to ONE project (they take a `project` argument) emit; the rest skip. The label is
made here from the tool name, counts and short shot codes: never the arguments or model text.
Anything going wrong in this module is logged and ignored: it must never fail a tool.
"""

from collections.abc import Callable
from dataclasses import dataclass, replace
import re
from typing import Any
import uuid

from fastmcp.server.dependencies import get_http_request
from fastmcp.server.middleware import Middleware, MiddlewareContext
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
import structlog

from lightwake_domain.agent_presence import MAX_TARGETS, BeaconPublisher, build_beacon
from lightwake_domain.auth import Actor
from lightwake_domain.db import workspace_scope
from lightwake_domain.errors import DomainError
from lightwake_domain.persistence.models import AuthUser, Member, Project
from lightwake_domain.services.common import get_project, get_shot_by_code

log = structlog.get_logger(__name__)

# What the people see: a catalogue by key, Spanish and English (ADR-021, like the consent pages).
# The beacon carries the Spanish phrase (the app's default language). Counts and codes are filled
# in by `describe`; nothing else ever goes in.
DEFAULT_LOCALE = "es"
LABELS: dict[str, dict[str, str]] = {
    "es": {
        "read_project": "Leyendo el proyecto",
        "read_shot": "Leyendo el plano {code}",
        "read_script": "Leyendo el guion",
        "work_project": "Trabajando en el proyecto",
        "write_shot": "Escribiendo la ficha de {code}",
        "write_shots": "Escribiendo {n} planos",
        "write_shots.one": "Escribiendo 1 plano",
        "move_shots": "Moviendo {n} planos",
        "move_shots.one": "Moviendo 1 plano",
        "write_script": "Escribiendo el guion",
        "reality": "Revisando la realidad de {code}",
        "canvas_place": "Colocando {n} nodos en el lienzo",
        "canvas_place.one": "Colocando 1 nodo en el lienzo",
        "canvas_move": "Moviendo {n} nodos",
        "canvas_move.one": "Moviendo 1 nodo",
        "canvas_remove": "Quitando {n} nodos del lienzo",
        "canvas_remove.one": "Quitando 1 nodo del lienzo",
        "canvas_layout": "Ordenando el lienzo",
        "canvas_tag": "Etiquetando {n} nodos",
        "canvas_tag.one": "Etiquetando 1 nodo",
    },
    "en": {
        "read_project": "Reading the project",
        "read_shot": "Reading shot {code}",
        "read_script": "Reading the script",
        "work_project": "Working on the project",
        "write_shot": "Writing the sheet of {code}",
        "write_shots": "Writing {n} shots",
        "write_shots.one": "Writing 1 shot",
        "move_shots": "Moving {n} shots",
        "move_shots.one": "Moving 1 shot",
        "write_script": "Writing the script",
        "reality": "Checking the reality of {code}",
        "canvas_place": "Placing {n} nodes on the canvas",
        "canvas_place.one": "Placing 1 node on the canvas",
        "canvas_move": "Moving {n} nodes",
        "canvas_move.one": "Moving 1 node",
        "canvas_remove": "Removing {n} nodes from the canvas",
        "canvas_remove.one": "Removing 1 node from the canvas",
        "canvas_layout": "Laying out the canvas",
        "canvas_tag": "Tagging {n} nodes",
        "canvas_tag.one": "Tagging 1 node",
    },
}

# a shot code ("1.1"), a voice code ("V5"): short and plain, so model text never rides along
_CODE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.\-_]{0,15}$")

_UUID = re.compile(r"^[0-9a-fA-F-]{36}$")

Described = tuple[str, list[str]]


def _text(key: str, locale: str = DEFAULT_LOCALE, **values: object) -> str:
    catalogue = LABELS[locale]
    template = catalogue.get(f"{key}.one") if values.get("n") == 1 else None
    return (template or catalogue[key]).format(**values)


def _items(args: dict[str, Any], key: str) -> list[Any]:
    value = args.get(key)
    return value if isinstance(value, list) else []


def _code(value: object) -> str | None:
    return value if isinstance(value, str) and _CODE.match(value) else None


def _field(items: list[Any], name: str) -> list[str]:
    out = []
    for item in items:
        value = item.get(name) if isinstance(item, dict) else getattr(item, name, None)
        if isinstance(value, uuid.UUID):
            value = str(value)
        if isinstance(value, str) and (_code(value) or _UUID.match(value)):
            out.append(value)
    return out


def _upsert_shots(args: dict[str, Any]) -> Described:
    shots = _items(args, "shots")
    codes = _field(shots, "code")
    if len(shots) == 1 and codes:
        return _text("write_shot", code=codes[0]), codes
    return _text("write_shots", n=len(shots)), codes


def _move_shots(args: dict[str, Any]) -> Described:
    order = [c for c in _items(args, "order") if _code(c)]
    return _text("move_shots", n=len(order)), order


def _shot_code(key: str) -> Callable[[dict[str, Any]], Described]:
    def run(args: dict[str, Any]) -> Described:
        code = _code(args.get("code"))
        return (_text(key, code=code), [code]) if code else (_text("work_project"), [])

    return run


def _plain(key: str) -> Callable[[dict[str, Any]], Described]:
    return lambda _args: (_text(key), [])


def _node_ids(key: str, name: str, *, field: str | None) -> Callable[[dict[str, Any]], Described]:
    def run(args: dict[str, Any]) -> Described:
        items = _items(args, name)
        raw = _field(items, field) if field else [str(i) for i in items]
        return _text(key, n=len(items)), [i for i in raw if _UUID.match(i)]

    return run


TOOLS: dict[str, Callable[[dict[str, Any]], Described]] = {
    "view_project": _plain("read_project"),
    "view_shot": _shot_code("read_shot"),
    "view_audio": _plain("read_script"),
    "studio_view": _plain("read_script"),
    "upsert_shots": _upsert_shots,
    "move_shots": _move_shots,
    "upsert_voice_blocks": _plain("write_script"),
    "set_voice_direction": _plain("write_script"),
    "set_reality": _shot_code("reality"),
    "place_on_canvas": _node_ids("canvas_place", "nodes", field="id"),
    "move_canvas_nodes": _node_ids("canvas_move", "moves", field="id"),
    "remove_canvas_nodes": _node_ids("canvas_remove", "node_ids", field=None),
    "layout_canvas": _plain("canvas_layout"),
    "tag_canvas_nodes": _node_ids("canvas_tag", "node_ids", field=None),
}
_READ_PREFIXES = ("view_", "list_", "get_")


def describe(tool: str, args: dict[str, Any] | None) -> Described:
    """The label and the targets for one tool call. Unknown tools get a generic label."""
    args = args or {}
    try:
        known = TOOLS.get(tool)
        if known is not None:
            label, targets = known(args)
            return label, targets[:MAX_TARGETS]
    except Exception:  # odd arguments: fall back to the generic phrase
        log.debug("agent_presence.describe_failed", tool=tool, exc_info=True)
    return _text("read_project" if tool.startswith(_READ_PREFIXES) else "work_project"), []


def request_actor() -> Actor | None:
    """The authenticated actor of this request, with the MCP session id on its agent (so its
    events and its beacons name the same peer). None when there is no authenticated request."""
    try:
        request = get_http_request()
        actor = request.state.actor
    except Exception:
        return None
    if not isinstance(actor, Actor):
        return None
    session = request.headers.get("mcp-session-id")
    if actor.agent is not None and session and actor.agent.session is None:
        return replace(actor, agent=replace(actor.agent, session=session))
    return actor


@dataclass(frozen=True)
class Scene:
    """What a beacon pair needs, found once per tool call."""

    actor: Actor
    project_id: uuid.UUID
    member_id: str | None
    person_name: str


class AgentPresence(Middleware):
    """Brackets every project-scoped tool call with a `working` and an `idle` beacon."""

    def __init__(
        self,
        app_factory: async_sessionmaker[AsyncSession],
        publisher: BeaconPublisher,
        inst: str | None = None,
    ) -> None:
        self.app_factory = app_factory
        self.publisher = publisher
        self.inst = inst or uuid.uuid4().hex

    async def on_call_tool(self, context: MiddlewareContext, call_next: Any) -> Any:
        tool = context.message.name
        args = context.message.arguments or {}
        scene: Scene | None = None
        label, targets = "", []
        try:
            scene = await self._scene(args)
            label, targets = describe(tool, args)
        except Exception:
            log.warning("agent_presence.prepare_failed", tool=tool, exc_info=True)
        if scene is not None:
            await self._beacon(scene, "working", tool, label, await self._rows(scene, targets))
        try:
            return await call_next(context)
        finally:
            if scene is not None:  # again: a shot the tool just created has a row id now
                await self._beacon(scene, "idle", tool, label, await self._rows(scene, targets))

    async def _rows(self, scene: Scene, targets: list[str]) -> list[str]:
        """Targets as ROW ids (what the room's events and selections use): shot codes become the
        shot's id; uuids pass; what cannot be found is dropped."""
        try:
            if all(_UUID.match(t) for t in targets):
                return targets
            out: list[str] = []
            async with workspace_scope(self.app_factory, scene.actor.workspace_id) as session:
                project = await session.get(Project, scene.project_id)
                for target in targets:
                    if _UUID.match(target):
                        out.append(target)
                    elif project is not None:
                        try:
                            out.append(str((await get_shot_by_code(session, project, target)).id))
                        except DomainError:
                            continue
            return out
        except Exception:
            log.warning("agent_presence.targets_failed", exc_info=True)
            return []

    async def _beacon(
        self, scene: Scene, status: str, tool: str, label: str, targets: list[str]
    ) -> None:
        agent = scene.actor.agent
        if agent is None:
            return
        try:
            raw = build_beacon(
                inst=self.inst,
                workspace_id=scene.actor.workspace_id,
                project_id=scene.project_id,
                agent=agent,
                user_id=scene.actor.user_id,
                member_id=scene.member_id,
                person_name=scene.person_name,
                op="state",
                status=status,
                tool=tool,
                label=label,
                targets=targets,
            )
            await self.publisher.publish(raw)
        except Exception:
            log.warning("agent_presence.beacon_failed", tool=tool, exc_info=True)

    async def _scene(self, args: dict[str, Any]) -> Scene | None:
        ref = args.get("project")
        actor = request_actor()
        if not isinstance(ref, str) or not ref or actor is None or actor.agent is None:
            return None  # not scoped to one project, or nobody to name
        async with workspace_scope(self.app_factory, actor.workspace_id) as session:
            project = await get_project(
                session, actor, ref
            )  # access rules apply: no project, no beacon
            member = (
                await session.execute(
                    select(Member.id, Member.name, Member.email).where(
                        Member.workspace_id == actor.workspace_id, Member.user_id == actor.user_id
                    )
                )
            ).one_or_none()
            user_name = (
                await session.execute(select(AuthUser.name).where(AuthUser.id == actor.user_id))
            ).scalar_one_or_none()
        name = user_name or (member.name if member else None)
        if not name and member:
            name = member.email.split("@")[0]
        return Scene(
            actor=actor,
            project_id=project.id,
            member_id=str(member.id) if member else None,
            person_name=name or actor.agent.client,
        )
