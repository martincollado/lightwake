# ADR-058 · Una voz para todo el proyecto; el autor no es el narrador

- **Estado**: propuesto (31 dic 2026)
- **Relacionado**: ADR-029 (cabina de voz), ADR-038 (roles y concurrencia)

## Contexto

Casi siempre una sola persona narra el vídeo entero, pero el narrador se ponía bloque a bloque. Además, enlazar un narrador escribía su nombre en `voice_blocks.author`, aunque quien escribe el texto y quien lo dice son personas distintas: se perdía el autor. La columna `projects.default_narrator_id` es de la migración 0070.

## Decisión

1. **Orden de resolución**, calculado al leer y nunca copiado en filas: el narrador de la toma (`voice_cues.narrator_id`), si no el del bloque, si no el del proyecto. Las vistas de estudio y de audio dan el narrador propio (`narrator`), el que se aplica (`voice_narrator`) y de dónde sale (`narrator_source`: `cue`, `block`, `project` o nulo).
2. **El autor es del texto.** Enlazar o desenlazar un narrador no escribe `author`, y escribir otro autor no desenlaza. Los datos antiguos, con el nombre del narrador copiado en `author`, no se migran: al renombrar un narrador se actualizan solo los `author` que eran exactamente su nombre anterior.
3. **`speaker` de la toma sí es quien habla**, lo mismo que su narrador, así que siguen acoplados como hasta ahora (enlazar escribe el nombre, renombrar lo reescribe, escribir otro desenlaza). El narrador del proyecto nunca se escribe ahí.
4. **Nombre de una toma o de un gasto**: `speaker` de la toma, si no el narrador que se aplica, si no `author`. La cabina de la web todavía manda `speaker`, `author` o el nombre de quien graba: cuando no hay `speaker`, hay narrador y llega uno de esos dos últimos, el servidor guarda el nombre del narrador.
5. **Archivado**: el narrador del proyecto sigue aplicándose, marcado `archived`, como en los bloques. No se puede elegir de nuevo; volver a mandar el que ya está no falla.
6. **Poner o quitar**: `PUT /v1/projects/{ref}/narrator` con `narrator_id` (nulo explícito para quitar) y `expected_updated_at` opcional, y la herramienta `set_project_narrator` del MCP. Solo proyectos de vídeo, desde `editor`, y solo narradores vivos del mismo espacio.
7. **No sale del espacio**: el formato de intercambio y `planos.json` no llevan el narrador. Las instantáneas sí lo guardan y lo restauran; las anteriores a este cambio dejan el actual.
8. En la cadena guiada, un bloque está incompleto solo si le falta el texto; que no tenga autor es un aviso que no bloquea.

## Consecuencias

- La web muestra el narrador que se aplica y de dónde sale, y el autor aparte («Escrito por…» frente a «Voz de…»). La fila «una voz para todo» está en Textos y en Sonido.
- La API confirma la transacción después de responder, así que una lectura inmediata puede llegar vieja: la web aplica la respuesta del `PUT` en vez de volver a leer.
- En datos antiguos, quitar el narrador de un bloque deja su nombre en `author`: no se puede distinguir de un autor de verdad, y se prefiere no borrar.
- La cabina ya manda el nombre de `voice_narrator`; la regla del punto 4 en el servidor queda para clientes sin actualizar.
