# ADR-031 — Catálogo de equipo: piezas, kits, equipo por plano y papeles del dron

- **Estado**: aceptado (23 nov 2026; Martin pidió ir directo)
- **Fecha**: 2026-11-23
- **Relacionado**: ADR-002 (espacios y RLS), ADR-003 (una capa de servicios), ADR-013 (aprobaciones), ADR-019 (propuestas), ADR-028 (derivadas), Aerset

## Contexto y problema

Martin: el catálogo de equipo es «súper importante». Hoy el plano solo tiene `camera` (texto libre) y `rig`, y la lista «Antes de salir» de la guía es texto que se escribe a mano. Así pasan tres cosas:

- Nadie sabe con qué objetivo se rueda un plano, ni qué filtro hace falta.
- Se sale con una batería sin cargar o una tarjeta sin vaciar.
- Se vuela un dron sin mirar qué subcategoría le toca (A1, A2 o A3) ni si el registro de operador o el seguro siguen en vigor.

Aerset ya resolvió el lado del dron: la flota, el registro, el seguro como documento con caducidad y el régimen de la categoría abierta según la clase y el peso. Lightwake lo reutiliza y lo amplía al resto del equipo de rodaje.

## Decisión

**1. El equipo es del espacio, no del proyecto.** La misma cámara sirve para todos los proyectos. Hay seis tablas, todas con `workspace_id` y RLS (`ENABLE` + `FORCE` y la política estándar):

| Tabla | Qué es |
|---|---|
| `gear_items` | Una pieza física: categoría, nombre, marca, modelo, número de serie, estado, fecha de compra, notas, foto (un `asset` con sus derivadas, ADR-028) y ficha técnica (`specs`, JSONB). Lo que las reglas consultan va en columnas: `drone_class`, `weight_g`, `aircraft_registration`, `charge_cycles`, `cycle_limit`, `firmware_version`, `firmware_checked_on` y `next_service_on`. |
| `gear_kits` + `gear_kit_items` | Maletas reutilizables («kit dron costa», «kit entrevista»). |
| `shot_gear` | Con qué piezas se rueda cada plano, en orden. |
| `gear_maintenance` | El historial de cada pieza: firmware, revisión, reparación, limpieza, calibración o comprobación. Una entrada de firmware actualiza la versión de la pieza, y una revisión con `next_due_on` mueve su próxima revisión. Lo hace el servicio, no un disparador. |
| `gear_documents` | Registro de operador, certificados de piloto A1/A3 y A2, y seguros, con titular, número, emisor y caducidad. `item_id` nulo significa que cubre toda la operación del espacio; con valor, que cubre una sola pieza. |

Categorías: cámara, objetivo, dron, batería, tarjeta, micrófono, grabadora, trípode, gimbal, luz, filtro y accesorio. Estados: lista, revisar, en reparación, perdida y retirada.

**2. Un kit se expande al asignarse.** Asignar un kit a un plano añade sus piezas. El plano no guarda el kit, así que cambiar un kit nunca reescribe los planos ya preparados.

**3. Lo calculado no se guarda** (regla de la casa). Se calcula al leer, con funciones puras en `lightwake_domain/gear.py`:

- **El régimen del dron.** Se copia la lógica de Aerset . Por debajo de 250 g, A1. C1, A1. C2, A2 (a 30 m de personas, 5 m en baja velocidad) o A3. C3, C4 y los que no tienen clase y pesan 250 g o más, solo A3. Desde 25 kg, fuera de la categoría abierta. Los requisitos son los mismos que en Aerset: registro de operador a partir de 250 g o con cámara, certificado A1/A3 o A2, identificación remota y seguro de RC donde lo pide el art. 8.2 del RD 517/2024 (A2 y específica). **Nombra el régimen y nunca da permiso.** Las zonas geográficas (ENAIRE Drones), la noche y la operación concreta siempre quedan como «compruébalo».
- **Avisos de mantenimiento**, con los mismos horizontes que Aerset:
  - Revisión vencida, o que vence en 30 días o menos.
  - Firmware sin comprobar en 90 días, o nunca comprobado, en drones, cámaras y gimbals.
  - Ciclos de batería al 90 % del límite o por encima de él. Sin límite escrito no hay aviso: no se inventa uno.
  - Documento caducado, que caduca en 30 días o menos, o sin fecha (sin fecha nunca cuenta como en vigor).
  - Piezas en reparación o perdidas que tienen planos pendientes asignados.
- **La lista «Antes de salir».** Se genera a partir del equipo de los planos de una fecha, con la misma pertenencia por fecha que el plan del día. En la guía, que es de todo el proyecto, se toman los planos pendientes. Cada categoría aporta sus líneas: cargar baterías (con sus ciclos), vaciar y formatear tarjetas en la cámara, meter el ND o el polarizador que pide el plano, pilas y protector de viento del micro, firmware y mapa de zonas del dron, número de operador visible en la aeronave… Las líneas son claves de i18n con parámetros, no frases guardadas. La guía las pone detrás de las que se escriben a mano.
- **Conflictos en el plan del día.** Se suman a los que ya hay:
  - Pieza asignada en reparación, perdida o retirada.
  - Dron sin clase o sin peso (por comprobar).
  - Registro de operador que falta o está caducado en la fecha del rodaje (como en Aerset, la fecha que cuenta es la del rodaje, no la de hoy).
  - Certificado de piloto que falta para la subcategoría.
  - Seguro que falta si la subcategoría lo pide.
  - Plano de dron sin permiso de tipo dron enlazado: zonas por comprobar.

**4. La ficha del plano enseña el equipo.** Se ve la cámara, el objetivo con su focal y apertura («24–70 mm f/2.8»), el filtro y el dron con su régimen. El campo libre `camera` se queda: sigue diciendo el encuadre o el movimiento; el equipo dice con qué se rueda. La guía y la ficha de MCP (`view_shot`) llevan el equipo de cada plano.

**5. La IA consulta y propone, y Martin aprueba.** El MCP suma estas herramientas:

- De lectura: `list_gear`, `view_gear`, `gear_alerts`, `gear_checklist`, `drone_check` y `gear_catalog`.
- `upsert_gear`, una escritura en lote e idempotente por `external_key` o por número de serie, para dar de alta lo que Martin dicte.
- `propose_gear`.

Asignar equipo a un plano desde la IA va **siempre por propuesta**: la operación `assign_gear` entra en el vocabulario cerrado de ADR-019 y se aplica al aceptar. No es de pago, así que la aprobación es la de las propuestas de siempre.

**6. Alta rápida.**

- **Catálogo semilla de modelos** (`lightwake_domain/gear_catalog.py`): DJI, Sony, Canon, Rode y Zoom, con specs públicas del fabricante y la URL de la ficha de cada uno. No lleva imágenes. La clase y el peso de los drones se copian del catálogo revisado de Aerset, que guarda la fuente de cada fila.
- **Lista pegada.** Una línea por pieza («2x batería Mini 4 Pro», «Sony A7 IV SN 1234567»). Se reconoce la cantidad, el modelo del catálogo y el número de serie, y se enseña una vista previa que Martin corrige antes de dar de alta. Lo que no se reconoce entra como accesorio con su nombre, nunca con specs inventadas.

**6 bis. Autocompletar la ficha con IA** (lo pidió Martin el 23 nov 2026), para cuando el modelo no está ni en la semilla ni en el catálogo de la instancia.

- **La entrada.** Al dar de alta una pieza se escribe la marca y el modelo, o se pega un enlace o el texto de la caja o de la factura. Primero se busca en la semilla y en el catálogo de la instancia, que no cuestan nada. Solo si no aparece se ofrece «Buscar la ficha con IA», con el coste estimado en el propio botón.
- **Es una generación más (ADR-013, ADR-024).** Una `Generation` de tipo `gear_specs` pasa por `presupuestada → aprobada → en curso → completada o fallida`, con su coste estimado y el real, y respeta el tope del mes. Al aprobarla se encola un trabajo `enrich_gear` y lo ejecuta el worker; nada se lanza solo.
- **El proveedor depende de las claves del espacio.** Si hay clave de Anthropic, se usa la API de mensajes con su herramienta de búsqueda web (el mismo modelo que el asistente). Si no, Gemini con grounding de búsqueda. Sin clave, o con `AI_NETWORK_ENABLED` apagado, la opción sale desactivada con su motivo («sin clave de IA», «red de IA apagada», «tope del mes alcanzado») y el alta manual sigue igual.
- **Cada campo lleva su fuente.** El resultado es una ficha propuesta, `gear_models` en estado `proposed`. Cada campo tiene su valor, la URL de donde sale, si esa fuente es la ficha oficial del fabricante y su confianza (alta, media o baja). La petición pide la ficha oficial antes que tiendas o foros.
- **Nada se guarda solo.** Martin revisa la propuesta campo a campo, con la fuente al lado, y la acepta entera o la corrige. Los campos que afectan a la normativa (peso, MTOM y clase C) salen **en rojo** si no vienen de fuente oficial; aceptarlos así es una decisión explícita y queda marcada.
- **Se reutiliza.** Una ficha aceptada entra en el catálogo de modelos de la instancia (`gear_models` en estado `accepted`) con la fecha de la búsqueda. La siguiente vez sale en la búsqueda sin gastar.
- **El mismo trabajo sirve para el firmware.** Con el modo `firmware`, busca la versión vigente de un modelo aceptado y la guarda con su fecha y su fuente. El aviso «hay firmware más nuevo» compara esa versión con la de cada pieza.
- **Desde el MCP:**
  - `enrich_gear_model` presupuesta la búsqueda; la aprobación sigue siendo de Martin.
  - `propose_gear_model` deja una ficha propuesta con sus fuentes, investigada por Claude con sus propios conectores, sin gasto en la app. Se revisa en la misma pantalla.
- **En los tests** el proveedor es falso, como en `providers.py`; nunca hay llamadas reales.

**7. En la web**, «Material» va en la navegación global. «Equipo» ya es el equipo de personas de Ajustes (E27). Pantallas nuevas:

- E60, inventario: piezas por categoría con avisos.
- E61, ficha de la pieza.
- E62, kits.
- E63, papeles del dron.
- E64, selector de equipo en la ficha del plano.

## Consecuencias

- Siete tablas nuevas en una migración (`0036_gear_catalogue`, detrás de la 0035 del corpus; la 0034 quedó sin usar), que va sola: las seis del equipo y `gear_models`, el catálogo de modelos de la instancia.
- La búsqueda con IA gasta créditos del espacio y por eso pasa por el presupuesto, la aprobación y el tope, como cualquier generación.
- La guía y el plan del día leen el equipo. Sin equipo asignado, siguen exactamente igual.
- Los textos de las reglas del dron son orientación de planificación, no asesoramiento legal, y la pantalla lo dice. Si la normativa cambia, se toca una función pura con sus tests.
- La foto de cada pieza pasa por las derivadas como cualquier otro asset. La guía no incrusta fotos de equipo.

## Alternativas descartadas

- **Equipo por proyecto.** Obliga a duplicar la cámara en cada proyecto y rompe el historial de mantenimiento.
- **Guardar el kit en el plano.** Al cambiar el kit, cambiarían planos ya rodados.
- **Generar la lista «Antes de salir» como `checklist_items`.** Duplicaría datos calculados, y se quedaría vieja al cambiar el equipo.
- **Dejar que la IA asigne equipo directamente.** Rompe ADR-019: la IA propone y Martin acepta.
