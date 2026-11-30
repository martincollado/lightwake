# SPDX-License-Identifier: AGPL-3.0-or-later
from lightwake_domain.cine.crosslingual import fold, to_english


def test_matches_accent_and_case_insensitively_on_word_boundaries():
    assert to_english("¿Qué pasa si la cámara CRUZA EL EJE?") == "crossing the line 180-degree rule"
    assert to_english("¿Cómo grabo el tono de sala?") == "room tone presence"
    assert (
        to_english("micrófono de corbata o pértiga")
        == "lavalier microphone boom pole boom operator"
    )


def test_longest_phrase_wins_and_duplicates_collapse():
    assert to_english("luz de clave alta y clave alta") == "high-key lighting"


def test_nothing_matches_returns_none():
    assert to_english("¿Cuándo es la hora dorada?") is None
    assert to_english("categoría abierta A1 A2 A3") is None  # drone rules: Spanish sources
    assert to_english("graduación") is None  # "grua" must not match inside another word


def test_fold():
    assert fold("Pértiga ÁNGULO ñ") == "pertiga angulo n"
