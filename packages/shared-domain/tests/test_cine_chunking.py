# SPDX-License-Identifier: AGPL-3.0-or-later
import itertools

from lightwake_domain.cine.chunking import MAX_CHARS, chunk_text
from tests.cine_fixtures import GOLDEN, LENSES


def test_sections_are_paths_and_reference_sections_are_dropped():
    chunks = chunk_text(GOLDEN.content)
    sections = [c.section for c in chunks]
    assert sections == [None, "Hora dorada", "Hora azul"]
    assert all("no deben indexarse" not in c.body for c in chunks)
    assert [c.ordinal for c in chunks] == [0, 1, 2]


def test_markdown_headings_and_line_wraps_are_joined():
    chunks = chunk_text(LENSES.content)
    assert [c.section for c in chunks] == ["Portraits", "Landscapes"]
    assert "subject from a soft background" in chunks[0].body  # the wrapped line is joined


def test_nested_headings_build_a_path_and_a_skipped_parent_drops_its_children():
    text = (
        "== Técnica ==\nIntro de la técnica con texto suficiente para quedarse.\n"
        "=== Exposición ===\nEl histograma ayuda a exponer sin quemar las altas luces.\n"
        "== Enlaces externos ==\n=== Vídeos ===\nUn enlace cualquiera que no es conocimiento.\n"
    )
    sections = [c.section for c in chunk_text(text)]
    assert sections == ["Técnica", "Técnica › Exposición"]


def test_long_sections_split_with_overlap_and_stay_under_the_limit():
    sentence = "La cámara en mano transmite urgencia y cercanía al personaje. "
    text = "== Movimiento ==\n" + "\n\n".join(sentence * 4 for _ in range(12))
    chunks = chunk_text(text, max_chars=600, overlap=100)
    assert len(chunks) > 3
    assert all(len(c.body) <= 600 + 2 for c in chunks)
    for prev, nxt in itertools.pairwise(chunks):
        assert nxt.body[:40] in prev.body  # the next chunk starts with the previous one's tail
    assert all(c.section == "Movimiento" for c in chunks)


def test_a_paragraph_without_sentence_ends_is_hard_cut():
    text = "palabra " * 400
    chunks = chunk_text(text, max_chars=MAX_CHARS, overlap=150)
    assert len(chunks) >= 3
    assert all(len(c.body) <= MAX_CHARS + 2 for c in chunks)


def test_embedding_text_carries_title_and_section():
    chunk = chunk_text(GOLDEN.content)[1]
    assert chunk.embedding_text("Luz de tarde").startswith("Luz de tarde › Hora dorada\n")
