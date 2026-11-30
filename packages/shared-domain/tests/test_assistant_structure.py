# SPDX-License-Identifier: AGPL-3.0-or-later
"""E25, a whole board from one sentence: the offline structure, its proposal and its cards.

The Writer on the canvas of an EMPTY project proposes parts, shots, places and voice slots as ONE
proposal with a card per change. Nothing here reaches a network: the model is the rule-based
`FakeSpecialist` or a script."""

import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from lightwake_domain import exchange
from lightwake_domain.ai.agents import (
    CLAUDE_STRUCTURE_TOKENS,
    GEMINI_STRUCTURE_TOKENS,
    RunMeta,
    claude_choice,
    litellm_choice,
)
from lightwake_domain.ai.endpoints import LiteLLMGateway
from lightwake_domain.assistant import service, structure
from lightwake_domain.assistant.model import FakeSpecialist, ModelReply, ModelRequest
from lightwake_domain.assistant.service import Runtime
from lightwake_domain.assistant.verdicts import find_verdict
from lightwake_domain.errors import ConflictError
from lightwake_domain.persistence.models import AssistantMessage, CanvasNode, Proposal, Snapshot
from lightwake_domain.schemas import ChangeIn, ProjectIn
from lightwake_domain.services import canvas, projects, proposals

RUNTIME = Runtime(network_enabled=True)
SENTENCE_ES = (
    "Corto de 3 minutos sobre el Barrio del Puerto de Muestra al amanecer, "
    "con voz de un pescador y sonido real. Vídeo y alguna foto para Instagram."
)
SENTENCE_EN = "A 2 minute film about the Fish Market at Dawn, with a narrator's voice."
CANVAS = {"screen": "canvas"}


@pytest.fixture
def factory(engines):
    return async_sessionmaker(engines[1], expire_on_commit=False)


@pytest.fixture
async def empty(scope, owner):
    async with scope(owner) as s:
        return (await projects.create_project(s, owner, ProjectIn(title="Nuevo"))).slug


def model_for(model):
    async def make(session, actor):
        return model

    return make


async def say(factory, actor, ref, text, model=None, **kw):
    events = []
    async for ev in service.send_message(
        factory,
        actor,
        ref,
        "writer",
        text,
        runtime=RUNTIME,
        model_for=model_for(model or FakeSpecialist()),
        context=kw.pop("context", CANVAS),
        **kw,
    ):
        events.append(ev)
    return events


class Scripted:
    name = "scripted"
    paid = False

    def __init__(self, reply):
        self.reply_, self.requests = reply, []

    async def reply(self, request):
        self.requests.append(request)
        return self.reply_


# ── the rule-based structure (pure) ─────────────────────────────────────────


def test_the_fake_structure_is_deterministic_and_plausible():
    a = structure.plan_from_sentence(SENTENCE_ES, "es")
    assert a == structure.plan_from_sentence(SENTENCE_ES, "es")
    ops = [c.op for c in a]
    assert ops[0] == "update_project" and ops.count("update_project") == 1
    assert ops.count("create_part") == 3
    assert ops.count("upsert_shot") == 9  # 3 minutes: about a shot per minute, per part
    project = a[0].data
    assert project["target_duration_s"] == 180 and project["angle"].startswith("Corto de 3")
    parts = [c.data for c in a if c.op == "create_part"]
    assert [p["start_s"] for p in parts] == [0, 45, 135]  # a quarter, a half, a quarter
    shots = [c.data for c in a if c.op == "upsert_shot"]
    assert shots[-1]["end_s"] == 180
    assert all(s["start_s"] < s["end_s"] for s in shots)
    # the sentence asks for a voice: one slot per part, with no text
    assert [s["voice_block"] for s in shots if s.get("spoken")] == ["V1", "V2", "V3"]
    assert not any(s.get("text") for s in shots)
    # the sentence says "al amanecer": the light is named, never a time of day
    assert all("amanecer" in s["light"] for s in shots)


def test_a_short_or_empty_sentence_proposes_nothing():
    assert structure.plan_from_sentence("Hola", "es") == []
    assert structure.plan_from_sentence("", "en") == []


def test_places_are_only_what_the_sentence_names_or_implies_and_never_invented():
    es = [c for c in structure.plan_from_sentence(SENTENCE_ES, "es") if c.op == "create_location"]
    assert [c.data["name"] for c in es] == ["Barrio del Puerto de Muestra"]
    # brands and formats are not places
    assert "Instagram" not in str(es)
    kinds = structure.plan_from_sentence("Un corto en el puerto y la lonja con luz de tarde", "es")
    assert [c.data["name"] for c in kinds if c.op == "create_location"] == ["Puerto", "Lonja"]
    none = structure.plan_from_sentence("Un corto sobre mi abuela y su cocina cada domingo", "es")
    assert not [c for c in none if c.op == "create_location"]


def places_of(sentence, locale):
    return [
        c.data["name"]
        for c in structure.plan_from_sentence(sentence, locale)
        if c.op == "create_location"
    ]


def test_a_capitalised_word_is_a_place_only_after_a_word_that_places_things():
    # the English fixture: a market, never «Dawn» (a time of day)
    assert places_of(SENTENCE_EN, "en") == ["Fish Market"]
    assert places_of("Un corto de 2 minutos en Puerto Norte con luz de tarde", "es") == [
        "Puerto Norte"
    ]
    assert places_of("A film near Lastres at Sunset", "en") == ["Lastres"]
    # a person after «about» or «sobre» is not a place, and neither is a time of day
    assert places_of("A 2 minute film about Marta and her kitchen at home", "en") == []
    assert places_of("Un corto de 2 minutos sobre Marta y su cocina", "es") == []
    assert places_of("Un corto de 2 minutos al Amanecer con mi hija", "es") == []


@pytest.mark.parametrize("sentence,locale", [(SENTENCE_ES, "es"), (SENTENCE_EN, "en")])
def test_no_coordinates_no_reality_and_every_place_is_flagged_to_check(sentence, locale):
    changes = structure.plan_from_sentence(sentence, locale)
    assert changes
    for c in changes:
        assert not c.paid
        if c.op == "create_location":
            assert set(c.data) == {"name", "notes"}  # nothing but the name and the flag
            assert c.data["notes"] in ("Por comprobar", "To check")
        if c.op == "upsert_shot":
            assert "reality" not in c.data  # it starts as to_check
            assert not {"lat", "lon", "access", "tide_station"} & set(c.data)
    for text in [x for c in changes for x in [c.why, *map(str, c.data.values())]]:
        assert find_verdict(text) is None, text


def test_every_change_validates_against_the_proposal_vocabulary():
    for sentence, locale in ((SENTENCE_ES, "es"), (SENTENCE_EN, "en")):
        for c in structure.plan_from_sentence(sentence, locale):
            proposals.validate_change(c)


def test_changes_are_ordered_project_parts_places_shots():
    shuffled = list(reversed(structure.plan_from_sentence(SENTENCE_ES, "es")))
    ordered = structure.order_changes(shuffled)
    assert [c.op for c in ordered][:5] == [
        "update_project",
        *["create_part"] * 3,
        "create_location",
    ]
    shots = [(c.data["part"], c.data["order"]) for c in ordered if c.op == "upsert_shot"]
    assert shots == sorted(shots)


def test_ghost_layout_is_the_layout_by_parts_geometry():
    changes = structure.plan_from_sentence(SENTENCE_ES, "es")
    hints = structure.ghost_layout(changes)
    frames = [h for c, h in zip(changes, hints, strict=True) if c.op == "create_part"]
    assert [f["x"] for f in frames] == [40, 372, 704]  # one column per part
    for part, frame in enumerate(frames, start=1):
        for c, h in zip(changes, hints, strict=True):
            if c.op == "upsert_shot" and c.data["part"] == part:
                assert frame["x"] < h["x"] < frame["x"] + frame["width"]
                assert frame["y"] < h["y"] < frame["y"] + frame["height"]
    # the vision and the places sit above the columns, never over them
    for c, h in zip(changes, hints, strict=True):
        if c.op in ("update_project", "create_location"):
            assert h["y"] < 0


# ── the turn: one proposal, a card per change ───────────────────────────────


async def test_the_empty_canvas_turn_makes_one_proposal_with_a_card_per_change(
    scope, factory, owner, empty
):
    events = await say(factory, owner, empty, SENTENCE_ES, locale="es")
    steps = [e["id"] for e in events if e["event"] == "step"]
    assert steps == [
        "reading_project",
        "computing_findings",
        "structuring",
        "drafting",
        "checking_reply",
    ]
    message = events[-1]["message"]
    cards = message["cards"]
    assert len(cards) == 1 + 3 + 1 + 9
    assert [c["index"] for c in cards] == list(range(len(cards)))
    assert {c["proposal_id"] for c in cards} == {cards[0]["proposal_id"]}
    assert all(c["state"] == "pending" and not c["paid"] for c in cards)
    assert not any("_canvas" in c["data"] for c in cards)  # layout hints are not card data
    async with scope(owner) as s:
        prop = await s.get(Proposal, uuid.UUID(cards[0]["proposal_id"]))
        assert prop.status == "pending" and len(prop.changes) == len(cards)
        assert prop.origin == "assistant" and prop.context["assistant"]["mode"] == "from_sentence"
        ghosts = list((await s.execute(select(CanvasNode))).scalars())
        # vision note + 3 frames + place + 9 shots; nothing written to the project yet
        assert sorted(n.kind for n in ghosts).count("part") == 3
        assert all(n.proposal_id == prop.id for n in ghosts)
        assert len(ghosts) == 1 + 3 + 1 + 9
        doc = await exchange.export_project(s, owner, empty)
        assert doc["parts"] == [] and doc["shots"] == [] and doc["locations"] == []


async def test_the_proposal_is_in_one_piece_when_asked_on_a_project_that_has_content(
    factory, owner, scope, example_v0
):
    async with scope(owner) as s:
        slug = (await exchange.import_v0(s, owner, example_v0)).slug
    model = Scripted(ModelReply(text="Vale.", model="m"))
    await say(factory, owner, slug, SENTENCE_ES, model=model)
    assert model.requests[0].mode == "chat"  # not empty: the normal Writer turn


async def test_the_mode_needs_the_writer_on_the_canvas(factory, owner, empty):
    model = Scripted(ModelReply(text="Vale.", model="m"))
    await say(factory, owner, empty, SENTENCE_ES, model=model, context={"screen": "vision"})
    assert model.requests[0].mode == "chat"
    await say(factory, owner, empty, SENTENCE_ES, model=model)
    assert model.requests[1].mode == "from_sentence"
    assert "MODE: a whole board from one sentence" in model.requests[1].system


async def accept_board(s, owner, empty, pid, *, incremental=False):
    """The canvas's «Aceptar el tablero»: ONE call to the proposal (paid changes are skipped), then
    the thread's last message shows each card's state."""
    await proposals.accept(s, owner, empty, pid, incremental=incremental)
    thread = await service.get_thread(s, owner, empty, "writer", runtime=RUNTIME)
    return thread["messages"][-1]


async def test_accept_everything_that_is_not_paid_gives_a_real_board(scope, factory, owner, empty):
    events = await say(factory, owner, empty, SENTENCE_ES, locale="es")
    pid = uuid.UUID(events[-1]["message"]["cards"][0]["proposal_id"])
    async with scope(owner) as s:
        view = await accept_board(s, owner, empty, pid)
        assert {c["state"] for c in view["cards"]} == {"applied"}
    async with scope(owner) as s:
        doc = await exchange.export_project(s, owner, empty)
        assert doc["project"]["angle"].startswith("Corto de 3")
        assert [p["name"] for p in doc["parts"]] == [
            "Antes de la luz",
            "La luz llega",
            "Ya es de día",
        ]
        assert len(doc["shots"]) == 9
        assert {sh["reality"]["status"] for sh in doc["shots"]} == {"to_check"}
        [loc] = doc["locations"]
        assert loc["name"] == "Barrio del Puerto de Muestra"
        assert loc["lat"] is None and loc["lon"] is None and loc["access"] is None
        assert loc["notes"] == "Por comprobar"
        assert len(doc["voice_blocks"]) == 3 and all(not v["text"] for v in doc["voice_blocks"])
        # the proposal is closed, the ghosts are real nodes pointing at their rows
        prop = (await s.execute(select(Proposal))).scalar_one()
        assert prop.status == "accepted"
        nodes = list((await s.execute(select(CanvasNode))).scalars())
        assert all(n.proposal_id is None for n in nodes)
        assert sum(n.part_id is not None for n in nodes) == 3
        assert sum(n.shot_id is not None for n in nodes) == 9
        assert sum(n.location_id is not None for n in nodes) == 1
        # one snapshot for the whole board, not one per card
        assert len((await s.execute(select(Snapshot))).scalars().all()) == 1
        await canvas.layout_by_parts(s, owner, empty)
        first = {
            n.id: (n.x, n.y, n.width, n.height)
            for n in (await s.execute(select(CanvasNode))).scalars()
        }
        await canvas.layout_by_parts(s, owner, empty)
        after = list((await s.execute(select(CanvasNode))).scalars())
        # ordering by parts reuses the accepted nodes (no second frame) and is stable
        assert sum(n.part_id is not None for n in after) == 3
        assert {n.id: (n.x, n.y, n.width, n.height) for n in after} == first


async def test_cards_can_be_accepted_and_discarded_one_by_one(scope, factory, owner, empty):
    events = await say(factory, owner, empty, SENTENCE_ES, locale="es")
    message = events[-1]["message"]
    msg_id = uuid.UUID(message["id"])
    pid = uuid.UUID(message["cards"][0]["proposal_id"])
    cards = message["cards"]
    async with scope(owner) as s:
        first = await service.accept_card(s, owner, empty, "writer", msg_id, 0)
        assert first["state"] == "applied"
        prop = await s.get(Proposal, pid)
        # the rest of the board survives the first accept
        assert prop.status == "pending"
        assert len(
            (await s.execute(select(CanvasNode).where(CanvasNode.proposal_id == pid))).all()
        ) == (len(cards) - 1)
        discarded = await service.discard_card(s, owner, empty, "writer", msg_id, 4)  # the place
        assert discarded["state"] == "discarded"
        with pytest.raises(ConflictError):
            await service.accept_card(s, owner, empty, "writer", msg_id, 4)
        view = await accept_board(s, owner, empty, pid, incremental=True)
        states = [c["state"] for c in view["cards"]]
        assert states[4] == "discarded" and states.count("applied") == len(cards) - 1
        assert (await s.get(Proposal, pid)).status == "partial"
        doc = await exchange.export_project(s, owner, empty)
        # the discarded place is not created by hand; the shots that name it still link to it
        assert len(doc["shots"]) == 9 and len(doc["parts"]) == 3
        # the discarded place is gone for good: the shots that named it do not create it
        assert doc["locations"] == []
        assert all(sh["locations"] == [] for sh in doc["shots"])
        nodes = list((await s.execute(select(CanvasNode))).scalars())
        assert all(n.proposal_id is None for n in nodes)
        assert sum(n.location_id is not None for n in nodes) == 0


async def test_a_place_left_unchecked_in_the_panel_is_not_created_by_its_shots(
    scope, factory, owner, empty
):
    events = await say(factory, owner, empty, SENTENCE_ES, locale="es")
    message = events[-1]["message"]
    pid = uuid.UUID(message["cards"][0]["proposal_id"])
    place = next(i for i, c in enumerate(message["cards"]) if c["op"] == "create_location")
    async with scope(owner) as s:
        everything_else = [i for i in range(len(message["cards"])) if i != place]
        await proposals.accept(s, owner, empty, pid, only=everything_else)
        doc = await exchange.export_project(s, owner, empty)
        assert doc["locations"] == [] and len(doc["shots"]) == 9


async def test_accepting_the_whole_board_never_applies_a_paid_card(scope, factory, owner, empty):
    """`sanitize_changes` strips `paid` from anything a model says, so the stored proposal is
    altered by hand: a paid change and its card, as if some future path produced one."""
    events = await say(factory, owner, empty, SENTENCE_ES, locale="es")
    message = events[-1]["message"]
    msg_id = uuid.UUID(message["id"])
    pid = uuid.UUID(message["cards"][0]["proposal_id"])
    async with scope(owner) as s:
        prop = await s.get(Proposal, pid)
        prop.changes = [
            *prop.changes,
            {"op": "add_note", "data": {"text": "PAID"}, "why": "", "paid": True},
        ]
        msg = await s.get(AssistantMessage, msg_id)
        msg.cards = [
            *msg.cards,
            {
                **msg.cards[0],
                "index": len(msg.cards),
                "op": "add_note",
                "data": {"text": "PAID"},
                "paid": True,
                "title_key": "card.add_note",
                "params": {},
            },
        ]
        await s.flush()
        view = await accept_board(s, owner, empty, pid)
        assert [c["state"] for c in view["cards"]][-1] != "applied"  # closed without it
        assert {c["state"] for c in view["cards"][:-1]} == {"applied"}
        notes = [
            n
            for n in (
                await s.execute(select(CanvasNode).where(CanvasNode.kind == "note"))
            ).scalars()
            if "PAID" in str(n.content)
        ]
        assert notes == []
        assert (await s.get(Proposal, pid)).status == "partial"  # closed with the paid one left out
        assert (
            await s.execute(select(CanvasNode).where(CanvasNode.proposal_id == pid))
        ).first() is None


async def test_a_board_decided_on_the_canvas_shows_each_card_in_the_thread(
    scope, factory, owner, empty
):
    events = await say(factory, owner, empty, SENTENCE_ES, locale="es")
    message = events[-1]["message"]
    pid = uuid.UUID(message["cards"][0]["proposal_id"])
    async with scope(owner) as s:
        await proposals.accept(s, owner, empty, pid, only=[0, 1, 2])  # the panel's check boxes
        thread = await service.get_thread(s, owner, empty, "writer", runtime=RUNTIME)
        states = [c["state"] for c in thread["messages"][-1]["cards"]]
        assert states[:3] == ["applied"] * 3 and set(states[3:]) == {"discarded"}
        status = await service.get_status(
            s, owner, runtime=RUNTIME, screen="canvas", project_ref=empty
        )
        assert status["proposals"] == 0


async def test_invalid_changes_are_dropped_and_the_cards_stay_aligned(scope, factory, owner, empty):
    bad = [
        ChangeIn(
            op="upsert_shot", data={"part": 1, "order": 1, "what": "A", "shot_size": 5}, why="x"
        ),
        ChangeIn(op="create_part", data={"order": 1, "name": "Uno"}, why="x"),
        ChangeIn(op="upsert_shot", data={"code": "no", "what": "B"}, why="x"),  # invalid code
        ChangeIn(op="create_part", data={"order": 2}, why="x"),  # no name
        ChangeIn(op="upsert_shot", data={"part": 1, "order": 2, "what": "C"}, why="x"),
        ChangeIn(op="create_permit", data={"entity": "X"}, why="x"),  # not a Writer operation
    ]
    reply = ModelReply(text="Esbozo.", changes=bad, model="m")
    events = await say(
        factory, owner, empty, "Un corto de 2 minutos sobre mi barrio", Scripted(reply)
    )
    cards = events[-1]["message"]["cards"]
    assert [c["op"] for c in cards] == ["create_part", "upsert_shot"]
    assert [c["data"].get("what") for c in cards] == [None, "C"]
    assert [c["index"] for c in cards] == [0, 1]
    pid = uuid.UUID(events[-1]["message"]["cards"][0]["proposal_id"])
    async with scope(owner) as s:
        view = await accept_board(s, owner, empty, pid)
        assert {c["state"] for c in view["cards"]} == {"applied"}


async def test_a_model_cannot_slip_coordinates_or_a_permit_status_into_the_board(
    scope, factory, owner, empty
):
    sneaky = [
        ChangeIn(op="create_part", data={"order": 1, "name": "Uno"}, why="x"),
        ChangeIn(
            op="create_location",
            data={
                "name": "Faro",
                "lat": 43.7,
                "lon": -3.8,
                "access": "libre",
                "tide_station": "S",
                "map_query": "faro 43.7,-3.8",
                "notes": "Abre de 9 a 14, telefono 942 000 000",
            },
            why="x",
        ),
        ChangeIn(
            op="upsert_shot",
            data={"part": 1, "order": 1, "what": "A", "reality": {"status": "safe"}},
            why="x",
        ),
    ]
    events = await say(
        factory,
        owner,
        empty,
        "Un corto en el faro",
        Scripted(ModelReply(text="Esbozo.", changes=sneaky)),
    )
    pid = uuid.UUID(events[-1]["message"]["cards"][0]["proposal_id"])
    async with scope(owner) as s:
        await accept_board(s, owner, empty, pid)
        doc = await exchange.export_project(s, owner, empty)
        [loc] = doc["locations"]
        assert (loc["lat"], loc["lon"], loc["access"], loc["tide_station"]) == (None,) * 4
        # a place is its name and the flag: no search query, no hours, no phone
        assert loc["map_query"] is None and loc["notes"] == "Por comprobar"
        assert doc["shots"][0]["reality"]["status"] == "to_check"


async def test_a_verdict_in_one_card_holds_the_whole_board(scope, factory, owner, empty):
    changes = [
        ChangeIn(op="create_part", data={"order": 1, "name": "Uno"}, why="Todo listo para rodar."),
    ]
    events = await say(
        factory,
        owner,
        empty,
        "Un corto en el puerto",
        Scripted(ModelReply(text="Vale.", changes=changes)),
    )
    message = events[-1]["message"]
    assert message["held"] and message["cards"] == []
    async with scope(owner) as s:
        assert (await s.execute(select(Proposal))).first() is None
        assert (await s.execute(select(CanvasNode))).first() is None


async def test_a_sentence_too_short_gets_a_question_and_no_cards(factory, owner, empty):
    events = await say(factory, owner, empty, "Hola", locale="es")
    message = events[-1]["message"]
    assert message["cards"] == [] and "una frase" in message["content"]


# ── the real adapter in this mode ───────────────────────────────────────────


def _request(mode):
    return ModelRequest(
        specialist="writer",
        locale="es",
        system="s",
        history=(),
        user_turn="u",
        question="q",
        tool_names=("update_project", "create_part", "upsert_shot", "create_location"),
        fence_key="k",
        mode=mode,
    )


def test_each_backend_asks_for_tools_and_room_in_this_mode():
    claude = claude_choice("sk-test-1234")
    whole = claude.settings(RunMeta(), whole=True, force_tool=True)
    chat = claude.settings(RunMeta(), whole=False, force_tool=False)
    assert whole["max_tokens"] == CLAUDE_STRUCTURE_TOKENS and whole["tool_choice"] == "required"
    assert chat["max_tokens"] < CLAUDE_STRUCTURE_TOKENS and "tool_choice" not in chat
    # the key never travels in the settings, and only a gateway gets the metadata
    assert "sk-test-1234" not in str(whole) and "extra_body" not in whole
    gateway = litellm_choice(
        LiteLLMGateway("http://gw:4000", "sk-gw", "vertex_ai/"), "gemini-4-argon"
    )
    assert gateway.label == "vertex_ai/gemini-4-argon" and gateway.price_id == "gemini-4-argon"
    assert gateway.settings(RunMeta("p", "writer", "u"), whole=True, force_tool=True)[
        "max_tokens"
    ] == (GEMINI_STRUCTURE_TOKENS)


def test_the_prompt_hash_tells_the_modes_apart():
    assert _request("chat").digest() != _request("from_sentence").digest()
