# ADR-032 — Normativa de dron, notas privadas y búsqueda entre idiomas en el corpus de cine

- **Estado**: propuesto (23 nov 2026; Martin aprobó ampliar el corpus)
- **Fecha**: 2026-11-23
- **Sustituye a**: —
- **Amplía**: ADR-030 (corpus de cine con pgvector)
- **Relacionado**: ADR-002 (espacios y roles), ADR-006 (la IA entra por MCP), ADR-013

## Contexto y problema

El corpus de ADR-030 tenía tres huecos:

1. **Sin normativa de dron**, cuando es la pregunta más frecuente al planificar un plano aéreo: categorías A1, A2 y A3, clases C0 a C4, distancia a personas, zonas geográficas, seguro y altura máxima.
2. **Sin sitio para las notas propias de Martin**: notas de director, ajustes de cámara y de dron, lecciones de rodaje.
3. **Una pregunta en español no llegaba a las fuentes en inglés.** Pasaba con la regla de los 180°, el tono de sala y el micrófono de corbata. Medido: hasta la pata vectorial sola prefería fragmentos en español.

Aerset ya tiene un corpus de normativa de dron, pero sus textos son PDF guardados en buckets (fuera del repositorio), troceados por párrafos. De internet solo descarga dos páginas de AESA. No se pueden reutilizar ni sus vectores (bge-m3/Gemini, otra dimensión) ni sus ficheros. Lo que sí sirve es su lista de fuentes, sus notas de licencia y la idea de su `crosslingual.py`.

## Decisión

### 1. Normativa de dron desde el origen oficial, con licencia y enlace

Tres cargadores nuevos en `lightwake_worker.cine_sources_official`, que se suman al de MediaWiki. Todos convierten el documento al formato de encabezados del troceador (`== Artículo N — Título ==`), así que un fragmento nunca cruza un artículo y la búsqueda cita el artículo.

| Origen | Cómo se descarga | Qué se carga | Licencia guardada |
| --- | --- | --- | --- |
| **EUR-Lex**, vía CELLAR de la Oficina de Publicaciones | `publications.europa.eu/resource/celex/{CELEX}` con `Accept: application/xhtml+xml` y `Accept-Language: spa`. EUR-Lex responde con un desafío anti-bots (HTTP 202); CELLAR sirve el mismo XHTML. | Reglamento de Ejecución (UE) 2019/947, consolidado a 2025-05-01. Reglamento Delegado (UE) 2019/945, consolidado a 2025-06-24 (clases C0–C6). Las versiones consolidadas se localizaron por SPARQL. | **CC BY 4.0**: el aviso legal de EUR-Lex, leído el 23 nov 2026, licencia así los textos consolidados, en el marco de la Decisión 2011/833/UE. Exige citar la fuente e indicar los cambios (aquí: convertido a texto y troceado por artículos). Sin valor jurídico; solo el DOUE es auténtico. |
| **BOE**, API de datos abiertos | `/datosabiertos/api/legislacion-consolidada/id/{id}/texto` (XML) y `/metadatos`. | Real Decreto 517/2024 (BOE-A-2024-11377): régimen jurídico de UAS, seguro (art. 8) y zonas (arts. 37 a 42). De cada bloque se toma la última versión, y las notas de nulidad o derogación se conservan: los arts. 53 a 58, anulados por el Supremo (BOE-A-2025-14308), salen como «(Anulado)» con su nota y nunca con el texto antiguo. | Reutilización con cita de la fuente. El texto consolidado se marca como informativo y lleva la fecha de su última actualización (condiciones de reutilización de boe.es, comprobadas en el aviso legal). |
| **EASA Easy Access Rules**, exportación XML | El zip «(XML)» de la página de la publicación: un paquete Word en el que un índice `er:toc` da id, título y tipo de cada tema, y cada tema va envuelto en su `w:sdt` en el cuerpo. Se lee con la stdlib. | Solo los **AMC y GM** de los Reglamentos 2019/947 y 2019/945 (revisión de junio de 2026, 168 temas, unos 988 000 caracteres), en inglés y únicos en el corpus: las reglas mismas ya entran en español desde EUR-Lex. | «Reproduction is authorised, provided the source is acknowledged» (aviso de copyright de EASA). |
| **Páginas oficiales** (AESA y EASA) | El HTML de la página, quedándose solo con el contenido principal (sin menús, pie ni banners). | AESA: categoría abierta, formación, registro, zonas geográficas, «¿Tienes un UAS?», categoría específica y eventos. La página «requisitos» es solo un índice de 243 caracteres y el cargador la rechaza. EASA (en inglés): categoría abierta, zonas geográficas, eventos y cómo se lee la normativa europea. | AESA: «Se prohíbe la reproducción … salvo que se cite la fuente» (aviso legal). EASA: «Reproduction is authorised, provided the source is acknowledged». |

- **Fuentes que no entran**:
  - **Temarios y guías en PDF de AESA**, incluida la «Guía de zonas geográficas» (Ed. 02). Necesitan un lector de PDF, es decir, una dependencia nueva. La normativa de zonas ya entra por el RD 517/2024 (arts. 37 a 42) y por la página de zonas de AESA.
  - **ENAIRE Drones**: es un visor de mapas con datos, no un texto que citar. El corpus remite a las zonas por la página de zonas de AESA y el RD 517/2024, y la app no inventa zonas (CLAUDE.md, «Realidad»).
- **Formato de la licencia**: es la del origen, tal como el origen la escribe, más el enlace a sus condiciones. Los textos legales llevan además la advertencia de que la consolidación es informativa.

### 2. Notas privadas: datos del espacio, filtradas por autor

Son dos tablas nuevas (migración `0035`; la 0034 la reservó el catálogo de equipo), y **no** se mezclan con el corpus global:

- **`cine_notes`**: `workspace_id`, `user_id`, título, cuerpo en Markdown, idioma, temas y lo que se indexó.
- **`cine_note_chunks`**: los mismos campos que `cine_chunks`, más `workspace_id` y `user_id` copiado, con su HNSW y su GIN.

Aislamiento en dos capas:

- **RLS estándar de espacio** (`ENABLE` + `FORCE`, política `workspace_isolation`): otro espacio no ve ni una fila.
- **Filtro por autor en el servicio** (`user_id = actor.user_id`), el mismo patrón que los tokens del MCP y los hilos del asistente.
  - Otro miembro del mismo espacio, incluido el propietario, no lista, no lee, no edita, no borra y no encuentra las notas.
  - A sus intentos se les responde «not found», igual que a una nota que no existe.
  - La búsqueda une, en el mismo «pool», el corpus global y `cine_note_chunks WHERE user_id = :uid`.

Ciclo de vida:

- **Al crear o editar**, se encola `index_cine_note` en la misma transacción. El worker la trocea y la embebe **en el ámbito del espacio con el rol app**: son datos del espacio y no necesitan el rol dueño.
- **Es idempotente** (sha256 de título y cuerpo, modelo y troceador). Una nota borrada mientras esperaba su job devuelve `gone`.
- **Una nota corta también se indexa**: el troceador acepta `min_chars=1` para notas.
- **Web**: «Saber de cine» → **Mis notas**, con lista, editor, estado «indexada/pendiente» y borrado. Los resultados de una nota llevan la etiqueta «Mi nota» y abren el editor.
- **API**: `/v1/cine/notes` (CRUD).
- **Notas como fichero**, públicas y con licencia: siguen siendo posibles por el manifiesto (`[[notes]]`). La plantilla está en `apps/worker/src/lightwake_worker/notes/` (README y `ejemplo.md`, que no se carga).

### 3. Tercera pata: la consulta traducida al inglés con un glosario

`lightwake_domain.cine.crosslingual.to_english` recibe la consulta y devuelve los términos ingleses de las frases del glosario que aparecen en ella, o `None`.

- **Coincidencia**: sin acentos ni mayúsculas, por palabra completa, y gana la frase más larga.
- **Qué hace la búsqueda con ella**: si hay traducción, y salvo con `lang=es`, añade dos patas sobre la consulta inglesa:
  - una léxica con la configuración `english`;
  - una vectorial con la consulta inglesa embebida.
- **Fusión**: las cuatro patas se juntan con RRF (k = 60). La respuesta trae `translated` y la web lo muestra.
- **Qué entra en el glosario**, la misma regla que Aerset y la que evita meter ruido: **solo conceptos cuya mejor fuente del corpus está en inglés**, o sinónimos españoles que las fuentes españolas no usan (por ejemplo, «micrófono de corbata» frente a «micrófono de solapa»).
  - La normativa de dron **no entra**: sus fuentes de autoridad están en español.
  - Tampoco el vocabulario que Wikipedia en español ya explica bien.
  - Si nada coincide, la búsqueda es idéntica a la de ADR-030.
- **Diversidad**: como mucho un resultado por sección y tres por fuente. Sin el tope por sección, una sola disposición larga del RD (la final segunda, sobre demostraciones aéreas) llenaba la lista y dejaba fuera el art. 8 sobre el seguro.
- **Más fuentes en español** sobre eje, raccord y sonido: «Regla de 180 grados», «Eje de acción», «Salto de eje», «Micrófono de solapa», «Micrófono de interferencia», «Ambientación sonora» y «Sonido cinematográfico».

### 4. Otros cambios

- **`cine_sources.license` pasa de 120 a 300 caracteres** en la migración 0035, que altera una tabla de la 0033 ya desplegada. La licencia de EUR-Lex no cabía en 120. Ampliar un varchar en PostgreSQL solo toca el catálogo y no reescribe la tabla.
- **El digest de una nota incluye el idioma**: cambiar solo es↔en reindexa con el stemming nuevo.
- **MCP**: con la clave compartida `MCP_API_KEY`, el actor es `mcp-api-key`, no es nadie y no ve notas. Las notas propias solo salen con un login (OAuth) o con un token personal.

## Medidas (corpus local, 23 nov 2026)

**El corpus**: 104 fuentes y 3426 fragmentos. Son 81 páginas de Wikipedia, 8 de Wikibooks, 2 reglamentos de la UE, el RD 517/2024, 7 páginas de AESA, 4 de EASA y los AMC/GM de EASA. Se cargan todas sin fallos.

**Las 14 preguntas de prueba**: para cada una se da el puesto del primer resultado que contiene el dato que la responde, buscado con un patrón sobre el texto.

| # | Pregunta | Puesto (límite 3) | Fuente |
| --- | --- | --- | --- |
| 1 | Focal para un retrato con fondo desenfocado | 1 | Distancia focal |
| 2 | Hora dorada en exteriores | 1 | Hora dorada |
| 3 | La cámara cruza el eje | 1 | Regla de 180 grados (antes: no aparecía) |
| 4 | Sonido ambiente de una localización | 1 | Sonido directo |
| 5 | Trávelin frente a panorámica | 1 | Movimientos de cámara |
| 6 | Para qué sirve el plano general | 1 | Plano (cinematografía) |
| 7 | Corregir el color de una toma | 1 | Corrección de color |
| 8 | Fotografía aérea con dron | 1 | Fotografía aérea |
| 9 | Subcategorías A1, A2 y A3 | 1 | AESA, categoría abierta |
| 10 | Clases C0 a C4 | 1 | Reg. 2019/945, anexo, parte 1 (C0: menos de 250 g) |
| 11 | Distancia a las personas en A2 | 2 | Reg. 2019/947, UAS.OPEN.030 (30 m, o 5 m a baja velocidad) |
| 12 | Zonas geográficas de UAS | 1 | RD 517/2024, art. 37 |
| 13 | Seguro de responsabilidad civil | 2 | AESA, «¿Tienes un UAS?» (el art. 8 del RD sale el 5.º con límite 10) |
| 14 | Altura máxima en la categoría abierta | 1 | AESA, categoría abierta («120m») |

**La pata inglesa**, en sondas con y sin glosario:
- «¿Cómo grabo el tono de sala?»: sin glosario devuelve tres fragmentos en español que no hablan del tono de sala. Con glosario, «Presence (sound recording)» sale el primero.
- «Medios aceptables de cumplimiento… A2»: con glosario los dos primeros son AMC de EASA; sin él, ninguno.
- «Micrófono de corbata» y «jump cut»: el resultado es el mismo con o sin glosario. En el primero, la fuente española «Micrófono de solapa» ya responde; el segundo término se escribe igual en los dos idiomas.

## Consecuencias

- **A favor**: la normativa de dron se responde citando artículo y fuente oficial. Las notas propias de Martin entran en la búsqueda sin exponerse a nadie más. Las preguntas en español alcanzan las fuentes inglesas cuando hace falta.
- **En contra**:
  - El glosario es una lista a mano que se mantiene midiendo, igual que en Aerset.
  - Los textos consolidados cambian: hay que volver a ejecutar `load` cuando se consolida una versión nueva (el sha256 decide si se reindexa).
  - Tres cargadores que dependen de la estructura HTML/XML de cada origen; los cubren tests con fixtures inventadas.
- **Privacidad**: el filtro por autor está en el servicio, no en RLS: el RLS solo conoce el espacio. Un servicio nuevo que lea `cine_notes` tiene que filtrar por `user_id`, igual que los que leen los tokens del MCP.
