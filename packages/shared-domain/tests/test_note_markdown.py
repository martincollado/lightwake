# SPDX-License-Identifier: AGPL-3.0-or-later
import pytest

from lightwake_domain.note_markdown import strip_note_markdown

ID = "7f3c2b1a-1111-4222-8333-444455556666"


@pytest.mark.parametrize(
    ("raw", "clean"),
    [
        ("Luz dura a las 12", "Luz dura a las 12"),
        ("# Título\n\nCuerpo", "Título\n\nCuerpo"),
        ("## Subtítulo", "Subtítulo"),
        ("###### Seis", "Seis"),
        ("- uno\n- dos", "uno\ndos"),
        ("* uno\n+ dos", "uno\ndos"),
        ("1. uno\n2. dos", "1. uno\n2. dos"),
        ("- [ ] pila\n- [x] trípode\n- [X] nd", "pila\ntrípode\nnd"),
        ("> cita\n>> anidada", "cita\nanidada"),
        ("**negrita** y *cursiva*", "negrita y cursiva"),
        ("__negrita__", "negrita"),
        ("2 * 3 * 4", "2 * 3 * 4"),
        ("snake_case_name", "snake_case_name"),
        (f"ver [el plano](lw://shot/{ID}) ahora", "ver el plano ahora"),
        (f"[playa](lw://site/{ID}) y [ref](lw://ref/{ID})", "playa y ref"),
        (f"antes ![](lw://asset/{ID}) después", "antes  después"),
        (f"![foto](lw://asset/{ID})\ntexto", "texto"),
        ("# Título #\n", "Título"),
        ("a\n\n\n\n\nb", "a\n\nb"),
        ("  \n\n", ""),
        ("", ""),
        ("a\r\nb", "a\nb"),
    ],
)
def test_strip_note_markdown(raw, clean):
    assert strip_note_markdown(raw) == clean


def test_a_whole_note():
    raw = (
        f"# Plan de la playa\n\n**Llegar** a las *6:30*.\n\n- [ ] dron\n- [x] ND\n\n"
        f"> luz baja\n\n[plano 1.1](lw://shot/{ID}) ![](lw://asset/{ID})"
    )
    assert strip_note_markdown(raw) == (
        "Plan de la playa\n\nLlegar a las 6:30.\n\ndron\nND\n\nluz baja\n\nplano 1.1"
    )
