# SPDX-License-Identifier: AGPL-3.0-or-later
"""Pacing of paid calls per provider and model (E2E-08).

A batch of 23 images sent at once hit Vertex's per-minute quota (HTTP 429) and 17 failed. The
worker now asks `reserve` before each paid call; it answers "go" or "not before <time>", and the job
waits in the queue (`run_after`), not in a sleeping worker, so exports and mail keep flowing.

Two limits per rule, both configured per instance (worker `GENERATION_PACING`):

- `concurrency`: how many calls of the bucket may be in flight at once, counted from the
  generations that are `running` right now (any worker, any replica, the API's single run too);
- `per_minute`: at most this many starts a minute, kept as the earliest next start in
  `generation_pacing` (one row per bucket, locked while it is read and moved).

A bucket is what shares a quota. A provider the instance serves (Vertex) has ONE quota for every
workspace: `<provider>/<model>`. A workspace's own key has its own: `ws:<id>/<provider>/<model>`.
The table is instance-level and owner-only, so `reserve` takes an OWNER-role session.

Spec: comma-separated `provider[/model]=concurrency/per_minute`, the most specific rule wins:
`gemini=1/10,gemini/gemini-3-pro-image-preview=1/5,elevenlabs=2/30`.
"""

from collections.abc import Collection, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
import uuid

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_domain.enums import GenerationStatus
from lightwake_domain.persistence.models import Generation, GenerationPacing

#: until a run proves otherwise: one call at a time, ten starts a minute
DEFAULT_RULE_SPEC = "1/10"
#: a bucket that is full is asked again this soon (a running call usually ends in seconds)
BUSY_RETRY = timedelta(seconds=5)


@dataclass(frozen=True)
class Rule:
    concurrency: int
    per_minute: int

    @property
    def interval(self) -> timedelta:
        return timedelta(seconds=60 / self.per_minute)

    @classmethod
    def parse(cls, text: str) -> Rule:
        try:
            concurrency, per_minute = (int(part) for part in text.strip().split("/"))
        except ValueError:
            raise ValueError(f"a pacing rule is concurrency/per_minute, not {text!r}") from None
        if concurrency < 1 or per_minute < 1:
            raise ValueError(f"a pacing rule needs at least 1/1, not {text!r}")
        return cls(concurrency, per_minute)


@dataclass(frozen=True)
class Rules:
    default: Rule = field(default_factory=lambda: Rule.parse(DEFAULT_RULE_SPEC))
    by_key: Mapping[str, Rule] = field(default_factory=dict)

    @classmethod
    def parse(cls, spec: str | None) -> Rules:
        by_key: dict[str, Rule] = {}
        default = Rule.parse(DEFAULT_RULE_SPEC)
        for item in (spec or "").split(","):
            if not item.strip():
                continue
            key, sep, rule = item.partition("=")
            if not sep or not key.strip():
                raise ValueError(f"a pacing entry is provider[/model]=c/n, not {item.strip()!r}")
            if key.strip() == "*":
                default = Rule.parse(rule)
            else:
                by_key[key.strip().lower()] = Rule.parse(rule)
        return cls(default, by_key)

    def rule_for(self, provider: str, model: str | None) -> Rule:
        provider = provider.lower()
        if model and (rule := self.by_key.get(f"{provider}/{model.lower()}")):
            return rule
        return self.by_key.get(provider, self.default)


def bucket(
    provider: str, model: str | None, workspace_id: uuid.UUID, managed: Collection[str]
) -> tuple[str, uuid.UUID | None]:
    """The bucket key and the workspace it is limited to (None: the instance's shared quota)."""
    model_part = model or "*"
    if provider in managed:
        return f"{provider}/{model_part}", None
    return f"ws:{workspace_id}/{provider}/{model_part}", workspace_id


async def reserve(
    owner: AsyncSession,
    rule: Rule,
    *,
    provider: str,
    model: str | None,
    workspace_id: uuid.UUID,
    managed: Collection[str],
    now: datetime,
) -> datetime | None:
    """None: start now (the next start in the bucket has been moved on). Otherwise the time to ask
    again. Runs in the caller's OWNER-role transaction, which must commit for the slot to count."""
    key, only = bucket(provider, model, workspace_id, managed)
    await owner.execute(
        insert(GenerationPacing)
        .values(bucket=key, next_start_at=now)
        .on_conflict_do_nothing(index_elements=["bucket"])
    )
    row = (
        await owner.execute(
            select(GenerationPacing).where(GenerationPacing.bucket == key).with_for_update()
        )
    ).scalar_one()
    in_flight = select(func.count()).where(
        Generation.status == GenerationStatus.RUNNING,
        Generation.provider == provider,
        Generation.model.is_not_distinct_from(model),
    )
    if only is not None:
        in_flight = in_flight.where(Generation.workspace_id == only)
    # never more than one interval ahead: a rule made looser, or a clock that stepped back, must
    # not leave the bucket waiting for a start time computed under other conditions
    if row.next_start_at > now + rule.interval:
        row.next_start_at = now + rule.interval
    if (await owner.execute(in_flight)).scalar_one() >= rule.concurrency:
        return max(now + BUSY_RETRY, row.next_start_at)
    if row.next_start_at > now:
        return row.next_start_at
    row.next_start_at = now + rule.interval
    await owner.flush()
    return None
