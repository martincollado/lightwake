# SPDX-License-Identifier: AGPL-3.0-or-later
"""Project templates (ADR-043): the catalogue and the document a template turns into.

Pure. A template is a data file in `template_data/` in the exchange shape (`lightwake/2`) plus a
`template` header and a `brief` block, so `exchange.import_project` is the engine that creates
the project. Everything in the files is invented and generic; it is never somebody's real project.
The Spanish catalogue is `template_data/*.json` (the default locale) and the English one is
`template_data/en/*.json`, the same documents translated (a test keeps the two in step).
Example shots carry `is_example: true` and every one is `to_check`: nothing here states a place,
a permit or a time as fact.
"""

from copy import deepcopy
from functools import cache
from importlib import resources
import json
from typing import Any

from pydantic import Field

from lightwake_domain.enums import ProjectKind
from lightwake_domain.errors import NotFoundError
from lightwake_domain.messages import DEFAULT_LOCALE, LOCALES
from lightwake_domain.messages_templates import EN_BLANK
from lightwake_domain.schemas import In

BLANK = "blank"


def resolve_locale(locale: str | None) -> str:
    """A supported locale, or the default one (templates ship in Spanish)."""
    return locale if locale in LOCALES else DEFAULT_LOCALE


class TemplateOptions(In):
    """What a project from a template brings. All on by default; switch pieces off."""

    example_shots: bool = Field(default=True, description="The example shots (marked as examples).")
    voice_texts: bool = Field(default=True, description="The example voice texts and their blocks.")
    checklists: bool = Field(default=True, description="The «before leaving» and sounds lists.")
    brief: bool = Field(
        default=True, description="The brief skeleton and the director's questions."
    )
    criteria: bool = Field(
        default=True, description="The director criteria note for the assistant."
    )
    kind: ProjectKind | None = Field(
        default=None, description="Only for the blank template: video (default) or photo."
    )


@cache
def _raw(locale: str = DEFAULT_LOCALE) -> dict[str, dict[str, Any]]:
    """The template documents of one catalogue: Spanish (`template_data/`) or English (`en/`)."""
    package = "lightwake_domain.template_data"
    if locale != DEFAULT_LOCALE:
        package += f".{locale}"
    out: dict[str, dict[str, Any]] = {}
    for entry in sorted(resources.files(package).iterdir(), key=str):
        if entry.name.endswith(".json"):
            doc = json.loads(entry.read_text(encoding="utf-8"))
            out[doc["template"]["id"]] = doc
    return out


# The colour key of a part by position: the gallery draws the structure with it. Four keys the
# interface maps to its own tokens (soft base, light accent, highlight, neutral). The cycle gives a
# five-part story its rhythm (base, light, base, highlight, neutral).
PART_TONES = ("soft", "fg", "soft", "warn", "muted")


def structure(doc: dict[str, Any]) -> list[dict[str, Any]]:
    """The parts of a template file: name, time range (video only), shot count and colour key.

    A part ends where the next one starts (the last one, at its last shot's end). Photo templates
    have no times, so `start_s` and `end_s` are null there. Names follow the document's language.
    """
    parts = doc["parts"]
    shots = doc["shots"]
    out: list[dict[str, Any]] = []
    for index, part in enumerate(parts):
        order = part["order"]
        mine = [s for s in shots if str(s["code"]).split(".")[0] == str(order)]
        start = part.get("start_s")
        if index + 1 < len(parts):
            end = parts[index + 1].get("start_s")
        else:
            end = max((s["end_s"] for s in mine if s.get("end_s") is not None), default=None)
        out.append(
            {
                "order": order,
                "name": part["name"],
                "start_s": start,
                "end_s": end if start is not None else None,
                "shots": len(mine),
                "tone": PART_TONES[index % len(PART_TONES)],
            }
        )
    return out


def catalogue(locale: str | None = None) -> list[dict[str, Any]]:
    """The gallery: the blank one first, then every template with its counts (from the files).

    Names, descriptions and part names follow `locale` (es by default).
    """
    locale = resolve_locale(locale)
    blank_name, blank_description = (
        ("En blanco", "Un proyecto vacío, sin partes ni planos.")
        if locale == DEFAULT_LOCALE
        else EN_BLANK
    )
    items: list[dict[str, Any]] = [
        {
            "id": BLANK,
            "kind": ProjectKind.VIDEO.value,
            "name": blank_name,
            "description": blank_description,
            "language": locale,
            "parts": 0,
            "shots": 0,
            "duration_hint_s": None,
            "structure": [],
        }
    ]
    for doc in _raw(locale).values():
        head = doc["template"]
        items.append(
            {
                "id": head["id"],
                "kind": head["kind"],
                "name": head["name"],
                "description": head["description"],
                "language": locale,
                "parts": len(doc["parts"]),
                "shots": len(doc["shots"]),
                "duration_hint_s": head.get("duration_hint_s"),
                "structure": structure(doc),
            }
        )
    return items


def build_document(
    template_id: str, name: str, options: TemplateOptions, locale: str | None = None
) -> dict[str, Any]:
    """The exchange document for `template_id` with the options applied and `name` as the title.

    Every text of the document (parts, shots, voice, brief, notes, lists) follows `locale` (es by
    default).
    """
    locale = resolve_locale(locale)
    raw = _raw(locale).get(template_id)
    if raw is None:
        raise NotFoundError("unknown template", template=template_id)
    doc = deepcopy(raw)
    doc["project"]["title"] = name
    doc["project"]["language"] = locale
    if not options.example_shots:
        doc["shots"], doc["voice_blocks"] = [], []
    if not options.voice_texts:
        doc["voice_blocks"] = []
        for s in doc["shots"]:
            s["text"], s["spoken"], s["voice_block"] = None, False, None
    if not options.checklists:
        doc["checklists"] = []
    for line in doc["checklists"]:
        line.pop("done", None)  # a new project starts with nothing ticked
    if not options.brief:
        doc["brief"] = None
        doc["documents"] = [d for d in doc["documents"] if d["kind"] != "vision"]
    if not options.criteria:
        doc["documents"] = [d for d in doc["documents"] if d["kind"] != "note"]
    return doc
