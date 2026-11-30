# SPDX-License-Identifier: AGPL-3.0-or-later
"""Server-side copy (the shooting guide, exports, errors) in every supported language (ADR-021).

Like Aerset's catalogue: a missing key in a locale is a test failure, never a runtime fallback.
The web has its own typed catalogue; this one covers what Python renders.
"""

from typing import Final

from lightwake_domain.messages_dossier import EN_DOSSIER, ES_DOSSIER
from lightwake_domain.messages_guide import EN_GUIDE, ES_GUIDE
from lightwake_domain.messages_tides import EN_TIDES, ES_TIDES

LOCALES: Final = ("es", "en")
DEFAULT_LOCALE: Final = "es"

ES: dict[str, str] = {
    "guide.title_suffix": "Guía de rodaje",
    "guide.brand": "Lightwake",
    "guide.shot_count": "planos",
    "guide.shot_done": "rodados",
    "guide.play": "Ver el animatic",
    "guide.pause": "Pausar",
    "guide.where": "Dónde estás",
    "guide.all": "Todo",
    "guide.only_missing": "Solo lo que falta",
    "guide.then": "Lo que inspira",
    "guide.today": "Hoy · lo que filmamos",
    "guide.spoken": "Se dice en la voz",
    "guide.inspires": "No se dice: inspira el plano",
    "guide.silent": "Sin texto: imagen y sonido",
    "guide.where_field": "Dónde",
    "guide.when": "Cuándo",
    "guide.light": "Luz",
    "guide.camera": "Cámara",
    "guide.sound": "Sonido",
    "guide.permit": "Permiso",
    "guide.why": "Por qué dura y suena así",
    "guide.on_screen": "En pantalla",
    "guide.mark": "Marcar rodado",
    "guide.marked": "Rodado",
    "guide.previous": "Anterior",
    "guide.next": "Siguiente",
    "guide.close": "Cerrar",
    "guide.sounds": "Sonidos que grabar",
    "guide.permits": "Permisos",
    "guide.before_leaving": "Antes de salir",
    "guide.breathes": "Cómo respira",
    "guide.voice_share": "La voz ocupa {voice} de {total}.",
    "guide.sun": "Sol",
    "guide.sunrise": "sale",
    "guide.sunset": "se pone",
    "guide.golden": "hora dorada",
    "guide.tide_check": "Marea: es una predicción de tabla, compruébala",
    "guide.tides": "Mareas",
    "guide.tides_note": "Predicción de la tabla del puerto, no medida: compruébala antes de bajar.",
    "guide.no_coords": "Sin coordenadas",
    "guide.export_progress": "Exportar lo rodado para la app",
    "guide.saved_here": "Lo que marques se guarda en este dispositivo.",
    "guide.part_shots": "planos",
    "guide.all_done": "Todo rodado en esta parte.",
    "reality.safe": "Seguro",
    "reality.permit": "Con permiso",
    "reality.to_check": "Por comprobar",
    "reality.changed": "Cambiado",
    "guide.weather": "Previsión del tiempo",
    "guide.weather_note": "Previsión, no garantía: mira el cielo antes de salir.",
    "guide.weather_fetched": "Previsión de {source} obtenida el {when}.",
    "guide.weather_stale": "Desactualizada: vuelve a generar la guía antes de salir.",
    "guide.weather_none": "Sin previsión guardada para este día.",
    "guide.weather_beyond": "Sin previsión todavía (más allá de 16 días).",
    "guide.weather_low": "Poca fiabilidad: faltan más de 7 días.",
    "guide.weather_cloud": "nubes",
    "guide.weather_rain": "lluvia",
    "guide.weather_wind": "viento",
    "guide.weather_gusts": "rachas",
    "guide.weather_temp": "temperatura",
    "guide.weather_attribution": "Datos meteorológicos de Open-Meteo.com (CC BY 4.0).",
    "weather.finding.cloud_overcast": "Cielo muy cubierto ({figure}{unit} de media): luz plana.",
    "weather.finding.cloud_low_golden": "Nube baja del {figure}{unit} en la ventana de luz: puede tapar el horizonte.",
    "weather.finding.cloud_high_golden": "Nube alta del {figure}{unit} en la ventana de luz: color o luz plana, míralo.",
    "weather.finding.rain_prob": "Probabilidad de lluvia de hasta el {figure}{unit}.",
    "weather.finding.rain_amount": "Lluvia prevista: {figure} {unit}.",
    "weather.finding.wind": "Viento de hasta {figure} {unit}: dron y sonido.",
    "weather.finding.gusts": "Rachas de hasta {figure} {unit}: dron.",
    "weather.finding.wind_sound": "Viento de {figure} {unit}: el micrófono lo va a notar.",
    "weather.finding.visibility": "Visibilidad mínima de {figure} {unit}.",
    "weather.finding.cold": "Frío de {figure}{unit}: las baterías pierden capacidad.",
    "weather.finding.heat": "Calor de {figure}{unit}: cuida baterías y equipo.",
}

EN: dict[str, str] = {
    "guide.title_suffix": "Shooting guide",
    "guide.brand": "Lightwake",
    "guide.shot_count": "shots",
    "guide.shot_done": "shot",
    "guide.play": "Play the animatic",
    "guide.pause": "Pause",
    "guide.where": "Where you are",
    "guide.all": "All",
    "guide.only_missing": "Only what is left",
    "guide.then": "What inspires it",
    "guide.today": "Today · what we film",
    "guide.spoken": "Spoken in the voice-over",
    "guide.inspires": "Not spoken: it inspires the shot",
    "guide.silent": "No text: image and sound",
    "guide.where_field": "Where",
    "guide.when": "When",
    "guide.light": "Light",
    "guide.camera": "Camera",
    "guide.sound": "Sound",
    "guide.permit": "Permit",
    "guide.why": "Why it lasts and sounds like this",
    "guide.on_screen": "On screen",
    "guide.mark": "Mark as shot",
    "guide.marked": "Shot",
    "guide.previous": "Previous",
    "guide.next": "Next",
    "guide.close": "Close",
    "guide.sounds": "Sounds to record",
    "guide.permits": "Permits",
    "guide.before_leaving": "Before leaving",
    "guide.breathes": "How it breathes",
    "guide.voice_share": "The voice takes {voice} of {total}.",
    "guide.sun": "Sun",
    "guide.sunrise": "rises",
    "guide.sunset": "sets",
    "guide.golden": "golden hour",
    "guide.tide_check": "Tide: a table prediction, check it",
    "guide.tides": "Tides",
    "guide.tides_note": "Port table prediction, not a measurement: check it before going down.",
    "guide.no_coords": "No coordinates",
    "guide.export_progress": "Export what was shot for the app",
    "guide.saved_here": "What you mark is saved on this device.",
    "guide.part_shots": "shots",
    "guide.all_done": "Everything in this part is shot.",
    "reality.safe": "Safe",
    "reality.permit": "With permit",
    "reality.to_check": "To check",
    "reality.changed": "Changed",
    "guide.weather": "Weather forecast",
    "guide.weather_note": "A forecast, not a guarantee: look at the sky before you leave.",
    "guide.weather_fetched": "Forecast from {source}, fetched {when}.",
    "guide.weather_stale": "Out of date: generate the guide again before you leave.",
    "guide.weather_none": "No forecast stored for this day.",
    "guide.weather_beyond": "No forecast yet (beyond 16 days).",
    "guide.weather_low": "Low confidence: more than 7 days away.",
    "guide.weather_cloud": "cloud",
    "guide.weather_rain": "rain",
    "guide.weather_wind": "wind",
    "guide.weather_gusts": "gusts",
    "guide.weather_temp": "temperature",
    "guide.weather_attribution": "Weather data by Open-Meteo.com (CC BY 4.0).",
    "weather.finding.cloud_overcast": "Heavy overcast ({figure}{unit} on average): flat light.",
    "weather.finding.cloud_low_golden": "{figure}{unit} low cloud in the light window: it may hide the horizon.",
    "weather.finding.cloud_high_golden": "{figure}{unit} high cloud in the light window: colour or flat light, check it.",
    "weather.finding.rain_prob": "Rain probability up to {figure}{unit}.",
    "weather.finding.rain_amount": "Expected rain: {figure} {unit}.",
    "weather.finding.wind": "Wind up to {figure} {unit}: drone and sound.",
    "weather.finding.gusts": "Gusts up to {figure} {unit}: drone.",
    "weather.finding.wind_sound": "Wind at {figure} {unit}: the microphone will pick it up.",
    "weather.finding.visibility": "Minimum visibility {figure} {unit}.",
    "weather.finding.cold": "Cold at {figure}{unit}: batteries lose capacity.",
    "weather.finding.heat": "Heat at {figure}{unit}: look after batteries and gear.",
}

ES.update(ES_DOSSIER)
EN.update(EN_DOSSIER)
ES.update(ES_GUIDE)
ES.update(ES_TIDES)
EN.update(EN_GUIDE)
EN.update(EN_TIDES)

CATALOGUE: Final[dict[str, dict[str, str]]] = {"es": ES, "en": EN}


def locale_of(value: str | None) -> str:
    return value if value in LOCALES else DEFAULT_LOCALE


def t(locale: str, key: str, **kw: object) -> str:
    text = CATALOGUE[locale_of(locale)][key]
    return text.format(**kw) if kw else text
