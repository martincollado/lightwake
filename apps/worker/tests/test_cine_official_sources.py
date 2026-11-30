# SPDX-License-Identifier: AGPL-3.0-or-later
"""Pure parsing tests for the official corpus loaders (EUR-Lex, BOE, agency web pages).

The fixtures are small, invented snippets that mimic the real structures; no network, no DB.
"""

from datetime import date
from pathlib import Path

import pytest

from lightwake_worker import cine_corpus
from lightwake_worker import cine_sources_official as official

EURLEX = """<!DOCTYPE html PUBLIC "-//W3C//DTD XHTML//EN" "xhtml-strict.dtd">
<html xmlns="http://www.w3.org/1999/xhtml"><head><title>TEXTO consolidado</title></head><body>
<p class="reference">0XXXXRXXXX</p>
<p class="disclaimer">Documento informativo sin valor jurídico.</p>
<p class="toc-1">Índice inventado</p>
<p class="title-doc-first">Reglamento inventado</p>
<div class="eli-subdivision" id="art_1">
  <p class="title-article-norm">Artículo 1</p>
  <div class="eli-title"><p class="stitle-article-norm">Objeto</p></div>
  <p class="modref"><a href="#">▼M1</a></p>
  <p class="norm">Este texto inventado fija las reglas<a href="#E0001" id="src.E0001"><span class="superscript">1</span></a> del ejemplo.</p>
  <div class="grid-container grid-list">
    <div class="list grid-list-column-1"><span>a) </span></div>
    <div class="grid-list-column-2"><p class="norm">primera condición inventada;</p></div>
  </div>
  <div class="grid-container grid-list">
    <div class="list grid-list-column-1"><span>b) </span></div>
    <div class="grid-list-column-2"><p class="norm">segunda condición inventada.</p></div>
  </div>
  <table><col/><col/><tr><td><p class="dlist-term">1)</p></td>
    <td><p class="dlist-definition">«Dron de ejemplo»: aeronave inventada.</p></td></tr></table>
</div>
<div class="eli-subdivision" id="art_2">
  <p class="title-article-norm">Artículo 2</p>
  <div class="eli-title"><p class="stitle-article-norm">Entrada en vigor</p></div>
  <div class="norm inline-element"><span><a href="#">►M3</a></span> Entra en vigor mañana.</div>
</div>
<div id="anx_1">
  <hr class="separator-annex"/>
  <p class="title-annex-1">ANEXO</p>
  <p class="title-annex-2">REQUISITOS INVENTADOS</p>
  <p class="title-gr-seq-level-1"><span class="italics">PARTE A</span></p>
  <p class="title-gr-seq-level-1">CLASE C9</p>
  <p class="norm">Los drones de clase C9 inventada pesan poco.</p>
  <table><tr><td><p class="tbl-norm">Masa</p></td><td><p class="tbl-norm">10 g</p></td></tr></table>
</div>
<hr class="separator-short"/>
<p class="footnote">(<a href="#src.E0001" id="E0001"><span class="superscript">1</span></a>) Nota al pie inventada.</p>
</body></html>"""


def test_eurlex_article_and_annex_headings() -> None:
    text = official.eurlex_to_text(EURLEX)
    heads = [ln for ln in text.splitlines() if ln.startswith("==")]
    assert heads == [
        "== Artículo 1 — Objeto ==",
        "== Artículo 2 — Entrada en vigor ==",
        "== ANEXO — REQUISITOS INVENTADOS ==",
        "=== PARTE A — CLASE C9 ===",
    ]


def test_eurlex_list_labels_definitions_and_cleaning() -> None:
    text = official.eurlex_to_text(EURLEX)
    paras = text.strip().split("\n\n")
    assert "Este texto inventado fija las reglas del ejemplo." in paras  # call-out dropped
    assert "a) primera condición inventada;" in paras
    assert "b) segunda condición inventada." in paras
    assert "1) «Dron de ejemplo»: aeronave inventada." in paras
    assert "Entra en vigor mañana." in paras  # loose text inside an inline-element div
    assert "Masa | 10 g" in paras
    for junk in (
        "▼",
        "►",
        "Nota al pie",
        "sin valor jurídico",
        "Índice inventado",
        "Reglamento inventado",
    ):
        assert junk not in text


def test_eurlex_published_from_celex_suffix() -> None:
    assert official.eurlex_published("02019R0947-20250501") == date(2025, 5, 1)
    assert official.eurlex_published("32019R0947") is None
    assert official.eurlex_permalink("X").endswith("uri=CELEX:X")


def test_eurlex_text_round_trips_through_the_chunker() -> None:
    from lightwake_domain.cine.chunking import chunk_text

    chunks = chunk_text(official.eurlex_to_text(EURLEX) * 1)
    assert chunks  # headings and paragraphs are in the shape the chunker splits on


BOE = """<?xml version="1.0" encoding="utf-8"?>
<response><status><code>200</code></status><data><texto>
  <bloque id="pr" tipo="preambulo" titulo="[preambulo]">
    <version fecha_vigencia="20240101"><p class="parrafo">Preámbulo inventado.</p></version>
  </bloque>
  <bloque id="ci" tipo="encabezado" titulo="CAPÍTULO I">
    <version fecha_vigencia="20240101">
      <p class="capitulo_num">CAPÍTULO I</p><p class="capitulo_tit">Disposiciones inventadas</p>
    </version>
  </bloque>
  <bloque id="a1" tipo="precepto" titulo="Artículo 1">
    <version fecha_vigencia="20240101">
      <p class="articulo">Artículo 1. Objeto.</p><p class="parrafo">Texto ANTIGUO derogado.</p>
    </version>
    <version fecha_vigencia="20250101">
      <p class="articulo">Artículo 1. Objeto.</p>
      <p class="parrafo">Texto VIGENTE con <em>énfasis</em>.</p>
      <p class="parrafo_2">a) apartado inventado;</p>
      <table class="tabla"><caption><p class="centro_redonda">Tabla 1. Ejemplo</p></caption>
        <tr><td><p class="cuerpo_tabla_izq">Clase</p></td><td><p class="cuerpo_tabla_izq">Valor</p></td></tr></table>
      <p class="nota_pie">Nota al pie inventada.</p>
    </version>
  </bloque>
  <bloque id="fi" tipo="firma" titulo="[firma]">
    <version fecha_vigencia="20240101"><p class="firma_rey">FIRMA INVENTADA</p></version>
  </bloque>
  <bloque id="an" tipo="encabezado" titulo="ANEXO">
    <version fecha_vigencia="20240101">
      <p class="anexo_num">ANEXO</p><p class="anexo_tit">Anexo inventado</p>
      <p class="parrafo">Contenido del anexo.</p>
    </version>
  </bloque>
</texto></data></response>"""

BOE_META = """<response><data><metadatos>
  <fecha_actualizacion>20251220T181251Z</fecha_actualizacion>
  <titulo>Real Decreto inventado, por el que se regula   algo.</titulo>
</metadatos></data></response>"""


def test_boe_uses_last_version_and_headings() -> None:
    text = official.boe_to_text(BOE)
    heads = [ln for ln in text.splitlines() if ln.startswith("==")]
    assert heads == [
        "== Preámbulo ==",
        "== CAPÍTULO I — Disposiciones inventadas ==",
        "== Artículo 1. Objeto ==",
        "== ANEXO — Anexo inventado ==",
    ]
    paras = text.strip().split("\n\n")
    assert "Texto VIGENTE con énfasis." in paras
    assert "a) apartado inventado;" in paras
    assert "Tabla 1. Ejemplo" in paras and "Clase | Valor" in paras
    for junk in ("ANTIGUO", "FIRMA INVENTADA", "Nota al pie"):
        assert junk not in text


def test_boe_metadata() -> None:
    title, published = official.boe_metadata(BOE_META)
    assert title == "Real Decreto inventado, por el que se regula algo."
    assert published == date(2025, 12, 20)
    assert official.boe_permalink("BOE-A-1").endswith("act.php?id=BOE-A-1")


WEB = """<html><head><title>x</title><script>var cookieBanner = 1;</script></head><body>
<header><nav><a href="/">Inicio</a> Menú principal</nav></header>
<div id="cookie-consent">Aceptar cookies</div>
<main id="content" role="main">
  <div class="breadcrumb">Inicio / Drones</div>
  <aside>Barra lateral</aside>
  <div class="ultima-modificacion"><p>Última modificación: Viernes, 23 Enero 2026</p></div>
  <span class="field-content"><div>
    <h1>Registro inventado</h1>
    <p>Para volar un dron inventado hay que registrarse como <strong>operador</strong>, aunque sea <a href="/x">de ocio</a>.</p>
    <h2>Requisitos</h2>
    <ul><li>Tener más de 16 años inventados
        <ul><li>y una cuenta inventada</li></ul></li><li>Pagar nada</li></ul>
    <h3>Detalle</h3>
    <table><tr><th>Clase</th><th>Peso</th></tr><tr><td>C0</td><td>250 g</td></tr></table>
    <form><p>Formulario de búsqueda</p></form>
    <h2>Sin cuerpo</h2>
  </div></span>
</main>
<footer><p>Pie de página legal</p></footer>
</body></html>"""


def test_web_main_content_and_nav_removal() -> None:
    page = official.web_to_page(WEB)
    assert page.h1 == "Registro inventado"
    assert page.published == date(2026, 1, 23)
    lines = page.text.strip().split("\n\n")
    assert "== Requisitos ==" in lines
    assert "=== Detalle ===" in lines
    assert (
        "Para volar un dron inventado hay que registrarse como operador, aunque sea de ocio."
        in lines
    )
    assert "- Tener más de 16 años inventados" in lines and "- y una cuenta inventada" in lines
    assert "Clase | Peso" in lines and "C0 | 250 g" in lines
    assert "Registro inventado" not in page.text  # the h1 is the title, not a heading
    assert "Sin cuerpo" not in page.text  # a heading without a body is dropped
    for junk in (
        "Menú principal",
        "cookies",
        "Barra lateral",
        "Inicio /",
        "Pie de página",
        "Formulario",
        "Última",
    ):
        assert junk not in page.text


def test_web_headings_shift_to_the_pages_top_level() -> None:
    html = "<main><h1>T</h1><h3>Uno</h3><p>a</p><h4>Dos</h4><p>b</p><h3>Tres</h3><p>c</p></main>"
    heads = [ln for ln in official.web_to_page(html).text.splitlines() if ln.startswith("==")]
    assert heads == ["== Uno ==", "=== Dos ===", "== Tres =="]


def test_web_falls_back_to_body_without_main() -> None:
    page = official.web_to_page("<body><div><p>Solo cuerpo.</p></div></body>")
    assert page.text.strip() == "Solo cuerpo."


def test_short_text_is_refused() -> None:
    with pytest.raises(LookupError, match="under 300"):
        official.require_min_text("web:example/x", "corto " * 10)
    assert official.require_min_text("web:example/x", "largo " * 100)


def test_manifest_reads_every_official_section(tmp_path: Path) -> None:
    mf = tmp_path / "m.toml"
    mf.write_text(
        """
[[eurlex]]
celex = "02019R0947-20250501"
title = "T"
topics = ["dron"]

[[boe]]
id = "BOE-A-2024-11377"
topics = ["dron"]

[[web]]
base = "https://example.org/"
author = "A"
license = "L"
language = "es"
kind = "aesa"
topics = ["dron"]
pages = ["/es/uno", { path = "/es/dos", title = "Dos" }]
""",
        encoding="utf-8",
    )
    m = cine_corpus.read_manifest(mf)
    assert [e.key for e in m.eurlex] == ["eurlex:02019R0947-20250501"]
    assert [e.key for e in m.boe] == ["boe:BOE-A-2024-11377"]
    assert [e.key for e in m.web] == ["web:example.org/es/uno", "web:example.org/es/dos"]
    assert m.web[0].title is None and m.web[1].title == "Dos"
    assert m.web[0].url == "https://example.org/es/uno"


def test_shipped_manifest_parses() -> None:
    m = cine_corpus.read_manifest(cine_corpus.DEFAULT_MANIFEST)
    assert len(m.eurlex) == 2 and len(m.boe) == 1 and len(m.web) == 11
    assert m.wiki  # the MediaWiki groups are untouched


ANNULLED = """<?xml version="1.0" encoding="utf-8"?>
<response><data><texto>
<bloque id="a9" tipo="precepto" titulo="Artículo 9">
  <version id_norma="BOE-A-2000-1" fecha_vigencia="20000101">
    <p class="articulo">Artículo 9. Registro inventado.</p>
    <p class="parrafo">Texto original que ya no está en vigor.</p>
  </version>
  <version id_norma="BOE-A-2001-2" fecha_vigencia="20010101">
    <p class="articulo">Artículo 9. Registro inventado.</p>
    <p class="parrafo"><strong>(Anulado)</strong></p>
    <blockquote><p class="nota_pie">Se declara la nulidad por una sentencia de prueba.</p></blockquote>
    <blockquote><p class="nota_pie">Una nota al pie cualquiera que no se guarda.</p></blockquote>
  </version>
</bloque>
</texto></data></response>"""


def test_boe_annulled_article_keeps_the_nullity_note_not_the_old_text() -> None:
    text = official.boe_to_text(ANNULLED)
    assert "== Artículo 9. Registro inventado ==" in text
    assert "(Anulado)" in text and "Se declara la nulidad" in text
    assert "ya no está en vigor" not in text
    assert "nota al pie cualquiera" not in text


EAR = b"""<?xml version="1.0" encoding="utf-8"?>
<pkg:package xmlns:pkg="http://schemas.microsoft.com/office/2006/xmlPackage">
<pkg:part pkg:name="/customXml/item1.xml"><pkg:xmlData>
<er:document pub-time="2026-01-02T00:00:00Z" xmlns:er="http://www.easa.europa.eu/erules-export"><er:toc>
<er:topic sdt-id="1" source-title="UAS.TEST.010 Invented rule" TypeOfContent="IR (Implementing rule);"/>
<er:topic sdt-id="2" source-title="AMC1 UAS.TEST.010 Invented rule" TypeOfContent="AMC to IR (Acceptable means of compliance to implementing rule);"/>
<er:topic sdt-id="3" source-title="GM1 UAS.TEST.010 Invented rule" TypeOfContent="GM to IR (Guidance material to implementing rule);"/>
</er:toc></er:document></pkg:xmlData></pkg:part>
<pkg:part pkg:name="/word/document.xml"><pkg:xmlData>
<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>
<w:sdt><w:sdtPr><w:alias w:val="topic"/><w:id w:val="1"/></w:sdtPr><w:sdtContent>
  <w:p><w:r><w:t>UAS.TEST.010 Invented rule</w:t></w:r></w:p>
  <w:p><w:r><w:t>The rule text itself, which comes from EUR-Lex instead.</w:t></w:r></w:p>
</w:sdtContent></w:sdt>
<w:sdt><w:sdtPr><w:alias w:val="topic"/><w:id w:val="2"/></w:sdtPr><w:sdtContent>
  <w:p><w:r><w:t>AMC1 UAS.TEST.010 </w:t></w:r><w:r><w:t>Invented rule</w:t></w:r></w:p>
  <w:sdt><w:sdtPr><w:alias w:val="Regulatory source"/><w:id w:val="9"/></w:sdtPr><w:sdtContent>
    <w:p><w:r><w:t>ED Decision 2000/000/R</w:t></w:r></w:p></w:sdtContent></w:sdt>
  <w:p><w:r><w:t>Keep</w:t></w:r><w:r><w:tab/><w:t>a distance from people.</w:t></w:r></w:p>
  <w:tbl><w:tr><w:tc><w:p><w:r><w:t>Class</w:t></w:r></w:p></w:tc><w:tc><w:p><w:r><w:t>Mass</w:t></w:r></w:p></w:tc></w:tr></w:tbl>
</w:sdtContent></w:sdt>
<w:sdt><w:sdtPr><w:alias w:val="topic"/><w:id w:val="3"/></w:sdtPr><w:sdtContent>
  <w:p><w:r><w:t>GM1 UAS.TEST.010 Invented rule</w:t></w:r></w:p>
  <w:p><w:r><w:t>Guidance in plain words.</w:t></w:r></w:p>
</w:sdtContent></w:sdt>
</w:body></w:document></pkg:xmlData></pkg:part></pkg:package>"""


def test_easy_access_rules_keep_only_amc_and_gm_with_headings() -> None:
    text = official.ear_to_text(EAR)
    assert "== AMC1 UAS.TEST.010 Invented rule ==" in text
    assert "== GM1 UAS.TEST.010 Invented rule ==" in text
    assert "comes from EUR-Lex" not in text  # the IR itself is skipped
    assert "ED Decision 2000/000/R" in text and "Keep a distance from people." in text
    assert "Class | Mass" in text
    assert text.count("AMC1 UAS.TEST.010") == 1  # the heading paragraph is not repeated
    assert official.ear_published(EAR) == __import__("datetime").date(2026, 1, 2)
