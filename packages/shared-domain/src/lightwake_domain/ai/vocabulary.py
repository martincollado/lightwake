# SPDX-License-Identifier: AGPL-3.0-or-later
"""The proposal vocabulary every assistant model works with (ADR-025, ADR-040).

Tools map 1:1 to the proposal operation vocabulary (`schemas.OpName`, minus the canvas-only
`add_edge`), so a tool call is already a `ChangeIn`. The model never writes: it proposes. The
schemas are plain JSON schemas: Pydantic AI hands them to whatever model the backend uses.
"""

import json
from typing import Any, Final

from lightwake_domain.ai.assistant import AssistantInput

#: The Claude defaults of the keys backend (assistant and spec researcher).
DEFAULT_MODEL: Final = "claude-sonnet-5-5"
API_URL: Final = "https://api.anthropic.com/v1/messages"
API_VERSION: Final = "2023-06-01"
MAX_EXPORT_CHARS: Final = 60_000

_WHY = {"type": "string", "description": "Why: the director criterion and the data it rests on."}
_REALITY = {
    "type": "object",
    "properties": {
        "status": {"enum": ["safe", "permit", "to_check", "changed"]},
        "note": {
            "type": "string",
            "description": "Source of the status. Required unless to_check.",
        },
    },
}


_SETTING = {"enum": ["interior", "exterior"], "description": "Indoors or out, if known."}


def _tool(
    name: str, description: str, props: dict[str, Any], required: list[str]
) -> dict[str, Any]:
    return {
        "name": name,
        "description": description,
        "input_schema": {
            "type": "object",
            "properties": {**props, "why": _WHY},
            "required": [*required, "why"],
        },
    }


TOOLS: Final[list[dict[str, Any]]] = [
    _tool(
        "upsert_shot",
        "Create or change a shot. Locate it with code ('1.2') or part + order.",
        {
            "code": {"type": "string", "pattern": r"^\d+\.\d+$"},
            "part": {"type": "integer"},
            "order": {"type": "integer"},
            "what": {"type": "string"},
            "text": {"type": "string"},
            "spoken": {"type": "boolean"},
            "voice_block": {
                "type": "string",
                "pattern": r"^V\d+$",
                "description": "Voice block this shot carries ('V1'); the text stays empty.",
            },
            "site": {"type": "string"},
            "camera": {"type": "string"},
            "light": {"type": "string"},
            "sound": {"type": "string"},
            "when": {"type": "string"},
            "start_s": {"type": "number"},
            "end_s": {"type": "number"},
            "shot_size": {"type": "string"},
            "movement": {"type": "string"},
            "locations": {"type": "array", "items": {"type": "string"}},
            "reality": _REALITY,
        },
        [],
    ),
    _tool(
        "set_reality",
        "Set the reality status of a shot. Unknown means to_check.",
        {"code": {"type": "string"}, **_REALITY["properties"]},
        ["code", "status"],
    ),
    _tool(
        "create_location",
        "Add a location. Give coordinates only if the user or a source gave them.",
        {
            "name": {"type": "string"},
            "map_query": {"type": "string"},
            "lat": {"type": "number"},
            "lon": {"type": "number"},
            "notes": {"type": "string"},
            "setting": _SETTING,
        },
        ["name"],
    ),
    _tool(
        "create_permit",
        "Add a permit to ask for. Status stays not_requested unless told otherwise.",
        {
            "entity": {"type": "string"},
            "scope": {"type": "string"},
            "kind": {"type": "string"},
            "notes": {"type": "string"},
        },
        ["entity"],
    ),
    _tool(
        "update_location",
        "Change the notes, or say whether it is indoors or out, of a location that already exists "
        "(by its name). It can never state "
        "coordinates, access, public/private, a tide station or a time zone: the user checks "
        "and fills those in.",
        {
            "name": {"type": "string", "description": "Exact name of the existing location."},
            "notes": {"type": "string"},
            "setting": _SETTING,
        },
        ["name"],
    ),
    _tool(
        "update_permit",
        "Change the scope, kind or notes of a permit that already exists (by its entity). It can "
        "never change its status, date or contact: only the user does, after checking.",
        {
            "entity": {"type": "string", "description": "Exact entity of the existing permit."},
            "scope": {"type": "string"},
            "kind": {"type": "string"},
            "notes": {"type": "string"},
        },
        ["entity"],
    ),
    _tool(
        "reorder_shots",
        "Put the shots of one or more parts in a new order. List EVERY shot code of each part "
        "you touch, in the new order; shots never change part.",
        {"order": {"type": "array", "items": {"type": "string", "pattern": r"^\d+\.\d+$"}}},
        ["order"],
    ),
    _tool(
        "add_note",
        "Drop a note on the canvas.",
        {"text": {"type": "string"}},
        ["text"],
    ),
    _tool(
        "add_cue",
        "Add a sound cue (video only).",
        {
            "kind": {"enum": ["effect", "ambience", "room_tone"]},
            "name": {"type": "string"},
            "start_s": {"type": "number"},
            "end_s": {"type": "number"},
            "record_real": {"type": "boolean"},
        },
        ["kind", "name", "start_s", "end_s"],
    ),
    _tool(
        "add_checklist_item",
        "Add a line to a checklist.",
        {"list": {"type": "string"}, "text": {"type": "string"}},
        ["list", "text"],
    ),
    _tool(
        "update_project",
        "Change project-level fields (angle, frame style, contrasts, note, ...). The frame "
        "style is frame_style_preset; frame_style is its text only when the preset is custom.",
        {
            "angle": {"type": "string"},
            "frame_style_preset": {
                "type": "string",
                "enum": ["cinematic", "wireframe", "comic", "charcoal", "watercolor", "custom"],
            },
            "frame_style": {"type": "string"},
            "contrasts": {"type": "array", "items": {"type": "string"}},
            "note": {"type": "string"},
            "target_duration_s": {"type": "number"},
        },
        [],
    ),
    _tool(
        "create_part",
        "Add a part (sequence) to the project.",
        {
            "order": {"type": "integer"},
            "name": {"type": "string"},
            "subtitle": {"type": "string"},
            "start_s": {"type": "number", "description": "Where the part starts, in seconds."},
        },
        ["order", "name"],
    ),
]
TOOL_NAMES: Final = {t["name"] for t in TOOLS}

RULES: Final = """\
You are the assistant of a shoot-planning canvas. You never write: every tool call is a PROPOSAL \
the user reviews and accepts or discards.

Rules:
- Never invent reality. Opening hours, phone numbers, permits, tides and coordinates that were not \
given to you are unknown: use status "to_check" and say so. A status other than to_check needs a \
note naming its source.
- Never spend money. You have no tool that generates images, voice or music.
- Use the director criteria below to justify each change in its `why`, and to fix the findings.
- Answer in the user's language (the language of the request; the project language is a hint).
- Use only the tools. Shot codes are part.order ("2.3"). Do not delete anything.
- Be concise: propose what was asked, not a whole new film."""


def compact_export(doc: dict[str, Any], max_chars: int = MAX_EXPORT_CHARS) -> str:
    """The project as short JSON: empty values dropped, heavy sections shed until it fits."""

    def clean(v: Any) -> Any:
        if isinstance(v, dict):
            return {k: c for k, x in v.items() if (c := clean(x)) not in (None, "", [], {})}
        if isinstance(v, list):
            return [clean(x) for x in v]
        return v

    work = {k: v for k, v in doc.items() if k != "format"}
    for d in work.get("documents", []):
        d["body_md"] = (d.get("body_md") or "")[:500]
    out = json.dumps(clean(work), ensure_ascii=False, separators=(",", ":"))
    for heavy in ("documents", "markers", "mix_spans", "sound_cues", "voice_blocks"):
        if len(out) <= max_chars:
            break
        work.pop(heavy, None)
        out = json.dumps(clean(work), ensure_ascii=False, separators=(",", ":"))
    return out[:max_chars]


def canvas_variables(data: AssistantInput) -> dict[str, str]:
    """The runtime values of the canvas-bar prompt: the variables of the managed prompt
    `lightwake-canvas-bar` (`deploy/litellm/generate_prompts.py`) and the pieces of `build_system`."""
    crit = "\n".join(f"- {c['key']}: {c['name']}. {c['explanation']}" for c in data.criteria)
    found = (
        "\n".join(
            f"- {f['criterion']}: shots {', '.join(f['shots']) or '-'}" for f in data.findings
        )
        or "- none"
    )
    return {
        "language": data.language,
        "criteria": crit,
        "findings": found,
        "project_json": compact_export(data.doc),
    }


CANVAS_TEMPLATE: Final = (
    "{rules}\n\nProject language: {language}\n\nDirector criteria:\n{criteria}\n\n"
    "Current findings:\n{findings}\n\nProject (JSON):\n{project_json}"
)


def build_system(data: AssistantInput) -> str:
    return CANVAS_TEMPLATE.format(rules=RULES, **canvas_variables(data))
