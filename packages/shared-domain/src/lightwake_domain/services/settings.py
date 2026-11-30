# SPDX-License-Identifier: AGPL-3.0-or-later
"""Workspace settings (E20): a typed view over `workspace.settings` (JSONB).

Each section is one key of that dict and is written alone, under a row lock, so the keys other
modules own (`monthly_cap_usd`, `allowed_domains`, `domain_role`...) are never touched. Reading
is lenient (a missing or malformed section reads as its defaults); writing is strict. Only the
owner writes. The monthly spend cap keeps its own service (`spend.set_cap`).

| section    | key in `workspace.settings` | read by                            |
|------------|-----------------------------|------------------------------------|
| checklists | `checklist_templates`       | new projects, "apply template"     |
| sun        | `sun_thresholds`            | `sun.solar_day` (API, MCP, guide)  |
| tides      | `tide_source`               | tide lookups (none: "check it")    |
| assistant  | `assistant_daily_caps`      | the assistant (cap per specialist) |
| assistant_enabled | `assistant_enabled`  | the assistant's off switch         |
| assistant_price   | `assistant_price_per_mtok` | the assistant's cost per call |
| weather    | `weather_thresholds`        | the weather lane                   |
| spend_policy | `spend_policy`            | who may approve spend (ADR-038 §2) |
"""

from collections.abc import Mapping
from dataclasses import fields
import math
from typing import Any, Literal
import uuid

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)
from pydantic import (
    ValidationError as PydanticValidationError,
)
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_domain import sun, weather
from lightwake_domain.auth import Actor
from lightwake_domain.enums import ChecklistKind, Role
from lightwake_domain.errors import NotFoundError, ValidationError
from lightwake_domain.persistence.models import ChecklistItem, Workspace
from lightwake_domain.services import projects as project_svc
from lightwake_domain.services.common import audit, get_project, quiet_audit

SPECIALISTS = ("writer", "director", "location_scout", "art_director", "sound_editor", "first_ad")
"""The assistant specialists, one per stage (ADR-025)."""

CAPS_DEFAULT_KEY = "default"
MAX_ITEMS = 100
MAX_TEXT = 300
MAX_CAP = 100_000


class _Section(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ChecklistTemplates(_Section):
    """Lines every new project starts with, per list. Empty by default: the owner writes them."""

    before_leaving: list[str] = Field(default_factory=list, max_length=MAX_ITEMS)
    sounds: list[str] = Field(default_factory=list, max_length=MAX_ITEMS)
    permits: list[str] = Field(default_factory=list, max_length=MAX_ITEMS)

    @field_validator("before_leaving", "sounds", "permits")
    @classmethod
    def _clean(cls, lines: list[str]) -> list[str]:
        out: list[str] = []
        for line in lines:
            text = line.strip()
            if not text:
                continue
            if len(text) > MAX_TEXT:
                raise ValueError(f"a line is longer than {MAX_TEXT} characters")
            if text not in out:
                out.append(text)
        return out


class SunSettings(_Section):
    """Elevation limits in degrees (same meaning and defaults as `sun.Thresholds`).

    Below `night` is night; `night`..`blue` is blue hour; `blue`..`golden` is golden hour;
    `golden`..`low` is raking light; above, day. They must increase in that order.
    """

    night: float = -6.0
    blue: float = -4.0
    golden: float = 6.0
    low: float = 10.0

    @model_validator(mode="after")
    def _ordered(self) -> SunSettings:
        values = [self.night, self.blue, self.golden, self.low]
        if any(not -30 <= v <= 60 for v in values):
            raise ValueError("elevations must be between -30 and 60 degrees")
        if not self.night < self.blue < self.golden < self.low:
            raise ValueError("elevations must increase: night < blue < golden < low")
        return self

    def thresholds(self) -> sun.Thresholds:
        return sun.Thresholds(night=self.night, blue=self.blue, golden=self.golden, low=self.low)


class TideSettings(_Section):
    """Which tide source this workspace uses (ADR-037). `None` (the default) is the instance's
    source, the IHM tide tables, which only speaks when the instance turns `TIDES_NETWORK_ENABLED`
    on or has the figures cached. `ihm` names it explicitly. Any other provider is one this version
    does not have, so the app says "check it" and never shows a figure."""

    provider: str | None = Field(default=None, pattern=r"^[a-z][a-z0-9_-]{0,31}$")


class AssistantCaps(_Section):
    """Daily cap per specialist (uses per day, 0 blocks). A missing key means the assistant's
    own default; `default` applies to every specialist without a key of its own. Stored as the
    bare dict under `assistant_daily_caps`."""

    caps: dict[str, int] = Field(default_factory=dict)

    @field_validator("caps")
    @classmethod
    def _keys(cls, caps: dict[str, int]) -> dict[str, int]:
        allowed = {*SPECIALISTS, CAPS_DEFAULT_KEY}
        unknown = sorted(set(caps) - allowed)
        if unknown:
            raise ValueError(f"unknown specialist: {', '.join(unknown)}")
        if any(not 0 <= v <= MAX_CAP for v in caps.values()):
            raise ValueError(f"a cap must be between 0 and {MAX_CAP}")
        return caps


class AssistantSwitch(_Section):
    """The assistant's off switch. On by default; off refuses every message (`assistant_off`)
    and the badge reads `apagado`. Stored as the bare boolean under `assistant_enabled`."""

    enabled: bool = True


MAX_PRICE_USD_PER_MTOK = 10_000


class AssistantPrice(_Section):
    """USD per million tokens, `[input, output]`, of the model the assistant uses. No built-in
    prices (they change and are not verified here). Without them a paid model is refused
    (`assistant_unpriced`) because its spend would be invisible. Stored as the bare pair under
    `assistant_price_per_mtok`; `None` clears it."""

    price_per_mtok: list[float] | None = None

    @field_validator("price_per_mtok")
    @classmethod
    def _pair(cls, pair: list[float] | None) -> list[float] | None:
        if pair is None:
            return None
        if len(pair) != 2:
            raise ValueError("expected [input, output], two prices")
        if any(not 0 <= v <= MAX_PRICE_USD_PER_MTOK for v in pair):
            raise ValueError(f"a price must be between 0 and {MAX_PRICE_USD_PER_MTOK}")
        return pair


class WeatherSettings(_Section):
    """Overrides of the weather limits (`weather.Thresholds`), stored bare under
    `weather_thresholds`. Only keys of `Thresholds` with a finite number are accepted."""

    thresholds: dict[str, float] = Field(default_factory=dict)

    @field_validator("thresholds")
    @classmethod
    def _known(cls, value: dict[str, float]) -> dict[str, float]:
        known = {f.name for f in fields(weather.Thresholds)}
        unknown = sorted(set(value) - known)
        if unknown:
            raise ValueError(f"unknown threshold: {', '.join(unknown)}")
        for key, number in value.items():
            if not math.isfinite(number) or number < (-50 if key.startswith("temp_") else 0):
                raise ValueError(f"{key} must be a finite number, not below its minimum")
        return value


SPEND_POLICIES = ("owner_only", "per_user_cap", "open")


class SpendPolicy(_Section):
    """Who may commit spend (ADR-038 §2): approving a generation and talking to the assistant.

    `policy` unset means automatic: `owner_only` when the workspace has more than one member,
    `open` when it has one (nothing changes for a solo workspace). `per_user_cap` lets everyone
    spend up to `per_user_daily_usd` a day (generations approved plus assistant cost, UTC day) and
    `assistant_per_user_daily` messages a day, whichever is set. The owner is never limited."""

    policy: Literal["owner_only", "per_user_cap", "open"] | None = None
    per_user_daily_usd: float | None = Field(default=None, ge=0, le=MAX_CAP)
    assistant_per_user_daily: int | None = Field(default=None, ge=0, le=MAX_CAP)

    @model_validator(mode="after")
    def _cap_needs_a_number(self) -> SpendPolicy:
        if (
            self.policy == "per_user_cap"
            and self.per_user_daily_usd is None
            and self.assistant_per_user_daily is None
        ):
            raise ValueError("per_user_cap needs per_user_daily_usd or assistant_per_user_daily")
        return self


# section -> (key in workspace.settings, model, field that holds the bare dict stored under it)
_SECTIONS: dict[str, tuple[str, type[_Section], str | None]] = {
    "checklists": ("checklist_templates", ChecklistTemplates, None),
    "sun": ("sun_thresholds", SunSettings, None),
    "tides": ("tide_source", TideSettings, None),
    "assistant": ("assistant_daily_caps", AssistantCaps, "caps"),
    "assistant_enabled": ("assistant_enabled", AssistantSwitch, "enabled"),
    "assistant_price": ("assistant_price_per_mtok", AssistantPrice, "price_per_mtok"),
    "weather": ("weather_thresholds", WeatherSettings, "thresholds"),
    "spend_policy": ("spend_policy", SpendPolicy, None),
}
SECTIONS = tuple(_SECTIONS)


def _parse(section: str, stored: object) -> _Section:
    _, model, wrapped = _SECTIONS[section]
    if stored is None:
        return model()
    try:
        return model.model_validate({wrapped: stored} if wrapped else stored)
    except PydanticValidationError:
        return model()


def _stored(section: str, value: _Section) -> Any:
    wrapped = _SECTIONS[section][2]
    data = value.model_dump()
    return data[wrapped] if wrapped else data


def _read_one(section: str, ws_settings: Mapping[str, Any] | None) -> _Section:
    return _parse(section, (ws_settings or {}).get(_SECTIONS[section][0]))


def read(ws_settings: Mapping[str, Any] | None) -> dict[str, _Section]:
    """Every section of a settings dict, defaults filled in. Pure."""
    return {name: _read_one(name, ws_settings) for name in _SECTIONS}


def sun_thresholds(ws_settings: Mapping[str, Any] | None) -> sun.Thresholds:
    """The thresholds `sun.solar_day` takes; empty settings give exactly `sun.Thresholds()`."""
    section = _read_one("sun", ws_settings)
    assert isinstance(section, SunSettings)
    return section.thresholds()


def spend_policy(ws_settings: Mapping[str, Any] | None) -> SpendPolicy:
    section = _read_one("spend_policy", ws_settings)
    assert isinstance(section, SpendPolicy)
    return section


def checklist_templates(ws_settings: Mapping[str, Any] | None) -> ChecklistTemplates:
    section = _read_one("checklists", ws_settings)
    assert isinstance(section, ChecklistTemplates)
    return section


async def _workspace(session: AsyncSession, actor: Actor, *, lock: bool = False) -> Workspace:
    stmt = select(Workspace).where(Workspace.id == actor.workspace_id)
    if lock:
        stmt = stmt.with_for_update()
    ws = (await session.execute(stmt)).scalar_one_or_none()
    if ws is None:
        raise NotFoundError("workspace not found")
    return ws


async def get_all(session: AsyncSession, actor: Actor) -> dict[str, dict[str, Any]]:
    """Every section as plain data (what the API returns), defaults included."""
    actor.read()
    ws = await _workspace(session, actor)
    return {name: section.model_dump() for name, section in read(ws.settings).items()}


async def load_thresholds(session: AsyncSession, workspace_id: uuid.UUID) -> sun.Thresholds:
    """For callers that only hold a session bound to the workspace (guide export, MCP)."""
    ws = await session.get(Workspace, workspace_id)
    return sun_thresholds(ws.settings if ws else None)


async def put_section(
    session: AsyncSession, actor: Actor, section: str, payload: Mapping[str, Any]
) -> dict[str, Any]:
    """Owner only. Replaces one section and leaves every other key of the settings alone."""
    actor.admin()
    if section not in _SECTIONS:
        raise NotFoundError("unknown settings section", section=section)
    key, model, _ = _SECTIONS[section]
    try:
        value = model.model_validate(dict(payload))
    except PydanticValidationError as exc:
        first = exc.errors()[0]
        where = ".".join(str(p) for p in first["loc"])
        raise ValidationError(f"{where}: {first['msg']}" if where else first["msg"]) from exc
    ws = await _workspace(session, actor, lock=True)
    settings = dict(ws.settings or {})
    settings[key] = _stored(section, value)
    ws.settings = settings  # a new dict: in-place JSONB mutation is not tracked
    audit(session, actor, f"settings.{section}", str(actor.workspace_id))
    return value.model_dump()


async def apply_templates(
    session: AsyncSession,
    actor: Actor,
    ref: str | uuid.UUID,
    kinds: list[ChecklistKind] | None = None,
) -> dict[str, int]:
    """Adds the template lines a project does not have yet (idempotent: a line already in the
    list, by exact text, is skipped). Returns how many lines were added per list."""
    actor.write()
    project = await get_project(session, actor, ref, need=Role.EDITOR)
    ws = await _workspace(session, actor)
    templates = checklist_templates(ws.settings)
    added: dict[str, int] = {}
    for kind in kinds or list(ChecklistKind):
        lines: list[str] = getattr(templates, kind.value)
        have = set(
            (
                await session.execute(
                    select(ChecklistItem.text).where(
                        ChecklistItem.workspace_id == actor.workspace_id,
                        ChecklistItem.project_id == project.id,
                        ChecklistItem.list == kind,
                    )
                )
            ).scalars()
        )
        new = [line for line in lines if line not in have]
        if new:
            with quiet_audit():  # `settings.*` is the entry of this call
                await project_svc.add_checklist_items(session, actor, str(project.id), kind, new)
        added[kind.value] = len(new)
    return added
