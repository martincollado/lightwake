# ADR-055 · Entradas de operador: aprobación, borrado y exportación

- **Estado**: propuesto (12 dic 2026). Lote 4 del operador: lo que la consola de Lightwake Cloud necesita de la base para atender a una persona (aprobar una generación en su nombre, borrar su cuenta por petición RGPD, entregarle sus datos).
- **Relación**: sigue el patrón del ADR-054 (servicios sin ruta HTTP, sesión del rol dueño, etiqueta `operator:<id>`). Usa la política de gasto del ADR-038 y los puntos de extensión del ADR-046; la consola es de Cloud (ADR-048).

## Contexto

Cloud llama a los servicios de la base con una sesión que se salta el RLS y una etiqueta de operador. Tres casos no tenían entrada propia: aprobar una generación necesitaba un actor miembro y un conjunto `managed` que solo calculaba la capa de la API (con un conjunto equivocado, la medición lo tomaría por clave propia del espacio y no cobraría); el borrado de cuenta solo existía como autoservicio (`DELETE /v1/me`); y no había exportación de los datos de una persona.

## Decisión

Todo vive en `lightwake_domain.services`, sin rutas HTTP en la base. Las tres entradas reciben una sesión del rol dueño, y el llamador confirma la transacción (si falla, la deshace entera). **Ninguna lleva un motivo en texto libre**: las filas de `audit_log` las leen los miembros del espacio y el SIEM de Enterprise, y el motivo del operador se queda en el registro de acciones de Cloud (ADR-054 §4).

### 1. `operator_entry.approve_generation_as_operator`

```python
approve_generation_as_operator(session, *, workspace_id, generation_id, operator, expected_cost,
                               ai_backend, gateway_voice) -> dict
```

- **`managed` se calcula en un solo sitio**: `ai.endpoints.instance_managed(ai_backend, gateway_voice)`. La API y el worker lo leen desde su `Settings.managed_providers` (antes duplicaban la línea `GATEWAY_KINDS if ... else frozenset()`), y la entrada de operador lo recibe por los dos ajustes que lo deciden (`AI_BACKEND` y `LITELLM_ELEVENLABS_VOICE`). Nunca se acepta un conjunto ya hecho: uno sin `.kinds` perdería la voz de la pasarela. `gateway_voice` no tiene valor por defecto y `ai_backend` debe ser `keys`, `vertex` o `litellm` (`validation_error` si no): un valor desconocido daría un conjunto vacío y la medición lo tomaría por clave propia, sin cobrar. Cloud debe pasar los mismos valores que la API de esa instancia.
- Actúa como **propietario** del espacio (rol de la etiqueta, como en `suspension`): mismas reglas de gasto que el sí del propietario (no hay límite por persona; el tope mensual sí cuenta), bajo el mismo candado del espacio, y la misma medición. Es `generations.approve` seguido de `generation_runs.enqueue_set`: una fila `generation.approved` (con `approved_by = operator:<id>`) y otra `generation.run_queued`, y un trabajo `run_generation`.
- Orden de las negativas: etiqueta o coste mal formados (`validation_error`); espacio suspendido (`workspace_suspended`); no existe en ese espacio (`not_found`); no es de las que la app ejecuta o no tiene proyecto (`generation_not_runnable`); no está presupuestada (`generation_not_budgeted`); el coste no coincide con la estimación (`cost_mismatch`, contexto `expected` y `estimated`); tope mensual (`budget`); créditos (`entitlement_denied` y su código). Con cualquier negativa no cambia nada.
- `expected_cost` se compara tras redondear a 4 decimales (la precisión de la columna). Es la defensa contra aprobar una cifra que nadie vio.

### 2. `operator_entry.delete_account_as_operator`

```python
delete_account_as_operator(session, *, user_id, operator, confirm_email) -> dict
forget_after_deletion_of(user_id, result) -> None   # después del COMMIT
```

Es `accounts.delete_account`, sin copiar nada: los mismos bloqueos (propietario único con más gente, el espacio de la instancia, los de la edición por `account_deletion_blockers`), el mismo borrado y las mismas `storage_purges` y `USER_COLUMNS`. `confirm_email` es la dirección que el operador copia de la petición y debe ser la de la cuenta (sin distinguir mayúsculas), `confirmation_mismatch` si no. Una persona **suspendida** sí se puede borrar por esta vía (por sí misma no puede, ADR-054).

- Auditoría: una fila `account.delete_by_operator` en cada espacio que la persona **solo deja** (en los que se borran con ella, el registro se va con ellos), con el **id opaco** de la cuenta como destino y la etiqueta del operador como actor. Nunca el correo: acaba de salir del registro y volver a escribirlo lo deshace.
- Después del commit, el llamador ejecuta `forget_after_deletion_of`, que es lo mismo que hace la ruta `DELETE /v1/me` (revocar las claves de pasarela de los espacios borrados y que el soporte olvide a la persona; mejor esfuerzo). Se ha movido a `accounts.forget_after_deletion` y la ruta lo usa.

### 3. `personal_data.export_personal_data`

```python
export_personal_data(session, *, user_id) -> dict   # JSON puro, sin `default=`
```

Lo que es de la persona, por secciones y **columna a columna** (nunca se vuelcan filas): su cuenta (sin el motivo de suspensión), sesiones (metadatos, sin token), inicios de sesión vinculados (proveedor, sin tokens ni hash), pertenencias a espacios, tokens MCP y claves de espacio (nombre, prefijo y fechas; nunca hash ni sal), concesiones OAuth, equipos y acceso a proyectos, preferencias y notificaciones (solo las claves de contenido propio del detalle: el extracto de un comentario ajeno o quién pidió algo se quedan fuera), sus comentarios (sin los nombres de las personas que mencionan) y, en `mentioned_in`, dónde y cuándo les mencionaron otros (id y fecha, sin el texto ajeno), hilos que abrieron o resolvieron, resúmenes que editaron, sus chats con el asistente y sus notas privadas, recibos de captura, invitaciones a su correo, su copia del proveedor de identidad, lo que hicieron (acción y fecha; **sin destino ni detalle**, que pueden nombrar a otros), generaciones que aprobaron, propuestas, enlaces de cliente (sin prefijo ni hash) y fichas de equipo que aceptaron.

**Inventario**: `personal_data.COVERAGE` asigna a cada **columna** de `accounts.USER_COLUMNS` su sección o dice por qué se omite (`mcp_oauth_codes`, secretos de minutos; `cine_note_chunks`, derivados de las notas, que sí van; los `*_name` de autores que no eran miembros, que no cuelgan de la cuenta). Un test falla si `USER_COLUMNS` gana una columna que no esté en ninguno de los dos lados (también en una tabla que ya se exporta), y otro que siembra valores centinela (hashes, sales, tokens, el correo de otra persona) y comprueba que ninguno aparece en el JSON.

## Consecuencias

- Cloud necesita en su proceso los mismos `AI_BACKEND` y `LITELLM_ELEVENLABS_VOICE` que la API de la instancia; si divergen, el cobro divergiría. Es lo único que la base no puede comprobar.
- La etiqueta del operador (su correo) queda visible para los miembros en `generations.approved_by` y `audit_log.actor`, como ya pasa con ADR-054. El trabajo encolado la lleva como `requested_by`, y el worker la pasa a la pasarela como nombre de quien lo pidió (el registro de gasto de la pasarela, que es de la instancia).
- La aprobación del operador no avisa a los propietarios del espacio (el operador es quien ve la fila `generation.approved`).
- El trabajo encolado lleva `requested_by: operator:<id>`; el worker lo trata como nombre de quien lo pidió, sin autorizar nada (autoriza el worker).
- La exportación no está en ninguna ruta de la base; el autoservicio (`GET /v1/me/export`) sería una ruta fina sobre el mismo servicio, si se decide.

## Alternativas descartadas

- **Recibir `managed` ya calculado**: Cloud podría equivocarse, que es el fallo que esto evita.
- **Un actor miembro para el operador**: no es miembro de ningún espacio; la etiqueta de operador con rol de propietario es el patrón del ADR-054.
- **Volcar filas enteras en la exportación**: un secreto nuevo en una tabla saldría solo.

## Preguntas abiertas

(a) Borrado y exportación funcionan también con una persona suspendida (ADR-054): ¿es lo que se quiere? (b) ¿Debe el autoservicio ofrecer también la exportación (`GET /v1/me/export`)? (c) ¿El operador debe avisar a los propietarios cuando aprueba en su nombre? Hoy solo queda la fila de auditoría.
