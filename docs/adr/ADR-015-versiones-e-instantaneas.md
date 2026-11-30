# ADR-015 — Versiones e instantáneas

- **Estado**: aceptado
- **Fecha**: 2026-11-22

**Qué**: En el corto de referencia hubo `planos.antes-realidad.json`, `planos.antes-tren.json` y `storyboard/antes-*`. Aquí:

- Las **viñetas tienen versiones**: muchas por plano y una activa. Las antiguas se conservan.
- Las **tomas de voz también**: varias voces por bloque (en el corto de referencia, dos voces) y una activa.
- Hay **instantáneas de proyecto**: el JSON completo con etiqueta, creado a mano o por MCP antes de un cambio grande («antes de la realidad»). Restaurar una instantánea crea una nueva, no machaca.

## Formato de la instantánea (v2, 24 nov 2026)

La instantánea guarda el documento de exportación (`lightwake/1`, ahora con el `id` de partes, planos, bloques de voz, sitios, permisos y documentos), `voice_cues`, `"snapshot_format": 2` y `rows`: un volcado literal, por tabla, de **todas** las filas del proyecto con sus UUID (sin `workspace_id`). Entran, además de lo anterior: viñetas con **todas sus versiones** (id de activo, metadatos y cuál es la activa), usos de stock, comentarios del cliente, vínculos plano-sitio/permiso/persona/equipo, personas del proyecto, filas completas de cues de sonido (activo, fundidos, ancla), bloques de voz y sus cues, marcadores, tramos de mezcla, lista de comprobación, nodos y aristas del lienzo, y el plano de cada toma. **Los activos se citan solo por id; los ficheros no se copian.**

- **Restaurar** (solo el propietario) primero guarda el estado actual y luego **concilia por id**: borra lo que la instantánea no tiene, actualiza o recrea el resto **con su UUID original**, reemplaza los hijos de plano (viñetas, usos de stock, vínculos) y solo **añade** lo que falte de comentarios del cliente, nodos del lienzo y vínculos de tomas. Una versión cuya fila de activo ya no existe se salta y se informa (`report`).
- **Compatibilidad**: una instantánea sin `snapshot_format` (v1) se importa como antes, recreando por claves naturales con ids nuevos; una de versión mayor que la conocida se rechaza.
- **Poda**: las `auto:` se limitan por proyecto (`AUTO_SNAPSHOTS_KEEP`, 20); las manuales nunca. Ver ADR-036.
