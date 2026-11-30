# Estudio de voz: plan de implementación

- **Estado**: propuesta para revisar (23 nov 2026). No se implementa nada hasta que se apruebe.
- **Especificación**: [`estudio-de-voz.md`](estudio-de-voz.md). **ADR**: [ADR-029](adr/ADR-029-grabar-la-voz-en-el-navegador-sin-perdida.md).
- **Incorpora** lo útil del borrador de la sesión principal (`docs/estudio-voz.md` y su ADR, sin commit): modo bucle, pitidos ajustables, pico real, escucha a igual nivel, riesgos de Chrome y Safari y criterios de aceptación.
- **Base**: la rama `feat/phase-1` en `e4a9cfe`. Antes del paso 1, esta rama (`claude/estudio-voz-spec-7c2a5f`) se rebasa sobre ella, y `design/estudio-voz.pen` se fusiona dentro de `design/lightwake.pen` (decisión 7 de Martin).

## Reglas de todos los pasos

- **Una rama por paso** y un PR por paso. La migración va **sola** en su PR (CLAUDE.md).
- **Cada paso deja `task verify` en verde** (ruff, ty con trinquete y pytest contra PostgreSQL real). `task verify` incluye también `lint-web` y `test-web`.
- **Tests primero**: cada paso lista sus tests. Los de dominio son puros; los de servicios, API y MCP van contra PostgreSQL con RLS (`lightwake_domain.testing`).
- **Sin datos del corto de referencia en el repositorio**: los tests usan `fixtures/example` o datos sintéticos. Un test opcional contra el `planos.json` real solo corre si el SSD está montado, como los que ya existen.
- **Commits en inglés y sin trailers**. Se hace commit solo cuando Martin lo pide.
- **Choques**: cada paso dice con qué ficheros de la sesión de medios (ADR-028: worker, derivadas, audio) puede chocar. La regla general: no se toca `handlers/derive.py`, `media_audio.py`, `media_image.py`, `derivatives.py` ni `services/derivatives.py`; si hace falta algo de ahí, se pide a esa sesión o se espera a que fusione.

## Mapa de choques con la sesión de medios (ADR-028)

Ficheros que esa sesión ha tocado entre `f3bd422` y `e4a9cfe`, o que tocará en sus pasos siguientes:

| Fichero | Riesgo | Qué hacemos |
| --- | --- | --- |
| `apps/api/alembic/versions/` (siguiente número, `0032`) | **Alto**: los dos necesitamos una migración | Reservar el número con esa sesión antes del paso 1. Si ella ya tomó `0032`, el estudio usa el siguiente y su `down_revision` |
| `packages/shared-domain/src/lightwake_domain/persistence/models.py` | Medio: añadimos `VoiceCue` y columnas a `VoiceTake`; ella añadió `AssetDerivative` | Cambios en zonas distintas del fichero; rebasar justo antes de abrir el PR |
| `packages/shared-domain/src/lightwake_domain/enums.py` | Bajo: añadimos `voice_direction` y valores de `source` y `placement` | Líneas nuevas al final de cada enumerado |
| `apps/worker/src/lightwake_worker/handlers/__init__.py` | Bajo: una línea en el registro | Handler nuevo en su propio fichero |
| `apps/worker/src/lightwake_worker/handlers/derive.py`, `media_audio.py`, `lightwake_domain/derivatives.py`, `services/derivatives.py` | Alto si se tocan | **No se tocan.** La derivada Opus de las tomas ya sale sola por el perfil `aud.voice.*` |
| `apps/worker/Dockerfile` | Bajo | No hace falta tocarlo: ffmpeg ya está en la imagen del worker |
| `packages/shared-domain/src/lightwake_domain/services/media.py` | Medio: encola `derive_asset` al guardar | No se toca; el job nuevo se encola desde `services/audio.py` |
| `apps/api/tests/test_audio.py` | Medio: esa sesión le añadió tests en `1eba2b8` | Los tests del estudio van en ficheros nuevos (`test_voice_studio.py`) |
| `apps/worker/src/lightwake_worker/handlers/guide.py` | Medio: la guía ya incrusta la derivada | Solo se cambia la vista de voz colocada en el dominio, no el handler |
| `docs/adr/README.md` | Bajo | Una fila; la sesión de medios tenía el índice modificado sin commit |
| `uv.lock` | Bajo | El estudio no añade dependencias de Python |

## Paso 1 · Migración: takes y columnas de toma (PR solo con la migración)

**Qué**: `apps/api/alembic/versions/0032_voice_studio.py` (o el número libre).

- Tabla `voice_cues` (`block_id`, `order`, `text_start`, `text_end`, `tc_in_s`, `tc_out_s`, `speaker`, `direction`, `marks`, `retake_request`, `workspace_id`, `created_at`, `updated_at`), con `ENABLE` y `FORCE ROW LEVEL SECURITY` y su política por `lightwake_domain.persistence.rls`, como `0031`.
- Relleno: **un take por bloque** (`order = 1`, `text_start = 0`, `text_end = length(text)`).
- `voice_takes`: `cue_id`, `take_number`, `source`, `placement`, `slot_offset_s`, `speech_start_s`, `speech_end_s`, `capture`, `measurements`, `note`, `director_note`, `direction_given`, `punch_of_take_id`, `punch_in_s`, `punch_out_s`, con los `CHECK` del ADR.
- Relleno de tomas: `source` según `generation_id`, `take_number` por orden de creación dentro del bloque, `placement = 'measured'`, `cue_id` nulo (tomas de bloque).
- Índices: se quita `uq_voice_takes_active` y entran el único por `cue_id` (activa, `cue_id` no nulo) y el único por `block_id` (activa, `cue_id` nulo); único por `(block_id, take_number)` y por `(cue_id, take_number)`; único diferible por `(block_id, order)` en `voice_cues`.
- Modelos SQLAlchemy (`persistence/models.py`) y enumerados (`enums.py`: `VoiceTakeSource`, `VoicePlacement`, `DocumentKind.VOICE_DIRECTION`).

**Tests**
- `apps/api/tests/test_migrations_rls.py`: `voice_cues` aparece con RLS forzado y política; la app (`lightwake_app`) no ve filas de otro espacio.
- Test nuevo de la migración: sobre una base con bloques y tomas, `upgrade` crea un take por bloque y deja las tomas como de bloque con `take_number` 1…n; `downgrade` vuelve al esquema anterior sin perder tomas.
- Los índices parciales rechazan dos activas por take y dos tomas de bloque activas por bloque, y aceptan una de cada.

**Choques**: número de migración y `models.py` (tabla de arriba).

## Paso 2 · Dominio puro: pautado, colocación y estados

**Qué**: `lightwake_domain/voice_cues.py` (nuevo) y cambios en `lightwake_domain/audio.py`. Funciones puras y síncronas, sin base de datos.

- Corte del texto: `cue_text(block_text, start, end)`, validación de cortes contiguos que cubren el bloque, detección de «el texto cambió».
- Líneas del convenio: `count_lines(text, width=60)` con línea incompleta contada entera; `propose_split(text)` que corta en final de frase o en «[…]» si pasa de 5 líneas.
- Código calculado: «V7.2» y «take 10 de 14».
- TCR estimado: entrada del bloque por la regla del tercio (con `lead_s`) y reparto por letras entre takes con una pausa entre ellos.
- Precedencia de colocación: ventana medida (`placement = measured` y desfase) > TCR del take > estimación; `placement = rule` fuerza la regla.
- Resolución de un bloque (§3.6 de la especificación): tomas de take si todos tienen elegida; si no, toma de bloque activa; si no, parciales con aviso por take.
- Estado de un take con su prioridad (pide otra > elegida > grabado sin elegir > con toma de bloque > sin grabar).
- Marca «para revisar»: hueco actual frente al guardado en `capture`, con tolerancia de 1 fotograma.
- Ducking por ventanas, uniendo huecos dentro de un bloque más cortos que la rampa.
- Pitidos: instantes de los tres pitidos y del pre-roll para un TCR dado.

**Tests** (`packages/shared-domain/tests/test_voice_cues.py` y ampliación de `test_audio.py`)
- Líneas: 60 caracteres exactos, 61, una palabra sola en la última línea; el texto de `fixtures/example` se parte donde toca.
- Corte propuesto nunca a mitad de palabra; respeta «[…]».
- **Colocación de la voz** (test obligatorio de CLAUDE.md): la regla del tercio sigue dando lo mismo que hoy para tomas sin desfase; con desfase y ventana, la voz va donde se dijo; con `placement = rule`, vuelve a la regla.
- **Envolvente de ducking** (test obligatorio): dos takes de un bloque con 1,2 s entre ellos dan una sola bajada; con 3 s, dos.
- Resolución de bloque en los tres casos y estados del take en todas las combinaciones.
- Marca «para revisar» con el hueco igual, más largo y más corto.
- Ida y vuelta del `planos.json` (test obligatorio): sigue pasando sin cambios, porque un bloque con un take es el caso de hoy.

**Choques**: ninguno con la sesión de medios.

## Paso 3 · Servicios: takes, tomas y dirección de voz

**Qué**: `lightwake_domain/services/voice_cues.py` (nuevo) y cambios en `services/audio.py`. La API y el MCP no tienen lógica: llaman a estos servicios.

- Pautar: `split_cue(block, position)` y `merge_cues(block, order)`, con las reglas de tomas del §3.6 (al partir, las tomas pasan a tomas de bloque o pierden la elección; al unir, pierden la elección).
- `set_cue_timing`, `set_cue_direction`, `set_cue_marks`, `set_cue_speaker`.
- Dirección: `request_retake(cue, take, text)` (nota en la toma y petición en el take), `set_director_note(take, text)`, `choose_take(cue, take)`.
- `add_voice_take` acepta `cue`, `source`, `slot_offset_s`, `capture` y guarda `direction_given` desde la petición pendiente, que se vacía. Las tomas `recorded` encolan el job del paso 5 en la misma transacción.
- `set_active_take` pasa a elegir por take o por bloque; `place_by_rule(take, on)` y `keep_here(take)` (actualiza el hueco guardado).
- Visión: alta y edición del documento `voice_direction` con `services/projects.upsert_documents`, que ya existe.
- Cada cambio deja su entrada en `audit_log` (`audit(...)`), de donde sale el historial de E53.
- Permisos: escritura solo con rol de edición (`actor.write()`); un lector solo lee.

**Tests** (`packages/shared-domain/tests/test_voice_studio_services.py`)
- Partir y unir con y sin tomas, comprobando qué toma queda elegida y cuál no.
- Pedir otra toma: la nota llega a la toma, la petición al take, y la toma siguiente la guarda en `direction_given`.
- Una sola activa por take y por bloque; elegir una toma de otro take da `NotFoundError`.
- Un lector recibe error de permiso en todas las escrituras.
- RLS: un actor de otro espacio no ve takes ni tomas.
- Idempotencia de `add_voice_take` por `(cue, asset)`.
- `add_voice_take` de una toma grabada encola un job (comprobado en la tabla de jobs).

**Choques**: `services/audio.py` no lo ha tocado la sesión de medios; `services/media.py` no se toca.

## Paso 4 · API y MCP

**Qué**
- Rutas en `apps/api/src/lightwake_api/routes/audio.py` (o un fichero nuevo `routes/voice_studio.py` para no crecer el actual): takes de un bloque (listar, partir, unir, TCR, indicación, marcas), tomas de un take (alta, elegir, nota, pedir otra, recolocar, mantener aquí), visión. Errores en `problem+json`.
- Esquemas Pydantic en `lightwake_domain/schemas.py` (`VoiceCueOut`, `VoiceCuePatch`, `VoiceTakeIn` ampliado).
- MCP (`apps/mcp/src/lightwake_mcp/server.py`): `activate_take` acepta «V7.2»; herramientas nuevas idempotentes por código (`split_voice_cue`, `set_voice_cue`, `request_retake`, `choose_take`, `set_voice_direction`). Escrituras con `lightwake:write`.
- La vista de audio (`timeline`) devuelve takes, estados, ventanas y la marca «para revisar».

**Tests**
- `apps/api/tests/test_voice_studio.py` (nuevo, para no chocar con `test_audio.py`): cada ruta, permisos, `problem+json`, RLS.
- `apps/mcp/tests/test_acceptance_mcp.py`: las herramientas nuevas aparecen con su alcance y son idempotentes.
- Contrato de la vista `timeline` con y sin takes partidos.

**Choques**: `apps/mcp/tests/test_acceptance_mcp.py` (la sesión de medios lo tocó en `f3bd422`): solo se añaden casos.

## Paso 5 · Worker: medir la toma grabada

**Qué**: job nuevo `measure_voice_take` en `apps/worker/src/lightwake_worker/handlers/voice_take.py` y su línea en el registro.

- Lee el original y mide con ffmpeg: ventana de voz (`silencedetect` con umbral relativo al ruido del pre-roll), ruido de fondo del pre-roll (`astats` sobre los primeros segundos), pico, true peak, LUFS integrado y muestras saturadas.
- Guarda `speech_start_s`, `speech_end_s`, `duration_s` (de la voz) y `measurements` en la toma.
- **No toca las derivadas**: la derivada Opus la hace `derive_asset` como con cualquier voz (perfil `aud.voice.*`).
- Si el handler `measure_audio` existente ya cubre LUFS y duración, se reutiliza su `measure_file` sin cambiarlo.

**Tests** (`apps/worker/tests/test_voice_take_job.py`)
- Audio sintético generado en el test (silencio con ruido de −70 dBFS, tono, silencio): ventana con error de menos de 20 ms; ruido medido cerca de −70.
- Una muestra a 0 dBFS cuenta como saturada.
- El job es idempotente y no modifica el `Asset` original (mismo `sha256`).

**Choques**: `handlers/__init__.py` (una línea). Ninguno con `derive.py` ni `media_audio.py`.

## Paso 6 · Consumidores: guía, cadena, instantáneas y paquete

**Qué**
- La guía (subtítulos, tira de pistas y «Cómo respira») usa la voz colocada por ventanas a través de la vista de dominio; el handler `guide.py` no cambia.
- `services/chain.py`: un bloque cuenta como «con voz» según la regla de resolución del §3.6.
- `services/snapshots.py`: las instantáneas incluyen `voice_cues` y las columnas nuevas.
- `services/runner_packages.py`: el manifiesto del paquete de Resolve lleva por bloque sus clips de voz (una toma por take, o la de bloque), con `slot_offset_s`, ventana, `placement`, latencia, si es con pérdida y los avisos de takes sin toma o «para revisar».

**Tests**
- Guía: los subtítulos de un bloque partido salen en dos tramos.
- Cadena: un bloque con un take sin toma no cuenta como «con voz».
- Instantánea y restauración conservan takes, tomas y elección.
- Manifiesto: un bloque partido da dos clips con su desfase; uno sin elegir da aviso; el formato sigue validando contra el modelo del runner.

**Choques**: `handlers/guide.py` solo si hiciera falta (no se prevé); la sesión de medios cambió cómo incrusta las imágenes, no la voz.

## Paso 7 · Runner local: colocar tomas en A1

**Qué**: `apps/local/src/lightwake_local/package.py`, `plan.py` y `resolve.py`.

- Paso 3 del §9.2: cada clip de voz va en `hueco + slot_offset_s` si `placement = measured` y hay desfase; si no, la regla del tercio, como hoy.
- Una toma por take en A1, y las hijas del punch-in como clips encima de su tramo.
- Avisos en el informe: takes sin toma, tomas «para revisar», tomas con pérdida o con latencia estimada.

**Tests** (`apps/local/tests/`, sin Resolve ni ffmpeg reales)
- Plan de pasos con un manifiesto de ejemplo: posiciones de clip en segundos y en fotogramas a 25 fps.
- Un manifiesto de hoy (sin takes) produce exactamente el mismo plan que antes.

**Choques**: ninguno.

## Paso 8 · Web: biblioteca de captura (sin interfaz)

**Qué**: `apps/web/src/lib/studio/` con funciones puras y los dos ficheros del navegador.

- `wav.ts`: cabecera RIFF de PCM de 24 bits y paso de Float32 a 24 bits con recorte.
- `levels.ts`: pico, pico real (sobremuestreo ×4), RMS, dBFS y los avisos SATURA, ALTO, BAJO y BIEN con sus umbrales.
- `latency.ts`: correlación cruzada para el loopback y mediana de las palmadas.
- `countdown.ts`: instantes de los pitidos (de 2 a 4, de 0,5 a 1 s; por defecto tres a 1 s) y del streamer para un TCR y un pre-roll, y el ciclo del modo bucle.
- `capture-worklet.js` (AudioWorklet) y `capture-worker.ts` (Worker con OPFS y `createSyncAccessHandle`), con la subida y la recuperación de tomas sin subir.
- `settings.ts`: lectura de `getSettings()` y la lista de comprobaciones.

**Tests** (`node --test`, como el resto de `apps/web/src/lib`)
- La cabecera WAV tiene los bytes esperados para 48 kHz, 24 bits y mono, y el tamaño final cuadra.
- La correlación encuentra un retardo conocido de 37 ms en una señal sintética.
- Los umbrales de nivel dan el aviso correcto en los bordes.
- Los pitidos caen en −3, −2 y −1 s del TCR, y con dos pitidos a 0,5 s, en −1 y −0,5 s.
- El pico real detecta un pico entre muestras que el pico simple no ve.

**Gate**: `task lint-web`, `task test-web` y `task verify`.

**Choques**: ninguno.

## Paso 9 · Web: pantallas del estudio

**Qué**: siguiendo el diseño aprobado (E50–E53, T50–T53).

- Páginas Astro en `apps/web/src/pages/p/[slug]/estudio/` (lector, sala, tomas, dirección) con islas React en `components/islands/` (`StudioReader`, `ControlRoom`, `TakesList`, `VoiceDirection`).
- Catálogos `apps/web/src/lib/i18n/studio.es.ts` y `studio.en.ts`; ningún texto escrito a mano.
- Tokens de `DESIGN.md` §2 y §6e, claro y oscuro; modo cabina con `#000000`.
- Teclado (`R`, `Espacio`, `←` `→`, `C`, `1`–`9`, `Enter`) sin actuar en campos editables.
- Comprobar que ninguna cabecera `Permissions-Policy` de la app (Astro, el ingress) restringe `microphone`.
- `lib/studio.ts` con las llamadas a la API, al estilo de `lib/audio.ts`.

**Tests**
- `lib/studio.test.ts`: llamadas y mapeo de estados.
- `lib/i18n/index.test.ts`: las claves de `studio.es` y `studio.en` coinciden.
- Revisión en el navegador, en escritorio y en tableta, en claro y oscuro, comparando con las capturas del Pen (CLAUDE.md: lo visual se juzga como lo vería un extraño).

**Gate**: `task lint-web`, `task test-web` y `task verify`.

**Choques**: `apps/web/src/components/islands/LoginPanel.tsx` está modificado sin commit en el checkout principal; el estudio no lo toca.

## Paso 10 · Prueba de captura en navegadores reales (sin código)

- Chrome, Safari y Firefox en el Mac de Martin, y Safari en un iPad, con un tono y con voz.
- Se comparan `getSettings()` con lo que llega (canales, frecuencia, procesado), se mide la latencia con loopback y con palmada, y se prueba abrir la app por `https://` con IP privada y certificado autofirmado.
- Los resultados se escriben en la especificación (§11, riesgos) y se comprueban los criterios de aceptación (§12) y pueden cambiar qué navegadores se recomiendan.

## Fuera de este plan

- La sesión remota (fase posterior a la 6, decisión 9).
- El estéreo (decisión 8).
- La alineación automática de texto y voz.
