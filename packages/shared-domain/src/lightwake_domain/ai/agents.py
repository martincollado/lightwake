# SPDX-License-Identifier: AGPL-3.0-or-later
"""The assistant on Pydantic AI (ADR-040): models for each AI backend and one agent run.

`ModelChoice` is a Pydantic AI model plus what Lightwake needs around it (the label a generation is
recorded with, the id the price table knows, the request settings the backend understands).
Backends:

- `litellm`: the team's LiteLLM gateway in OpenAI format (`{base}/v1/chat/completions`), model
  names as the gateway exposes them (`vertex_ai/gemini-4-argon`). Every request carries the
  person id as `user` and the project, specialist and person as `metadata` (LiteLLM filters and
  traces by them; never an email or a name).
- `vertex`: Gemini straight on Vertex AI with the pods' federated identity (Pydantic AI's Google
  provider, which finds the credentials through `GOOGLE_APPLICATION_CREDENTIALS`).
- `keys`: Claude with the workspace key (Pydantic AI's Anthropic provider).

`run_agent` is the loop. It is deliberately thin: the service owns the cap, the spend, the verdict
filter and the persistence, and hands the model its read tools as plain callables. Proposal tools
only COLLECT a `ChangeIn` and answer `{"status": "proposed"}`: the model never writes.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Sequence
from contextlib import suppress
from dataclasses import dataclass, field
from functools import lru_cache
import json
import os
from typing import Any, Final

import httpx2
from pydantic_ai import (
    Agent,
    ModelAPIError,
    RunContext,
    SkipModelRequest,
    Tool,
    UnexpectedModelBehavior,
    UsageLimitExceeded,
    UsageLimits,
)
from pydantic_ai import messages as pm
from pydantic_ai.agent import capture_run_messages
from pydantic_ai.capabilities.hooks import Hooks
from pydantic_ai.models import Model
from pydantic_ai.settings import ModelSettings

from lightwake_domain.ai import guardrails, mcp_tools, tracing
from lightwake_domain.ai.assistant import AssistantInput, sanitize_changes
from lightwake_domain.ai.endpoints import LiteLLMGateway, VertexConfig
from lightwake_domain.ai.gateway_features import ManagedPrompt
from lightwake_domain.ai.gateway_scope import current_call
from lightwake_domain.ai.transport import GuardrailBlockedError, GuardrailFailedError, ProviderError
from lightwake_domain.ai.vocabulary import DEFAULT_MODEL as CLAUDE_MODEL
from lightwake_domain.ai.vocabulary import TOOLS, build_system, canvas_variables
from lightwake_domain.errors import ValidationError
from lightwake_domain.schemas import ChangeIn, ProposalIn

# The start-up banner would land in the JSON log stream of every pod.
os.environ.setdefault("PYDANTIC_AI_NO_BANNER", "1")

#: Thinking tokens count against the cap, so Gemini gets more room than Claude for the same output.
GEMINI_REPLY_TOKENS: Final = 8192
GEMINI_STRUCTURE_TOKENS: Final = 24576  # a whole board is ~30 tool calls
CLAUDE_REPLY_TOKENS: Final = 2048
CLAUDE_STRUCTURE_TOKENS: Final = 8192
TIMEOUT_S: Final = 180.0
PROPOSED: Final = "proposed"
#: The stand-in answer of a request that was not made (an empty one would be asked again).
SETTLED: Final = "<settled>"

ReadFn = Callable[[dict[str, Any]], Awaitable[str]]


@dataclass(frozen=True)
class RunMeta:
    """Who and what a request is for. Ids only: the gateway stores it and Lens filters on it."""

    project_id: str = ""
    specialist: str = ""
    person_id: str = ""
    #: the assistant thread, when there is one: Lens groups a conversation's turns by it
    thread_id: str = ""

    def trace_attributes(self) -> dict[str, str]:
        """Ids for the run's root span (Lens). Never an email or a name."""
        return {
            "lightwake.project.id": self.project_id,
            "lightwake.person.id": self.person_id,
            "lightwake.specialist": self.specialist,
        }


def agent_name(meta: RunMeta, default: str) -> str:
    """`gen_ai.agent.name` of the run: the specialist's key (`director`, `writer`, `canvas`, `brief`)."""
    return meta.specialist or default


@dataclass(frozen=True)
class ModelChoice:
    model: Model
    #: the provider column of a generation: `gemini` or `anthropic`, as before ADR-040
    provider: str
    #: the model id as a person reads it (`vertex_ai/gemini-4-argon`)
    label: str
    #: the id the Gemini price table knows (`gemini-4-argon`)
    price_id: str
    reply_tokens: int = GEMINI_REPLY_TOKENS
    structure_tokens: int = GEMINI_STRUCTURE_TOKENS
    #: an OpenAI-compatible gateway: it takes `user` and `metadata`
    gateway: bool = False
    #: the gateway itself (managed prompts, guardrails and MCP tools are read from it)
    gw: LiteLLMGateway | None = None

    def settings(
        self,
        meta: RunMeta,
        *,
        whole: bool,
        force_tool: bool,
        extra: dict[str, Any] | None = None,
    ) -> ModelSettings:
        out: dict[str, Any] = {
            "max_tokens": self.structure_tokens if whole else self.reply_tokens,
            "timeout": TIMEOUT_S,
        }
        if force_tool:
            out["tool_choice"] = "required"
        if self.gateway:
            if meta.person_id:
                out["openai_user"] = meta.person_id
            ids = {
                "project_id": meta.project_id,
                "specialist": meta.specialist,
                "person_id": meta.person_id,
            }
            tags = ["lightwake"] + ([f"specialist:{meta.specialist}"] if meta.specialist else [])
            # an empty id would be a filter value in the gateway's logs: leave it out
            call = current_call()
            out["extra_body"] = {
                "metadata": {
                    "app": "lightwake",
                    **{k: v for k, v in ids.items() if v},
                    **(call.metadata() if call is not None else {}),
                    "tags": tags,
                },
                # prompt_id / prompt_variables / guardrails: built once, by `run_agent`
                **(extra or {}),
            }
        return out  # ty: ignore[invalid-explicit-return]


def bare_id(model_id: str) -> str:
    """`vertex_ai/gemini-4-argon` is `gemini-4-argon` to the price table."""
    return model_id.rsplit("/", 1)[-1]


async def _workspace_key(request: httpx2.Request) -> None:
    """The workspace's own virtual key, when the call runs inside a `use_gateway` scope that has
    one: one client per model serves every workspace, the key is swapped per request."""
    call = current_call()
    if call is not None and call.key:
        request.headers["Authorization"] = f"Bearer {call.key}"


async def _record_cost(response: httpx2.Response) -> None:
    """Tallies the cost the gateway reported (headers only: the body is not read here)."""
    call = current_call()
    if call is not None:
        call.record(response.headers)


def gateway_http_client() -> httpx2.AsyncClient:
    """The HTTP client of the gateway's OpenAI route: per-request key and cost tally."""
    return httpx2.AsyncClient(
        timeout=TIMEOUT_S,
        event_hooks={"request": [_workspace_key], "response": [_record_cost]},
    )


@lru_cache(maxsize=16)
def litellm_choice(gateway: LiteLLMGateway, model_id: str) -> ModelChoice:
    """Gemini through the gateway's OpenAI route (one client per process: choices are cached). The client never retries by itself: a retry would
    be a second charge the tally does not see."""
    from openai import AsyncOpenAI
    from pydantic_ai.models.openai import OpenAIChatModel
    from pydantic_ai.providers.openai import OpenAIProvider

    name = f"{gateway.model_prefix}{model_id}"
    client = AsyncOpenAI(
        base_url=f"{gateway.base_url.rstrip('/')}/v1",
        api_key=gateway.api_key,
        max_retries=0,
        timeout=TIMEOUT_S,
        http_client=gateway_http_client(),
    )
    return ModelChoice(
        model=OpenAIChatModel(name, provider=OpenAIProvider(openai_client=client)),
        provider="gemini",
        label=name,
        price_id=bare_id(model_id),
        gateway=True,
        gw=gateway,
    )


@lru_cache(maxsize=16)
def vertex_choice(vertex: VertexConfig, model_id: str) -> ModelChoice:
    from google.genai import Client
    from pydantic_ai.models.google import GoogleModel
    from pydantic_ai.providers.google import GoogleProvider

    # the client finds the pods' federated identity through GOOGLE_APPLICATION_CREDENTIALS
    client = Client(vertexai=True, project=vertex.project, location=vertex.location)
    provider = GoogleProvider(client=client)
    return ModelChoice(
        model=GoogleModel(model_id, provider=provider),
        provider="gemini",
        label=model_id,
        price_id=bare_id(model_id),
    )


def gemini_choice(vertex: VertexConfig, model_id: str) -> ModelChoice:
    """Gemini as the instance serves it: through its gateway, else straight on Vertex."""
    if vertex.gateway is not None:
        return litellm_choice(vertex.gateway, model_id)
    return vertex_choice(vertex, model_id)


@lru_cache(maxsize=16)
def claude_choice(api_key: str, model_id: str = CLAUDE_MODEL) -> ModelChoice:
    from anthropic import AsyncAnthropic
    from pydantic_ai.models.anthropic import AnthropicModel
    from pydantic_ai.providers.anthropic import AnthropicProvider

    client = AsyncAnthropic(api_key=api_key, max_retries=0, timeout=TIMEOUT_S)
    return ModelChoice(
        model=AnthropicModel(model_id, provider=AnthropicProvider(anthropic_client=client)),
        provider="anthropic",
        label=model_id,
        price_id=model_id,
        reply_tokens=CLAUDE_REPLY_TOKENS,
        structure_tokens=CLAUDE_STRUCTURE_TOKENS,
    )


# ── One run ─────────────────────────────────────────────────────────────────


@dataclass
class AgentOutcome:
    texts: list[str] = field(default_factory=list)
    changes: list[ChangeIn] = field(default_factory=list)
    model: str = ""
    #: the provider cut the answer at the token cap
    cut: bool = False


def history_messages(turns: Sequence[dict[str, str]]) -> list[pm.ModelMessage]:
    """`{role, content}` turns (user first, alternating) as Pydantic AI history."""
    out: list[pm.ModelMessage] = []
    for turn in turns:
        if turn["role"] == "user":
            out.append(pm.ModelRequest(parts=[pm.UserPromptPart(content=turn["content"])]))
        else:
            out.append(pm.ModelResponse(parts=[pm.TextPart(content=turn["content"])]))
    return out


def _texts(messages: Sequence[pm.ModelMessage]) -> list[str]:
    return [
        part.content
        for m in messages
        if isinstance(m, pm.ModelResponse)
        for part in m.parts
        if isinstance(part, pm.TextPart) and part.content.strip() and part.content != SETTLED
    ]


def _proposal_tool(decl: dict[str, Any], sink: list[ChangeIn]) -> Tool[None]:
    name = decl["name"]

    async def propose(ctx: RunContext[None], **args: Any) -> dict[str, str]:
        data = dict(args)
        why = str(data.pop("why", ""))
        # an operation outside the vocabulary is dropped, not trusted
        with suppress(ValueError):
            sink.append(ChangeIn.model_validate({"op": name, "data": data, "why": why}))
        return {"status": PROPOSED}

    return Tool.from_schema(
        propose,
        name=name,
        description=decl["description"],
        json_schema=decl["input_schema"],
        takes_ctx=True,
    )


def _read_tool(decl: dict[str, Any], run: ReadFn, last_read_step: int) -> Tool[None]:
    name = decl["name"]

    async def read(ctx: RunContext[None], **args: Any) -> str:
        if ctx.run_step > last_read_step:  # the last round must end in words, not in one more read
            return '{"error": "not_available_now"}'
        return await run(dict(args))

    return Tool.from_schema(
        read,
        name=name,
        description=decl["description"],
        json_schema=decl["input_schema"],
        takes_ctx=True,
        sequential=True,  # one at a time, in the order asked: the trace is shown that way
    )


def gateway_extras(
    choice: ModelChoice, path: str, prompt_vars: dict[str, str] | None, meta: RunMeta
) -> tuple[dict[str, Any], ManagedPrompt | None, dict[str, str]]:
    """What the gateway adds to a request of `path`: the request body extras (managed prompt,
    guardrails), the managed prompt when one is used (then NO system text may be sent), and the
    root span's attributes."""
    attributes = meta.trace_attributes()
    extra: dict[str, Any] = {}
    managed: ManagedPrompt | None = None
    if choice.gw is None:
        return extra, managed, attributes
    features = choice.gw.features
    if prompt_vars is not None:
        managed = features.prompt_for(path, prompt_vars)
    if managed is not None:
        extra.update(managed.extra_body())
        attributes["lightwake.prompt.id"] = managed.prompt_id
        if managed.version is not None:
            attributes["lightwake.prompt.version"] = str(managed.version)
    if guardrails := features.guardrails_for(path):
        extra["guardrails"] = guardrails
    return extra, managed, attributes


async def run_agent(
    choice: ModelChoice,
    *,
    system: str,
    turns: Sequence[dict[str, str]],
    proposals: Sequence[dict[str, Any]],
    meta: RunMeta,
    on_usage: Callable[[int, int, int], None],
    reads: Sequence[tuple[dict[str, Any], ReadFn]] = (),
    max_rounds: int = 5,
    whole: bool = False,
    one_shot: bool = False,
    on_trace: Callable[[str], None] | None = None,
    path: str = "",
    prompt_vars: dict[str, str] | None = None,
    fence: Callable[[str, Any], str] | None = None,
    mcp_client: mcp_tools.ClientFactory | None = None,
) -> AgentOutcome:
    """Runs one turn of the assistant: the user turn is the last of `turns`.

    A chat turn is a loop of at most `max_rounds` model requests plus a closing one: a request
    whose answer holds read-tool calls runs them and asks again; the last round's reads are
    refused so it ends in words. `one_shot` (a whole board from a sentence, the canvas bar) forces
    a tool call and asks the model ONCE: the proposals it made in that answer are all the run has.
    `on_trace(trace_id)` is told the turn's trace id when tracing is on.
    `on_usage(input, output, cached)` is told after EVERY model response, so a turn that is stopped
    or fails mid-way still knows what its finished rounds cost (output tokens include thinking;
    `cached` is the part of `input` the provider served from its cache).
    `path` names the call for the gateway's features (default: the specialist); with `prompt_vars`
    and the gateway's managed prompts on, the request names its prompt (`prompt_id`) and carries NO
    system text; otherwise `system` (the code prompt) is sent. `fence` fences MCP tool results.
    Raises whatever the provider raises; a cut answer is reported in `cut`, never half-trusted."""
    outcome = AgentOutcome(model=choice.label)
    sink = outcome.changes
    hooks: Hooks[None] = Hooks()

    @hooks.on.after_model_request
    async def _tally(
        ctx: RunContext[None],
        /,
        *,
        request_context: Any,
        response: pm.ModelResponse,
    ) -> pm.ModelResponse:
        on_usage(
            response.usage.input_tokens,
            response.usage.output_tokens,
            response.usage.cache_read_tokens,
        )
        outcome.model = response.model_name or outcome.model
        if response.finish_reason == "length":
            outcome.cut = True
        return response

    proposal_names = {d["name"] for d in proposals}

    @hooks.on.before_model_request
    async def _settle(ctx: RunContext[None], request_context: Any) -> Any:
        """A model that already spoke and only proposed has nothing left to say: asking again
        would pay for the whole history just to hear the same thing. (One that proposed in silence
        is asked once more, for the words.)"""
        previous = next(
            (m for m in reversed(ctx.messages) if isinstance(m, pm.ModelResponse)), None
        )
        if previous is not None and ctx.messages and isinstance(ctx.messages[-1], pm.ModelRequest):
            calls = [p.tool_name for p in previous.parts if isinstance(p, pm.ToolCallPart)]
            spoke = any(isinstance(p, pm.TextPart) and p.content.strip() for p in previous.parts)
            # a one-shot run (whole board, canvas bar) asks the model ONCE and is settled after that
            # answer, whatever it held: ending here keeps the run, and its trace, a success instead
            # of a limit error, and never pays for a second request
            if (spoke and calls and all(c in proposal_names for c in calls)) or one_shot:
                raise SkipModelRequest(pm.ModelResponse(parts=[pm.TextPart(content=SETTLED)]))
        return request_context

    tools = [
        *(_proposal_tool(d, sink) for d in proposals),
        *(_read_tool(d, fn, max_rounds - 1) for d, fn in reads),
    ]
    path = path or meta.specialist
    extra, managed, attributes = gateway_extras(choice, path, prompt_vars, meta)
    toolsets: list[Any] = []
    if choice.gw is not None and not one_shot and fence is not None:
        mcp = await mcp_tools.toolset(
            choice.gw, path, fence=fence, last_read_step=max_rounds - 1, make_client=mcp_client
        )
        if mcp is not None:
            toolsets.append(mcp)
    agent: Agent[None, str] = Agent(
        choice.model,
        instructions=None if managed is not None else system,
        tools=tools,
        toolsets=toolsets or None,
        # a callable: Pydantic AI refuses a static forced tool choice (it expects output tools), but
        # here the single request IS the answer (the limit below ends the run after it)
        model_settings=lambda _ctx: choice.settings(
            meta, whole=whole, force_tool=one_shot, extra=extra
        ),
        name=agent_name(meta, "assistant"),
        capabilities=[
            hooks,
            *tracing.capabilities(attributes, ignore_output=SETTLED, on_trace=on_trace),
        ],
    )
    *earlier, last = turns
    # one-shot: the second request is the one `_settle` skips, so it is counted but never made
    limit = 2 if one_shot else max_rounds + 1
    with capture_run_messages() as seen:
        try:
            result = await agent.run(
                last["content"],
                message_history=history_messages(earlier),
                usage_limits=UsageLimits(request_limit=limit),
                conversation_id=meta.thread_id or None,
            )
        except UsageLimitExceeded:
            # expected: the answer was all we asked for (one-shot), or the model would not stop
            # calling tools; what it proposed and said so far stands.
            outcome.texts = _texts(seen[len(earlier) + 1 :])
        else:
            outcome.texts = _texts(result.new_messages())
    return outcome


class AgentAssistant:
    """«Ask the canvas» (README §6.3.2): one request in, a proposal out, on the instance's model.
    The model must call at least one proposal tool; nothing it says is stored as a fact."""

    def __init__(self, choice: ModelChoice) -> None:
        self.choice = choice
        self.name = choice.provider
        self.model = choice.label

    async def propose(self, data: AssistantInput) -> ProposalIn:
        user = data.request
        if data.context:
            user += "\n\nCanvas context:\n" + json.dumps(data.context, ensure_ascii=False)
        spent = [0, 0]

        def tally(tokens_in: int, tokens_out: int, cached: int) -> None:
            spent[0] += tokens_in
            spent[1] += tokens_out

        try:
            out = await run_agent(
                self.choice,
                system=build_system(data),
                path="canvas",
                prompt_vars=canvas_variables(data),
                turns=[{"role": "user", "content": user}],
                proposals=TOOLS,
                meta=RunMeta(specialist="canvas"),
                on_usage=tally,
                one_shot=True,
            )
        except ModelAPIError as exc:  # never the provider's text: it may echo the request
            if guardrails.blocked(exc):
                raise GuardrailBlockedError(
                    "the assistant's safety rule blocked the request",
                    reason=guardrails.reason(exc),
                ) from exc
            if guardrails.failed(exc):
                raise GuardrailFailedError("the assistant's safety check could not run") from exc
            raise ProviderError(
                "assistant provider error", status=getattr(exc, "status_code", None)
            ) from exc
        except UnexpectedModelBehavior as exc:
            raise ValidationError("the assistant answered with something unusable") from exc
        if not out.changes:
            raise ValidationError("the assistant proposed no changes", reply="\n".join(out.texts))
        return ProposalIn(
            request=data.request,
            summary="\n".join(t.strip() for t in out.texts if t.strip()),
            changes=sanitize_changes(out.changes),
            criteria=[c["key"] for c in data.criteria],
            context={
                "assistant": {
                    "provider": self.name,
                    "model": out.model or self.model,
                    "input_tokens": spent[0],
                    "output_tokens": spent[1],
                }
            },
        )
