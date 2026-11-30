# ADR-036 — Borrados con instantánea automática y cascada explícita

- **Estado**: aceptado (24 nov 2026; decisión del equipo del dueño; instantánea completa y poda añadidas el mismo día)
- **Fecha**: 2026-11-24
- **Relacionado**: ADR-014 (códigos derivados), ADR-015 (instantáneas), ADR-028 (originales intactos), README §5.2 (cobertura del MCP)

## Contexto y problema

Hasta ahora nada podía borrar partes, planos, localizaciones, permisos, personas ni documentos del proyecto: ni servicio, ni ruta, ni herramienta del MCP, ni operación de propuesta. Un borrado arrastra viñetas, tomas y voz, y renumera los códigos visibles, así que no se podía inventar dentro de una herramienta. Hacía falta una regla única.

## Decisión

1. **Borrar = instantánea automática del proyecto y, justo después, el borrado, todo en una transacción.** La instantánea usa el servicio de ADR-015 (`created_by` = vía del actor) y su etiqueta dice qué se borró: `auto: before deleting shots 1.2, 1.4`. Se hace **una vez por llamada**. Si nada de lo pedido existe, no se hace instantánea (no hay nada que deshacer). Si la transacción falla, la instantánea se deshace con ella.
2. **Solo editor o propietario** (`actor.write()`). Deshacer con `restore_snapshot` sigue siendo del propietario (ADR-015).
3. **Lote e idempotente.** Cada servicio recibe una lista de referencias; lo que ya no existe vuelve en `missing`, no es un error. Referencias: plano = código (`1.2`) o id; parte = número o id; sitio = id, slug o nombre exacto; permiso = id o entidad; persona = id o nombre; documento = id o título. Un nombre ambiguo se rechaza (hay que usar el id). Máximo 500 por llamada.
4. **Los ficheros en almacenamiento no se tocan jamás.** Solo se borran filas: un activo puede estar compartido (ADR-028). Las filas `assets` de viñetas borradas quedan sin dueño; limpiarlas es otro asunto.
5. **Servicios** en `lightwake_domain/services/deletes.py` (`delete_shots`, `delete_parts`, `delete_locations`, `delete_permits`, `delete_people`, `delete_documents`). La API (`DELETE /v1/projects/{ref}/{shots|parts|locations|permits|people|documents}` con cuerpo `{refs: [...]}`, y `with_shots` en partes) y el MCP (`delete_*`, ámbito de escritura) son envoltorios finos. La respuesta lleva `deleted`, `missing`, `snapshot_id`, `snapshot_label`, `undo` y `cascade` (recuentos de lo arrastrado).

## Reglas de cascada

Se apoyan en las claves foráneas (`ON DELETE CASCADE` o `SET NULL`) y el servicio cuenta lo que arrastra para decirlo.

| Se borra | Se va con ello | Se queda, desvinculado | No se toca |
|---|---|---|---|
| **Plano** | Viñetas (versiones), usos de stock, equipo por plano, vínculos con sitios, permisos y personas, comentarios del cliente sobre él, nodos del lienzo que lo señalan (y sus aristas) | Tomas (`shot_id` a nulo; conservan valoración, mejor y puesto en el montaje) y cues de sonido (`anchor_shot_id` a nulo) | Bloques de voz, cues y tomas de voz (cuelgan del bloque, no del plano); referencias; la pieza de equipo; los activos |
| **Parte** | Su nodo del lienzo; con `with_shots`, sus planos con la regla anterior | | El resto de partes |
| **Sitio** | Vínculos plano-sitio y nodos del lienzo | Los planos (sin ese sitio) | No hay caché de sol en BD (se calcula) y el tiempo se cachea por celda de rejilla, no por sitio |
| **Permiso** | Vínculos plano-permiso y nodos del lienzo | Los planos | No hay relación permiso-sitio en el modelo |
| **Persona** | Vínculos plano-persona | Los planos | |
| **Documento** | Nodos del lienzo | | |

- **Parte con planos**: se rechaza (`conflict`, con los códigos) salvo `with_shots=true`. En ese caso se aplica la regla de planos sin segunda instantánea.
- **Lista de comprobación**: los elementos son del proyecto (o plantilla), no de un plano; no hay nada que arrastrar.
- **Personas del espacio** (`project_id` nulo): se rechazan, porque las comparten otros proyectos.

### Órdenes: densas en planos, con huecos en partes

- Los planos de cada parte quedan **densos** (1..n) tras borrar, en la misma transacción, igual que `move_shots`. Los códigos de los planos siguientes cambian a propósito (ADR-014); los vínculos van por UUID.
- Los **números de parte no se compactan**: son una numeración escrita por la autora (puede haber una parte 5 sin la 4 desde `upsert_parts`), y compactarlos cambiaría el código de todos los planos posteriores y los nombres de fichero exportados. Quedan huecos y es válido.
- De los vínculos plano-sitio que quedan se renumera el orden, y el primero pasa a ser el principal.

## Deshacer: qué trae de vuelta la instantánea

Desde el formato 2 de instantánea (ADR-015) `restore_snapshot` deja el proyecto como estaba, **con los mismos UUID**, y todo lo que apunta a ellos se reengancha:

- **Vuelve**: partes, planos, sitios, permisos, documentos, personas del proyecto, bloques de voz y sus cues, cues de sonido (con su activo, fundidos y **ancla al plano**), marcadores, tramos de mezcla, lista de comprobación; de cada plano, **todas las viñetas con sus versiones y la activa**, los usos de stock, los vínculos con sitios, permisos, personas y equipo; los **comentarios del cliente**; las **tomas vinculadas** (`shot_id` solo se rellena si la toma sigue sin plano) y los **nodos y aristas del lienzo** que se fueron con una fila (los que siguen en el lienzo no se tocan).
- **Los demás planos no se recrean**: la restauración concilia por id (borra lo que la instantánea no conoce, actualiza o recrea el resto), así que las viñetas, tomas y nodos de los planos que no se borraron se conservan.
- **Lo que no vuelve**: los ficheros no se copian nunca. Si la fila `assets` de una versión ya no existe, esa versión se salta y la respuesta la cita (`report.skipped`, `report.missing_assets`); si era la activa, pasa a serlo la versión más reciente que sí volvió (`reactivated_frames`). Una instantánea guarda el estado **de ese momento**: viñetas o comentarios añadidos después de ella se pierden al restaurar (la instantánea de seguridad «before restoring…» que se guarda antes de restaurar los conserva). Tampoco vuelven las tomas de voz de bloques que se borraron después, ni las filas `assets` borradas.
- **Instantáneas antiguas** (formato 1, sin `rows`) siguen restaurándose como antes: recrean el contenido por claves naturales y **con ids nuevos**, por lo que pierden viñetas, usos de stock, comentarios, personas y enlaces. El diálogo de la web no distingue; la etiqueta de las antiguas no cambia.

## Poda de instantáneas automáticas

Las instantáneas cuya etiqueta empieza por `auto:` (las de los borrados) se podan **en la misma transacción que crea la nueva**: se conservan las `AUTO_SNAPSHOTS_KEEP` más recientes por proyecto (por defecto 20, mínimo 1; la recién creada nunca se poda). Las manuales y las demás automáticas por otras vías (`before restoring…`, `before guide progress import`, propuestas aplicadas) **no se podan nunca**. Las instantáneas llevan ahora un JSON mucho mayor (filas completas), por eso el tope.

## Permisos

Borrar es de editor o propietario; **restaurar sigue siendo solo del propietario** (`actor.admin()`), porque pisa el estado actual. Para que el editor sepa a quién acudir, la respuesta de cada borrado lleva `snapshot_label` y `undo` («el propietario puede deshacerlo restaurando la instantánea X»), y el diálogo de la web y las descripciones del MCP lo dicen en español e inglés.

## Consecuencias

- **A favor**: un solo camino para borrar, con red de seguridad real (vuelve todo lo que el borrado arrastró) y reglas escritas; el MCP y la web ya pueden corregir un proyecto sin tocar la base de datos.
- **En contra**: cada borrado guarda un JSON con las filas del proyecto (acotado por la poda); restaurar sigue siendo un acto del propietario; una restauración es un viaje en el tiempo completo del contenido del proyecto, no un deshacer quirúrgico de solo lo borrado.
- **Web**: botón «Borrar» con confirmación que avisa de la instantánea en la ficha del plano, en la parte (al filtrar por parte), en la ficha del sitio, en permisos y en textos. No hay página de personas, así que allí no hay botón.
- **Preguntas abiertas resueltas** (24 nov 2026): viñetas, personas y vínculos de tomas **sí** van en la instantánea (formato 2); la poda de automáticas **sí** existe (20 por proyecto). Sigue abierto: borrar los activos huérfanos con una acción aparte y explícita; recuperar voz (tomas de bloques borrados) y restaurar solo lo borrado, sin el viaje completo.
