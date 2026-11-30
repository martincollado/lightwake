# SPDX-License-Identifier: AGPL-3.0-or-later
from typing import get_args

from pydantic_ai.exceptions import ModelHTTPError
from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.usage import RequestUsage
import pytest

from lightwake_domain import exchange
from lightwake_domain.ai.agents import AgentAssistant, ModelChoice
from lightwake_domain.ai.assistant import AssistantInput, FakeAssistant, ask_canvas
from lightwake_domain.ai.transport import ProviderError
from lightwake_domain.ai.vocabulary import TOOL_NAMES
from lightwake_domain.auth import Actor
from lightwake_domain.enums import Role
from lightwake_domain.errors import ForbiddenError, ValidationError
from lightwake_domain.schemas import OpName
from lightwake_domain.services import proposals


def call(tool, **args):
    return ToolCallPart(tool_name=tool, args=args)


def test_tools_map_one_to_one_to_ops():
    # assign_gear comes in through the MCP `propose_gear` tool, not through the assistant tools
    assert set(get_args(OpName)) - {"add_edge", "assign_gear"} == TOOL_NAMES


async def test_fake_assistant_proposes_without_writing(scope, owner, example_v0):
    async with scope(owner) as s:
        p = await exchange.import_v0(s, owner, example_v0)
        before = (await exchange.export_project(s, owner, p.slug))["shots"]
        prop = await ask_canvas(
            s, owner, p.slug, "add 2 shots to part 1", {"scope": "board"}, FakeAssistant()
        )
        assert prop.origin == "canvas" and len(prop.changes) == 2
        assert prop.context["canvas"] == {"scope": "board"}
        assert (await exchange.export_project(s, owner, p.slug))["shots"] == before
        await proposals.accept(s, owner, p.slug, prop.id)
        assert len((await exchange.export_project(s, owner, p.slug))["shots"]) == len(before) + 2


async def test_fake_assistant_patterns_and_unknown(scope, owner, example_v0):
    async with scope(owner) as s:
        p = await exchange.import_v0(s, owner, example_v0)
        doc = await exchange.export_project(s, owner, p.slug)
    fake = FakeAssistant()
    for req, op in [
        ("crea parte Alba", "create_part"),
        ("note: more wind", "add_note"),
        ("location Faro", "create_location"),
        ("permit from Port Authority", "create_permit"),
        ("check reality of 1.1", "set_reality"),
    ]:
        out = await fake.propose(AssistantInput(request=req, doc=doc))
        assert out.changes[0].op == op
    with pytest.raises(ValidationError):
        await fake.propose(AssistantInput(request="dance", doc=doc))


async def test_viewer_cannot_ask(scope, owner, example_v0):
    viewer = Actor(workspace_id=owner.workspace_id, user_id="v", role=Role.VIEWER)
    async with scope(owner) as s:
        p = await exchange.import_v0(s, owner, example_v0)
    async with scope(viewer) as s:
        with pytest.raises(ForbiddenError):
            await ask_canvas(s, viewer, p.slug, "add 1 shot to part 1", None, FakeAssistant())


def agent_assistant(*parts_, usage=(10, 5)):
    seen: list[tuple[list, AgentInfo]] = []

    async def brain(messages_, info: AgentInfo) -> ModelResponse:
        seen.append((list(messages_), info))
        return ModelResponse(
            parts=list(parts_),
            usage=RequestUsage(input_tokens=usage[0], output_tokens=usage[1]),
            model_name="fm-1",
        )

    choice = ModelChoice(FunctionModel(function=brain, model_name="fm-1"), "gemini", "fm-1", "x")
    return AgentAssistant(choice), seen


async def test_the_agent_builds_the_request_and_converts_tool_calls(scope, owner, example_v0):
    assistant, seen = agent_assistant(
        TextPart("Dos cambios."),
        call("create_location", name="Faro", why="coverage"),
        call("set_reality", code="1.1", status="safe", why="trust me"),
        call("upsert_shot", part=1, order=9, what="x", why="breathe", estimated_cost=5),
    )
    async with scope(owner) as s:
        p = await exchange.import_v0(s, owner, example_v0)
        prop = await ask_canvas(s, owner, p.slug, "ampliar", None, assistant)
    messages_, info = seen[0]
    assert len(seen) == 1  # one request: the canvas bar asks once
    assert {t.name for t in info.function_tools} == TOOL_NAMES
    assert info.model_settings["tool_choice"] == "required"
    system = str(info.instructions)
    assert "Never invent reality" in system and "breathe" in system and p.slug in system
    assert prop.summary == "Dos cambios." and prop.context["assistant"]["output_tokens"] == 5
    assert prop.context["assistant"]["model"] == "fm-1"
    assert [c["op"] for c in prop.changes] == ["create_location", "set_reality", "upsert_shot"]
    # reality without a source is forced back to to_check; nothing is paid
    assert prop.changes[1]["data"]["status"] == "to_check"
    assert prop.changes[2]["data"]["reality"] == {"status": "to_check"}
    assert "estimated_cost" not in prop.changes[2]["data"] and not prop.changes[2]["paid"]
    assert prop.changes[1]["why"] == "trust me"


async def test_the_agent_errors_become_domain_errors():
    data = AssistantInput(request="r", doc={"project": {}, "shots": []})

    async def down(messages_, info):
        raise ModelHTTPError(status_code=500, model_name="fm-1", body="secret-ish text")

    choice = ModelChoice(FunctionModel(function=down), "gemini", "fm-1", "x")
    with pytest.raises(ProviderError) as err:
        await AgentAssistant(choice).propose(data)
    assert "secret-ish" not in str(err.value)
    with pytest.raises(ValidationError):  # words and no proposal
        await agent_assistant(TextPart("hm"))[0].propose(data)
    with pytest.raises(ValidationError):  # a tool outside the vocabulary never works
        await agent_assistant(call("rm_rf", why=""))[0].propose(data)


async def test_nothing_is_stored_when_the_assistant_fails(scope, owner, example_v0):
    async with scope(owner) as s:
        p = await exchange.import_v0(s, owner, example_v0)
        with pytest.raises(ValidationError):
            await ask_canvas(s, owner, p.slug, "dance", None, FakeAssistant())
        assert await proposals.list_pending(s, owner, p.slug) == []
