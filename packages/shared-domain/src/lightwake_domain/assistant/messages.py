# SPDX-License-Identifier: AGPL-3.0-or-later
"""Catalogue of the assistant's fixed texts (ADR-021, ADR-025): findings, sources, steps, cards.

Same shape as `criteria.MESSAGES`: a dict per locale, keys shared. Findings carry a key and
parameters, never prose, so the web can translate them again. Step texts are fixed here and are
never written by the model. Every string must pass the verdict filter (a test walks them all).
"""

from datetime import date
from typing import Any, Final

from lightwake_domain import criteria

ES: Final[dict[str, str]] = {
    # findings
    "finding.duration_vs_target": "La duración ({actual} s) no coincide con el objetivo ({target} s)",
    "finding.voice_overlap": "La voz de {a} y la de {b} se solapan {overlap} s",
    "finding.cue_beyond_end": "El cue «{name}» acaba pasada la duración ({end} s)",
    "finding.voice_unused": "Ningún plano usa el bloque de voz {code}",
    "finding.reality_to_check": "{n} planos con la realidad por comprobar ({where})",
    "finding.no_coords": "«{name}» no tiene coordenadas: no se puede calcular el sol",
    "finding.permit_not_requested": "Permiso de {entity} sin pedir (planos que lo usan: {n})",
    "finding.permit_denied": "Permiso de {entity} denegado (planos que lo usan: {n})",
    "finding.sun_day": "Sol el {date} en «{name}»: sale a las {sunrise} y se pone a las {sunset}",
    "finding.sun_behind_camera": "Sol a la espalda de la cámara en el plano {code}: {spans}",
    "finding.sun_behind_camera_none": "El sol no queda a la espalda de la cámara en el plano {code}",
    "finding.sun_cannot_compute": "No se puede calcular el sol del plano {code}: falta {missing}",
    "finding.no_shoot_dates": "El proyecto no tiene fechas de rodaje: el sol no se calcula",
    "finding.no_frame": "{n} planos sin viñeta",
    "finding.no_style": "El proyecto no tiene estilo de viñetas",
    "finding.spend_month": "Gasto del mes: {spent} USD de {cap} USD",
    "finding.spend_month_open": "Gasto del mes: {spent} USD (sin tope fijado)",
    "finding.no_before_leaving": "La lista «antes de salir» está vacía",
    "finding.essential_unchecked": "{n} planos esenciales con la realidad por comprobar",
    "finding.no_angle": "Falta la idea en una frase",
    "finding.spoken_without_block": "{n} planos con voz sin bloque de voz",
    "finding.voice_block_empty": "El bloque de voz {code} no tiene texto",
    "finding.no_documents": "El proyecto no tiene documentos de apoyo ni fuentes",
    "missing.camera_heading": "el rumbo de la cámara",
    "missing.coordinates": "las coordenadas",
    "missing.dates": "las fechas",
    # sources
    "source.criteria": "criterios de director",
    "source.timeline.duration": "línea de tiempo",
    "source.timeline.voice": "tiempos de voz",
    "source.timeline.cues": "tiempos de los cues",
    "source.voice_blocks.usage": "bloques de voz",
    "source.reality": "estado de realidad de los planos",
    "source.locations.coords": "coordenadas de las localizaciones",
    "source.permits.status": "estado de los permisos",
    "source.sun.solar_day": "sol calculado",
    "source.sun.sun_behind_camera": "sol calculado y rumbo de la cámara",
    "source.project.shoot_dates": "fechas de rodaje del proyecto",
    "source.frames.active": "viñetas activas",
    "source.project.frame_style": "estilo de viñetas del proyecto",
    "source.generations.monthly_spend": "gasto del mes",
    "source.checklists.before_leaving": "lista «antes de salir»",
    "source.project.angle": "la idea en una frase",
    "source.shots.voice_block": "planos con voz",
    "source.documents": "documentos del proyecto",
    # steps (fixed texts: the model never writes them)
    "step.reading_project": "Leyendo el proyecto",
    "step.computing_findings": "Calculando los hallazgos",
    "step.drafting": "Redactando",
    "step.checking_reply": "Comprobando la respuesta",
    "step.structuring": "Esbozando la estructura entera",
    # structure from one sentence (fixed texts; the fake writes the cards from these)
    "structure.summary": "Propongo una estructura entera a partir de tu frase: {parts} partes, {shots} planos y sitios por comprobar: {locations}. Nada se ha escrito todavía: acepta lo que quieras, tarjeta a tarjeta o todo de golpe.",
    "structure.too_short": "Cuéntame algo más del proyecto en una frase (de qué trata, dónde, cuánto dura) y esbozo el tablero.",
    "structure.why_vision": "Sale de tu frase: la tomo tal cual como la idea en una frase, sin añadir nada.",
    "structure.why_contrast": "Pareja de contrastes que la frase sugiere; cámbiala si no es tu idea.",
    "structure.why_part": "Reparto tentativo de los {total} s que pides; los tiempos son un objetivo, no una medida.",
    "structure.why_shot": "Plano de partida para esta parte; la realidad del sitio queda por comprobar.",
    "structure.why_location": "Tu frase nombra este sitio. No sé nada más de él: sin coordenadas, horarios ni permisos hasta que lo compruebes.",
    "structure.why_voice": "Hueco para la voz que pides en la frase; sin texto todavía.",
    "structure.to_check": "Por comprobar",
    "structure.vision_contrast": "{a} frente a {b}",
    # system
    "held": "El asistente iba a dar un veredicto que no le corresponde.",
    "failed": "No se pudo obtener la respuesta del modelo.",
    "blocked": "Una regla de seguridad del asistente ha bloqueado este mensaje. Reformúlalo.",
    # cards
    "card.upsert_shot": "Plano {code}",
    "card.upsert_shot_new": "Plano nuevo: {what}",
    "card.create_part": "Parte {name}",
    "card.set_reality": "Realidad del plano {code}",
    "card.create_location": "Localización {name}",
    "card.create_permit": "Permiso de {entity}",
    "card.add_cue": "Cue {name}",
    "card.add_checklist_item": "Lista {list}: {text}",
    "card.update_project": "Cambios del proyecto",
    "card.add_note": "Nota",
    "card.assign_gear": "Equipo para {code}: {items}",
    "card.update_location": "Cambios en la localización {name}",
    "card.update_permit": "Cambios en el permiso de {entity}",
    "card.reorder_shots": "Reordenar planos",
    # tool traces (what the model read or proposed; a human line per call)
    "tool.list_shots": "Leyó {n} planos",
    "tool.get_shot": "Leyó el plano {code}",
    "tool.list_parts": "Leyó {n} partes",
    "tool.list_sites": "Leyó {n} localizaciones",
    "tool.sun_window": "Consultó el sol de «{name}» el {date}",
    "tool.tides": "Consultó las mareas de «{name}»",
    "tool.weather": "Consultó el tiempo de «{name}»",
    "tool.drone_briefing": "Consultó la normativa de dron (Aerset) de «{name}»",
    "tool.check": "Sin dato fiable sobre {what}: compruébalo",
    "tool.list_permits": "Leyó {n} permisos",
    "tool.list_persons": "Leyó {n} personas",
    "tool.list_voice_blocks": "Leyó {n} bloques de voz",
    "tool.list_music_and_cues": "Leyó la música y {n} cues",
    "tool.list_references": "Leyó {n} referencias",
    "tool.list_gear_and_kits": "Leyó {n} piezas de equipo y {kits} kits",
    "tool.get_day_plan": "Leyó el plan del día {date}",
    "tool.canvas_summary": "Leyó el lienzo ({n} nodos)",
    "tool.start": "Consultando el proyecto",
    "tool.failed": "No pudo leer: {name}",
    "tool.propose": "Propuso: {title}",
    "tool.no_answer": "No he podido redactar una respuesta con lo que leí; vuelve a intentarlo.",
    "tool.what.sun": "el sol",
    "tool.what.tides": "las mareas",
    "tool.what.weather": "el tiempo",
    "tool.what.drone_briefing": "la normativa de dron",
    "thread.new": "Chat nuevo",
    # fake assistant (offline, deterministic)
    "proposal.only": "Te propongo cambios en las tarjetas de abajo: acepta o descarta cada una.",
    "fake.summary": "Miré {n} hallazgos de este especialista ({warnings} avisos y {notes} notas).",
    "fake.proposed": "Propongo {n} cambios para que los revises.",
    "fake.nothing": "No he entendido qué cambiar; dime, por ejemplo, «añade 2 planos a la parte 1».",
}

EN: Final[dict[str, str]] = {
    "finding.duration_vs_target": "The duration ({actual} s) does not match the target ({target} s)",
    "finding.voice_overlap": "The voice of {a} and {b} overlap by {overlap} s",
    "finding.cue_beyond_end": "Cue «{name}» ends after the duration ({end} s)",
    "finding.voice_unused": "No shot uses voice block {code}",
    "finding.reality_to_check": "{n} shots with reality still to check ({where})",
    "finding.no_coords": "«{name}» has no coordinates: the sun cannot be computed",
    "finding.permit_not_requested": "Permit from {entity} not requested (shots that use it: {n})",
    "finding.permit_denied": "Permit from {entity} denied (shots that use it: {n})",
    "finding.sun_day": "Sun on {date} at «{name}»: rises at {sunrise} and sets at {sunset}",
    "finding.sun_behind_camera": "Sun behind the camera for shot {code}: {spans}",
    "finding.sun_behind_camera_none": "The sun is never behind the camera for shot {code}",
    "finding.sun_cannot_compute": "The sun for shot {code} cannot be computed: missing {missing}",
    "finding.no_shoot_dates": "The project has no shoot dates: the sun is not computed",
    "finding.no_frame": "{n} shots without a frame",
    "finding.no_style": "The project has no frame style",
    "finding.spend_month": "Spend this month: {spent} USD of {cap} USD",
    "finding.spend_month_open": "Spend this month: {spent} USD (no cap set)",
    "finding.no_before_leaving": "The «before leaving» list is empty",
    "finding.essential_unchecked": "{n} essential shots with reality still to check",
    "finding.no_angle": "The idea in one sentence is missing",
    "finding.spoken_without_block": "{n} spoken shots without a voice block",
    "finding.voice_block_empty": "Voice block {code} has no text",
    "finding.no_documents": "The project has no supporting documents or sources",
    "missing.camera_heading": "the camera heading",
    "missing.coordinates": "the coordinates",
    "missing.dates": "the dates",
    "source.criteria": "director criteria",
    "source.timeline.duration": "timeline",
    "source.timeline.voice": "voice timings",
    "source.timeline.cues": "cue timings",
    "source.voice_blocks.usage": "voice blocks",
    "source.reality": "shot reality status",
    "source.locations.coords": "location coordinates",
    "source.permits.status": "permit status",
    "source.sun.solar_day": "computed sun",
    "source.sun.sun_behind_camera": "computed sun and camera heading",
    "source.project.shoot_dates": "project shoot dates",
    "source.frames.active": "active frames",
    "source.project.frame_style": "project frame style",
    "source.generations.monthly_spend": "monthly spend",
    "source.checklists.before_leaving": "«before leaving» list",
    "source.project.angle": "the idea in one sentence",
    "source.shots.voice_block": "spoken shots",
    "source.documents": "project documents",
    "step.reading_project": "Reading the project",
    "step.computing_findings": "Computing the findings",
    "step.drafting": "Drafting",
    "step.checking_reply": "Checking the reply",
    "step.structuring": "Sketching the whole structure",
    "structure.summary": "I propose a whole structure from your sentence: {parts} parts, {shots} shots and places to check: {locations}. Nothing has been written yet: accept what you like, card by card or all at once.",
    "structure.too_short": "Tell me a bit more about the project in one sentence (what it is about, where, how long) and I will sketch the board.",
    "structure.why_vision": "It comes from your sentence: I take it as the idea in one sentence, adding nothing.",
    "structure.why_contrast": "A pair of contrasts the sentence suggests; change it if it is not your idea.",
    "structure.why_part": "A tentative split of the {total} s you ask for; the times are a target, not a measure.",
    "structure.why_shot": "A starting shot for this part; the reality of the place is still to check.",
    "structure.why_location": "Your sentence names this place. I know nothing else about it: no coordinates, hours or permits until you check it.",
    "structure.why_voice": "A slot for the voice you ask for in the sentence; no text yet.",
    "structure.to_check": "To check",
    "structure.vision_contrast": "{a} versus {b}",
    "held": "The assistant was about to give a verdict that is not its call.",
    "failed": "The model's answer could not be obtained.",
    "blocked": "A safety rule of the assistant blocked this message. Rephrase it.",
    "card.upsert_shot": "Shot {code}",
    "card.upsert_shot_new": "New shot: {what}",
    "card.create_part": "Part {name}",
    "card.set_reality": "Reality of shot {code}",
    "card.create_location": "Location {name}",
    "card.create_permit": "Permit from {entity}",
    "card.add_cue": "Cue {name}",
    "card.add_checklist_item": "List {list}: {text}",
    "card.update_project": "Project changes",
    "card.add_note": "Note",
    "card.assign_gear": "Gear for {code}: {items}",
    "card.update_location": "Changes to location {name}",
    "card.update_permit": "Changes to the permit from {entity}",
    "card.reorder_shots": "Reorder shots",
    "tool.list_shots": "Read {n} shots",
    "tool.get_shot": "Read shot {code}",
    "tool.list_parts": "Read {n} parts",
    "tool.list_sites": "Read {n} locations",
    "tool.sun_window": "Looked up the sun of «{name}» on {date}",
    "tool.tides": "Looked up the tides of «{name}»",
    "tool.weather": "Looked up the weather of «{name}»",
    "tool.drone_briefing": "Looked up the drone regulations (Aerset) of «{name}»",
    "tool.check": "No reliable data for {what}: check it",
    "tool.list_permits": "Read {n} permits",
    "tool.list_persons": "Read {n} people",
    "tool.list_voice_blocks": "Read {n} voice blocks",
    "tool.list_music_and_cues": "Read the music and {n} cues",
    "tool.list_references": "Read {n} references",
    "tool.list_gear_and_kits": "Read {n} pieces of gear and {kits} kits",
    "tool.get_day_plan": "Read the plan of {date}",
    "tool.canvas_summary": "Read the canvas ({n} nodes)",
    "tool.start": "Looking up the project",
    "tool.failed": "Could not read: {name}",
    "tool.propose": "Proposed: {title}",
    "tool.no_answer": "I could not write an answer from what I read; please try again.",
    "tool.what.sun": "the sun",
    "tool.what.tides": "the tides",
    "tool.what.weather": "the weather",
    "tool.what.drone_briefing": "the drone regulations",
    "thread.new": "New chat",
    "proposal.only": "I propose changes in the cards below: accept or discard each one.",
    "fake.summary": "I looked at {n} findings of this specialist ({warnings} warnings and {notes} notes).",
    "fake.proposed": "I propose {n} changes for you to review.",
    "fake.nothing": "I did not understand what to change; try «add 2 shots to part 1».",
}

MESSAGES: Final = {"es": ES, "en": EN}
LOCALES: Final = tuple(MESSAGES)

_MONTHS: Final = {
    "es": ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"],
    "en": ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"],
}


def norm_locale(locale: str | None) -> str:
    code = (locale or "es").lower()[:2]
    return code if code in MESSAGES else "es"


def fmt_date(d: date, locale: str) -> str:
    """«25 nov» or «Nov 25»."""
    month = _MONTHS[norm_locale(locale)][d.month - 1]
    return f"{d.day} {month}" if norm_locale(locale) == "es" else f"{month} {d.day}"


class _Safe(dict[str, Any]):
    def __missing__(self, key: str) -> str:
        return "{" + key + "}"


def text(key: str, locale: str | None = "es", **params: Any) -> str:
    """The text of `key`, formatted. Criteria names and explanations come from `criteria`."""
    loc = norm_locale(locale)
    if key.startswith("criteria."):
        return criteria.text(key, loc)
    return MESSAGES[loc][key].format_map(_Safe(params))
