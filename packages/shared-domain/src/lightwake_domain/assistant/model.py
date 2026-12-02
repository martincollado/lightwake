# SPDX-License-Identifier: AGPL-3.0-or-later
"""The conversational seam: what the service asks a model, and what it gets back.

`AssistantProvider.propose` (the canvas bar) must return changes; a chat turn often has none, so
this is a separate, text-first interface. A reply is `{text, changes, usage}`. The service, not
the model, enforces the whitelist, the verdict filter and sanitisation on whatever comes back.
A reply arrives whole (the verdict filter needs all of it) and is split into sentences after.
"""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from decimal import Decimal
import hashlib
import json
from typing import Any, Protocol

from lightwake_domain.ai import agents, gemini_models
from lightwake_domain.ai.assistant import AssistantInput, FakeAssistant
from lightwake_domain.ai.transport import ProviderError
from lightwake_domain.ai.vocabulary import TOOLS
from lightwake_domain.assistant import messages, structure
from lightwake_domain.assistant.findings import Finding, counts
from lightwake_domain.assistant.profiles import fence
from lightwake_domain.assistant.tools import MAX_ROUNDS, ToolResult, declarations
from lightwake_domain.errors import ValidationError
from lightwake_domain.schemas import ChangeIn


@dataclass
class ReplyTally:
    """What a turn has spent so far, round by round. Mutable on purpose: when the user stops a
    turn the model call is cancelled, and what its completed rounds cost must still be known."""

    input_tokens: int = 0
    output_tokens: int = 0
    #: the part of `input_tokens` the provider served from its cache (billed at the cached price)
    cached_tokens: int = 0
    rounds: int = 0
    #: the turn's trace id in Lens (32 hex), empty when tracing is off
    trace_id: str = ""

    def set_trace(self, trace_id: str) -> None:
        self.trace_id = trace_id

    def add(self, tokens_in: int, tokens_out: int, cached: int = 0) -> None:
        self.input_tokens += tokens_in
        self.output_tokens += tokens_out
        self.cached_tokens += cached
        self.rounds += 1


ToolRunnerFn = Callable[[str, dict[str, Any]], Awaitable[ToolResult]]


@dataclass(frozen=True)
class ModelRequest:
    specialist: str
    locale: str
    system: str
    history: tuple[tuple[str, str], ...]  # (role, text), oldest first
    user_turn: str  # fenced untrusted blocks, then the user's question
    question: str
    tool_names: tuple[str, ...]
    fence_key: str
    findings: tuple[Finding, ...] = ()
    doc: dict[str, Any] = field(default_factory=dict)
    mode: str = "chat"  # "from_sentence": the whole structure of an empty project (E25)
    #: read tools the model may call, and the runner that answers them (none: one-shot)
    read_tool_names: tuple[str, ...] = ()
    tool_runner: ToolRunnerFn | None = field(default=None, compare=False, repr=False)
    tally: ReplyTally = field(default_factory=ReplyTally, compare=False, repr=False)
    #: ids for the gateway's metadata (ADR-040); never part of the prompt or its digest
    project_id: str = field(default="", compare=False)
    person_id: str = field(default="", compare=False)
    #: the conversation the turn belongs to (Lens groups traces by it); an id, never part of the prompt
    thread_id: str = field(default="", compare=False)

    def tools(self) -> list[dict[str, Any]]:
        return [t for t in TOOLS if t["name"] in self.tool_names]

    def read_tools(self) -> list[dict[str, Any]]:
        return declarations(self.read_tool_names)

    def digest(self) -> str:
        """sha256 of the prompt with the per-request fence key masked, so equal prompts match."""
        mask = lambda s: s.replace(self.fence_key, "<KEY>")  # noqa: E731
        payload = {
            "system": mask(self.system),
            "history": [[r, mask(t)] for r, t in self.history],
            "user": mask(self.user_turn),
            "tools": sorted(self.tool_names),
            "read_tools": sorted(self.read_tool_names),
            "mode": self.mode,
        }
        raw = json.dumps(payload, ensure_ascii=False, sort_keys=True).encode()
        return hashlib.sha256(raw).hexdigest()


@dataclass
class ModelReply:
    text: str
    changes: list[ChangeIn] = field(default_factory=list)
    model: str = ""
    input_tokens: int = 0
    output_tokens: int = 0
    #: the part of `input_tokens` served from the provider's cache
    cached_tokens: int = 0
    #: trace of the read tools it used (dicts shaped like `ToolCallOut`, plus `summary_key`)
    tool_calls: list[dict[str, Any]] = field(default_factory=list)


class SpecialistModel(Protocol):
    name: str
    paid: bool  # True when a call spends money: the service then insists on a configured price

    async def reply(self, request: ModelRequest) -> ModelReply: ...


class FakeSpecialist:
    """Deterministic and offline: summarises the findings it was given and, when the request is
    one the canvas fake understands («add 2 shots to part 1»), proposes those changes."""

    name = "fake"
    paid = False

    async def reply(self, request: ModelRequest) -> ModelReply:
        if request.mode == structure.MODE_FROM_SENTENCE:
            changes = structure.plan_from_sentence(request.question, request.locale)
            text = (
                structure.summary(changes, request.locale)
                if changes
                else messages.text("structure.too_short", request.locale)
            )
            return ModelReply(text=text, changes=changes, model="fake")
        trace: list[dict[str, Any]] = []
        if request.tool_runner and "list_shots" in request.read_tool_names:
            # one deterministic read, so the UI has a tool card offline and at no spend
            trace.append((await request.tool_runner("list_shots", {"limit": 3})).trace)
        c = counts(request.findings)
        text = messages.text(
            "fake.summary",
            request.locale,
            n=len(request.findings),
            warnings=c["warning"],
            notes=c["note"],
        )
        changes: list[ChangeIn] = []
        try:
            proposal = await FakeAssistant().propose(
                AssistantInput(request=request.question, doc=request.doc, language=request.locale)
            )
            changes = proposal.changes
            text += " " + messages.text("fake.proposed", request.locale, n=len(changes))
        except ValidationError:
            if not request.findings:
                text += " " + messages.text("fake.nothing", request.locale)
        return ModelReply(text=text, changes=changes, model="fake", tool_calls=trace)


class AgentSpecialist:
    """The specialist on Pydantic AI (ADR-040): one `Agent` per turn over whichever model the
    instance's backend gives (`ai.agents`). The proposal tools, narrowed to the specialist's
    whitelist, only collect `ChangeIn`s; the read tools run through the request's runner."""

    paid = True

    def __init__(
        self, choice: agents.ModelChoice, writer: agents.ModelChoice | None = None
    ) -> None:
        self.choice = choice
        self.writer = writer or choice
        self.name = choice.provider

    def choice_for(self, request: ModelRequest) -> agents.ModelChoice:
        return self.writer if request.specialist == "writer" else self.choice

    def price_per_mtok(self, specialist: str) -> tuple[Decimal, Decimal, Decimal] | None:
        """(input, output, cached input) USD per million tokens from the Vertex table (an estimate:
        unknown models cost as the dearest row). A workspace `assistant_price_per_mtok` overrides
        it. Only Gemini is in the table: a Claude model needs the workspace price."""
        choice = self.writer if specialist == "writer" else self.choice
        if choice.provider != "gemini":
            return None
        p = gemini_models.price_for(choice.price_id)
        return p.input, p.output, p.cached

    async def reply(self, request: ModelRequest) -> ModelReply:
        """At most `MAX_ROUNDS` model requests (plus a closing one when the last held calls and no
        words). Tokens of every round add up into one reply (one cost, one generation, one cap
        slot) through the request's tally, which is told after each response."""
        whole = request.mode == structure.MODE_FROM_SENTENCE
        choice = self.choice_for(request)
        traces: list[dict[str, Any]] = []
        runner = request.tool_runner
        reads: list[tuple[dict[str, Any], agents.ReadFn]] = []
        if runner is not None:
            for decl in request.read_tools():
                reads.append((decl, self._reader(runner, decl["name"], traces)))
        out = await agents.run_agent(
            choice,
            system=request.system,
            turns=alternate(request.history, request.user_turn),
            proposals=request.tools(),
            meta=agents.RunMeta(
                request.project_id, request.specialist, request.person_id, request.thread_id
            ),
            on_usage=request.tally.add,
            on_trace=request.tally.set_trace,
            reads=reads,
            max_rounds=MAX_ROUNDS,
            whole=whole,
            one_shot=whole,
            path="writer_from_sentence" if whole else request.specialist,
            prompt_vars={"fence_key": request.fence_key},
            fence=lambda label, data: fence(label, data, request.fence_key),
        )
        if whole and out.cut:
            # half a board would look like a whole one: refuse it (what the cut answer cost stays charged)
            raise ProviderError("assistant reply was cut")
        return ModelReply(
            text="\n".join(t.strip() for t in out.texts if t.strip()),
            changes=out.changes,
            model=out.model or choice.label,
            input_tokens=request.tally.input_tokens,
            output_tokens=request.tally.output_tokens,
            cached_tokens=request.tally.cached_tokens,
            tool_calls=traces,
        )

    @staticmethod
    def _reader(runner: ToolRunnerFn, name: str, traces: list[dict[str, Any]]) -> agents.ReadFn:
        async def read(args: dict[str, Any]) -> str:
            result = await runner(name, args)
            traces.append(result.trace)
            return result.text

        return read


def alternate(history: tuple[tuple[str, str], ...], user_turn: str) -> list[dict[str, str]]:
    """Messages that start with a user turn and alternate: held and failed turns leave two user
    turns in a row, and the window may open on an assistant turn; neither may reach the API."""
    turns = [*history, ("user", user_turn)]
    out: list[dict[str, str]] = []
    for role, content in turns:
        if not out and role != "user":
            continue
        if out and out[-1]["role"] == role:
            out[-1]["content"] += "\n\n" + content
        else:
            out.append({"role": role, "content": content})
    return out
