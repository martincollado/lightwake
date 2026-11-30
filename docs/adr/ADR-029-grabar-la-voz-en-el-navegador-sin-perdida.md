# ADR-029 — Estudio de voz: takes como en el doblaje español, captura sin pérdida en el navegador y tomas colocadas donde se dijeron

- **Estado**: propuesto
- **Fecha**: 2026-11-23
- **Decisiones de Martin** (23 nov 2026, «Tus recomendaciones»): V7 en dos takes por intención; punch-in sí, como herramienta secundaria; botón para recolocar con la regla; si el hueco cambia, la toma se marca «para revisar» y no se mueve sola; pitidos a 1 s con streamer como opción; Chrome recomendado; mono por defecto; sesión remota en una fase posterior a la 6.
- **Sustituye a**: —
- **Relacionado**: ADR-014 (ids estables y código derivado), ADR-015 (versiones), ADR-016 (tiempo en segundos), ADR-023 (expuesta a internet), ADR-028 (originales intactos y derivadas en el worker). Especificación: [`docs/estudio-de-voz.md`](../estudio-de-voz.md)

## Contexto y problema

Martin quiere grabar la voz en off dentro de Lightwake, contra el animatic, con calidad de estudio. El 23 nov 2026 fijó el modelo de trabajo (decisión transmitida por la sesión principal): «haremos como en España con takes, visión del director, tomas». Hoy una `VoiceTake` solo llega generada o subida y cuelga del bloque entero, y cuatro cosas no encajan:

1. **La unidad de grabación**. En el doblaje español se graba por **take**: un trozo del guion pautado, de cinco líneas como mucho para un solo personaje (convenio de Cataluña, arts. 12–13), con su número y su TCR. El modelo solo tiene el bloque (V7), que es la unidad del guion y del montaje, no la de la sala.
2. **La dirección**. El director de doblaje da indicaciones, decide si se repite el take y da el visto bueno. No hay sitio para la visión general, las indicaciones por take ni las peticiones de otra toma.
3. **La captura**. El navegador procesa el micrófono por defecto y `MediaRecorder` solo graba con pérdida.
4. **La colocación**. La voz colocada es un cálculo (la regla del tercio, README §9.2 paso 3). Una toma grabada contra la imagen ya tiene sitio: donde se dijo, corregido por la latencia. Eso es una medida.

## Decisión

**1. El take es una entidad nueva dentro del bloque: `VoiceCue`.**
- En inglés se llama `VoiceCue` (el «cue» del ADR), porque `VoiceTake` ya es la toma y `ShotTake` la toma de rodaje. En la interfaz en español es «take». Se añade al glosario.
- Un bloque tiene uno o varios takes, en orden; un take nunca cruza bloques. El bloque sigue siendo la unidad del guion y del montaje (texto literal, planos, `lead_s`, `duck_db`, `planos.json`).
- Un take es un **corte del texto del bloque** (`text_start`, `text_end`, en caracteres), no una copia. Si el texto del bloque cambia y los cortes no cuadran, se avisa y no se reescribe nada.
- El código se calcula (ADR-014): bloque más orden, «V7.2». No hay número global de take guardado.
- Al migrar se crea **un take por bloque** que lo cubre entero, así que el corto de referencia y el `planos.json` siguen igual hasta que alguien pauta.

**2. Cada toma cuelga de un take; las tomas de bloque entero siguen valiendo.**
- `voice_takes.cue_id` apunta al take. Es nulo en las **tomas de bloque** (las generadas o subidas para el bloque entero, como las del corto de referencia), que siguen existiendo.
- La regla de una sola activa pasa a ser **una por take** (`cue_id` no nulo) y **una por bloque** entre las tomas de bloque.
- Qué suena y qué se exporta de un bloque: las tomas elegidas de sus takes si todos tienen una; si no, su toma de bloque activa; si no, lo que haya, con un aviso por take sin toma. Nunca se rellena un hueco.
- Al **partir** un take, sus tomas pasan a tomas de bloque si cubría el bloque entero; si no, se quedan en el primer trozo sin elección. Al **unir** dos, sus tomas pasan al take unido sin elección. Una toma nunca queda elegida para un texto que no dice.

**3. La dirección de voz es una función, no un rol.**
- Dirige quien tiene permiso de edición en el proyecto; un lector solo escucha. Todo funciona con una persona haciendo de narrador y de dirección.
- La **visión** general es un documento del proyecto con un tipo nuevo, `voice_direction`, en el mecanismo de documentos que ya existe.
- La **indicación** de cada take, las **notas** a cada toma y la **petición de otra toma** son columnas (tabla siguiente). Pedir otra guarda la indicación en la toma escuchada y en el take; la toma siguiente guarda qué se le había pedido. Cada nota, petición, pautado y elección deja una entrada en `audit_log` (`AuditEntry`, que ya existe), con autor y hora; de ahí sale el historial de la dirección.

**4. Cambios en el modelo** (una migración, sola en su PR):

| Tabla | Columna | Tipo | Qué es |
| --- | --- | --- | --- |
| `voice_cues` (nueva) | `block_id`, `order` | `uuid`, `int` | El bloque y el orden del take dentro de él. Único por `(block_id, order)`, diferible |
| `voice_cues` | `text_start`, `text_end` | `int` | El corte del texto del bloque |
| `voice_cues` | `tc_in_s`, `tc_out_s` | `NUMERIC(9,3)` nulos | TCR de entrada y salida, relativos al inicio del hueco del bloque. Nulos = estimados (regla del tercio y reparto por letras), y la interfaz lo rotula |
| `voice_cues` | `speaker` | `varchar(200)` nulo | Quién lo dice. Nulo se ve como «Narrador» (no hay un campo de narrador en el proyecto) |
| `voice_cues` | `direction` | `text` nulo | Indicación de la dirección para el take |
| `voice_cues` | `marks` | `JSONB` nulo | Marcas de ajuste sobre el texto, sin tocarlo: pausa corta «/», pausa larga «//» y respiración, por posición de carácter |
| `voice_cues` | `retake_request` | `text` nulo | Lo que la dirección pide para la próxima toma; se vacía al grabarla |
| `voice_takes` | `cue_id` | `uuid` nulo | El take. Nulo = toma de bloque entero |
| `voice_takes` | `take_number` | `int` nulo | 1, 2, 3… por take (o por bloque, en las tomas de bloque): «V7.2 · toma 4». Máximo + 1, no se reutiliza. Nulo en las hijas de un punch-in |
| `voice_takes` | `source` | `varchar(12)` | `generated`, `uploaded` o `recorded` |
| `voice_takes` | `placement` | `varchar(8)` | `measured` (va donde se dijo, si hay desfase) o `rule` (regla del tercio). «Recolocar con la regla» lo cambia sin borrar el desfase |
| `voice_takes` | `slot_offset_s` | `NUMERIC(9,3)` nulo | Dónde cae la **primera muestra del fichero**, ya corregida la latencia, **relativo al inicio del hueco del bloque**. Suele ser negativo por el pre-roll. Nulo en las tomas sin desfase |
| `voice_takes` | `speech_start_s`, `speech_end_s` | `NUMERIC(9,3)` nulos | La ventana de voz dentro del fichero. El inicio parte del pre-roll y lo afina el worker; el final lo mide el worker |
| `voice_takes` | `capture` | `JSONB` nulo | Método (`worklet` o `mediarecorder`), con pérdida o no, frecuencia y bits, `getSettings()` aplicado, dispositivo (nombre, no id), navegador, latencia aplicada y cómo se midió (`loopback`, `clap` o `estimated`), y el hueco del bloque con el que se grabó. En una hija de punch-in, además, `parent_offset_s`: dónde empieza su fichero respecto al de la madre, para que la siga si la madre se recoloca |
| `voice_takes` | `measurements` | `JSONB` nulo | Lo que mide el worker sobre el original: pico, true peak, LUFS integrado, ruido del pre-roll y muestras saturadas |
| `voice_takes` | `note` | `text` nulo | Nota del narrador o de quien graba |
| `voice_takes` | `director_note` | `text` nulo | Nota de la dirección sobre esta toma |
| `voice_takes` | `direction_given` | `text` nulo | La petición de la dirección que tenía el take cuando se grabó esta toma |
| `voice_takes` | `punch_of_take_id`, `punch_in_s`, `punch_out_s` | `uuid` nulo, `NUMERIC(9,3)` nulos | Toma hija que regraba un tramo de su madre (segundos del fichero de la madre). `CHECK` de que van los tres o ninguno, y de que una hija no es activa. El servicio comprueba que el tramo cabe en el fichero de la madre y no pisa otra hija; la hija no gasta la petición de la dirección. Suena solo en ese tramo |

- `duration_s` pasa a significar, para una toma grabada, la duración de la **voz**; la del fichero está en el `Asset`.
- Índices de activa: `uq_voice_takes_active` (por bloque) se sustituye por uno único por `cue_id` donde `active` y `cue_id` no es nulo, y otro por `block_id` donde `active` y `cue_id` es nulo.
- `voice_cues` lleva `workspace_id`, `ENABLE` y `FORCE ROW LEVEL SECURITY` y su política, como todas. Las columnas nuevas de `voice_takes` no cambian su política.
- El enumerado de tipos de documento gana `voice_direction`.

**5. Captura en el navegador, sin pérdida.**
- `getUserMedia` con `echoCancellation`, `noiseSuppression` y `autoGainControl` en `false`, mono, 48 kHz como ideal.
- Un `AudioWorklet` pasa los bloques de 128 muestras a un Worker por `MessagePort` (buffers transferibles), y el Worker escribe **WAV PCM de 24 bits** de forma incremental en OPFS. Al parar, se sube el fichero intacto como `Asset` original.
- **Sin `SharedArrayBuffer`**, para no exigir COOP/COEP en toda la app (romperían Google One Tap y los assets de GCS).
- No se remuestrea en el navegador. `MediaRecorder` queda como reserva, y la toma se marca «con pérdida». Lo que el navegador aplicó de verdad se guarda con cada toma.

**6. La toma grabada se queda donde se dijo, relativa a su hueco.**
- Una sola precedencia: la **ventana de voz medida** de la toma elegida, después el **TCR del take** si se fijó, y por último la **estimación** (regla del tercio con su corte J y reparto del bloque entre sus takes por letras).
- Si una toma tiene `slot_offset_s`, el fichero empieza en `hueco + slot_offset_s` y su voz colocada es su ventana: de `hueco + slot_offset_s + speech_start_s` a `hueco + slot_offset_s + speech_end_s`. Es lo que leen el ducking (que une los huecos entre takes de un mismo bloque si son más cortos que la rampa), los subtítulos de la guía, el informe de mezcla y «Cómo respira».
- Relativa al hueco, la toma se mueve con su bloque si se retocan los planos. Si el hueco cambia de duración, la toma queda **«para revisar»** (se calcula comparando con el hueco guardado en `capture`) y no se mueve sola; «Mantenerla aquí» actualiza ese hueco y «Recolocar con la regla» pone `placement = rule`.
- El paquete de Resolve lleva por toma el take, el desfase y la ventana, y el runner pone cada toma elegida como un clip en A1.

**7. Punch-in como toma hija, sin tocar el original.** La hija tiene su propio WAV y apunta a la madre y al tramo. La escucha compone madre e hijas; en Resolve van como clips separados. Si se mantiene es una decisión abierta: con takes cortos lo normal es repetir el take entero.

**8. La latencia se calibra en el cliente** (loopback o palmadas sobre clics, por correlación cruzada), se guarda en el navegador por dispositivo y se copia en cada toma. Sin calibrar, `baseLatency + outputLatency`, que solo cubre la salida, y la toma lo dice. El animatic suena por el mismo `AudioContext` que graba, para compartir reloj.

**9. Derivadas y medidas, las del ADR-028.** Original intacto, `derive_asset` en la misma transacción y la derivada Opus para escuchar. El worker además rellena `measurements` y la ventana de voz.

## Alternativas descartadas

- **El bloque como take** (la primera versión de esta propuesta): obliga a grabar V6-B (10 líneas) de un tirón y no deja partir V7 por intención, que es justo lo que pide el pautado «con criterios interpretativos».
- **El take en vez del bloque** (partir los bloques en bloques más pequeños): rompe el cotejo del literal, los huecos por planos, el corte J y el `planos.json`.
- **Copiar el texto en el take**: se desfasa del literal cotejado.
- **Un número global de take guardado**: partir un take renumeraría todos los siguientes; el código se calcula (ADR-014).
- **Un rol «director» en el espacio**: duplica el de editor y no sirve cuando una persona hace los dos papeles.
- **La bande rythmo francesa** como modo de lectura: decisión de Martin; además está pensada para la sincronía labial, que la voz en off no tiene, y obliga a marcar cada palabra en el tiempo.
- **Grabar con `MediaRecorder` como vía principal**: ningún navegador documenta un formato sin pérdida, y Safari solo da AAC.
- **`SharedArrayBuffer` con un búfer circular**: exige aislar el origen en toda la app; para tomas cortas basta `MessagePort`.
- **Grabar en el runner local** (`apps/local`): mejor latencia, pero obliga a tener el runner en marcha y saca la grabación de la tableta. Plan B si la prueba de captura sale mal en todos los navegadores.
- **Guardar la posición absoluta en la línea de tiempo**: se quedaría vieja al retocar los planos.
- **Reescribir el WAV en el punch-in**: contradice ADR-028.
- **Una tabla de calibraciones de latencia**: la latencia es del hardware, no del espacio.

## Consecuencias

- **Una migración**: la tabla `voice_cues` (con un take por bloque existente), las columnas de `voice_takes`, los índices de activa nuevos y el tipo de documento `voice_direction`. Las tomas existentes quedan como tomas de bloque (`cue_id` nulo), con `source` según tengan `generation_id`, `take_number` por orden de creación y `slot_offset_s` nulo: se siguen colocando igual.
- **El dominio**: `lightwake_domain.services.audio` cambia `set_active_take` (activa por take o por bloque), `add_voice_take` (acepta take, desfase, captura y petición) y `timeline` (resuelve qué suena por bloque); `lightwake_domain.audio` cambia la colocación y el ducking por ventanas; `services/chain.py` cuenta un bloque como «con voz» según la regla del punto 2. Servicios nuevos para pautar (partir y unir takes), fijar TCR, indicaciones, notas, pedir otra toma y la visión.
- **El MCP**: `activate_take` pasa a aceptar un take («V7.2») además del bloque, y llegan herramientas para pautar y para las notas de la dirección. Escrituras idempotentes por código del take.
- **El runner** (`apps/local/src/lightwake_local/package.py`): coloca por desfase cuando existe, pone una toma por take en A1 y las hijas del punch-in como clips separados. El manifiesto lleva en cada hija `trim_in_s` y `trim_out_s` (segundos de su propio fichero); el runner la recorta con fundidos de 10 ms y deja a la madre en silencio en ese tramo, sobre una copia.
- **La subida de assets** responde también con su `sha256`, para que el navegador borre su copia en OPFS solo cuando coincide con la local.
- **Los listados de tomas** (API, MCP, guía, paquete) filtran `punch_of_take_id IS NULL`.
- **La web** gana un AudioWorklet y un Worker en `apps/web`, sin dependencias nuevas, y las pantallas E50–E53 y T50–T53.
- **Importar el guion de voz** propone las notas de lectura como indicaciones de take.
- **Prueba de captura obligatoria** antes de dar el estudio por bueno: Chrome, Safari y Firefox en el Mac de Martin y en un iPad, con tono y con voz, comparando `getSettings()` con lo que llega; incluye abrir la app por `https://` con IP privada y certificado autofirmado.
- **La sesión remota** (especificación §10) necesitará su propio ADR: WebRTC, señalización y un servidor TURN.
