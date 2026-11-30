# SPDX-License-Identifier: AGPL-3.0-or-later
"""Catalogue entries for tides (es, en): tool answers, the guide section and the shot texts."""

ES_TIDES: dict[str, str] = {
    "tides.unconfigured": "No hay previsión de mareas disponible (fuente sin conectar o sin datos guardados todavía): compruébalo en la tabla de mareas de {place} ({start} a {end}).",
    "tides.unavailable": "La fuente de mareas no responde ahora: compruébalo en la tabla de mareas de {place} ({start} a {end}).",
    "tides.no_data": "La fuente no tiene tabla de mareas para esas fechas: compruébalo en la tabla de mareas de {place} ({start} a {end}).",
    "tides.unknown_station": "La estación de marea asignada a {place} no está en la lista del IHM: compruébalo en la tabla de mareas ({start} a {end}).",
    "tides.no_coordinates": "{place} no tiene coordenadas ni estación de marea: compruébalo en la tabla de mareas ({start} a {end}).",
    "tides.no_port_nearby": "No hay un puerto del IHM cerca de {place}: compruébalo en la tabla de mareas ({start} a {end}).",
    "tides.ok": "Predicción de la tabla de mareas del IHM para {station}, no una medición: compruébala antes de depender de ella. {note}",
    "tides.nearest": "Es el puerto más cercano, a {km} km del sitio.",
    "guide.tides": "Mareas",
    "guide.tides_note": "Predicción de tabla, no una medición: el viento y la presión la mueven. Compruébala antes de salir.",
    "guide.tides_high": "pleamar",
    "guide.tides_low": "bajamar",
    "guide.tides_station": "Puerto de la tabla: {station}",
    "guide.tides_station_nearest": "Puerto más cercano: {station}, a {km} km del sitio",
    "guide.tides_none": "Sin previsión de marea guardada: compruébalo en la tabla de mareas.",
    "guide.tides_rising": "subiendo",
    "guide.tides_falling": "bajando",
}

EN_TIDES: dict[str, str] = {
    "tides.unconfigured": "No tide forecast is available (source not connected, or nothing stored yet): check the tide table for {place} ({start} to {end}).",
    "tides.unavailable": "The tide source is not answering right now: check the tide table for {place} ({start} to {end}).",
    "tides.no_data": "The source has no tide table for those dates: check the tide table for {place} ({start} to {end}).",
    "tides.unknown_station": "The tide station assigned to {place} is not in the IHM list: check the tide table ({start} to {end}).",
    "tides.no_coordinates": "{place} has no coordinates and no tide station: check the tide table ({start} to {end}).",
    "tides.no_port_nearby": "There is no IHM port near {place}: check the tide table ({start} to {end}).",
    "tides.ok": "Prediction from the IHM tide table for {station}, not a measurement: check it before relying on it. {note}",
    "tides.nearest": "It is the nearest port, {km} km from the place.",
    "guide.tides": "Tides",
    "guide.tides_note": "A table prediction, not a measurement: wind and pressure move it. Check it before you leave.",
    "guide.tides_high": "high tide",
    "guide.tides_low": "low tide",
    "guide.tides_station": "Table port: {station}",
    "guide.tides_station_nearest": "Nearest port: {station}, {km} km from the place",
    "guide.tides_none": "No tide forecast stored: check the tide table.",
    "guide.tides_rising": "rising",
    "guide.tides_falling": "falling",
}
