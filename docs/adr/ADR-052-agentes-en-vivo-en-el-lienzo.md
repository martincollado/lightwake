# ADR-052 · Agentes en vivo en el lienzo

- **Estado**: aceptado (3 dic 2026; diseño aprobado por Martin, frames E101a–d y M101 en el Pen). Petición de Martin: «como hace Pen […] que mientras el MCP está trabajando, o los distintos agentes trabajan sobre un lienzo, se vea en tiempo real qué está haciendo qué».
- **Relación**: amplía el ADR-038 (presencia y eventos en vivo). Se apoya en el ADR-006 (la IA entra por MCP con OAuth por persona), el ADR-019 (la IA trabaja en el lienzo con propuestas) y el ADR-040 (asistente).

## Contexto

Las personas ya se ven en el lienzo: cursor, selección, nodo que arrastran y modo seguir (ADR-038, `Presence.tsx`). Los agentes, en cambio, no se ven. Cuando Claude escribe por MCP o el asistente trabaja, los cambios aparecen de golpe, sin decir quién los hizo, dónde ni si todavía sigue trabajando.

Lo que ya hay y se reutiliza:

- **Hub**: una sala por proyecto y presencia de pares de otras réplicas por `pg_notify('lightwake_presence')`. Esa presencia caduca sola (TTL) y no necesita socket. Un agente cabe ahí.
- **Eventos de datos**: `live.emit` sale al confirmar la transacción y ya lleva `by` (persona) y `via` (`mcp`, `worker`, …).

Lo que falta:

- **Identidad**: el `Actor` no sabe qué cliente actúa. «Claude», su concesión OAuth o el token están en `mcp_oauth`, pero no llegan ni al actor ni al evento.
- **Momento**: `live.emit` va dentro de la transacción y llega junto al resultado. Para ver «empieza a trabajar» hace falta un aviso antes, fuera de la transacción.

## Decisión

### 1. El agente es un par más de la sala, sin socket

- Cada agente activo es un par con `info.kind = "agent"`. Lo publica el proceso que actúa (MCP, API del asistente, worker) en `lightwake_presence`, con su propia conexión en autocommit, nunca dentro de la transacción del cambio.
- **Identificador del par**: `agent:<concesión o token>:<sesión MCP>`. Así dos Claude de la misma persona son dos pares, y el mismo Claude no se duplica entre llamadas.
- **`info`**:
  - `name`: el nombre del cliente («Claude», «Cursor», «Asistente»). Lo declara el propio cliente al registrarse, así que se recorta a 40 caracteres, se escapa y nunca se usa como HTML.
  - `onBehalfOf`: la persona en cuyo nombre actúa (nombre y color). Se muestra siempre: «Claude · de Martin».
  - `color`: el de esa persona, para que su agente se reconozca.
- **Caducidad**: TTL corto (30 s) que se renueva con cada llamada. Sin llamadas en 30 s el agente pasa a «en espera» y a los 2 min sale de la sala. MCP no tiene «desconectar», así que solo el TTL lo saca.

### 2. Qué se cuenta, y con qué honestidad

- **Estado** (`state.activity`): `{status: working|idle, tool, label, targets[]}`.
  - `label` es una frase hecha en el servidor a partir de la herramienta: «Moviendo 3 planos», «Escribiendo la ficha de V5», «Leyendo el guion». Nunca lleva los argumentos ni el texto del modelo.
  - `targets` son los ids de los nodos o filas que toca (máximo 20).
- **Antes** de ejecutar la herramienta sale `working` con sus objetivos; **después** sale `idle`. Las lecturas también cuentan, como presencia breve («Leyendo…»).
- **Cursor**: no es un ratón real. El cliente lo coloca en el centro de los objetivos y lo desliza hasta allí, como mucho en 600 ms. Con `prefers-reduced-motion` salta sin animación.
- **Escritura**: cuando llega el resultado (`via = mcp`, `by` = la persona, más el agente), el texto nuevo de una ficha se revela con un efecto de tecleo de 1,2 s como mucho. Es una animación del cambio ya hecho y se dibuja así en el Pen. Con movimiento reducido no hay animación.
- **Privacidad**: a la sala solo llegan ids, nombre del cliente y etiqueta. Lo que el asistente le dice a una persona sigue llegando solo a ella.

### 3. Identidad de punta a punta

- **`Actor`** gana `agent: AgentRef | None` con `kind` (`mcp`, `assistant`, `worker`), `client` (nombre recortado), `grant_id` o `token_id` y `session`. Lo rellenan:
  - el MCP, con OAuth (`client_name` de la concesión), con token personal o con clave de API («API»);
  - el asistente («Asistente»).
- **`live.emit`** añade `agent` (`{peer, name}`), y el cliente sabe así qué agente hizo cada cambio.
- **`audit_log`** no cambia de formato (`actor = "mcp:<user>"`, que es lo que lee la actividad). El agente va en `detail.agent`, y la actividad dice «Claude (de Martin) movió 3 planos».

### 4. Interfaz (se dibuja primero en el Pen, página «Web · app»)

- **Cursor de agente**: la forma del de las personas con una marca de agente, la etiqueta «Claude · de Martin» y debajo la acción en curso.
- **Halo** en los nodos que toca, mientras trabaja, con el color de su persona.
- **Lista «Ahora en el proyecto»**: los agentes van con su estado («Trabajando: Moviendo 3 planos» / «En espera») y botón **Seguir**, que reutiliza el modo seguir de personas.
- **Tira de actividad del agente**: las últimas 5 acciones, que se pliega.
- En móvil no hay cursor: solo la lista y el aviso «Claude está trabajando en este proyecto».

### 5. Fases

La colaboración entre personas en un mismo lienzo ya existe (ADR-038: cursores, selección y modo seguir). Este ADR la extiende a los agentes con el mismo canal, así que una mejora de la sala sirve para los dos.


1. **MCP** (lo que pide Martin): identidad del agente, avisos antes y después de cada herramienta, el par agente en el hub, la interfaz del lienzo y la actividad.
2. **Asistente**: los mismos avisos desde su bucle de herramientas. Va después de lightwake#78, que toca el mismo código.
3. **Worker**: progreso de los trabajos largos (generaciones, dosieres) como par «Lightwake».

### 6. Seguridad del canal (revisada el 3 dic 2026)

Lo que ya hay y se comprobó en pro desde fuera: un `Origin` ajeno o la falta de `Origin` sin token se rechazan en el saludo (HTTP 403); sin sesión, o con una cookie falsa, el socket se cierra con 4401; el acceso se decide al entrar con `get_project`, igual que en cualquier ruta, y perder el acceso (equipos, miembros) cierra los sockets en todos los procesos (`access_changed` → `revoke`); `DEV_AUTH_BYPASS=false` en stg y pro.

Lo que se añade:

- **Sesión viva**: cada minuto el socket vuelve a comprobar la sesión. Si se cerró, caducó o se revocó desde otro dispositivo, se corta con 4401.
- **Tope por persona**: como mucho 16 sockets por persona y proceso, para que nadie llene la sala.
- **El agente no se puede fingir**: `activity` e `info.kind = "agent"` solo llegan por `lightwake_presence` desde procesos del servidor. Lo que mande un navegador por su socket nunca lleva `activity`, porque `clean_state` la descarta.

## Consecuencias

- **Un solo canal**: no hay WebSocket ni bus nuevo; se reutilizan la sala, el TTL y el modo seguir.
- **Compatibilidad**: una web antigua ve al agente como una persona sin cursor (pasa `info`, y `clean_state` descarta `activity`). Una web nueva con una API antigua no ve agentes.
- **Despliegue**: toca base (shared-domain, api, mcp), Cloud (imágenes de pro fijadas por digest) y web. El orden es base → Cloud → web.
- **Riesgo**: en pro, el WebSocket de larga duración detrás de Cloudflare no está verificado (ADR-038, «No verificado»). Hay que comprobarlo antes de dar la fase 1 por buena.
- **Coste**: un `pg_notify` más por llamada de herramienta, dos como mucho. Insignificante frente a la llamada.
