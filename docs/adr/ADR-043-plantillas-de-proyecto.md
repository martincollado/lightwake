# ADR-043 — Plantillas de proyecto

- **Estado**: propuesto
- **Fecha**: 2026-11-28
- **Sustituye a**: —
- **Relacionado**: ADR-007 (fotos), ADR-036 (borrados con instantánea), ADR-038 (acceso por proyecto), README §11 Fase 7 punto 2

## Contexto y problema

Un proyecto vacío intimida. La Fase 7 pide una galería de plantillas al crear un proyecto: corto, documental, pieza de marca, viaje o familia, videoclip y sesión de foto, cada una con brief, partes, planos de ejemplo, criterios, lista «antes de salir» y lienzo colocado. Este ADR cubre solo el backend (dominio, migración, API y MCP); la interfaz (E93 y M93) espera la aprobación del dueño.

El contenido de ejemplo no puede confundirse con el trabajo real: no debe salir en la guía de rodaje ni en el dosier, y tiene que poder borrarse de una vez.

## Decisión

- **Motor: el importador de intercambio, no uno nuevo.** Cada plantilla es un fichero JSON en `lightwake_domain/template_data/` con la forma `lightwake/2` (la que ya lee `exchange.import_project`: proyecto, partes, planos, bloques de voz, documentos y listas) más una cabecera `template` y un bloque `brief`. `create_project_from_template` carga el fichero, aplica las opciones, llama a `import_project` y después escribe el brief, aplica las listas plantilla del espacio (igual que `POST /projects`) y coloca el lienzo por partes. El importador v0 (`planos.json`) no sirve: no lleva fotos, listas, documentos ni tamaño de plano. Cambio mínimo en el importador: un plano sin `reality` entra como `to_check`.
- **Catálogo calculado de los ficheros** (`project_templates.catalogue()`): id, tipo (vídeo o foto), nombre, descripción, partes, planos y duración orientativa. «En blanco» es la primera entrada y equivale a `POST /projects` (con `kind` opcional).
- **Opciones**: `example_shots`, `voice_texts`, `checklists`, `brief` (el esqueleto y las tres preguntas del director) y `criteria` (todas activadas por defecto), más `kind` solo para «en blanco».
- **Planos de ejemplo: columna `shots.is_example`** (migración 0050, en su propia PR, `NOT NULL DEFAULT false`: todo plano existente es real). Se respeta al crear. En un plano existente solo baja: un cambio real de un valor (o de la realidad, por `set_reality`) lo pone a falso; reenviar el plano sin cambios no (un formulario que manda todos los campos no lo adopta), y un cliente no puede volver a subirlo. `export_project` lo incluye; `ShotIn` lo acepta, así importar y restaurar siguen funcionando (la restauración de formato 2 copia filas, así que las marcas vuelven).
- **Exclusión**: `build_guide_data` y `build_dossier_data` (puras, con varios llamadores) quitan los planos con `is_example` al empezar (`lightwake_domain.examples.without_examples`); el documento del dosier lleva el campo en su lista de claves permitidas. La página del cliente compartido (`share.public_view`, y sus marcas y viñetas por código) y el manifiesto del paquete de Resolve (`runner_packages`) tampoco los llevan. La exportación completa, las instantáneas, el asistente, el estudio de voz y el plan del día ven todos los planos.
- **Borrado en bloque**: `deletes.delete_example_shots` reúne los ids marcados y delega en `delete_shots` (instantánea automática, renumeración, cascada y archivo de hilos). Sin ejemplos no hace nada ni toma instantánea.
- **Contenido**: inventado, genérico, en español y de oficio (cobertura, ritmo, sonido real). Ningún plano afirma sitio, permiso, hora ni coordenadas: todos `to_check`. Las preguntas del director (emoción final, idea en una línea y lo que se queda fuera, con redacción propia) van como documento `vision` con sus tres epígrafes (sin respuesta, para que la cadena no lo dé por hecho) y los criterios como documento `note` del proyecto («Criterios del director»); los criterios del espacio (`director_criteria`) son del espacio entero y una plantilla no los toca.
- **API**: `GET /v1/templates`, `POST /v1/projects/from-template` y `DELETE /v1/projects/{ref}/shots/examples`, con la autenticación y los roles de crear proyecto y de borrar planos (editor o propietario). **MCP**: `list_templates` (`lightwake:read`), `create_project_from_template` y `delete_example_shots` (`lightwake:write`).
- Todo corre con el rol de la app dentro del ámbito del espacio (RLS); nada usa `POSTGRES_USER`.

## Alternativas descartadas

- Ampliar el importador v0: no puede expresar fotos, documentos ni listas, y su forma es la de un fichero de mano.
- Plantillas en base de datos o editables por el espacio: pide tablas, RLS, interfaz y migraciones para un catálogo que cambia con el código. Las plantillas propias siguen en la hoja de ruta.
- Un campo `source` o una tabla de planos de ejemplo aparte: dobla el modelo del plano; una columna booleana basta.
- Filtrar en `export_project`: lo leen la web, las instantáneas y el asistente, que necesitan ver los ejemplos.
- Criterios por proyecto como filas de `director_criteria`: son del espacio.

## Consecuencias

- Migración 0050 aditiva; las exportaciones llevan `is_example` en cada plano.
- Las duraciones orientativas (cortometraje 9 min, documental 7, pieza de marca 50 s, viaje 3,5 min y videoclip 3,5) salen de la suma de los planos de ejemplo.
- **Catálogo en dos idiomas** (28 nov 2026, #57): los ficheros en español están en `template_data/` y los mismos documentos traducidos al inglés en `template_data/en/` (nombre, descripción, partes, planos de ejemplo, textos de voz, visión, criterios y listas). El `locale` de la petición elige el catálogo; una prueba exige que ambos tengan las mismas claves, códigos y cifras, para que no se separen.
- Siguen viendo los ejemplos el plan del día y el estudio de voz (que coloca la voz sobre los planos): se decidirá con la interfaz si deben excluirse también.
- Escribir un criterio de proyecto en un documento `note` depende de que el asistente lea los documentos (los lee el perfil de redacción); si el dueño quiere criterios activables por proyecto, hará falta otro ADR.
