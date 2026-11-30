# SPDX-License-Identifier: AGPL-3.0-or-later
"""The assistant's wire contract (ADR-025). The models are the source of truth; the JSON Schemas in
`apps/api/contracts/assistant*.v1.schema.json` are generated from them and a test keeps them equal.
Outputs forbid extra fields, so a response that grows a field without a contract change fails.

Regenerate with `uv run python -m lightwake_api.assistant_contract`.
"""

import json
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

CONTRACTS = Path(__file__).resolve().parents[2] / "contracts"

SpecialistLiteral = Literal[
    "writer", "director", "location_scout", "art_director", "sound_editor", "first_ad"
]
StateLiteral = Literal["active", "no_key", "cap", "offline", "off"]
Scalar = str | int | float | bool | None


class _Out(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ── input ───────────────────────────────────────────────────────────────────


class ContextIn(BaseModel):
    """What the screen publishes to the assistant (ADR-025 §7). Bounded; treated as untrusted."""

    model_config = ConfigDict(extra="forbid")
    screen: str = Field(default="project", max_length=40)
    selection: list[str | dict[str, Scalar]] = Field(default_factory=list, max_length=20)
    hover: str | dict[str, Scalar] | None = None


MentionKind = Literal[
    "shot", "part", "site", "permit", "person", "reference", "voice_block", "gear"
]


class MentionIn(BaseModel):
    """An @-mention chip: a kind and a reference (a shot code, a name or an id). The server
    resolves it through the services; the client's label is never trusted."""

    model_config = ConfigDict(extra="forbid")
    kind: MentionKind
    ref: str = Field(min_length=1, max_length=80)


class MessageIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=2000)
    context: ContextIn = Field(default_factory=ContextIn)
    locale: Literal["es", "en"] | None = None
    #: the thread to continue; none means the user's most recently used thread (or a new one)
    thread_id: str | None = Field(default=None, max_length=36)
    #: retry or edit: the last turn (user message and answer) is superseded, pending cards discarded
    replace_last: bool = False
    #: omitted (null) on a retry: the replaced message's stored chips are reused. A list, even an
    #: empty one, is the chips of this turn.
    mentions: list[MentionIn] | None = Field(default=None, max_length=10)


class ThreadRenameIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(min_length=1, max_length=80)


class FeedbackIn(BaseModel):
    """A thumb on one assistant answer: 1 up, 0 down, plus an optional note."""

    model_config = ConfigDict(extra="forbid")
    score: int = Field(ge=0, le=1)
    comment: str | None = Field(default=None, max_length=2000)


# ── status and findings ─────────────────────────────────────────────────────


class Counts(_Out):
    warning: int
    note: int


class StatusOut(_Out):
    specialist: SpecialistLiteral
    state: StateLiteral
    used: int
    cap: int
    has_key: bool
    network_enabled: bool
    priced: bool
    findings: Counts | None
    #: cards still undecided in this user's thread with the specialist (0 without a project)
    proposals: int


class EntityOut(_Out):
    kind: str
    code: str | None = None
    codes: list[str] | None = None
    name: str | None = None


class FindingOut(_Out):
    id: str
    severity: Literal["warning", "note"]
    title_key: str
    title: str
    params: dict[str, Any]
    figure: float | int | None
    unit: str | None
    source: str = Field(min_length=1)
    source_label: str
    entity: EntityOut


class FindingsOut(_Out):
    specialist: SpecialistLiteral
    locale: Literal["es", "en"]
    findings: list[FindingOut]
    counts: Counts


# ── thread, message, cards ──────────────────────────────────────────────────


class CardOut(_Out):
    index: int
    proposal_id: str
    op: str
    data: dict[str, Any]
    why: str
    paid: bool
    state: Literal["pending", "applied", "discarded", "error"]
    reason: str | None
    title_key: str
    params: dict[str, str]
    title: str


class ToolCallOut(_Out):
    """One tool the model used in a turn: a read (`kind` read) or a proposal it made (`propose`)."""

    id: str
    name: str
    kind: Literal["read", "propose"]
    args: dict[str, Any]
    #: one human line, in the turn's locale («Leyó 29 planos»)
    summary: str
    ok: bool
    #: the bounded JSON the model got back (truncated), for the expandable card
    output: str


class MentionOut(_Out):
    """A chip stored with a user message: what the server resolved, its label for display."""

    kind: MentionKind
    ref: str
    label: str


class FeedbackOut(_Out):
    score: int
    comment: str | None


class MessageOut(_Out):
    id: str
    thread_id: str
    role: Literal["user", "assistant"]
    content: str
    #: the `@` chips of a user message (empty for answers and for messages older than 0045)
    mentions: list[MentionOut] = Field(default_factory=list)
    #: `blocked` is a user message a guardrail refused: it keeps no text and shows as «not sent»
    status: Literal["ok", "held", "error", "stopped", "blocked"]
    held: bool
    cards: list[CardOut]
    tool_calls: list[ToolCallOut] = Field(default_factory=list)
    tokens: int | None
    cost: float | None
    model: str | None
    #: the turn's trace in Lens (32 hex); the workspace owner's only (null for anyone else, on user
    #: messages, on older answers and when tracing is off)
    trace_id: str | None = None
    #: the Lens page of that trace, for the workspace owner only
    lens_url: str | None = None
    #: the thumbs the person gave this answer, if any
    feedback: FeedbackOut | None = None
    created_at: str | None
    #: seconds the turn took, only on the `final` event of the turn that produced the message
    thought_s: float | None = None


class QualityLens(_Out):
    #: the Lens home, null when the instance has no Lens page configured
    url: str | None


class QualityInstructions(_Out):
    source: Literal["litellm", "lightwake"]
    #: the specialists whose instructions the gateway serves (empty when they come from Lightwake)
    specialists: list[SpecialistLiteral]


class QualityOut(_Out):
    """The «Quality and traces» card: counts only, for everyone in the workspace."""

    days: int
    #: the instance traces assistant turns (read only: the instance decides)
    traces: bool
    #: usable answers of the window, and the thumbs given to them
    answers: int
    up: int
    down: int
    #: the owner's only: null for anyone else
    lens: QualityLens | None
    instructions: QualityInstructions | None


class Usage(_Out):
    used: int
    cap: int


class ThreadSummary(_Out):
    id: str
    title: str
    updated_at: str | None
    message_count: int
    preview: str


class ThreadListOut(_Out):
    threads: list[ThreadSummary]


class CancelOut(_Out):
    #: false when the turn was already over (or is not this user's)
    stopped: bool


class ThreadOut(_Out):
    thread_id: str | None
    title: str | None = None
    specialist: SpecialistLiteral
    messages: list[MessageOut]
    usage: Usage


# ── the NDJSON stream ───────────────────────────────────────────────────────


class StepEvent(_Out):
    event: Literal["step"]
    id: str
    text: str


class TextEvent(_Out):
    event: Literal["text"]
    delta: str


class TurnEvent(_Out):
    """First event of a turn: ids for Stop (`/cancel`) and for the thread a new chat just created."""

    event: Literal["turn"]
    turn_id: str
    thread_id: str


class ToolEvent(_Out):
    event: Literal["tool"]
    id: str
    name: str
    kind: Literal["read", "propose"]
    state: Literal["start", "done"]
    args: dict[str, Any]
    summary: str
    ok: bool | None = None


class StoppedEvent(_Out):
    """The user stopped the turn: what was spent is recorded and the partial message is stored."""

    event: Literal["stopped"]
    message: MessageOut


class HeartbeatEvent(_Out):
    event: Literal["heartbeat"]


class FinalEvent(_Out):
    event: Literal["final"]
    message: MessageOut


class ErrorEvent(_Out):
    event: Literal["error"]
    #: `guardrail_blocked` (the text was refused), `guardrail_error` (the guardrail could not run:
    #: try again), `provider_error` or `internal`
    code: str
    message: str
    #: only with `guardrail_blocked`: `secrets` (a key or a token) or `other`; never the pattern
    reason: Literal["secrets", "other"] | None = None


StreamLine = Annotated[
    StepEvent
    | TurnEvent
    | ToolEvent
    | TextEvent
    | HeartbeatEvent
    | FinalEvent
    | StoppedEvent
    | ErrorEvent,
    Field(discriminator="event"),
]
STREAM_LINE: TypeAdapter[Any] = TypeAdapter(StreamLine)

#: file name -> what it describes
SCHEMAS: dict[str, TypeAdapter[Any]] = {
    "assistant-status.v1.schema.json": TypeAdapter(StatusOut),
    "assistant-findings.v1.schema.json": TypeAdapter(FindingsOut),
    "assistant-thread.v1.schema.json": TypeAdapter(ThreadOut),
    "assistant-message-request.v1.schema.json": TypeAdapter(MessageIn),
    "assistant-message.v1.schema.json": TypeAdapter(MessageOut),
    "assistant-card.v1.schema.json": TypeAdapter(CardOut),
    "assistant-stream.v1.schema.json": STREAM_LINE,
    "assistant-thread-list.v1.schema.json": TypeAdapter(ThreadListOut),
    "assistant-quality.v1.schema.json": TypeAdapter(QualityOut),
}


def schema_text(adapter: TypeAdapter[Any]) -> str:
    return json.dumps(adapter.json_schema(), indent=2, ensure_ascii=False, sort_keys=True) + "\n"


def main() -> None:
    CONTRACTS.mkdir(exist_ok=True)
    for name, adapter in SCHEMAS.items():
        (CONTRACTS / name).write_text(schema_text(adapter), encoding="utf-8")


if __name__ == "__main__":
    main()
