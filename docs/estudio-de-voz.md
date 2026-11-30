# Estudio de voz en off

- **Estado**: propuesta, pendiente de que Martin apruebe la especificación y el diseño (23 nov 2026).
- **Modelo de trabajo** (decidido por Martin el 23 nov 2026, transmitido por la sesión principal): «haremos como en España con takes, visión del director, tomas». El estudio sigue el **doblaje español**: el texto se pauta en takes, la dirección de voz escribe su visión y sus indicaciones, cada intento es una toma y la dirección elige la buena.
- **Fase**: 4, sonido y animatic (README §11). La sesión remota (§10) queda para una fase posterior, fuera de la fase 6 (decisión de Martin).
- **Decisión de arquitectura**: [ADR-029](adr/ADR-029-grabar-la-voz-en-el-navegador-sin-perdida.md).
- **Plan de implementación**: [estudio-de-voz-plan.md](estudio-de-voz-plan.md).
- **Relacionado**: ADR-014 (códigos calculados), ADR-016 (tiempo en segundos), ADR-028 (originales intactos y derivadas en el worker), README §2.2 (`BloqueVoz`, `TomaVoz`) y §9.2 (paquete de Resolve).
- **Pantallas en Pen**: E50 (lector), E50b (modo cabina), E50c (aviso de toma sin subir), E51 (sala de control), E52 (tomas) y E52 claro, E53 (dirección de voz); T50, T51, T52 y T53 en tableta. Ver §13.

## 1. Qué es y para qué

Hoy la voz de un proyecto llega de fuera: se genera con ElevenLabs o se graba en otro programa y se sube (commit `3420f00`). El estudio de voz deja grabar la voz en off **dentro de Lightwake**, contra el animatic, con la calidad de un estudio y sin salir del navegador, y con la forma de trabajar de una sala de doblaje española.

Hay dos papeles, que pueden ser la misma persona:

- **El narrador** lee. Ve la imagen arriba y el take debajo, oye tres pitidos, dice el texto en su sitio y el resultado queda guardado como una toma del take.
- **La dirección de voz** decide cómo debe sonar. Escribe la visión general y la indicación de cada take, escucha las tomas sobre el animatic con la música y los efectos, pide otra toma con una indicación concreta y elige la buena.

**Lo que no es**: un editor de audio. No corta, no limpia ni procesa el original (ADR-028). La limpieza y la mezcla siguen en Resolve.

### 1.1 El ejemplo: un corto con once bloques de voz

Las pantallas se diseñan sobre un corto de ejemplo con once bloques de voz (V1–V11, más una alternativa V6-B), repartidos en cinco partes. Los tiempos son los de la voz colocada del animatic, y los takes salen de pautar el guion con las reglas del §3. El texto de los bloques es inventado o de dominio público, y no se reproduce aquí.

En total, 14 takes. Las pantallas se diseñan sobre **V7.2**, el final del bloque más difícil: lento, con una exclamación en medio y seguido de 6–8 segundos de silencio, el centro del corto.

## 2. Cómo lo hace la industria

Cada fuente lleva cómo se comprobó: sin marca, la página se abrió y dice lo que se cita (23 nov 2026); **visto en buscador, sin abrir**, solo apareció en un resumen de búsqueda; **sin verificar**, no se encontró fuente.

### 2.1 Doblaje en España: pautado, take y sala (el modelo principal)

**El take y el pautado.**

- El convenio de los profesionales del doblaje de Cataluña define el **take** como cada una de las fracciones en que se divide el texto a doblar «mediante su marcado o pautaje previo», y pide que el pautado se haga con **criterios interpretativos y funcionales** (art. 12). Fija como máximo **ocho líneas por take cuando interviene más de un personaje y cinco líneas por personaje**, y una línea es como mucho **sesenta espacios** contando espacios y signos; una línea incompleta cuenta entera (art. 13). [Convenio Colectivo de Profesionales del Doblaje de Cataluña (rama artística), AADPC](https://app.aadpc.cat/documents/7/Convenio-Colectivo-de-Profesionales-del-Doblaje-de-Cataluna-_rama-artistica__202410271730067373506.pdf). No se ha comprobado su vigencia ni la de los convenios de otras comunidades.
- Las guías de oficio dicen lo mismo: takes de ocho líneas de unos 60 caracteres, cinco si habla un solo personaje (por ejemplo, en documentales), y el take es la unidad por la que cobra el actor. Los programas de pautado (MR2) numeran los takes («TAKE # 1») y les ponen el código de tiempo. [¿Cómo se dividen los takes en un guion de doblaje?, Más allá del guion](https://masalladelguion.substack.com/p/como-se-dividen-los-takes-en-un-guion) · [Cómo se realiza el doblaje de películas, Treintaycinco mm](https://35mm.es/como-realiza-doblaje-peliculas/) · [Curso de doblaje: qué es un take, Treintaycinco mm](https://35mm.es/curso-doblaje-que-es-take/)
- Un estudio de campo con los estudios de doblaje de España (grupo TRAMA, Universitat Jaume I) encontró que **no hay homogeneidad** en los símbolos ni en las líneas por take: cada estudio aplica sus normas. Sí hay mayoría en tres cosas: el **88,9 %** corta el take cuando hay una **pausa larga** (entre 10 y 30 s según el estudio); casi el **90 %** pone en el guion el **número de take y el TCR de entrada**; el TCR de salida y los TCR internos los usa alrededor de la mitad. [Las normas profesionales de la traducción para el doblaje en España, TRANS. Revista de Traductología 17, 2013](https://hispadoc.es/descarga/articulo/4656760.pdf)

**El ajuste.**

- El **ajustador** adapta el texto a la boca del actor y suele ser el propio director de doblaje. Marca las posiciones del personaje (ON, OFF, DE), los gestos (G) y risas (R), y las **pausas que deben respetar los actores: «/» corta y «//» larga**. [El proceso de doblaje en España, ISTRAD](https://institutotraduccion.com/el-proceso-de-doblaje-en-espana/)
- Los símbolos más usados, según el estudio de TRAMA: (ON), (OFF), (P) pisa, (R) risa, (G) gesto y «/» pausa en más del 80 % de los estudios; (DE), (LL) lloro, «//» pausa larga y (AMB) en más de la mitad (misma fuente, tablas 1 y 2).

**La sala.**

- El director guía a los actores, da la orden de quitar el sonido original y de grabar, y al terminar decide **si se repite el take** después de escucharlo con la imagen. [Cómo se realiza el doblaje de películas, Treintaycinco mm](https://35mm.es/como-realiza-doblaje-peliculas/)
- «El director es el encargado de determinar si hay que repetirlo o de si tiene su visto bueno». [El proceso de doblaje en España, ISTRAD](https://institutotraduccion.com/el-proceso-de-doblaje-en-espana/)
- El TCR de cada take se lleva en la cabecera del take. Más datos del pautado (código de tiempo de entrada y salida de cada intervención): [¿Sabes qué es un take de doblaje?, cursos.es](https://cursos.es/noticias/que-es-un-take-doblaje/) (**visto en buscador, sin abrir**).
- Los **tres pitidos** antes de cada take: ninguna fuente española abierta los describe (**sin verificar** en el doblaje español). Los pone el estudio por **decisión de Martin**, con el respaldo de la práctica de ADR (§2.3).

**Qué se toma.**

| Del doblaje español | En Lightwake |
| --- | --- |
| Guion de doblaje | El guion de voz: los bloques V1… con su texto literal cotejado |
| Pautado o takeo | Partir cada bloque en **takes** (`VoiceCue`, §3) con las reglas del convenio y criterios interpretativos |
| Take numerado con TCR de entrada | Take con código calculado (V7.2) y TCR de entrada y salida |
| Ajuste: pausas «/» y «//» | Marcas de pausa sobre el texto del take, sin tocar el literal (§3.4) |
| Director de doblaje | **Dirección de voz** (§5): visión, indicaciones, pedir otra toma, elegir la buena |
| Repetir el take o darle el visto bueno | Cada intento es una **toma**; la dirección elige la activa |
| Actor que entra con la imagen | El narrador entra tras **tres pitidos** (decisión de Martin) o un streamer |

### 2.2 La bande rythmo francesa: alternativa descartada

En el doblaje francés el texto desfila bajo la imagen y una barra fija marca el momento de decir cada palabra; antes, la **detección** transcribe el diálogo alineado con la boca del actor. [Detection and adaptation, The dubbing process](https://sites.google.com/site/dubbingdoublage/the-dubbing-process/detection-and-adaptation) · [VoiceQ](https://voiceq.com) (su «Rythmoband» digital).

**Se descarta** (decisión de Martin del 23 nov 2026): el estudio trabaja como el doblaje español. Además, la banda está pensada para la sincronía labial, que una voz en off no tiene, y obliga a marcar cada palabra en el tiempo. Del primer diseño queda solo el **teleprompter sincronizado** como apoyo de lectura dentro del take (§4.2).

### 2.3 ADR en Pro Tools: pitidos y streamers

- Antes de cada línea el actor oye **tres pitidos, normalmente separados un segundo**, y entra en el **cuarto tiempo, en silencio**. PremiumBeat lo da como consejo, con el último pitido a un segundo de la primera palabra ([ADR: tips and tricks, PremiumBeat](https://www.premiumbeat.com/blog/adr-automated-dialogue-replacement-tips-and-tricks/)), y un técnico describe en su flujo de Pro Tools tres pitidos a 1 s delante del marcador donde empieza el diálogo ([ADR Workflow, Tom Burge](https://tomburgeaudio.wordpress.com/2019/11/12/adr-workflow/)). Son prácticas, no una norma. Una variante pone el primero a dos segundos y 20 fotogramas entre los demás ([First ADR session, Avid Pro Audio Community](https://duc.avid.com/showthread.php?t=12669), foro, **visto en buscador, sin abrir**).
- Los técnicos preparan la sesión colocando los tres pitidos delante de cada cue; si no hay cues MIDI, se usa una pista de pitidos aparte. EdiPrompt ofrece barridos, cuenta atrás, fotograma de destello o pitidos como señal. [How to prepare for an ADR session, Production Expert](https://www.production-expert.com/home-page/2018/9/18/how-to-prepare-for-an-adr-session) · [The Baker Blog](https://www.bakersound.com/blog_171110_adr.html) (**visto en buscador, sin abrir**)
- El **streamer** es una línea vertical que barre la imagen durante el pre-roll y llega al borde en el instante del cue. Su duración típica (2–3 s) y el tono de los pitidos (1 kHz) son práctica extendida pero **sin verificar** en fuente abierta.

**Qué se toma**: los tres pitidos a 1 s con entrada en el cuarto tiempo, antes de **cada take** (por defecto), y el streamer como alternativa visual (§4.3).

### 2.4 Grabar a distancia: el «double-ender»

- Una llamada normal graba una sola pista comprimida. En un **double-ender** cada participante graba en local sin comprimir y las pistas se juntan después; la llamada solo sirve para oírse. [Double ender recording, Riverside (texto del proveedor)](https://riverside.com/blog/double-ender-recording)
- Source-Connect transmite en tiempo real a 48 kHz y repone en segundo plano el audio local completo cuando hay cortes (**sin verificar**: [reseña de Sound On Sound](https://www.soundonsound.com/reviews/source-elements-source-connect-41)).

**Qué se toma**: la sesión remota de la fase 2 (§10).

### 2.5 Niveles de referencia

- La norma de audiolibros de ACX pide picos de **−3 dB como máximo**, RMS entre **−23 y −18 dB** y ruido de fondo de **−60 dB como máximo**. No es una norma de cine, pero es la referencia pública más clara para una voz grabada en casa. [Audiobook mastering, Audacity](https://support.audacityteam.org/au3/audio-editing/audiobook-mastering)
- 48 kHz y 24 bits es la práctica de la postproducción de vídeo y la que ya usan las tomas del corto de ejemplo (ADR-028). No se ha buscado una norma que lo fije.

**Qué se toma**: los umbrales de la sala de control (§6.2). Son ajustes del espacio, con estos valores por defecto.

## 3. Bloques, takes y tomas

### 3.1 Tres niveles

| Nivel | Qué es | En el modelo | Código |
| --- | --- | --- | --- |
| **Bloque** | Un fragmento del guion de voz, con su texto literal y su hueco en el montaje (los planos que cubre) | `VoiceBlock` (existe) | V7 |
| **Take** | La unidad de grabación del pautado: un trozo contiguo del texto del bloque, con TCR de entrada y salida, quién lo dice y la indicación de la dirección | `VoiceCue` (nuevo, ADR-029) | V7.2 |
| **Toma** | Cada intento de grabar un take | `VoiceTake` (existe; pasa a colgar del take) | V7.2 · toma 4 |

En inglés el take del doblaje se llama `VoiceCue`, como el «cue» del ADR, porque `VoiceTake` ya es la toma y `ShotTake` la toma de rodaje (`docs/glossary.md`).

### 3.2 Por qué el take vive dentro del bloque

- **El bloque sigue siendo la unidad del guion y del montaje.** Es lo que se coteja con la fuente, lo que cubre unos planos, lo que lleva corte J (`lead_s`) y bajada de música (`duck_db`), y lo que entra en el `planos.json`. Nada de eso cambia.
- **El take es la unidad de la sala.** Se graba, se repite y se elige por take, como en el doblaje. Un bloque se parte en uno o varios takes; un take nunca cruza dos bloques, porque cada bloque tiene su hueco y su sitio en el montaje.
- **El texto no se copia.** Un take es un **corte del texto del bloque** (desde el carácter n hasta el m). Si el texto del bloque cambia, los takes que no cuadren se marcan «el texto de V7 cambió: revisa el pautado», y no se reescriben solos.
- **Al migrar, un take por bloque.** Todo bloque existente tiene un take que lo cubre entero (V7.1). Así el `planos.json`, la guía y el paquete de Resolve del corto de referencia siguen igual mientras nadie pauta.
- **El código se calcula** (ADR-014): bloque más orden del take dentro de él («V7.2»). No se usa un número global de take, porque partir un take renumeraría todos los siguientes. La lista de la sala enseña también el orden («take 10 de 14») como dato calculado.

### 3.3 Pautar: cómo se parte un bloque

Al abrir el estudio, cada bloque tiene ya un take. La dirección de voz (o el narrador) puede **pautar**:

- **Regla del convenio**: un take de un solo personaje tiene como mucho **cinco líneas de 60 espacios**. Si el bloque pasa de cinco líneas, el estudio **propone** cortarlo, siempre en un final de frase o en un «[…]», nunca a mitad de palabra. V6-B (10 líneas) sale en dos takes.
- **Criterio interpretativo**: se puede cortar donde cambia la intención aunque el bloque sea corto, que es lo que pide el convenio. En V7 la dirección corta donde cambia la intención: V7.1 es el recuerdo y V7.2 la pérdida.
- **Pausa larga**: si dentro de un bloque hay un silencio largo marcado, se propone cortar ahí, como hace casi el 90 % de los estudios.
- Pautar es arrastrar un separador entre dos palabras en la ficha del take (E53) o con el MCP. Unir dos takes es quitarlo. Ninguna de las dos cosas borra tomas (§3.6).

### 3.4 Lo que lleva un take

- **Texto**: el corte del bloque, en solo lectura (el literal se edita en el bloque, E14).
- **Marcas de ajuste**, encima del texto sin tocarlo: pausa corta «/» y pausa larga «//» entre dos palabras, y respiración. Se ven en el teleprompter y se guardan en el take. Los símbolos de posición (ON, OFF) no hacen falta: el narrador siempre está en OFF.
- **TCR de entrada y de salida**, en segundos relativos al inicio del hueco del bloque (ADR-016), y en pantalla como código de tiempo del proyecto («02:51,6 → 03:01,4»). Mientras nadie los fija, se **estiman** y se rotulan «estimado» (§3.5).
- **Quién lo dice**: un nombre libre («Martin»). Vacío se ve como «Narrador». Un take puede tener otra voz (una cita dicha por otra persona).
- **Indicación de la dirección**: cómo debe sonar este take: tono, intención, ritmo. Ejemplo de V7.2: «La pérdida. Más lento que V7.1. Respira antes de la exclamación, sin subir. Después, 6–8 s de silencio: no rellenes».
- **Petición de otra toma** (§5.3), si la dirección la ha pedido y aún no se ha grabado.

### 3.5 Dónde va cada cosa en la línea de tiempo

Una sola regla de precedencia, de más a menos fiable:

1. **La ventana de voz medida de la toma elegida** (§7.4): donde se dijo de verdad.
2. **El TCR del take**, si la dirección lo fijó al pautar.
3. **La estimación**: la entrada del bloque por la regla del tercio (README §9.2, paso 3, con su corte J si lo tiene), y los takes repartidos por número de letras dentro de la duración del bloque, con una pausa entre ellos.

Los **pitidos** cuentan sobre el TCR de entrada del take (fijado o estimado). Para un take ya grabado, sobre el inicio de la voz de su toma activa, para que repetir caiga en el mismo sitio.

### 3.6 Estados mezclados

- **Tomas de bloque entero**: las tomas generadas o subidas que ya existen (por ejemplo, dos voces distintas para un mismo bloque) no se grabaron por take. Quedan como **tomas de bloque** (`cue_id` nulo) y se pueden seguir eligiendo.
- **Qué suena y qué se exporta** para un bloque:
  1. si **todos** sus takes tienen toma elegida, las tomas de los takes, cada una en su sitio;
  2. si no, y el bloque tiene una toma de bloque activa, esa toma entera;
  3. si no, las tomas de take que haya, con un aviso por cada take sin toma («V7.2 sin toma»): en la guía y en el paquete se ve el hueco, nunca se rellena.
- **Partir un take que ya tiene tomas**: sus tomas dicen el texto entero del take partido, así que no pueden ser la toma de ninguno de los dos trozos. Si el take cubría el bloque entero, sus tomas pasan a **tomas de bloque** (y la elegida sigue sonando por la regla 2 hasta que los dos takes nuevos tengan toma). Si cubría solo una parte, se quedan en el primer trozo con la marca «grabada antes de pautar» y **pierden la elección**.
- **Unir dos takes**: las tomas de los dos pasan al take unido con la marca «grabada antes de unir» y sin elección, porque cada una dice solo una parte.
- **Estado de un take**, uno solo y con este orden de prioridad: «pide otra» (`rotate-ccw`, `warn`), «elegida» (`circle-check`, `ok`), «grabado sin elegir» (`circle-dot`, `fg-muted`), «con toma de bloque» (`layers`, `fg-muted`: suena la toma del bloque entero) y «sin grabar» (`circle`, `fg-muted`). Un take con toma elegida y una petición pendiente cuenta como «pide otra». Justo después de migrar, todos los takes del corto de referencia están «con toma de bloque».
- **Bajada de música**: el ducking se aplica a cada ventana de voz y une los huecos entre takes de un mismo bloque si son más cortos que la rampa de subida (2 s por defecto), para que la música no suba y baje entre V7.1 y V7.2.

## 4. El lector (E50, E50b, T50)

Ruta: `/p/<slug>/estudio` y `/p/<slug>/estudio/<take>` («V7.2»). Solo para proyectos de vídeo. Se entra desde Sonido (E15), desde el bloque de voz en el lienzo o desde la etapa «Sonido» de la cadena guiada.

### 4.1 Disposición

- **Barra superior**: miga («Nombre del proyecto · Estudio de voz»), el take («V7.2 · take 10 de 14»), la cuenta atrás (Pitidos o Streamer), el interruptor **Cabina** y el botón primario único **«Grabar V7.2 · toma 4»** (tecla `R`; `Espacio` para parar).
- **Columna izquierda (240 px)**: el **guion pautado**: los bloques con sus takes debajo («V7 · 2 takes» y «V7.1», «V7.2»), cada take con su estado (`circle-check` en `ok` «toma 3 elegida», `rotate-ccw` en `warn` «la dirección pide otra», `circle` «sin grabar»). El actual en `accent-soft`. La alternativa V6-B va sangrada debajo de V6.
- **Centro arriba**: el **animatic** en 16:9. Es la derivada de vídeo del animatic si existe; si no, las viñetas activas con su deriva del 4 % (como la guía, README §6.4). Encima, el código de tiempo del proyecto, el plano que se ve («3.6 · Centro») y, mientras corre la cuenta atrás, los pitidos o el streamer.
- **Bajo el animatic**: la **cabecera del take**, como en un guion de doblaje: «TAKE V7.2 · TCR 02:51,6 → 03:01,4 · NARRADOR · NOMBRE», y la barra del tramo con el pre-roll, el take y la cola.
- **Indicación de la dirección** encima del texto, en `info` con el icono `message-square-quote` y el rótulo «DIRECCIÓN». Si la dirección pidió otra toma, encima va su petición: «LA DIRECCIÓN PIDE OTRA TOMA · más bajo en “vacío en el hogar”», con `rotate-ccw` en `warn`.
- **Centro abajo**: el **texto del take** en grande (§4.2).
- **Columna derecha (320 px)**: la sala de control en pequeño (§6) y las tomas del take.
- El texto que va encima del animatic (plano, tiempo, cuenta atrás, subtítulo) va en `#FAFAFA` sobre `#0A0A0ACC` en los dos temas.

### 4.2 El texto del take (teleprompter)

- Un take tiene como mucho cinco líneas de 60, así que **cabe entero en pantalla**: el narrador lo ve todo, como en el guion de sala. DM Sans 500 a **38 px** (30 px en tableta y 40 px en cabina, donde el animatic se hace más pequeño), interlineado 1,3, como mucho 40 caracteres por línea de pantalla. A un metro, una letra de 38 px en un portátil de 14″ mide unos 6 mm de alto; la regla habitual de legibilidad pide ~5 mm por metro (cálculo propio, a validar con Martin delante de la pantalla).
- **Apoyo de lectura**: mientras se graba, la línea que toca lleva una marca de 4 px en `accent` y las siguientes van al 60 %. El avance sale del TCR del take repartido por letras (§3.5); no hay marcas por palabra.
- Las marcas de ajuste se ven en el texto: «/» y «//» en `info` entre las palabras, y los cortes «[…]» como un punto medio en `fg-muted`.

### 4.3 Cuenta atrás antes de cada take

- **Tres pitidos** (por defecto, decisión de Martin, a 1 s): tono de 1 kHz de 100 ms a −18 dBFS, en −3 s, −2 s y −1 s antes del TCR de entrada del take, y la entrada en el cuarto tiempo, en silencio. En pantalla, tres puntos que se encienden a la vez que suenan y un cuarto vacío, el tiempo de entrar («● ● ● ○»), para quien graba sin auriculares.
- **Streamer** (opción, decisión de Martin): una línea vertical en `accent` de 6 px, con una estela degradada detrás, que **barre el animatic de izquierda a derecha durante 2 s** y llega al borde derecho en el instante de entrar. Sin sonido.
- **Ajustable** en Ajustes: de 2 a 4 pitidos y de 0,5 a 1 s entre ellos; por defecto, tres a 1 s (decisión de Martin).
- **Modo bucle** (opcional, útil cuando una sola persona graba y dirige): el take se repite con su pre-roll y sus pitidos hasta pararlo, y cada pasada es una toma. Idea del borrador de la sesión principal, como la grabación en bucle de Pro Tools.
- La elección se guarda por usuario. Las dos empiezan con un **pre-roll** ajustable (por defecto 5 s antes de entrar, para oír la imagen y la música de antes).
- **Dentro de un bloque partido**, el pre-roll de un take suena con la toma elegida del take anterior (en V7.2 se oye el final de V7.1, que acaba 1,2 s antes), y los pitidos van encima, solo en los auriculares. Si el hueco entre los dos takes es de menos de 1 s, el lector propone unirlos.
- Los pitidos **nunca se graban**: suenan solo por la salida de auriculares, y si la salida es el altavoz, la sala de control avisa de que se colarán en la toma (§6.4).
- Con `prefers-reduced-motion`, el streamer se sustituye por una cuenta «3 · 2 · 1» fija.

### 4.4 Modo cabina (E50b)

- Pensado para leer de pie a un metro, en una habitación a oscuras o con una manta encima.
- Fondo `#000000` (el único color fuera de los tokens, añadido a los fijos de DESIGN.md §2), texto en `fg` y nada más en pantalla: el animatic, la cabecera del take, la indicación, el texto del take a 40 px, la cuenta atrás y un piloto de grabación.
- El piloto de grabación es un círculo `destructive` con el rótulo «GRABANDO · V7.2 · TOMA 4» y el tiempo; en pausa, «EN ESPERA», en `fg-muted`. Nunca solo color.
- Sin barra lateral ni sala de control. El vúmetro queda como una barra fina de 4 px bajo el animatic, que solo cambia de color con un aviso (y el aviso sale con texto: «SATURA»).
- Se entra y se sale con la tecla `C`. Se fuerza el tema oscuro mientras dura.

### 4.5 Teclado

`R` grabar el take · `Espacio` parar o escuchar · `←` `→` take anterior o siguiente · `C` cabina · `1`–`9` escuchar la toma n · `Enter` elegir la toma seleccionada (solo con permiso de edición) · `A` el asistente, como en toda la app. Ninguna actúa con el foco en un campo editable.

## 5. Dirección de voz (E53, T53)

Ruta: `/p/<slug>/estudio/direccion`. En la interfaz se llama **«Dirección de voz»**, para no confundirla con el especialista «Director» del asistente (DESIGN §6b).

### 5.1 Quién dirige

- No es un rol nuevo del espacio. **Dirige quien tiene permiso de edición** en el proyecto (propietario o editor). Un lector puede escuchar y ver las notas, pero no pedir tomas ni elegir.
- Todo funciona con **una sola persona** haciendo los dos papeles, que es el caso de Martin: dirige, cambia a cabina, graba, vuelve y elige. Con dos personas en la misma sala, una lleva el lector y otra la dirección en otro dispositivo (la tableta, T53); con dos sitios distintos, es la sesión remota (§10).
- Cada nota, petición y elección lleva su autor y su hora.

### 5.2 La visión

- Un texto general de cómo debe sonar la voz de todo el proyecto: la persona que habla, el tono, el ritmo, lo que no debe hacer. Ejemplo: «Un vecino que enseña su casa a un invitado, no un locutor. Bajo y cercano, sin énfasis de documental. Las preguntas se quedan abiertas. Los silencios mandan».
- Vive en los **documentos del proyecto** (como la visión del director y la biblia visual), con un tipo nuevo, `VOICE_DIRECTION` (ADR-029). Se ve arriba en E53 y, plegada, en el lector.
- Las **indicaciones de cada take** se pueden empezar desde las notas de lectura que ya tiene el guion de voz (en el corto de ejemplo: «lector amigo» como pacto con el espectador en V1, V4 dicho despacio y saboreando, el silencio de 6–8 s tras V7, la pregunta sin contestar de V9 y V11). Al importar el guion, cada nota se propone como indicación del take que toca, y la dirección la acepta o la cambia.

### 5.3 Lo que hace la dirección

En E53, con el guion pautado a la izquierda y el take elegido en el centro:

- **Escribir** la visión y la indicación de cada take, y fijar su TCR y su pautado (§3.3).
- **Escuchar** las tomas del take sobre el animatic con la música y los efectos, colocadas en su sitio, y cambiar de una a otra sin perder el punto (`1`–`9`).
- **Anotar una toma**: una nota corta pegada a la toma («la segunda frase, perfecta»; «sube en la exclamación»).
- **Pedir otra toma con una indicación**: «Pedir otra» abre un campo; lo escrito se guarda en la toma escuchada como nota de la dirección y en el take como petición. El lector lo enseña encima del texto hasta que se graba la toma siguiente, que guarda qué se le pidió.
- **Elegir la buena**: «Elegir esta toma» la deja activa en el take (una sola por take). Es la que suena en la guía y entra en el paquete de Resolve.
- **Estado del pautado**: un resumen: «14 takes · 7 elegidos · 1 pide otra · 6 sin grabar» (el corto de ejemplo en las pantallas).

## 6. Sala de control (E51, T51)

Ruta: `/p/<slug>/estudio/sala`. También es el panel derecho del lector, en pequeño.

### 6.1 Dispositivos

- **Micrófono**: lista de `enumerateDevices()` con su nombre (las etiquetas solo aparecen después de dar permiso). Al elegir uno se reabre el micrófono y se enseña lo que el navegador ha aplicado: frecuencia, canales y si la cancelación de eco, la supresión de ruido y el control de ganancia están apagados, cada uno con `check` u `x` y texto.
- **Salida de auriculares**: el animatic suena **por el mismo `AudioContext` que graba** (el vídeo va en silencio y su audio entra al contexto), para que la reproducción y la captura compartan reloj (§7.4). La salida se elige con `AudioContext.setSinkId()`. Donde no exista (Safari no lo tiene en `AudioContext`, **visto en buscador, sin abrir**; Firefox usa `selectAudioOutput()` desde la 116, [Can I use](https://caniuse.com/mdn-api_mediadevices_selectaudiooutput)) se dice: «Este navegador usa la salida del sistema: elígela en Ajustes del sistema».
- **Mezcla de escucha**: tres deslizadores (animatic con música y efectos, la toma de referencia y la propia voz en directo). La propia voz en directo va **apagada por defecto**: con latencia, oírse tarde molesta.

### 6.2 Vúmetro y avisos

- Vúmetro de pico y RMS en dBFS, de −60 a 0, con **retención del pico** 1,5 s, el **pico real** (true peak, por sobremuestreo ×4) y el número del pico máximo de la toma en mono («pico −7,8 dBFS»).
- Avisos, siempre con icono y texto:

| Aviso | Cuándo | Forma |
| --- | --- | --- |
| **SATURA** | Una muestra a ≥ −0,1 dBFS | `destructive`, `octagon-alert`, «SATURA · baja la ganancia del micrófono». El indicador se queda encendido hasta pulsarlo |
| **ALTO** | Picos por encima de −3 dBFS | `warn`, `triangle-alert` |
| **BAJO** | RMS de la frase por debajo de −30 dBFS | `warn`, `volume-1`, «BAJO · acércate o sube la ganancia» |
| **BIEN** | Picos entre −18 y −6 dBFS | `fg-muted`, `circle-check`. Nunca «perfecto» |

- Los umbrales salen del §2.5 y son ajustes del espacio. En el navegador son **orientativos**; los valores que se guardan son los que mide el worker sobre el original.

### 6.3 Latencia

Dos pruebas, las dos medidas por correlación cruzada entre lo que sale y lo que entra:

- **Loopback**: se conecta la salida a la entrada (un cable, o los auriculares pegados al micrófono) y se reproduce una ráfaga corta. Es la más exacta.
- **Palmada**: suenan cuatro clics a 1 s y el narrador da una palmada **a la vez que cada uno**. Se toma la mediana de los cuatro desfases. Menos exacta (depende del narrador), pero no necesita cable.

El resultado se enseña en milisegundos y en fotogramas al fps del proyecto («38 ms · 1 fotograma a 25 fps»), con el método y la fecha. Se guarda **por navegador y dispositivo** (en el navegador, porque depende del hardware) y se copia en cada toma. Si cambia el micrófono o la salida, se pide repetir. Con auriculares Bluetooth se avisa de que la latencia es alta y variable (**sin verificar** la cifra) y se recomienda cable.

### 6.4 Ruido de fondo y comprobaciones

- **Medir el ruido**: 5 s de silencio en la sala; se enseña el RMS en dBFS y se compara con el umbral (−60 dBFS por defecto): «Ruido −64 dBFS · por debajo del umbral» o «Ruido −52 dBFS · por encima de −60: se oirá».
- Cada toma mide además el ruido de su pre-roll (los segundos antes de entrar), sin hacer nada aparte.
- **Lista antes de grabar**, cada punto con su estado: permiso de micrófono, procesado del navegador apagado, frecuencia real, captura sin pérdida o con pérdida, latencia calibrada o estimada, salida por auriculares o por altavoz (si es altavoz: «Los pitidos y el animatic se colarán en la toma»).

## 7. Captura sin pérdida

### 7.1 Qué se graba

- **WAV PCM de 48 kHz y 24 bits, mono**, una toma por fichero. Es lo que ya entra hoy por subida y lo que pide el paquete de Resolve.
- Peso: 48 000 × 3 bytes = **8,6 MB por minuto**. V7.2 (unos 10 s más 5 s de pre-roll y 3 s de cola) pesa unos 2,6 MB. Una toma de take queda muy por debajo del límite de subida de 50 MB, que admite tomas de hasta unos 5 minutos y medio.
- Se graba **todo el pre-roll y la cola** (desde que arranca la cuenta atrás hasta 3 s después del TCR de salida), para que haya aire alrededor y se pueda ajustar en Resolve.

### 7.2 Cadena en el navegador

```
getUserMedia(micrófono, sin procesado) → MediaStreamAudioSourceNode
  → AudioWorkletNode «capture» (Float32, bloques de 128 muestras)
      → MessagePort (buffers transferibles) → Worker
          → PCM de 24 bits → OPFS (escritura incremental, a prueba de cierres)
  → AnalyserNode → vúmetro y ruido (hilo principal, 30 fps)
al parar: el Worker cierra el WAV (cabecera RIFF con tamaño real) → subida al API → Asset original
```

- **Restricciones de `getUserMedia`**: `echoCancellation: false`, `noiseSuppression: false`, `autoGainControl: false`, `channelCount: 1` y `sampleRate: 48000` (como ideal, no exacto, para no fallar). El micrófono elegido va por `deviceId: {exact: …}`.
- **Comprobar lo aplicado**: tras abrir el micrófono se lee `track.getSettings()` y se guarda con la toma (`VoiceTake.capture`, ADR-029). Si alguna de las tres sigue activa, la sala de control lo dice con texto: «El navegador mantiene la supresión de ruido: la toma no será limpia». No se supone nada del navegador.
- **AudioWorklet**: el procesador corre fuera del hilo principal y recibe bloques de 128 muestras ([Audio Worklet, Chrome for Developers](https://developer.chrome.com/blog/audio-worklet)). Manda los bloques a un Worker por `MessagePort` con buffers transferibles.
- **Sin `SharedArrayBuffer`**: exige aislamiento de origen cruzado (cabeceras COOP y COEP) ([SharedArrayBuffer, MDN](https://developer.mozilla.org/en-US/docs/Web/JavaScript/Reference/Global_Objects/SharedArrayBuffer)), y esas cabeceras pueden romper Google One Tap y la carga de assets de GCS. Si un día hace falta por rendimiento, se aíslan solo las rutas del estudio.
- **OPFS**: el Worker escribe el PCM en el sistema de ficheros privado del origen con `createSyncAccessHandle()`, que solo existe en workers ([Origin private file system, MDN](https://developer.mozilla.org/en-US/docs/Web/API/File_System_API/Origin_private_file_system)). Si la pestaña se cierra o el navegador se cuelga, la toma sigue en disco y al volver se ofrece «Toma sin subir · V7.2 · toma 5 · 0:18» (E50c). Hecho así: el hilo principal ya recibe los bloques del worklet para el vúmetro y los reenvía al worker de OPFS (una copia transferible por bloque); el worker escribe la cabecera con el tamaño real cada segundo, y al recuperar se rehace con la longitud del fichero.
- **`AudioContext({sampleRate: 48000, latencyHint: "interactive"})`**: se lee `ctx.sampleRate` después de crearlo, porque el navegador puede no respetarlo ([AudioContext(), MDN](https://developer.mozilla.org/en-US/docs/Web/API/AudioContext/AudioContext)). Si no es 48 kHz, se graba a la frecuencia real y se dice («Grabando a 44,1 kHz: lo da el dispositivo»); **no se remuestrea en el navegador**. Si hace falta, la derivada la hace el worker.

### 7.3 Reserva: MediaRecorder

- Solo si no hay AudioWorklet o falla al arrancar. Graba con pérdida: WebM/Opus en Chrome y Firefox, MP4/AAC en Safari ([MediaRecorder API, WebKit](https://webkit.org/blog/11353/mediarecorder-api/) · [isTypeSupported(), MDN](https://developer.mozilla.org/en-US/docs/Web/API/MediaRecorder/isTypeSupported_static)). Ninguno documenta una opción sin pérdida.
- La toma se marca como **«con pérdida»** (insignia `warn` con `triangle-alert`), la sala de control lo avisa antes de grabar y el paquete de Resolve la acepta igual, pero el informe lo dice.

### 7.4 Dónde cae la toma

- La toma graba desde un instante conocido de la línea de tiempo del proyecto: el inicio del pre-roll. El reproductor del animatic y el micrófono comparten el `AudioContext`, así que se sabe en qué muestra de la captura empezó a sonar ese instante.
- A ese instante se le resta la **latencia de ida y vuelta** medida (§6.3). Lo que queda es **dónde cae la primera muestra del fichero**, y se guarda **relativo al inicio del hueco del bloque** (el mínimo inicio de sus planos): `VoiceTake.slot_offset_s`, en segundos con tres decimales (ADR-016).
- Así, si se retocan los tiempos de los planos, la toma se mueve con su bloque. Si el hueco cambia de **duración**, la toma puede dejar de encajar: la captura guarda el hueco con el que se grabó y la toma se marca **«para revisar»** y Tomas avisa «El hueco de V7 cambió 1,2 s desde que se grabó esta toma». **No se mueve sola** (decidido, §14): «Mantenerla aquí» guarda el hueco nuevo como el de la toma y quita la marca; «Recolocar con la regla» la pasa a la regla del tercio. La marca se calcula comparando el hueco actual con el guardado, no se guarda aparte.
- **Ventana de voz**: el inicio de la voz dentro del fichero se conoce (la duración del pre-roll, más lo que el worker detecte de silencio) y el final lo mide el worker. Se guardan `speech_start_s` y `speech_end_s`, relativos al fichero. `VoiceTake.duration_s` es la duración de la **voz**, no la del fichero (que está en el `Asset`). La voz colocada de una toma grabada va de `hueco + slot_offset_s + speech_start_s` a `hueco + slot_offset_s + speech_end_s`, y es lo que usan el ducking de la música, los subtítulos de la guía, el informe de mezcla y «Cómo respira» (§3.5).
- Precisión: con la latencia calibrada, el error esperado está por debajo de un fotograma a 25 fps (40 ms). Sin calibrar, se usa `baseLatency + outputLatency` del contexto como estimación, que **solo cubre la salida** (la latencia de entrada no la da el navegador de forma fiable), y la toma lleva «latencia estimada» (insignia `warn`).

### 7.5 Subida y derivadas

- Al parar, el WAV se sube **intacto** como `Asset` original (`kind=VOZ`, `origin=uploaded`, con su `sha256`), y se crea la `VoiceTake` del take con su número, su desfase, su captura y lo que la dirección había pedido. La ventana de voz la completa el worker.
- El dominio encola `derive_asset` en la misma transacción (ADR-028): el worker hace la derivada Opus mono para escuchar (ADR-028 §4) y **mide** la toma: pico, true peak, LUFS integrado, ruido de fondo en el pre-roll y número de muestras saturadas. Se guarda en `VoiceTake.measurements`.
- Mientras la derivada no existe, Tomas reproduce el original desde OPFS (está en el propio navegador), así que se puede escuchar al instante.
- Si la subida falla, la toma queda en OPFS como «sin subir» y se reintenta; nunca se borra del disco local hasta que el API confirma el `sha256`.

## 8. Tomas (E52, E52 claro, T52)

Ruta: `/p/<slug>/estudio/<take>/tomas`, o la pestaña «Tomas» del lector. Es la vista de trabajo del narrador; E53 es la de la dirección, con las mismas tomas.

- **Arriba**: el animatic del take con su pre-roll y su cola, y la línea de tiempo del tramo con las pistas A1 (toma), A3–A5 (ambientes) y A4 (música), con los colores fijos de DESIGN.md §2.
- **Lista de tomas** del take, la más reciente arriba: número, quién lee, hora, duración de la voz, forma de onda, medidas (pico, LUFS, ruido; «sin medir» mientras el worker no ha terminado), origen (grabada, subida o generada), lo que la dirección pidió antes de esa toma y su nota sobre ella.
- **Escuchar**: cada toma suena **sobre el animatic** con la música y los efectos, colocada en su sitio, desde su **derivada normalizada** (ADR-028), para comparar las tomas **a igual nivel**; el original no se toca. `1`–`9` cambian de toma en el mismo instante.
- **Elegir la buena**: «Elegir esta toma» (con permiso de edición). La elegida lleva `circle-check` en `ok` y el rótulo «ELEGIDA».
- **Regrabar un trozo dentro de la toma (punch-in)**: se arrastra sobre la forma de onda y «Regrabar este trozo» graba solo ese tramo con su pre-roll. Con takes cortos lo normal es repetir el take entero, así que el punch-in queda como herramienta secundaria (decidido, §14). Ver §8.1.
- **Recolocar con la regla**: en el menú de cada toma grabada. La toma deja de usar su desfase y se coloca con la regla del tercio (README §9.2, paso 3); «Volver a donde se dijo» lo deshace. El desfase medido no se borra.
- **Borrar** una toma va al final, con el botón de peligro y confirmación. Borrar la toma no borra el original en GCS hasta la purga del espacio.

### 8.1 Punch-in sin tocar el original

El original es intocable (ADR-028), así que el punch-in no puede reescribir el fichero. Dos maneras:

| Opción | Qué se guarda | Cómo se escucha y se exporta |
| --- | --- | --- |
| **A · Toma hija** (propuesta) | Una `VoiceTake` nueva con `punch_of_take_id` (la madre), `punch_in_s` y `punch_out_s` (relativos a la madre) y su propio WAV | La escucha compone madre + hija con fundidos cruzados de 10 ms. En Resolve, la madre y la hija van como **dos clips en A1**, la hija encima del tramo |
| **B · Derivada compuesta** | Igual que A, más una derivada `voice.comp` hecha por el worker | Un solo fichero en A1, pero un cambio obliga a rehacer la derivada y el montador pierde los cortes |

Una hija **no lleva número de toma propio** (se rotula «4.1», «4.2» por orden), **nunca puede ser la elegida** y no sale en los listados de tomas ni en el MCP salvo dentro de su madre.

## 9. Exportación a Resolve

- Cada bloque aporta a la pista **A1 Voz** lo que dice el §3.6: las tomas elegidas de sus takes, cada una como un clip, o su toma de bloque, siempre desde el **original**.
- Una toma grabada se coloca en `hueco + slot_offset_s` (el fichero entero, con su aire, que el montador recorta si quiere); una toma sin desfase, con la regla del tercio. El paso 3 del README §9.2 cambia solo en eso.
- El paso 2b (nivelar la voz a `voz_lufs`) sigue igual: trabaja sobre una copia, nunca sobre el original.
- Con punch-in de la opción A, la madre y las hijas van como clips separados.
- El manifiesto lleva por toma: el take («V7.2»), `slot_offset_s`, la ventana de voz, la latencia, el método de captura y si es con pérdida, para que el informe del paso 9 lo cuente. Un take sin toma elegida sale en el informe como hueco.

## 10. Sesión remota (fase posterior a la 6, solo especificada)

La dirección y el narrador en sitios distintos. No se implementa en la fase 4.

- **Escucha por WebRTC**: la dirección oye al narrador, y el narrador oye el animatic y a la dirección, por una conexión WebRTC con Opus. Es solo para oírse y dirigir; **nunca es la toma**.
- **Cada uno graba en local a máxima calidad** (double-ender, §2.4): el narrador con la cadena del §7, y la toma se sube igual que en local. La dirección puede grabar su lado como referencia.
- **Mandos de la dirección**: elegir el take, arrancar la cuenta atrás en los dos lados (la orden lleva el TCR del take, y cada navegador cuenta con su reloj de audio), pedir otra toma con indicación, anotar y elegir la buena (§5.3). El narrador ve las peticiones en el lector al momento.
- **Sincronía de las pistas**: cada lado cuenta sobre el `currentTime` del animatic y deja una marca sonora al empezar, para alinear las dos grabaciones al subirlas.
- **Señalización y NAT**: la señalización va por el API (WebSocket autenticado con la sesión). Hace falta un servidor TURN para redes con NAT simétrico; para autohospedar, coturn (BSD). Es un componente nuevo y necesita su ADR cuando llegue.
- **Permisos**: el narrador puede ser un invitado con permiso de edición solo para ese proyecto (ADR-002). Su toma lleva su usuario.
- **Lo que no se hace**: ni grabar la llamada como toma, ni mezclar en el servidor, ni transcodificar en directo.

## 11. Riesgos

| Riesgo | Qué se sabe | Qué se hace |
| --- | --- | --- |
| **Safari no respeta la captura sin procesado** | WebKit corrigió en 2019 que `echoCancellation: false` no hiciera nada, y apagarla apaga también el control de ganancia ([WebKit 179411](https://bugs.webkit.org/show_bug.cgi?id=179411)). Hay informes abiertos de audio solo en el canal izquierdo con la cancelación apagada ([WebKit 281978](https://bugs.webkit.org/show_bug.cgi?id=281978), bug tracker, **visto en buscador, sin abrir**) y de estéreo aunque se pida mono: un desarrollador lo describe en Safari 26 para macOS con `channelCount: 1` y la cancelación de eco apagada ([Apple Developer Forums](https://developer.apple.com/forums/thread/804765), foro, sin respuesta de Apple). El modo de micrófono de macOS (Aislamiento de voz) va por encima del navegador y no hay API para apagarlo (**sin verificar**) | Se lee `getSettings()` y se enseña lo aplicado (§7.2). Si el canal izquierdo está vacío o el derecho duplicado, se graba el canal con señal y se dice. **Prueba de captura el día de implementar** en Chrome, Safari y Firefox en el Mac de Martin y en un iPad, con un tono y con voz, y los resultados van a este documento. Chrome es el navegador recomendado hasta que la prueba diga otra cosa |
| **Chrome y la supresión de ruido del hardware en macOS** | Chrome solo deja de tocar la supresión de ruido del propio dispositivo cuando `echoCancellation` va apagado, y lo presentó en Chrome 64 como experimento con origin trial o bandera, solo en macOS y en dispositivos que la dejan conmutar ([Disabling hardware noise suppression, Chrome for Developers](https://developer.chrome.com/blog/disabling-hardware-noise-suppression/)). No se sabe si hoy viene por defecto (**sin verificar**) | Pedir siempre las tres restricciones a la vez y medir en la prueba de captura si el ruido de fondo cambia al apagarlas; lo trajo el borrador de la sesión principal |
| **Elegir la salida en Safari e iOS** | Safari para iOS tenía un fallo por el que `setSinkId()` decía que sí pero no cambiaba la salida con un `MediaStream` de WebRTC de una pista; está corregido en WebKit desde julio de 2026, sin versión de Safari anunciada ([WebKit 320087](https://bugs.webkit.org/show_bug.cgi?id=320087)) | En Safari se recomienda elegir los auriculares en el sistema y no se promete la selección de salida; afecta sobre todo a la sesión remota |
| **Latencia de entrada y salida** | `outputLatency` está en Chrome 102, Firefox 70 y Safari 18.4 ([web.dev](https://web.dev/articles/audio-output-latency) · [MDN](https://developer.mozilla.org/en-US/docs/Web/API/AudioContext/outputLatency)), pero es una estimación de la salida. Los auriculares Bluetooth la suben mucho | Calibrar con loopback o palmada (§6.3), guardar la latencia en cada toma y marcar «latencia estimada» cuando no se calibró. El desfase se puede corregir a mano en Tomas (±1 fotograma) |
| **Permiso de micrófono en HTTPS con IP privada** | `getUserMedia` exige contexto seguro. `https:` cuenta como seguro y `localhost`/`127.0.0.1` también aunque sean `http`, pero una IP privada (`192.168.x.x`) **no** tiene excepción ([Secure contexts, MDN](https://developer.mozilla.org/en-US/docs/Web/Security/Secure_Contexts)): con `http://192.168…` no hay micrófono. Que `https://192.168…` con un certificado autofirmado aceptado a mano funcione es una **deducción, sin probar**: entra en la prueba de captura. El aviso de Acceso a la red local de Chrome 142 afecta a peticiones de páginas públicas hacia la red local, no al micrófono ([Local Network Access, Chrome](https://developer.chrome.com/blog/local-network-access)) | La instancia pública (`lightwake.app`) ya va por HTTPS válido. Para autohospedar en casa, `docs/self-hosting.md` recomendará un nombre con certificado real (Caddy con DNS-01, o `*.ts.net` de Tailscale) en vez de una IP. Si la página no es contexto seguro, el estudio no se abre y lo explica: «El micrófono necesita HTTPS: abre Lightwake por su nombre, no por la IP». Si el estudio se incrusta en un iframe, hace falta `allow="microphone"`. La `Permissions-Policy` de `microphone` permite por defecto el propio origen (`self`, [MDN](https://developer.mozilla.org/en-US/docs/Web/HTTP/Headers/Permissions-Policy/microphone)): basta con que ninguna cabecera de la app la restrinja, y se comprueba al implementar |
| **Safari pide permiso a menudo** | Safari puede volver a pedir el micrófono en cada carga (**sin verificar**) | El estudio es una sola página: se pide una vez al entrar y el micrófono se mantiene abierto mientras se está en ella |
| **Perder una toma** | Cierre de pestaña, cuelgue o subida fallida | OPFS y reintento (§7.5); la toma se borra del navegador solo con el `sha256` confirmado |
| **Pitidos en la toma** | Si la salida es el altavoz, el micrófono los recoge | Aviso en la sala de control (§6.4) y recomendación de auriculares cerrados |
| **El pautado se desfasa del texto** | Si se corrige el literal de un bloque, los cortes de sus takes pueden caer en otro sitio | Los takes no se reescriben solos: el bloque avisa «revisa el pautado» y la dirección mueve los cortes (§3.2) |

## 12. Criterios de aceptación

Tomados del borrador de la sesión principal y adaptados a los takes:

1. **Una toma de take** de 30 s se graba en Chrome y en Safari en WAV de 48 kHz y 24 bits, se sube intacta (mismo `sha256`) y aparece como `VoiceTake` de su take, con su derivada Opus y sus medidas.
2. **`getSettings()`** confirma el procesado apagado, o la sala de control lo avisa antes de grabar.
3. **La prueba de latencia** coloca una palmada grabada sobre el pitido con un error de **±1 fotograma** (40 ms a 25 fps) o menos.
4. **Un punch-in** de 2 s sustituye su tramo sin clic audible y llega a Resolve como clip encima de la toma madre.
5. **Las tomas elegidas** de los takes de un bloque entran en A1 del paquete de Resolve, cada una en su sitio; un take sin toma sale como aviso.
6. **La dirección** pide otra toma desde E53 y el lector la enseña antes de la cuenta atrás siguiente; la toma nueva guarda qué se pidió.
7. **Partir V7** en dos takes no rompe la ida y vuelta del `planos.json` ni la guía.

## 13. Diseño en Pen

Las pantallas están en `design/lightwake.pen` (fusionadas el 24 nov 2026), y las capturas en `design/capturas/2026-11-23-estudio-voz/`. Las dos rutas están fuera de git, como el resto del diseño (contienen material de un proyecto real). Escritorio a 1440 × 1024; **tableta en horizontal a 1180 × 820** (iPad Air), que no estaba fijada en DESIGN.md.

| # | Pantalla | Estado que enseña |
| --- | --- | --- |
| E50 | Lector | V7.2 en cuenta atrás de pitidos (●●●○), cabecera del take con TCR y narrador, petición de la dirección, indicación, texto del take entero, guion pautado a la izquierda y sala de control en pequeño |
| E50b | Modo cabina | V7.2 grabando (toma 4): piloto de grabación, cabecera del take, indicación y texto a 40 px con la línea actual marcada |
| E51 | Sala de control | Dispositivos, procesado aplicado, vúmetro con aviso de saturación, ruido medido, latencia calibrada y lista antes de grabar |
| E52 | Tomas | Cuatro tomas de V7.2, la 3 elegida, lo que pidió la dirección y su nota en cada una, la 4 con un trozo elegido para punch-in, «Recolocar con la regla» en la 2 y la 1 marcada «para revisar» porque el hueco cambió |
| E52 claro | Tomas en tema claro | La misma E52 con el tema claro |
| E53 | Dirección de voz | La visión, el guion pautado con el estado de cada take, el take V7.2 con su texto partido, TCR e indicación, sus tomas para escuchar, «Pedir otra» con su campo abierto y «Elegir esta toma» |
| T50 | Lector en tableta | V7.2 con la cuenta atrás de streamer; el take se elige arriba y la sala de control queda en una barra de estado abajo |
| T51 | Sala de control en tableta | Hoja inferior sobre el lector, con los estados de aviso: nivel BAJO, ruido por encima del umbral, Safari que da estéreo (se graba el canal izquierdo), salida del sistema sin `setSinkId` y salida por altavoz |
| T52 | Tomas en tableta | Animatic y línea de tiempo arriba, la lista de tomas debajo |
| T53 | Dirección de voz en tableta | La dirección en otro dispositivo de la misma sala: el take, sus tomas, pedir otra y elegir |

Las cifras de los vúmetros y medidas de las pantallas son **valores de ejemplo** y lo dicen.

Capturas: `E50-lector.png`, `E50b-modo-cabina.png`, `E51-sala-de-control.png`, `E52-tomas.png`, `E52-tomas-claro.png`, `E53-direccion-de-voz.png`, `T50-lector-tableta.png`, `T51-sala-de-control-tableta.png`, `T52-tomas-tableta.png` y `T53-direccion-de-voz-tableta.png`. Los números E31–E33 ya estaban usados en el `.pen` (entrega al cliente y su página), por eso el estudio va en E50–E53.

## 14. Decisiones de Martin (23 nov 2026)

Martin aceptó las recomendaciones («Tus recomendaciones», transmitido por la sesión principal):

1. **V7 se parte en dos takes por intención** (V7.1 y V7.2).
2. **Punch-in dentro de la toma: sí**, como toma hija con dos clips en A1; pero lo normal es regrabar el take entero, como en sala (§8.1).
3. **Botón «Recolocar con la regla»** en cada toma grabada: la toma deja de usar su desfase y se coloca con la regla del tercio; «Volver a donde se dijo» lo deshace (§8).
4. **Si el hueco del bloque cambia de duración** después de grabar, la toma se marca **«para revisar»** y se avisa; no se mueve sola. «Mantenerla aquí» quita la marca (§7.4).
5. **Pitidos a 1 s** con entrada en el cuarto tiempo; el **streamer queda como opción** (§4.3).
6. **Chrome recomendado; Safari con aviso** hasta que la prueba de captura diga otra cosa (§11).
7. `design/estudio-voz.pen` **se fusiona dentro de `design/lightwake.pen`** al fusionar la rama. Hecho el 24 nov 2026.
8. **Mono por defecto** (el estéreo no se ofrece en la fase 4).
9. **La sesión remota** queda para una fase posterior, fuera de la fase 6 (§10).
10. **El corto de ejemplo se describe en abstracto** en esta especificación: sin textos literales ni autores.

## 15. Estado de la implementación (23 nov 2026)

Implementado en la rama `claude/estudio-voz-spec-7c2a5f`, sobre `feat/phase-1`, con el plan aprobado por Martin de antemano.

**Hecho**
- Migración `0032_voice_studio` (tabla `voice_cues` con RLS, columnas de `voice_takes`, índices de activa por take y por bloque) y un take por bloque al migrar.
- Dominio y servicio `services/studio.py`: pautar (partir y unir), TCR, indicaciones, marcas, tomas grabadas con su desfase y su captura, elegir, pedir otra, notas, recolocar con la regla, mantener aquí, visión e historial (`audit_log`). La línea de tiempo, la cadena, las instantáneas y el manifiesto de Resolve siguen las reglas del §3.
- API `/v1/projects/{ref}/studio` y herramientas MCP (`studio_view`, `split_voice_cue`, `set_voice_cue`, `request_retake`, `choose_take`, `set_voice_direction`; `activate_take` acepta «V7.2»).
- Worker: `measure_voice_take` (ventana de voz, ruido del pre-roll, pico, pico real, LUFS y muestras saturadas), sin tocar las derivadas del ADR-028.
- Runner local: una toma por take en A1 en su sitio medido y avisos en el informe. Las hijas del punch-in van encima, recortadas a su trozo con fundidos de 10 ms, y la madre queda en silencio debajo (sobre una copia; el original no se toca).
- Copia de seguridad en el navegador (§7.2, §7.5): mientras se graba, un worker escribe el PCM en OPFS (`studio-takes/<id>.wav`, con la cabecera al día cada segundo) y un JSON al lado con el take (por su UUID, no por su código), el número y el cuerpo de la toma, escrito en el primer bloque. La toma sale del navegador solo cuando el `sha256` del asset subido coincide con el local. Al volver, el lector ofrece «Toma sin subir · V7.1 · toma 3 · 0:08,5» con «Subirla» y «Descartar» (E50c). Una toma cortada antes del TCR de entrada, o sin cuerpo, se descarta sola; una cortada a mitad de la voz se ofrece con su duración real. Probado en Chrome: recarga a mitad de grabación, subida fallida y recarga, y subida normal; el worker midió la toma recuperada.
- Punch-in (§8.1): en Tomas se arrastra sobre la forma de onda de una toma grabada; sale «Trozo 3.1 · 0:07,8–0:12,1 del fichero de la toma 3 · seleccionado» con «Escuchar el trozo» y «Regrabar este trozo». El lector graba solo ese tramo (pre-roll, pitidos al punto de entrada, 1 s de cola) y en el pre-roll suena la madre. La hija guarda en `capture.parent_offset_s` dónde empieza su fichero respecto al de la madre, así que la sigue si se recoloca; suena solo en `[punch_in, punch_out]`. El servicio comprueba que el trozo cabe en el fichero y no pisa otro, y un punch-in no gasta la petición de la dirección. Una toma con trozos se escucha compuesta (fundidos de 10 ms). Probado en Chrome con un proyecto real: V7.2 toma 3, trozo 7,8–12,1 s, colocado en 174,043–178,343 dentro de la madre, un solo ducking, y sigue a la madre al recolocarla.
- Web: biblioteca de captura (AudioWorklet a WAV de 48 kHz y 24 bits, comprobada en Chrome con un oscilador: método `worklet`, cabecera y tamaño correctos, subida y alta de la toma con 201), pantallas E50 lector, E50b cabina, E51 sala, E52 tomas y E53 dirección, en claro, oscuro y tableta, en español e inglés.

**Pendiente**
- La reserva con MediaRecorder (§7.3) no pasa por OPFS: sus trozos comprimidos no se pueden escribir como PCM, así que una toma con pérdida que no se sube se pierde al cerrar la pestaña.
- Tomas no reproduce desde OPFS mientras la derivada no existe (§7.5): escucha el asset subido.
- Borrar un trozo regrabado (punch-in) desde la interfaz; hoy se graba otro trozo o se repite la toma.
- En Resolve, la madre y la hija comparten A1: falta comprobar en Resolve que la hija queda encima sin desplazar a la madre (en la mezcla del paso 9 ya suenan bien, porque la madre va en silencio en ese tramo).
- El modo bucle y la escucha sobre la mezcla con los deslizadores (hoy la toma suena sola o con sus trozos).
- Grabar otra vez el mismo trozo: el servicio lo rechaza porque pisa la hija que ya existe, y el lector lo dice y ofrece descartarla. Falta decidir si un intento nuevo debe sustituir a la hija anterior.
- Sin probar: la interfaz nueva (aviso de toma sin subir, selección del trozo, aviso del punch-in) en tableta, en tema claro y en inglés; Safari; dos pestañas del lector abiertas a la vez (una puede ofrecer, y borrar, la toma que la otra está grabando).
- En el paquete de Resolve, la hija se nivela (paso 2b) por separado de su madre, así que puede quedar a otro nivel. Además, la madre se silencia en seco en su tramo, sin fundido; solo la hija lleva fundidos de 10 ms.
- La ruta es `/p/<slug>/estudio?take=V7.2`, no `/estudio/<take>`.
- La guía sigue sacando los subtítulos de los planos, no de las ventanas de voz.
- Prueba de captura con micrófono real en Chrome, Safari, Firefox y iPad (§11) y medir la latencia real.

**Riesgos conocidos**
- **Restaurar una instantánea borra las tomas grabadas**: la restauración borra los bloques de voz y, en cascada, sus tomas (ya pasaba antes del estudio). Las instantáneas guardan los takes, pero no las tomas.
