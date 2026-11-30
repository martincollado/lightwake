# ADR-025 — El asistente es ciudadano de primera: un especialista por etapa, visible en cada pantalla, que propone y opina sin decidir

- **Estado**: aceptado
- **Aceptado por**: Martin, 22 nov 2026 (evidencia: «acepto adr y diseño», en el chat; el diseño es la pantalla E21 de `design/lightwake.pen`)
- **Fecha**: 2026-11-22
- **Origen**: Martin, 22 nov 2026: «recuerda al asistente como first citizen de nuestra plataforma, algo parecido a hovercue». Hovercue es el proyecto de Martin para la flota de drones. Allí el patrón ya está decidido, construido y medido (su ADR-069, asistente por etapa, y su ADR-070, respuestas enriquecidas). Aquí se adopta el patrón y se adapta al rodaje. No se copian sus datos ni sus textos.
- **Relación**: amplía el ADR-019 (la IA trabaja en el lienzo por propuestas) y sustituye la pantalla E21 del README §6.0 («panel de chat dentro del proyecto»). Respeta el ADR-013 (nada de pago sin presupuesto ni aprobación), el ADR-024 (claves y gasto por espacio) y las reglas de realidad de `CLAUDE.md`.

## Contexto

Hoy la IA aparece en sitios sueltos: la barra «Pide al lienzo» (E23), la ruta `POST /v1/projects/{ref}/ask` y el MCP. No hay un sitio común, y fuera del lienzo el asistente no existe. Martin quiere que sea un actor de primera en **toda** la plataforma, como en Hovercue: presente en cada pantalla, que sepa dónde estás y qué miras, que avise sin que se lo pidan y que sea un especialista distinto según la etapa.

## Decisión

### 1. Vista híbrida, igual en todas las pantallas

- **Insignia en la barra superior**, siempre visible y sin ocupar sitio: el especialista y su estado. Por ejemplo, `◆ Director · ▲ 2 avisos`, `◆ Localizador · ◇ sin hallazgos` o `○ sin clave`. Es un botón que abre y cierra el panel (`aria-pressed`, `aria-keyshortcuts="A"`). Cada estado lleva glifo y texto, nunca solo color.
- **Avisos anclados** a la cosa de la que hablan: la tarjeta del plano en el lienzo, la fila en la tabla de planos, el pin en el mapa, el bloque de voz o el cue. Llevan glifo, rótulo (`▲ AVISO` o `◇ NOTA`), título y cifra con su fuente. Al pulsar uno, el hallazgo se abre en el panel.
- **Panel bajo demanda** a la derecha, en el sitio de la ficha lateral. Se abre con la tecla `A` y desde la insignia. Cerrado no ocupa nada. Por orden contiene:
  - qué está mirando el especialista;
  - los hallazgos, con cifra y fuente;
  - las propuestas en tarjetas;
  - la conversación;
  - la entrada, con el contador «usado/tope hoy».

  Todas sus acciones son secundarias, porque cada pantalla tiene una sola acción primaria (DESIGN §5).
- La barra «Pide al lienzo» del lienzo (E23) pasa a ser la entrada de este mismo panel cuando se está en el lienzo, con la selección como contexto. No hay dos asistentes.

### 2. Un especialista por etapa: un perfil sobre el mismo agente

Cada perfil es un prompt de sistema, un constructor de contexto y una **lista blanca de herramientas**. No hay varios servicios.

| Pantallas y etapas (§6.2) | Especialista | Qué lee | Qué puede hacer | Qué no hace nunca |
|---|---|---|---|---|
| Visión, estilo y textos (E14) | **Guionista** | Visión, ángulo, contrastes, guion de voz y fuentes | Proponer ángulo, partes, bloques de voz y frases | Inventar citas o fuentes |
| Partes, planos y lienzo (E6, E7, E8, E22–E26) | **Director** | Planos, criterios de director (`criteria.evaluate`), tiempos y orden | Proponer planos, orden, tamaños y movimientos por el vocabulario cerrado de propuestas | Aplicar sin el sí del usuario, o tocar viñetas de pago |
| Realidad, sitios, sol y permisos (E10, E11, E13) | **Localizador** | Localizaciones, sol calculado, permisos y estado de realidad | Señalar lo que está por comprobar, proponer plan B y pedir datos que faltan | Dar por comprobado un horario, teléfono, permiso, marea o coordenada, o decir que se puede rodar |
| Viñetas y gasto (E9, E18, E24) | **Director de arte** | Estilo, prompts, versiones y presupuesto | Proponer prompts y presupuestos | Lanzar una generación de pago |
| Sonido (E15) | **Montador de sonido** | Bloques de voz, cues, músicas y medidas de LUFS | Señalar huecos, solapes y niveles, y proponer cues | Fijar niveles sin medida |
| Animatic, guía y rodaje (E16, E17) | **Ayudante de dirección** | Plan del día, sol de las fechas, pendientes y lista de «antes de salir» | Ordenar por sol, señalar lo que falta antes de salir y preparar la guía | Decir «todo listo» o «puedes rodar» |

El especialista lo elige la pantalla, no el modelo. En una pantalla sin etapa (proyectos, ajustes) habla el Director con el contexto del proyecto, si lo hay.

### 3. Las cifras no las calcula el modelo

Los hallazgos salen de **funciones deterministas** del dominio, que el modelo llama como herramientas y cita con su fuente:

- criterios de director (`criteria.evaluate`);
- pendientes (por comprobar, sin coordenadas, permisos sin pedir y planos sin viñeta);
- sol (`sun.solar_day`, y si el sol queda detrás de la cámara);
- solapes de voz;
- duración contra el objetivo;
- gasto del mes.

Un hallazgo sin fuente no se pinta. El modelo resume, prioriza, conversa y propone. **Los hallazgos se ven sin clave de IA**: las funciones corren igual, y solo la conversación necesita modelo.

### 4. Nunca un veredicto

Un filtro de salida retiene frases del tipo «puedes rodar», «todo listo», «está permitido», «el permiso está concedido» o «es seguro», en español y en inglés, con un test que puede ponerse en rojo. Una respuesta retenida se ve como `▲ RESPUESTA RETENIDA` y su texto nunca se muestra. El asistente dice qué miró y con qué cifra, y la decisión es de Martin. Ningún dato de realidad pasa de `por comprobar` sin una nota con su fuente (ya lo fuerza `sanitize_changes`).

### 5. Propone, no decide

- Todo cambio llega como **propuesta** (el vocabulario cerrado de `proposals`), con una **tarjeta por cambio que se acepta o se descarta una a una**: «Aceptar» y «Descartar».
- Aceptar vuelve a validar en el servidor y hace antes una instantánea.
- Lo de pago nunca va preseleccionado ni se aplica solo (ADR-013).
- Estados de la tarjeta: `pendiente`, `✓ aplicada`, `○ descartada` (con «Deshacer») y `✕ no se puede aplicar: motivo`.

### 6. Respuestas enriquecidas y progreso en vivo

- **Markdown seguro, en un subconjunto propio** (ampliado el 24 nov 2026 a petición de Martin): párrafos, títulos, negrita, cursiva, código en línea y en bloque (con copiar), listas, tablas y citas. Enlaces e imágenes quedan como texto, el HTML se escapa y nunca `innerHTML`.
- **Herramientas de lectura** por especialista (planos, partes, sitios, sol, marea, tiempo, permisos, personas, voz, música, referencias, equipo, plan del día y resumen del lienzo), con salida acotada y el rol del usuario. Un turno puede hacer hasta 5 rondas con el modelo dentro de un mismo uso del tope, más una llamada de cierre sin herramientas cuando la última ronda propuso cambios sin decir nada (para que la propuesta llegue explicada); cada llamada se cobra y se registra. El modelo recibe la fecha del día para resolver «el sábado», «mañana». Escribir sigue siendo solo por propuesta.
- **Detener**: `POST …/turns/{id}/cancel` corta el turno; lo gastado hasta entonces se registra y el uso del tope no se devuelve.
- **NDJSON sobre la respuesta del mismo POST**, con estos eventos:
  - `step {id, text}`: textos cerrados en el código, nunca escritos por el modelo («Leyendo los planos», «Calculando el sol», «Redactando», «Comprobando la respuesta»);
  - `text {delta}`: solo frases completas que ya pasaron el filtro de veredictos;
  - `heartbeat` cada 10 s;
  - `final {message}`, con las tarjetas ya validadas;
  - `error {code, message}`.
- Las tarjetas no salen hasta el final. Si la conexión no admite streaming, el cliente cae a JSON.

### 7. Contexto de pantalla y de selección

Cada pantalla publica su contexto al asistente: el proyecto, la etapa y lo seleccionado (planos, sitio o bloque) o, a falta de selección, lo que hay bajo el ratón. El contexto va como datos delimitados y no confiables en el prompt, igual que el contenido del proyecto, con defensa frente a instrucciones escondidas en los campos.

### 8. Gasto y rastro

- **Tope diario por especialista y espacio**, configurable en Ajustes (E20). El panel enseña lo consumido. El gasto del modelo se apunta en el gasto del espacio (ADR-024).
- **Registro de cada llamada**: quién, especialista, modelo, hash del prompt, herramientas, tokens, coste y resultado.
- **Conversaciones guardadas** por proyecto y especialista, para retomarlas al volver.

### 9. Estados

| Estado | Qué significa | Hallazgos | Entrada |
|---|---|---|---|
| `activo` | Funciona con normalidad | Se ven | Habilitada |
| `sin clave` | El espacio no tiene clave de IA | Se ven, porque son deterministas | Deshabilitada, con el enlace a Ajustes |
| `tope` | Se agotó el tope diario | Siguen valiendo | Deshabilitada |
| `sin red` | La instancia tiene la red de IA apagada | Se ven | Deshabilitada |
| `apagado` | El asistente no está disponible | — | Deshabilitada |

### 10. Orden de construcción

1. **Fase 0, el armazón común**: insignia, avisos anclados, panel y tecla `A`; perfiles; hallazgos deterministas; filtro de veredictos; NDJSON; tarjetas; topes y registro.
2. **Director** (lienzo, planos y ficha).
3. **Localizador**.
4. **Ayudante de dirección**.
5. **Guionista**.
6. **Montador de sonido**.
7. **Director de arte**, con la fase 4 del roadmap.

Cada fase cierra el flujo completo, con tests que usan un modelo falso y que pueden fallar.

## Descartado

- **Columna lateral fija**: quita sitio al lienzo y a la tabla siempre, y aleja los avisos de lo que señalan.
- **Barra de comando inferior en todas las pantallas**: choca con la barra de herramientas del lienzo, y no cabe una propuesta con sus tarjetas.
- **Un servicio o agente por especialista**: duplicaría topes, rastro y herramientas. Basta con un perfil por etapa.
- **Que el asistente aplique cambios solo**: va contra el ADR-019 y el ADR-013.

## Consecuencias

- **Base de datos:** tablas nuevas para las conversaciones (`assistant_threads` y `assistant_messages`, con `workspace_id` y RLS) y para el consumo diario por especialista. Es una migración aditiva, sola en su rama.
- **API:** `GET /v1/projects/{ref}/assistant/{specialist}/findings` y `POST /v1/projects/{ref}/assistant/{specialist}/messages` (JSON o NDJSON), más el estado y el consumo. La ruta `/ask` se mantiene como atajo del Director.
- **Web:** `AssistantBadge`, `AnchoredFindings`, `AssistantPanel`, `ProposalCards`, `RichText` y `useAssistant`, montados en el layout de todas las pantallas. DESIGN.md recibe la sección del asistente.
- La tecla `A` queda reservada para el asistente en toda la aplicación.

## No verificado

- Que Anthropic emita el texto por partes con las herramientas activas sin retrasar el primer evento.
- La tasa de hallazgos útiles frente a ruido de los criterios de director, sin un proyecto real medido.
- La resistencia a inyección de instrucciones desde campos del proyecto.
