# Notas propias para el corpus de cine

Dos maneras de añadir notas tuyas (de director, ajustes de cámara y de dron, lecciones de rodaje) a
lo que encuentra «Saber de cine» y la herramienta `cine_search` del MCP.

## 1. Desde la web: privadas (la recomendada)

«Saber de cine» → **Mis notas** → «Nueva nota».

- **Solo tú** las ves y las encuentras. Ningún otro miembro del espacio, ni el propietario, las lista
  ni las ve en una búsqueda (ADR-032).
- Al guardar, el worker las trocea e indexa solas (job `index_cine_note`); en unos segundos salen en
  las búsquedas con la etiqueta «Mi nota».
- Se escriben en Markdown. Cada `## Título` es una sección: el buscador cita la sección que encaja.
- Viven en la base de datos de la instancia, no en el repositorio.

## 2. Como fichero: compartidas en el corpus de la instancia

Para notas que quieras publicar con licencia abierta (por ejemplo, una guía de rodaje del equipo).

1. Copia `ejemplo.md` a `notes/<nombre>.md` y escríbela. Nada de datos de proyectos reales,
   personas o lugares privados: lo que va aquí acaba en el repositorio y en el corpus que ven
   todos los miembros.
2. Añade una entrada `[[notes]]` en `../cine_manifest.toml`:

   ```toml
   [[notes]]
   file = "notes/<nombre>.md"
   key = "notes:<nombre>"
   title = "Título de la nota"
   author = "Tu nombre"
   license = "CC BY 4.0"
   license_url = "https://creativecommons.org/licenses/by/4.0/"
   url = "https://…"          # dónde se puede leer (tu web, el repositorio público…)
   language = "es"
   topics = ["dron", "luz"]
   ```

3. Cárgala: `python -m lightwake_worker.cine_corpus load --only notes:<nombre>`.

`ejemplo.md` es solo una plantilla: no está en el manifiesto y no se carga.

## Cómo escribir una nota que se encuentre bien

- Una idea por sección, con un título que diga de qué va («Viento y dron en costa», no «Varios»).
- Los datos concretos, tal cual: «ISO 100, 1/50 s a 25p, ND16». El buscador encuentra números y siglas.
- Escribe en el idioma en el que vas a preguntar. Las preguntas en español encuentran mejor el texto en español.
- No inventes datos de realidad (horarios, permisos, normas). Si es una norma, enlaza la fuente: el
  corpus ya tiene el Reglamento (UE) 2019/947, el Real Decreto 517/2024 y las guías de AESA.
