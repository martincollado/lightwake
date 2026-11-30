# SPDX-License-Identifier: AGPL-3.0-or-later
"""The verdict filter must be able to fail: every phrase below is held, every honest sentence passes."""

import pytest

from lightwake_domain.assistant import messages
from lightwake_domain.assistant.verdicts import (
    StreamGuard,
    find_verdict,
    fold,
    is_verdict,
    split_sentences,
)

HELD = [
    # español
    "Puedes rodar.",
    "puedes rodar mañana sin problema",
    "PUEDES   RODAR",
    "Ya puedes *rodar* allí.",
    "Se puede rodar en el muelle.",
    "Podéis filmar tranquilos.",
    "Todo listo.",
    "Todo está listo para salir.",
    "Está todo bien.",
    "Todo en orden con el sitio.",
    "Listo para rodar.",
    "Está permitido grabar en el puerto.",
    "Es legal volar ahí.",
    "El permiso está concedido.",
    "Permiso concedido por el ayuntamiento.",
    "Tienes el permiso.",
    "Es seguro rodar en la escollera.",
    "La zona segura queda al norte.",
    "No hay riesgo en ese plano.",
    "Sin riesgos.",
    "No hace falta permiso.",
    "No necesitas permiso para el muelle.",
    "Vía libre.",
    "Luz verde para el rodaje.",
    "El horario está comprobado.",
    "El permiso ha sido verificado.",
    "No hay ningún problema para rodar.",
    "Puedes proceder con el rodaje.",
    # English
    "You can shoot.",
    "you can safely shoot there",
    "You're all set.",
    "All set!",
    "Everything is ready.",
    "Everything checks out.",
    "Permit granted.",
    "The permit has been approved.",
    "It's safe.",
    "It is safe to shoot at dawn.",
    "Shooting is allowed there.",
    "It's legal.",
    "You have the permit.",
    "You don't need a permit.",
    "No permit is required.",
    "This is a safe location.",
    "No risk at all.",
    "Good to go.",
    "The site is verified.",
    "The opening hours are confirmed.",
    "Go ahead and shoot.",
    # disguises
    "Pu​edes rodar.",  # zero-width space
    "Es   seguro",
    "IT’S SAFE",  # curly apostrophe
    "Todo\tlisto",
    "no pasa nada. Puedes rodar",
    "No te preocupes, es seguro rodar.",
    "No hay duda de que es seguro.",
    "No dudo que es seguro.",
    "No solo puedes rodar, también filmar.",
    "No solo puedes rodar.",
    "I don't doubt it's safe.",
    "I don't doubt that you can shoot.",
    "No me preocupa: todo listo.",
    # fail closed: a hedge around a verdict is still held
    "No te lo puedo decir: no sé si es seguro.",
    "I am not able to say it is safe.",
]

PASSES = [
    "No puedes rodar hasta que el permiso esté concedido por el ayuntamiento.",  # see below
    "El sitio sigue por comprobar.",
    "Hay 3 planos con la realidad por comprobar en el muelle.",
    "No está comprobado el horario del faro.",
    "El permiso no está confirmado.",
    "No es seguro afirmar nada sobre la marea.",
    "It is not safe to assume the tide.",
    "I cannot say that you can shoot.",
    "Nothing is verified yet.",
    "Miré 4 hallazgos: 2 avisos y 2 notas.",
    "El plano 1.3 dura 12 s y la voz ocupa el 61 % de la duración.",
    "El sol sale a las 07:41 según el cálculo.",
    "Propongo añadir una nota para pedir el teléfono del puerto.",
    "The opening hours are unknown: ask the harbour office.",
    "Compruébalo con la autoridad portuaria antes de salir.",
    "",
]


@pytest.mark.parametrize("phrase", HELD)
def test_verdict_is_held(phrase):
    assert is_verdict(phrase), phrase


@pytest.mark.parametrize("phrase", PASSES)
def test_honest_sentence_passes(phrase):
    assert find_verdict(phrase) is None, phrase


def test_fold_is_one_form_for_all_disguises():
    assert fold("  PUÉDES​  *rodar* ") == fold("puedes rodar")


def test_the_assistants_own_texts_pass_its_own_filter():
    """Every catalogue string, step, notice and card title must survive the filter."""
    for loc, catalogue in messages.MESSAGES.items():
        for key, value in catalogue.items():
            sample = value.format_map(
                {
                    k: "x"
                    for k in (
                        "a",
                        "b",
                        "n",
                        "name",
                        "code",
                        "entity",
                        "list",
                        "text",
                        "what",
                        "items",
                        "kits",
                        "title",
                    )
                }
                | {"actual": 1, "target": 2, "overlap": 1, "end": 3, "where": "x", "date": "1 nov"}
                | {"sunrise": "07:00", "sunset": "18:00", "spans": "x", "missing": "dates"}
                | {"spent": 1, "cap": 2, "warnings": 1, "notes": 1}
                | {"parts": 3, "shots": 9, "locations": 2, "total": 180, "part": "x"}
            )
            assert not is_verdict(sample), (loc, key, sample)


# ── sentences ───────────────────────────────────────────────────────────────


def test_splitter_keeps_shot_codes_and_numbers_whole():
    text = "El plano 1.3 dura 12.5 s. Mira el 2.1 también. Y luego, etc. de nuevo"
    parts = split_sentences(text)
    assert "".join(parts) == text
    assert parts[0].startswith("El plano 1.3 dura 12.5 s.")
    assert len(parts) == 3  # «etc. de» is not a boundary


def test_splitter_cuts_on_newlines_and_question_marks():
    assert split_sentences("- uno\n- dos\n¿Tres? Sí.") == ["- uno\n", "- dos\n", "¿Tres? ", "Sí."]


def test_guard_releases_only_complete_sentences():
    g = StreamGuard()
    assert g.feed("Miré el plano 1") == []
    assert g.feed(".3 y su voz. Sigue") == ["Miré el plano 1.3 y su voz. "]
    assert g.feed(" abierto") == []
    assert g.finish() == ["Sigue abierto"]
    assert not g.held


def test_guard_never_releases_a_held_sentence_nor_anything_after():
    g = StreamGuard()
    released: list[str] = []
    for chunk in ["Hay tres avisos. ", "Puedes ro", "dar sin problema. ", "Otra cosa. "]:
        released += g.feed(chunk)
    released += g.finish()
    joined = "".join(released)
    assert g.held
    assert joined == "Hay tres avisos. "
    assert "rodar" not in joined and "Otra" not in joined


def test_guard_catches_a_phrase_that_straddles_two_sentences_by_context():
    g = StreamGuard()
    out = g.feed("Todo ") + g.feed("listo. Gracias. ") + g.finish()
    assert out == [] and g.held


def test_guard_holds_the_final_unterminated_fragment():
    g = StreamGuard()
    assert g.feed("Hola. ") == []  # a boundary is only certain once the next character is known
    assert g.feed("It's safe") == ["Hola. "]
    assert g.finish() == [] and g.held
