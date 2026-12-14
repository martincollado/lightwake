---
name: Lightwake
status: fase-0B · aprobado el 22 nov 2026, ampliación incluida (lienzo completo, open source)
stack: Astro + React + Tailwind v4 + shadcn (radix-nova)
fuente: design/lightwake.pen (copia del documento vivo de Pencil, storyflow.pen)
tokens: apps/web/src/styles/global.css (cuando exista)
---

# DESIGN.md: sistema de diseño de Lightwake

Plataforma open source (AGPL-3.0) y autohospedable para preparar rodajes de vídeo y foto. Nace como la herramienta de Martin. Hereda el sistema de un proyecto anterior del autor, que a su vez viene de Aerset: neutros puros, Space Grotesk 600, DM Sans, JetBrains Mono en versal para los datos y radio de 10 px. Se adapta a un producto de trabajo creativo con mucha imagen. **Manda el diseño aprobado en `design/lightwake.pen`.** Este fichero explica sus reglas, y si los dos no coinciden, se corrige este.

## 1 · Qué es y cómo habla

- **Preparar y comprobar, no inventar.** La interfaz enseña lo que hay y lo que falta. Un dato sin comprobar se rotula «por comprobar» o «compruébalo»; nunca se rellena para quedar bien.
- **Voz operativa y seca.** Frases cortas, verbo primero, sin exclamaciones: «6 planos por comprobar», no «¡Te quedan cosas!».
- **La imagen manda.** Viñetas, mapas y la línea de tiempo son la región dominante. Los datos van alrededor, en mono.
- **La app nunca concede permisos.** Cita lo que hay, con fuente y fecha, y no dice «puedes rodar».
- **Nada de pago sin un sí.** Cualquier acción que gasta enseña el coste estimado en el propio botón: «Aprobar y generar · 0,21 $».

## 2 · Tokens

Son variables del `.pen` con tema `mode`: `dark`, que es el de por defecto, y `light`. **Los dos temas son de primera clase** (ADR-022): el usuario elige oscuro, claro o «como el sistema». E8 tiene su versión clara en el `.pen` como prueba. En código se usan por rol, **nunca** un hexadecimal a pelo.

| Token | Oscuro | Claro | Rol |
|---|---|---|---|
| `bg` | `#0A0A0A` | `#FFFFFF` | Fondo de página |
| `surface` | `#141414` | `#FFFFFF` | Tarjetas, paneles, barra lateral |
| `surface-2` | `#1F1F1F` | `#F5F5F5` | Elemento activo, hover y campos secundarios |
| `fg` | `#FAFAFA` | `#0A0A0A` | Texto principal |
| `fg-muted` | `#A1A1A1` | `#6F6F6F` | Texto de apoyo. Es el suelo: sin alfa encima |
| `border` | `#262626` | `#E5E5E5` | Filetes y bordes de tarjeta |
| `control-border` | `#717171` | `#868686` | Borde de una acción o un campo (3:1) |
| `secondary` / `secondary-hover` | `#2A2A2A` / `#363636` | `#EBEBEB` / `#DEDEDE` | Relleno del botón secundario: lo que un campo no tiene (aprobado el 4 dic 2026) |
| `primary` / `primary-fg` | `#E5E5E5` / `#171717` | `#171717` / `#FAFAFA` | La acción primaria, que se invierte con el tema |
| `accent` | `#4FB6BF` | `#0E6B75` | **El único acento**: azul petróleo, la marea |
| `accent-soft` | `#0F2A2D` | `#E3F2F3` | Fondo de lo seleccionado o actual |
| `ok` | `#56D980` | `#008235` | Seguro, hecho, completado |
| `info` | `#60B0FF` | `#186BC5` | Con permiso, voz, información |
| `warn` | `#F5AA00` | `#874F00` | Por comprobar, sin coordenadas, sin fuente |
| `destructive` | `#FF6467` | `#DD0000` | Borrar, error, correo rechazado, tramo sin música |

Aprobado (§6f): ocho colores por persona `presence-1`…`presence-8` y `presence-fg` (valores en §6f), solo para cursores, selección ajena y avatares; nunca como estado.

Variables de forma: `radius` vale 10 y `radius-sm` vale 6. Variables de familia: `font-display`, `font-text` y `font-mono`.

### Para qué es el acento (y para qué no)

El azul petróleo marca **lo vivo** y nada más:

- La etapa actual de la cadena.
- La marca del elemento activo en la navegación.
- La selección: el nodo del lienzo, la fila de la tabla, la versión activa y el cue.
- El cabezal de la línea de tiempo.
- La caja del presupuesto.

No es decoración, ni un color de estado, ni un color de marca para titulares.

### Colores fijos del sol y de la línea de tiempo

No cambian con el tema, porque representan cosas del mundo:

| Uso | Color |
|---|---|
| Noche | `#101A2E` |
| Hora azul | `#2A4A8A` |
| Hora dorada | `#C98A2B` |
| Luz rasante | `#8C7A55` |
| Día | `#5E6B73` |
| Clip de voz (A1) | `#1E4A6B` |
| Sonido real (A2) | `#6B4A12` |
| Ambientes (A3 y A5) | `#2F4F3A` |
| Música (A4) | `#3A3F66` |
| Stock (V2) | `#7A4A1E`, con borde `#C9772B` |
| Tramo sin música | `#FF6467` al 20 % con borde discontinuo |
| Fondo del modo cabina (estudio de voz, propuesta) | `#000000` |
| Marcas de las integraciones (Ajustes → Integraciones, Pen E99a) | Los colores de cada dueño, dentro de su propio azulejo con fondo (`apps/web/src/assets/integrations/`): una marca no se recolorea, y el azulejo la hace legible en claro y en oscuro |
| Texto sobre imagen o sobre una pista | `#FAFAFA` |
| Fotograma de respaldo (imagen ausente o rota), en claro y en oscuro | `#0A0A0A`, rótulo `#FAFAFA` al 50 % |
| Estilos del boceto (tres, Pen E99e/E99f; elección del dueño 2026-12-02: «las 3 con un selector de estilos») | Los mismos nombres de papel y tinta pintados con otro juego de colores. El boceto guarda `style` (`classic`, `notebook`, `slate`) solo cuando alguien lo elige en el menú Papel; sin `style` sigue al tema del lienzo: **Tinta de cuaderno** en claro y **Pizarra de rodaje** en oscuro. Cambiar de estilo recolorea todo el boceto y no toca ningún trazo. El PNG lleva el papel del estilo; el SVG va sin papel, con las tintas del estilo |
| Clásico (`classic`) | Papel `#F4F4F2`, Marfil `#F1EBDD`, Azul plano `#E4EDF4`, Gris claro `#E1E3E5`. Negro `#1F2328`, Rojo `#C2413A`, Azul `#2E7DB5`, Verde `#2E8556`, Violeta `#7A4FB5` (azul y verde bajan a 3,5:1 en los papeles más oscuros) |
| Tinta de cuaderno (`notebook`) | Blanco `#FAFAF8`, Marfil `#F3EEE2`, Azul plano `#E8F0F7`, Gris claro `#E6E7E9`. Negro `#111418`, Rojo `#C8102E`, Azul `#1A5FB4`, Verde `#17773F`, Violeta `#5B2FB0` (todas ≥ 4,5:1 en los cuatro papeles) |
| Pizarra de rodaje (`slate`) | Pizarra `#1B1D21`, Grafito `#23262B`, Noche `#14213A`, Sepia `#2A2622`. Tiza `#F2F2F0`, Rojo `#FF6B5E`, Azul `#5DB4FF`, Verde `#4CD08A`, Violeta `#B99CFF` y **Ámbar** `#F5B83D`, que solo se ofrece aquí (sobre papel oscuro se lee ámbar, no marrón) |
| Nombres guardados | Papel: `paper`, `ivory`, `blue`, `grey`. Tinta: `fg`, `destructive`, `info`, `ok`, `violet`, `warn`. Nunca el hexadecimal; cambiar de tinta solo afecta a lo nuevo. Fuera de Pizarra, los trazos antiguos con `warn` se pintan como se dibujaron (`#874F00`) |
| Herramientas del boceto (Pen E99g en la web, M99e en el iPad) | Pluma, Lápiz, Rotulador y Subrayador; Goma (por trazo o por zona), Lazo, Formas (línea, flecha, rectángulo, elipse) y Texto; grosor fino, medio o grueso. Cada trazo guarda su herramienta en `t` (`pencil`, `marker`, `highlighter`, `shape`); sin `t` es la pluma. La presión del Apple Pencil da grosor a la pluma y al lápiz; con el dedo o el ratón el grosor es fijo. El subrayador se pinta al 35 % y debajo de la tinta; el lápiz, al 85 %. Solo las formas se cierran. La goma por zona parte el trazo en piezas y el lazo mueve quitando y añadiendo los mismos trazos, así que la fusión trazo a trazo no cambia |

Los colores de los marcadores son los de Resolve: azul para las partes, amarillo para los momentos, rojo para el silencio y morado para el título.

## 3 · Tipografía

| Rol | Familia | Uso |
|---|---|---|
| Display | **Space Grotesk** 600 | Titulares, códigos grandes (`1.1`), cifras clave y la cita literal en la ficha |
| Texto | **DM Sans** 400/500 | Cuerpo, botones, etiquetas |
| Meta y datos | **JetBrains Mono** | Rótulos en versal de 10–11 px con `letterSpacing` 1,5, además de códigos, tiempos, horas, azimuts y coordenadas |

- **Rótulo de sección**: mono, versal y `fg-muted`, por ejemplo «PARTE 1 · LLEGAR · 0:00–0:14».
- **Tiempos y cifras**: mono y tabulares, con coma decimal en castellano: «0,21 $» y «20,5 s».
- **Tipografías**: van como ficheros locales (OFL), nunca cargadas de Google Fonts en producción.

### Escala (revisada el 23 nov 2026: «la web es muy pequeño todo»)

Toda la web mide en `rem`, y la escala se cambia en **un solo sitio**: el tamaño raíz de `html` en `apps/web/src/styles/global.css`. Nada de tamaños fijos en px en las clases (salvo filetes de 1–2 px y el `letterSpacing`). Los tamaños de este documento son los de diseño a 16 px de raíz, y la pantalla los multiplica:

| Ancho | Raíz | Cuerpo (`text-sm`) | Rótulo mono | Control (`h-10`) |
|---|---|---|---|---|
| Móvil (< 768 px) | 17 px (×1,0625) | 14,9 px | 11,7 px | 42,5 px |
| Tableta (≥ 768 px) | 18 px (×1,125) | 15,8 px | 12,4 px | 45 px |
| Escritorio (≥ 1280 px) | 19,2 px (×1,2) | 16,8 px | 13,2 px | 48 px |

El lienzo (`packages/canvas-ui`) se queda en px: sus nodos se colocan en JS con medidas fijas y él mismo hace zoom.


## 4 · Espaciado, radios y movimiento

- Barra lateral flotante de 240 px (la del Lienzo, §6d; 52 px plegada) y barra superior de 60 px con miga y acciones (a 16 px de raíz; ver la escala en §3). El contenido de las páginas empieza a 280 px del borde (92 px con la barra plegada): `--board-left` (264/76, lo que usa el lienzo) más 16 px, para que la caja de la página mida lo mismo que con la barra fija de antes. El contenido lleva 24–40 px de margen y **empieza alineado a la izquierda del área principal**: un `max-w` limita el ancho de lectura, nunca un `mx-auto` que deje media pantalla vacía (fallo repetido, corregido en Ajustes y en el plan del día).
- Radio de 10 px en tarjetas y paneles, 6 px en botones, campos y chips, y 99 en insignias de estado.
- Casi sin sombras. Solo el diálogo modal lleva una, de desplazamiento 20 y desenfoque 60, sobre un velo negro al 70 %.
- El escritorio se diseña a 1440 px y el móvil a 390 px.
- **Cabecera móvil**: una sola barra de 56 px de diseño (≡, nombre del proyecto y campana, más un botón «⋯»), nada de migas ni chips apilados antes del contenido. Presencia, rol del asistente, «Compartir» y las acciones de la pantalla viven en el menú «⋯» (un `popover`, `.topbar-menu`), que se cierra al tocar una opción. El aviso «Hay cambios» sigue visible aunque el menú esté cerrado. En una página sin proyecto, la barra lleva el título de la página, como en M90a y M91a, y el H1 de la página, si dice lo mismo, queda solo para lectores de pantalla en el móvil.
- Movimiento mínimo y respetando `prefers-reduced-motion`. La deriva del 4 % de las viñetas en la guía es la única animación con intención.

## 5 · Marca

**Arco** (elegido por Martin el 23 nov 2026). Los maestros están en `design/brand/arco/`. Es el diagrama de trayectoria solar reducido a lo esencial: el sol recién salido sobre el horizonte y, por delante, en puntos, el camino que le queda. Cuenta el *despertar* de la hora dorada y lo que Lightwake calcula.

- **Piezas**: el símbolo (sol, cuatro puntos y barra de horizonte) y el logotipo «lightwake» en minúsculas, Space Grotesk 500 en trazos, con el horizonte apoyado en la línea base. En la web, el lockup es `components/brand/Logo.astro`; el símbolo solo va en los iconos (`apps/web/public`) y en la cabecera de la guía.
- **Un solo color**: `currentColor`, que en la app es `fg`. **Nunca** en `accent`, amarillo, naranja ni con degradado: el acento es solo para lo vivo, y el sol coloreado lo acerca a los iconos de las apps solares.
- **Por tamaño** (versiones ópticas, dibujadas en VectorCraft: `design/brand/arco-afinado/arco-optico.vectorcraft`). Cada tamaño usa su dibujo y no se escala uno al tamaño de otro:
  - **Hasta 20 px**: `design/brand/arco/simbolo-16.svg`, en rejilla de 16. Lleva tres puntos en vez de cuatro, sol de 6 px y horizonte de 2 px, todo encajado en píxel entero. Va en el favicon SVG, en la capa de 16 del ICO y en la cabecera de la guía.
  - **De 21 a 63 px**: `simbolo-32.svg`, en rejilla de 32. Mantiene los cuatro puntos, pero algo más gruesos que en la maestra (3 px), con los bordes en píxel entero; el sol mide 8 px y el horizonte 3 px. Va en las capas de 32 y 48 del ICO.
  - **De 64 px en adelante**: `simbolo.svg`, la maestra en rejilla de 64. Va en el icono de Apple y en los del manifest.
  - El lockup (`Logo.astro`, el logotipo con el símbolo) es la excepción: lleva siempre la geometría de la maestra, porque se escala en fracciones de píxel junto con las letras y ahí no se puede encajar en la rejilla. En la barra lateral va a 20–22 px de alto, y a ese tamaño los puntos de la maestra aún se leen.
  - Los tres dibujos están centrados en su caja. Los iconos se regeneran con `python3 design/brand/arco/iconos.py`, que elige el dibujo según el tamaño. La lámina `design/brand/arco-afinado/antes-despues.png` compara el antes y el después.
- **Iconos**: el favicon SVG sigue al sistema (negro sobre claro y blanco sobre oscuro). El ICO, los PNG, el icono de Apple y los del manifest llevan una tesela `#0A0A0A` con el símbolo en `#FAFAFA`, para que se lean sobre cualquier fondo. El icono enmascarable deja el símbolo dentro de la zona segura (66 %). En el ICO, los dibujos de 16 y de 32 llenan la tesela: ya traen su margen, y a ese tamaño cada píxel cuenta.
- **Aire**: alrededor del símbolo, como mínimo el radio del sol. El lockup no baja de 16 px de alto.
- El `.pen` todavía muestra la marca provisional (la palabra LIGHTWAKE en Space Grotesk 600).

## 6 · Reglas de uso

### Jerarquía de acciones

Hay seis botones componente en el `.pen` (marco «00b · Botones · jerarquía y estados», aprobado por Martin el 4 dic 2026). Son las variantes estándar del botón de shadcn:

- **Primario** (relleno `primary`): UNO por pantalla o sección mayor.
- **Secundario** (relleno `secondary`, sin borde, con icono): la acción de apoyo dentro de una tarjeta o junto a un campo, por ejemplo «Nuevo sitio», «Guardar la realidad», «Añadir equipo» o «Comentar este campo». Un campo es transparente y lleva borde `control-border`; el relleno es lo que hace que el botón no se lea como otro campo.
- **Línea** (borde `control-border` con icono): navegación y barras, como «Abrir en el lienzo», anterior y siguiente.
- **Enlace** (texto `fg` con icono, subrayado al pasar): la acción de la cabecera de una sección, como «Aplicar un kit».
- **Discreto** (solo texto `fg-muted`): cancelar o descartar.
- **Peligro** (borde y texto `destructive`): acciones destructivas, nunca junto a la acción que se acaba de pulsar. Borrar la fila que enseña la pantalla es una acción de pantalla: en la ficha del sitio va en la barra superior; en la ficha del plano, cuya barra ya va llena, cierra la columna en escritorio (filete y «Borrar el plano 1.1»). En el móvil, en las dos, va en el menú «⋯».

Tamaños: 40 px por defecto. Junto a un campo, el botón tiene la misma altura que el campo (nunca el de 32 px al lado de un select de 40). Estados: hover, foco (anillo `accent`), deshabilitado (50 %) y ocupado (`loader` y el verbo en gerundio, «Guardando…»). La etiqueta no se parte nunca: es la fila la que envuelve o el campo el que encoge, y hay que aguantar el inglés y un 30 % más (§8b).

**Secciones de una ficha** (E8u): cada sección mayor (Sitio de rodaje, Realidad, Equipo, Hilos) lleva un título en Space Grotesk 15/600 con su icono (`SectionHeading`) y, si tiene una acción propia, esta va a la derecha del título. Los rótulos mono de 10 px quedan para los campos de dentro.

El nombre accesible es verbo más destino («Abrir la ficha»), y el icono va con `aria-hidden`.

### Estados por forma, nunca solo por color

La **insignia de realidad** lleva icono, rótulo y color:

| Estado | Icono (lucide) | Color | Rótulo |
|---|---|---|---|
| Seguro | `circle-check` | `ok` | SEGURO |
| Con permiso | `key-round` | `info` | CON PERMISO |
| Por comprobar | `circle-alert` | `warn` | POR COMPROBAR |
| Cambiado | `repeat` | `fg-muted` | CAMBIADO |

Lo mismo vale para las etapas de la cadena (`check`, `circle-dot`, `circle`), los pasos del runner (`circle-check`, `loader`, `circle`) y los avisos («SIN COORDENADAS» con `map-pin-off`).

### Datos honestos

- Sin coordenadas, no hay sol exacto: se avisa con «sin coordenadas» y el botón «Resolver coordenadas».
- Sin fuente de mareas, aparece «compruébalo» en `warn`. Nunca se pinta una hora de pleamar.
- Un valor de ejemplo o aproximado se rotula como tal: «(APROX.)» o «VALORES DE EJEMPLO».
- Los costes importados sin importe se ven como «sin registrar», no como 0.

### Lienzo

- Los nodos de dominio son tarjetas: la viñeta, el código sobre fondo `#0A0A0ACC` y la insignia de realidad. Los grupos de parte llevan borde discontinuo de 6/4.
- **Ordenar** (24 nov 2026, motor único en `lightwake_domain.canvas_layout`; API, MCP y web llaman al mismo servicio): nunca se solapa nada. Modos: por partes (una columna por parte), por tiempo (la cadena, en filas por parte, de izquierda a derecha), por sitios (los planos bajo su sitio), cuadrícula compacta y solo la selección. Notas, referencias, permisos, sitios y voces van junto al plano al que apuntan; lo que no apunta a nada, en una franja bajo el tablero. El tamaño de cada tarjeta es el guardado (la tarjeta se pinta a esa medida, con el texto recortado), no el medido, así que no depende del zoom. «Deshacer orden» devuelve posiciones y tamaños de la última ordenación.
- Las aristas siguen las reglas de «Aristas del lienzo» (abajo). INSPIRA va en `info` y discontinua, con su etiqueta en mono.

### Aristas del lienzo (revisado el 22 nov 2026: las de antes no quedaban bien)

Una arista tiene que leerse como un hilo que lleva de una cosa a otra, no como un cable suelto.

- **Trazado**: curva Bézier suave que sale **horizontal** por el lado derecho del origen y entra horizontal por el izquierdo del destino (curvatura 0,4). La lectura va de izquierda a derecha. Si el destino queda detrás del origen o en vertical, la curva sale y entra por arriba o por abajo, según el lado más cercano, para no cruzar la tarjeta. Nunca pasa por encima de un nodo: las aristas van por debajo de las tarjetas.
- **Grosor**: 1,5 px en reposo, 2,5 px al pasar el ratón o al seleccionar. Extremos redondeados (`stroke-linecap: round`). La zona de clic es invisible y mide 18 px de ancho.
- **Punta**: un chevrón abierto pequeño (8 px y trazo de 1,5 px, en el color de la arista), pegado al borde del destino. Va solo en SECUENCIA, LIBRE e INSPIRA. REFERENCIA y ALTERNATIVA no llevan punta. Nunca el triángulo relleno por defecto.
- **Color por tipo**, siempre con tokens y nunca con un hexadecimal a pelo (salvo los fijos del §2):
  - SECUENCIA: `fg-muted`.
  - LIBRE: `control-border`.
  - REFERENCIA: morado `#B48CFF`, discontinua 2/4.
  - INSPIRA: `info`, discontinua 6/4.
  - ALTERNATIVA: `fg-muted`, discontinua 1/5 (de puntos) y doble sentido, sin punta.
  - PROPUESTA (fantasma): `accent`, discontinua 6/4, animada con el guion avanzando (se desactiva con `prefers-reduced-motion`) y al 60 %.
- **Foco**: al seleccionar un nodo, sus aristas toman el color `accent` y el resto baja al 25 %. Al pasar el ratón por una arista se resaltan sus dos extremos.
- **Etiqueta**: una píldora mono de 10 px (`surface-2`, borde `border`) en el punto medio, que solo aparece al pasar el ratón o al seleccionar. Si hay tipo, dice el tipo («SECUENCIA», «REFERENCIA»…), y si no, la nota de la arista. Con la arista seleccionada, al lado de la píldora aparece un botón × de 16 px para quitar la arista. Quitarla nunca borra los nodos.
- **Aristas paralelas** entre los mismos dos nodos: se separan 12 px con un desfase de la curvatura, para que no se pisen.
- **Asas de conexión**: puntos de 8 px con borde `accent` que solo se ven al pasar el ratón por el nodo o mientras se arrastra una conexión. La línea que se arrastra es la misma Bézier en `accent` y discontinua. Al soltar sobre un nodo válido, el nodo se ilumina con un anillo `accent` de 2 px.
- **Claro y oscuro**: todos los colores salen de variables CSS de los tokens, así que cambian solos con el tema.
- Una nota libre va en `surface-2` y tiene la acción «Convertir en plano» en `accent`.
- Quitar algo del lienzo nunca borra el plano, y la interfaz lo dice.

### Cuerpo de página (anchos)

- Los anchos los decide el contenedor, no el contenido ni la ventana. `<main class="page-body @container">` (`layouts/App.astro`) ocupa todo el ancho libre entre la barra lateral y el panel del asistente; las páginas no llevan `max-w-*` duros.
- Los bloques se reparten con consultas de contenedor (`@3xl:`, `@4xl:`), nunca con `md:`/`lg:`/`xl:`, porque la barra lateral (280 px con sus márgenes) y el panel (400 px) se comen la ventana. Ojo: 1 rem = 19,2 px aquí, así que `@3xl` = 922 px y `@4xl` = 1075 px. A 1440 el área libre mide unos 1064 px (1440 − 280 de barra − 96 de márgenes, con barras de desplazamiento superpuestas como en el Mac), así que **`@4xl` no se activa nunca a 1440 con la barra lateral**: el corte de dos columnas del escritorio es `@3xl` (con el panel del asistente abierto, 400 px menos, vuelve a una columna). Usa `@4xl` solo para pasar a más de dos columnas en pantallas de 1600 px o más.
- Solo el texto corrido lleva tope de lectura: clase `page-prose` (70ch).
- `main` es un contenedor con contención de layout: un `fixed` dentro de una página se posiciona respecto a `main`. Toasts y superposiciones van por portal a `document.body`.

## 6b · El asistente (ADR-025)

El asistente se ve igual en todas las pantallas, con tres piezas: insignia, avisos anclados y panel. En cada etapa habla su especialista: Guionista, Director, Localizador, Director de arte, Montador de sonido o Ayudante de dirección.

- **Insignia** (barra superior, a la izquierda de las acciones). Muestra el especialista y su estado, por ejemplo `◆ Director · ▲ 2 avisos`. Es un botón (`aria-pressed`, `aria-keyshortcuts="A"`) que abre y cierra el panel. Cada estado lleva glifo y texto:
- **Barra superior compacta** (`.app-topbar`, `.topbar-status` en `global.css`): la barra es un contenedor `topbar`. Por debajo de 1700 px de barra, presencia e insignia forman **una sola píldora** (la campana va aparte, a su izquierda): sin palabras (siguen en el nombre accesible) y con los números de avisos y notas. La acción propia de la pantalla va en la misma fila, sola, como en el Pen. Las acciones secundarias solo pierden la etiqueta (`tb-label-wide`, por debajo de 1280 px de barra; `tb-label-narrow` en «Compartir», por debajo de 1020 px) y mantienen el `title`. Los avisos de conexión conservan su texto.

  | Glifo y texto | Color |
  |---|---|
  | `▲ n avisos` | `warn` |
  | `◇ n notas` | `fg-muted` |
  | `◇ sin hallazgos` | `fg-muted` |
  | `◆ n propuestas` | `accent`, porque una propuesta es «lo vivo» |
  | `○ sin clave` | `fg-muted` |
  | `▲ tope` | `warn` |
  | `○ apagado` | `fg-muted` |
  | `○ sin precio` | `fg-muted`; el modelo es de pago y Ajustes no fija su precio por millón de tokens, así que no se envían mensajes (el servidor los rechaza con `assistant_unpriced`); los hallazgos se ven |

  Mientras carga muestra `◐ …`. Nunca dice «todo bien», «listo» ni «sin problemas».
- **Aviso anclado** (`AnchoredFindings`). Va pegado a la entidad: la esquina superior derecha de la tarjeta del plano en el lienzo, la fila en la tabla de planos, el pin en el mapa, el bloque de voz o el cue.
  - Lleva una pastilla con glifo y rótulo (`▲ AVISO` en `warn` o `◇ NOTA` en `fg-muted`) y, al pasar el ratón, una tarjeta `surface-2` con título, cifra con unidad y fuente en mono 10 px.
  - Si dos avisos se tapan, el segundo se pliega en el primero con «+1».
  - Al pulsarlo, el hallazgo se abre en el panel.
  - Con `apagado` no se pinta. Con `sin clave` o `tope` sí, porque las cifras son deterministas.
- **Panel** (`AssistantPanel`). Ocupa el sitio de la ficha lateral derecha, mide 400 px por defecto y se redimensiona arrastrando el borde izquierdo o con las flechas sobre el separador (de 320 px al 60 % de la ventana; doble clic vuelve a 400 px; se recuerda por navegador). Tiene un botón para ensancharlo. Es `surface` y lleva el borde izquierdo `border`. De arriba abajo:
  1. Cabecera: `◆ Localizador`, subtítulo de qué mira («Sitios y permisos · Marea baja»), chip de estado y botón × para cerrar.
  2. `// Qué miro`: el contexto, con la selección como fichas.
  3. `// Hallazgos · n`: glifo, título, cifra y `Fuente: sol calculado · 25 nov`. Pulsar uno selecciona la entidad.
  4. `// Propuestas`: una tarjeta por cambio. Lleva el rótulo `◆ PROPUESTA`, el título, el porqué con su criterio, «Aceptar» (secundario, enmarcado) y «Descartar» (de texto). Los estados son `✓ aplicada`, `○ descartada · Deshacer` y `✕ no se puede aplicar: motivo` (`destructive`). Lo de pago lleva su coste y nunca va preseleccionado.
  5. Conversación: la burbuja del usuario en `surface-2`, alineada a la derecha, y la del asistente sin fondo, con Markdown seguro (títulos, listas, tablas, citas y bloques de código con botón de copiar; el HTML se escapa y enlaces e imágenes quedan como texto). Las herramientas que usa salen como filas plegables con sus datos. Cada mensaje tiene copiar; el último, reintentar o editar y reenviar. Arriba, «Nuevo chat», el historial de conversaciones por proyecto y especialista y el selector de especialista.
  6. Entrada: textarea que crece, Intro para enviar (Mayús+Intro, salto de línea; ⌘↵ también), `/` abre los comandos del especialista y `@` adjunta planos, partes, sitios, permisos, bloques de voz, personas, referencias o equipo como fichas. Contador `usado/tope hoy` en mono, coste por mensaje si hay precio y botón Detener mientras responde.

  En pantallas estrechas (menos de 1024 px) el panel es una hoja inferior al 70 % de alto. Todas sus acciones son secundarias.
- **Pensando**. Muestra `◐ Pensando · 12 s` y, debajo, los pasos reales (`✓` hecho y `●` en curso), con los textos fijados por el servidor. Una burbuja en curso va sumando frases completas ya filtradas.
  - Desde los 20 s añade «Suele tardar 10–30 s; puedes seguir trabajando».
  - Al terminar muestra «pensó 14 s».
  - Sin movimiento con `prefers-reduced-motion`.
  - **Animación de cine** (aprobada por Martin el 24 nov 2026), en lugar del círculo giratorio: SVG en línea y CSS, 28 px de alto junto al texto, decorativa (`aria-hidden`), solo con los tokens (`fg-muted` para las líneas, `accent` para lo que se enciende y `sun-golden` para el sol). Se elige AL AZAR en cada turno, nunca la misma dos veces seguidas:
    1. **Arco del sol**: arco discontinuo (el del logotipo) con línea de horizonte; un sol pequeño lo recorre con `offset-path`, con fundido a la entrada y a la salida, en bucle de 2,8 s.
    2. **Claqueta**: la barra rayada superior se abre (-22°) y se cierra (0°) en bucle de 1,6 s.
    3. **Tira de película**: perforaciones arriba y abajo que se desplazan en horizontal mientras los fotogramas se encienden uno tras otro en `accent`.
    4. **Visor que enfoca**: las esquinas del visor respiran mientras el punto central pasa de grande y borroso a nítido, 2,2 s.

    Con `prefers-reduced-motion` queda el fotograma fijo de la animación elegida (sin bucle) y solo cambia el texto.
  - **Verbos de cine**: el texto rota cada 2,5 s por una lista del catálogo (es y en: «Encuadrando…», «Revelando…», «Etalonando…», «Rodando…»…), nunca el mismo dos veces seguidas. El estado REAL manda: un paso del servidor («Leyendo los planos») o una herramienta en marcha («Usando: tides») sustituye al verbo mientras es reciente (8 s sin novedades) y la animación sigue. Solo se anuncia a los lectores de pantalla el estado real, nunca el verbo. Los segundos transcurridos no cambian.
- **Respuesta retenida**. Aviso del sistema `▲ RESPUESTA RETENIDA` con «El asistente iba a dar un veredicto que no le corresponde». El texto retenido no se muestra nunca.
- **Tecla `A`**. Abre y cierra el panel en toda la aplicación. No actúa si el foco está en un campo editable ni si se pulsa con un modificador.
- **Nota al pie fija del Localizador y del Ayudante de dirección**: «Segunda opinión: no concede permisos ni dice si se puede rodar. Lo que no está comprobado sigue por comprobar.»

## 6c · Montaje (aprobado por Martin el 22 nov 2026; Pen «E30 · Montaje» y «E30b · Montaje · estados y conformado»)

Pantalla `/p/<slug>/montaje`. Se reordena en escritorio y tableta; en el móvil solo se puntúa y se marca.

- **Cabecera**: el contador («7 mejores de 23 tomas»), el estado del guardado con texto («Guardando…», «Guardado», o el fallo con «Reintentar»), la duración total frente a la objetivo del guion («1:42 de 2:00 · faltan 0:18», con barra; si sobra, «sobran» en `warn`) y el botón primario único «Preparar conformado».
- **Montaje por partes del corto**: un marco por parte con su nombre y su duración frente a la de sus planos en el guion. Dentro, la tira de las mejores tomas en orden. Se reordena dentro de la parte (arrastrando por el asa, con ← → o con el teclado en el asa); las partes no se mezclan. Las tomas sin plano van al final, en «Sin plano». El orden guardado es el de las partes y, dentro, el de la tira: es el que sigue el conformado.
- **Tarjeta**: fotograma (sin texto encima), asa, número de orden, código del plano, duración `m:ss.t`, clip, cinco estrellas con la nota escrita al lado («4/5» o «sin nota»), ← →, «Metáfora visual» y «Quitar».
- **Planos sin toma**: un plano del guion sin toma elegida sale en su sitio de la parte como hueco «Sin toma» (borde discontinuo, código y duración prevista del guion). La parte lo cuenta aparte («1 sin toma (+0:25)»), la cabecera también («2 planos sin toma») y el panel de conformado avisa de qué planos faltan.
- **Plano repetido**: si un plano tiene más de una toma marcada como mejor, entra varias veces (se permite, para comparar), pero se avisa con texto: en cada tarjeta («Plano repetido: 2 tomas en el montaje»), en la cabecera y en el panel de conformado.
- **Nota**: el campo vacío dice «Añade una nota» en cursiva y atenuado, para que no se lea como texto escrito.
- **Tomas sin elegir**: cuadrícula más pequeña ordenada por plano, con la nota y una acción que depende del plano: «Usar en el montaje» si rellena un hueco (entra en su sitio), «Cambiar por la actual» si el plano ya tiene toma (dice a cuál sustituye y pide confirmación con la misma etiqueta; la nueva queda en la posición de la anterior) y «Marcar como mejor» si la toma no tiene plano, que la manda al final.
- **Conformado**: panel que dice que el comando se ejecuta en el Mac, no aquí; el comando con «Copiar comando», cuántas tomas lleva el paquete y que Resolve tiene que estar abierto.
- **Estados**: sin rushes («Aún no hay rushes» con el comando `rushes`), error de carga con «Reintentar», guardando y fallo al guardar; todos con icono y texto, nunca solo color.
- **Tokens**: solo los de §2. El acento queda para el botón de conformar y la estrella puesta; el foco de una tarjeta y la guía de arrastre usan `fg-muted`.

## 6d · Lienzo primero (aprobado por Martin el 22 nov 2026; Pen «E40a» y «E40b»)

Abrir un proyecto lleva al lienzo, que ocupa toda la ventana (layout `Board.astro`). Todo lo demás son complementos que flotan encima:

- **Barra lateral** a la izquierda (12 px de margen, 240 px; plegada, un riel de 52 px con solo iconos). Menús de siempre, agrupados: Tablero (Lienzo, Cadena guiada, Resumen, Actividad), Proyecto (Brief, Planos, Sitios, Referencias, Plan del día, Sonido, Textos, Permisos), Después del rodaje (Montaje, Exportar) y abajo, fijos, Saber de cine, Material, Ajustes, Ayuda, Cuenta y Salir. Desde el 13 dic 2026 (regla de navegación) Entrega no tiene fila: es la pestaña Entrega de Exportar; y el Gasto del proyecto se abre desde la tarjeta Gasto del Resumen. En esas dos páginas se ilumina la fila madre (Exportar, Resumen). Ayuda abre la ayuda pública (`/ayuda`) en otra pestaña, para que el estudio siga donde estaba (la ayuda es una página pública, con su propia cabecera). **Es la barra de todas las páginas** (decidido por Martin el 7 dic 2026: «como lienzo es la base correcta»): un único componente, `BoardSidebar.astro`, con la misma tarjeta, las mismas filas y el mismo orden en el Lienzo y en el resto; solo cambia la fila activa. Fija sus propios tokens (letra y radios), porque el CSS del lienzo redefine los de Tailwind en esa página. Ctrl/⌘ + B la pliega. El estado plegado se guarda y se aplica antes de pintar. Por debajo de md no hay tarjeta: barra superior de 56 px y panel lateral con la misma lista y el mismo orden.
- **Complementos**: «Sitios» y «Referencias» se abren como panel junto a la barra (340 px, uno cada vez, debajo de la fila de arriba) en vez de cambiar de página; elegir un sitio resalta y encuadra sus planos. Las demás secciones siguen siendo páginas hasta que tengan su diseño de panel.
- **Panel «Referencias»** (23 nov 2026, pedido por Martin; sin pantalla en Pen, sigue el patrón del panel de Sitios): buscador arriba, sin palabras enseña lo último de la biblioteca y con un plano elegido empieza por lo que se ve en él (primera frase, cinco palabras como mucho) sin pisar lo que se haya escrito a mano. Rejilla de dos columnas con la fuente en una etiqueta mono; cada imagen se arrastra al lienzo. Soltada encima de un plano queda anotada en el plano (`shot:<código>`) y unida a él con una arista REFERENCIA; soltada en vacío es solo una imagen. Al pulsar una, abajo y fijo sale su detalle: autor y licencia con enlace, el aviso de licencia restringida, «Ver en la fuente» y «Añadir al lienzo» (o «Añadir y enlazar con <plano>»), que la pone en el centro del área libre. El nodo lleva la línea de crédito sin enlaces. La página `/referencias` sigue siendo la biblioteca completa.
- **Inspector** a la derecha (340 px, bajo la fila del Director): ficha corta del plano cuando hay uno solo elegido, con pestaña «Director» que abre el panel del asistente. Si llega una propuesta, la propuesta ocupa la derecha y el inspector se retira.
- **Barra de herramientas** flotante arriba, centrada en el hueco libre; «Pide al lienzo» abajo, centrada también; minimapa abajo a la derecha.
- **El hueco libre manda**: el lienzo recibe `insets` con lo que tapa cada lado y todos los encuadres (encajar, propuestas, resaltar) centran en lo que queda.
- **Móvil**: no hay lienzo; la ruta del lienzo enseña el título del proyecto y la lista de secciones.

## 6e · Estudio de voz (E50–E53 aprobado el 24 nov 2026; rediseñado en tres espacios, Pen «E110»–«M110» en `design/lightwake.pen`)

Especificación completa en `docs/estudio-de-voz.md`. Se trabaja como en el doblaje español: guion pautado en takes, dirección de voz y tomas. Son **tres espacios** con un selector segmentado común en la cabecera (Cabina · Sala de control · Pase); en móvil el selector baja a ancho completo bajo el título. Cada uno es una ruta: `/p/{slug}/estudio` (Cabina), `/estudio/sala?tab=tomas|direccion|equipo` y `/estudio/pase`; `/estudio/tomas` y `/estudio/direccion` redirigen a la sala. La cabecera lleva la miga, «V7.2 · take 10 de 14» y a la derecha acciones propias de cada espacio. La miga enlaza al proyecto y a Sonido («Proyecto › Sonido»; el espacio ya lo dicen el título y el selector), y si falta ancho se corta el nombre del proyecto, nunca «Sonido». La cabecera va en tres columnas (miga, selector, acciones) desde 1280 px; por debajo el selector baja a su propia fila, como en el teléfono. Sonido abre el estudio con el mismo selector, sin espacio activo, en el cuerpo de la página (no en las acciones de la cabecera, que en el móvil se pliegan): cada espacio queda a un clic (Pen E110j y M110j, 13 dic 2026). La guía a pantalla completa (`/p/{slug}/guia`) lleva encima una barra fina con «‹ Exportar» (Pen E16b).

- **Contador de sala**: sección siempre oscura (`data-theme="dark"` en el contenedor, nunca hex) con el TC del proyecto HH:MM:SS:FF a 25 fps, «Entra en» en `accent`, el tiempo del take y una píldora de estado con punto de color: EN ESPERA, PRE-ROLL, GRABANDO, ESCUCHANDO o REPRODUCIENDO. La píldora lleva siempre texto, nunca solo color.
- **Cabina (E110a)**: pautado a la izquierda con puntos de estado; en el centro el fotograma con su chip de plano y la cuenta atrás de tres puntos, el contador, la barra del tramo, la nota de dirección y el teleprompter (línea actual con filete `accent` a la izquierda, hechas en `fg-muted`, las que vienen al 55 %). Arriba, un chip del micro que enlaza a Sala > Equipo y «A oscuras» (tecla C). Abajo, un dock fijo: «Ritmo propuesto» (interruptor), modo de cuenta atrás (3 pitidos | Streamer), nivel de entrada y el botón rojo Grabar (tecla R). El dock deja libre la insignia del asistente. Con «Ritmo propuesto» apagado el texto no avanza por tiempo: todas las líneas se leen igual y no hay progreso automático (la grabación no cambia).
- **Cabina a oscuras (E110b)**: negro a pantalla completa y siempre oscuro. Piloto rojo «GRABANDO · V7.2 · TOMA 4» (o «EN ESPERA» en gris), TC enorme centrado (~84 px), «Queda del take» en `accent`, fotograma con una barra de streamer en su borde inferior, texto a 46 px y vúmetro vertical a la derecha. Abajo: barra de avance del take con pre-roll / entra / sale / cola, «Ritmo propuesto», Parar (Espacio) y Salir (C).
- **Sala de control (E110c)**: subpestañas «Tomas · N», «Dirección» y «Equipo y niveles», con el selector de take a la derecha y «Ir a la cabina». En Tomas, el Monitor (fotograma con el subtítulo de la línea que suena, contador compacto, texto del take con la línea oída marcada según la ventana de voz medida, A/B entre esta toma y la elegida, transporte y forma de onda); debajo, las tomas de más nueva a más antigua con play, «Toma N · 6,4 s», insignia MICRO/IA, línea de origen, miniatura de onda, LUFS/pico, avisos (recorte, latencia estimada) o nota, «Elegir»/ELEGIDA y un menú «…» (Escuchar en el pase, Recolocar con la regla, Dejarla aquí, Añadir nota, Grabar encima, Borrar toma… en `destructive`, solo propietario y editor). A la derecha, el resumen de Equipo y «Pedir otra toma a la cabina». Teclas: 1–9 escuchar, Espacio parar, Enter elegir, Supr borrar. En móvil el «…» abre una hoja inferior.
- **Borrar una toma (E110d)**: diálogo «¿Borrar la toma 2 de V7.2?». Si era la elegida, pasa a serlo la más reciente que queda; lista los punch-in hijos; el gasto de IA sigue en Gasto. Borrar la última devuelve la frase a «sin grabar». Los lectores no ven la acción.
- **Pase (E110e)**: reproduce el montaje entero (fotograma del plano bajo el cursor, tomas elegidas colocadas y música) con el texto de la frase como subtítulo: lo ya dicho en `fg`, el resto atenuado. Contador, transporte (take anterior, play/pausa, siguiente, «Repetir el take»; teclas Espacio, ←/→, L), carriles V / A1 VOZ (grabada en `tl-voice`, IA en `info`, falta o silencio de cabeza o cola con contorno `warn`) / A4 MÚSICA con leyenda, lista de takes con la toma que suena y el conmutador «Mezcla completa | Solo voz».
- **Informe de mezcla (E110f)** en Sonido: avisos «El vídeo empieza con X s de silencio» (Alargar la música) y «Y acaba con X s de silencio» (Alargar la música, Recortar a m:ss,s), y la línea de OK cuando no hay nada que avisar.
- **La dirección habla en `info`** con `message-square-quote` y el rótulo «DIRECCIÓN»; una petición de otra toma va en `warn` con `rotate-ccw`. Las pausas «/» y «//» del ajuste van en `info` entre las palabras.
- **Avisos de nivel con forma y texto**: SATURA (`destructive`, `octagon-alert`), ALTO y BAJO (`warn`, `triangle-alert` y `volume-1`), BIEN (`fg-muted`, `circle-check`). Nunca «perfecto».
- **Texto sobre imagen o sobre los colores fijos de las pistas**: siempre `#FAFAFA` sobre `#0A0A0ACC` o sobre el color de la pista, en los dos temas.
- **Móvil (M110a–c)**: el selector a ancho completo bajo el título; el dock de la cabina con «Ritmo propuesto», nivel y Grabar a ancho completo; la lista de tomas con hoja inferior para «…»; el pase con transporte y lista de takes debajo.

## 6f · Colaboración (aprobado por Martin el 24 nov 2026; Pen E70–E75 en `design/lightwake.pen`)

Del ADR-038, en `design/lightwake.pen`. Pantallas: E70a–d y T70 (lienzo con presencia), E71a–b (ficha con cambio ajeno), E72a–b y M72 (Compartir), E73a–d y M73a–b (Equipos en Ajustes), E74a–b (gasto con equipo) y E75 (píldora «Hay cambios» y conexión). Datos inventados («Faro de invierno», Lucía Ferrer, Iker Sanz, Nora Vidal). Aprobado por Martin el 24 nov 2026: si cambia algo, se corrige primero el `.pen` y luego este apartado.

### Color por persona

- Paleta fija de 8 tokens temáticos `presence-1`…`presence-8` más `presence-fg` (texto sobre el color). El color de una persona sale de su id: `presence-(hash(user_id) mod 8 + 1)`; si ya lo lleva otra persona conectada al proyecto, se toma el siguiente libre. No lo elige el usuario y no se guarda.
- Valores (oscuro / claro). `presence-fg` es `#0A0A0A` / `#FFFFFF`. Todos pasan 4,5:1 con su texto y 3:1 contra `bg`, `surface` y `surface-2` en su tema:

| Token | Nombre | Oscuro | Claro |
|---|---|---|---|
| `presence-1` | rosa | `#FF7AB8` | `#B8105F` |
| `presence-2` | naranja | `#FF8F4A` | `#B24A00` |
| `presence-3` | amarillo | `#F0DC4E` | `#7D6400` |
| `presence-4` | lima | `#A6E34F` | `#427000` |
| `presence-5` | lavanda | `#92A0FF` | `#3F4DD0` |
| `presence-6` | orquídea | `#D87CF2` | `#9327B8` |
| `presence-7` | arena | `#D1AB82` | `#7A5A33` |
| `presence-8` | pizarra | `#B6BECB` | `#4B5563` |

- **No son estado ni acento.** Tu propia selección sigue en `accent`. El color de una persona nunca significa ok, aviso, error ni tipo de arista; algunos tonos se parecen a `ok`, `warn`, `info` o REFERENCIA, y por eso **nunca va solo**: cursor y selección ajena llevan siempre la etiqueta con el nombre, y el avatar lleva iniciales.

### Presencia en el lienzo (E70)

- **Pila de avatares** en la barra de arriba a la derecha, dentro de una píldora `surface` con borde `border` (44 px), a la izquierda de la insignia del asistente y de «Compartir» (el único botón primario de la pantalla). Avatares de 32 px solapados 8 px, con anillo de 2 px `bg`: foto o, sin foto, iniciales sobre el color de la persona. Tú vas primero, con anillo `accent` de 2 px. Máximo 4 avatares y luego «+n» (`surface-2`, mono 11). Pulsarla abre «Ahora en el proyecto · n»: fila por persona con qué mira o edita («Editando la ficha V2») y el botón de línea «Seguir». Solo tú: un círculo discontinuo 3/3 con `user-plus` (invitar) y el rótulo «SOLO TÚ».
- **Cursor ajeno**: flecha de 14 × 20 px en el color de la persona con filete `bg` de 1,2 px, y etiqueta pegada debajo a la derecha: píldora de 20 px de alto, `presence-N` de fondo, nombre de pila en DM Sans 11/600 con `presence-fg`. Se recorta al borde del lienzo y se oculta tras 30 s sin moverse. No se dibuja el cursor propio.
- **Nodo seleccionado por otra persona**: borde de 2 px en su color y su etiqueta (solo el nombre) sobre la esquina superior izquierda, fuera de la tarjeta. Si lo elegimos a la vez, gana el aro `accent` y la etiqueta sigue visible.
- **Nodo que alguien mueve en vivo**: la tarjeta se ve en su posición nueva con el borde de 2 px y sombra de desplazamiento 10 y desenfoque 30; su sitio original queda como hueco discontinuo 6/4 del mismo color al 50 %; la etiqueta dice «Nora mueve V5» con el icono `move`. Al soltar, el hueco desaparece. Es solo disposición (ADR-008): gana el último.
- **Minimapa**: la vista de cada persona va como rectángulo discontinuo 4/3 en su color; la tuya, continua en `accent`.
- **Seguir** (E70c): desde «Seguir» en la pila. Marco de 3 px dentro de toda la ventana en el color de la persona y banner `surface` centrado bajo la barra (540 × 46, borde de 2 px en su color): avatar, «Siguiendo a Lucía», su vista («ve la Parte 2 al 82 %») y el botón de línea «Dejar de seguir» con la tecla `Esc`. Seguir bloquea el paneo y el zoom propios; un gesto de paneo o `Esc` lo deja. Si la persona se desconecta, el banner pasa a «Lucía se ha ido» y se suelta solo a los 5 s.
- **Tableta** (T70): la pila se queda y la insignia del asistente pasa a icono. **Móvil**: sigue sin lienzo (§9), así que no hay presencia.

### Ficha con cambio ajeno (E71)

- Aviso **sin bloqueo** bajo la barra superior: `surface`, borde `border` y filete de 3 px `warn` con `triangle-alert`. Título «Iker cambió esta ficha mientras la editabas» y «hace 12 s»; debajo, qué campos cambió y cuáles tienes sin guardar. Los campos siguen editables.
- Acciones: **«Ver cambios»** (primario, la salida segura), «Sobrescribir» (de línea; pide confirmación si el otro cambio toca un campo que no has tocado tú) y «Descartar los míos» (discreto). Ninguna es de peligro, porque ninguna pierde un dato que no esté en pantalla.
- «Ver cambios» abre una tabla por campo: tuyo, de Iker y un segmentado «Lo mío / Lo de Iker». Choque: fila en `surface-2` con `triangle-alert` «CHOQUE» en `warn`. Un campo que solo cambió él parte en «Lo de Iker»; uno que solo cambiaste tú, en «Lo mío». Nada se guarda hasta «Aplicar y guardar» (primario). El servidor devuelve 409 con la `updated_at` que leyó el cliente (ADR-038).
- Campo con cambio tuyo: punto `accent` y «TUYO · SIN GUARDAR». Campo que edita otra persona: borde de 2 px en su color y etiqueta «Nora está editando» con `pencil`. Arriba, una pila pequeña con «2 EN ESTA FICHA».

### Compartir proyecto (E72)

- Diálogo de 720 px (hoja inferior a pantalla completa en móvil, 375 px), con la sombra y el velo del modal. De arriba abajo: título del proyecto, **nota de privacidad** (`lock`, rótulo «PRIVADO» y «Solo lo ven las personas y equipos de esta lista, y el propietario del espacio. Los clientes entran con un enlace de cliente, nunca con cuenta.»), invitar por correo con selector de rol y **«Invitar»** (el único primario), leyenda de roles (editor cambia, lector ve, cliente solo lo compartido), «Añadir un equipo entero…» con su rol, la lista y el pie con «Copiar enlace de invitación» (de línea) y «Cerrar» (discreto).
- **Lista «Con acceso»**: persona o equipo, de dónde viene («Directa y por el equipo Rodaje»), selector de **rol en el proyecto**, columna **efectivo** y quitar (`x`). El rol efectivo es el menor entre el del proyecto y el del espacio (ADR-038): si difiere, la fila lo dice en `warn` con `arrow-down-to-line` («Es lectora en el espacio: el proyecto no puede darle más»). El **propietario** lleva la insignia `crown`, su rol es «del espacio» y no se puede quitar (`lock`). Una invitación pendiente tiene círculo discontinuo, caducidad y «Reenviar».
- Quitar a alguien cierra sus conexiones en vivo en el acto; el diálogo lo dice al pedir confirmación. «Copiar enlace de invitación» solo sirve a quien ya tiene cuenta en el espacio. No hay «cualquiera con el enlace puede ver».
- Cliente en este diálogo es una invitación por correo con enlace; no entra en equipos.

### Equipos en Ajustes (E73)

- Dentro del `SettingsShell`: barra lateral de la app, título «Ajustes», navegación de secciones a la izquierda (208 px, «Colaboradores» al final tras un filete) y la sección a la derecha; pestañas Personas, Equipos, Invitaciones y Acceso y SSO.
- **Lista de equipos**: filas separadas por filete, no tarjetas: icono, nombre en Space Grotesk 15/600, descripción, pila de avatares (28 px, «+n») y «n proyectos» (un equipo sin proyectos dice «SIN PROYECTOS» en `warn` con `folder-x`). Botón primario «Crear equipo»; «Invitar personas» es de línea.
- **Detalle**: lista a la izquierda (300 px, el equipo elegido en `accent-soft` con marca `accent`) y a la derecha cabecera, «Añadir personas» (primario), personas con «Quitar del equipo» y proyectos con acceso (rol, «Quitar acceso» y «Dar acceso a un proyecto»). En móvil, lista y detalle son dos pantallas (M73a, M73b) y las pestañas pasan a una barra.
- **Crear equipo**: diálogo con nombre, descripción opcional, personas y acceso opcional a proyectos; el equipo solo ve lo que se le añade.
- **Invitaciones** pendientes: destinatario, destino (proyecto, equipo o espacio), rol, envío y estado; «Reenviar» (línea) y «Revocar» (texto `destructive`). Caducada: `circle-alert` en `warn`.

### Gasto con equipo (E74)

- Tres reglas en una lista de opciones con explicación; la elegida va en `accent-soft`: **Solo el propietario aprueba** (por defecto con más de una persona), **Tope diario por persona** y **Libre** (con `triangle-alert` «SIN FRENO ENTRE PERSONAS»). El ADR-038 solo nombra las dos primeras; «Libre» es una propuesta que hay que confirmar. Botón primario «Guardar regla».
- Topes por persona: campo mono, barra de gasto (`accent`; `warn` al 90 % o más con «CASI TOPE»), gasto de hoy y el tope mensual del espacio aparte. Lectores y clientes nunca gastan. Los importes del diseño llevan «VALORES DE EJEMPLO».
- **Quien no puede gastar** (E74b): en el asistente, la insignia pasa a `▲ tope`, el campo se bloquea con «Tope de hoy agotado…», leer y recibir hallazgos sigue funcionando y la propuesta de pago cambia «Aceptar» por el primario **«Pedir aprobación · 0,63 $»**. En la aprobación de presupuesto, caja `accent` con el coste, aviso `info` «Solo el propietario aprueba gasto en este espacio» y el mismo botón. El propietario recibe «Lucía Ferrer pide aprobar 0,63 $» con «Aprobar y generar · 0,63 $». Todo gasto lleva su coste en el botón (§1).

### Píldora «Hay cambios» y conexión (E75)

- En páginas renderizadas en el servidor, si otra persona cambia lo que ves, aparece una píldora flotante `accent-soft` con borde `accent` de 1,5 px, `refresh-cw`, «Hay cambios», cuántos planos y quién, y el botón «Actualizar». **Nunca recarga sola** y, si estás escribiendo, no pisa nada («tu edición se queda»). Al pulsar: `loader` y «Actualizando…», y solo se pide lo que cambió. Las filas cambiadas llevan un punto del color de quien las cambió hasta que actualizas.
- Indicador de conexión en la barra superior (píldora con icono y texto, nunca solo color): `radio` «EN VIVO · 3» (`fg-muted`), `loader` «RECONECTANDO · INTENTO 2» (`warn`; se puede leer y editar, los cambios esperan), `wifi-off` «SIN CONEXIÓN · SOLO LECTURA» (`destructive`, con «Reintentar»; a los 30 s, y se bloquea editar), `circle-check` «RECONECTADO · 3 CAMBIOS NUEVOS» (`ok`) y `lock` «YA NO TIENES ACCESO A ESTE PROYECTO» (`destructive`).

### Pendiente de decidir

- Anchura del móvil: aquí 375 px, como se pidió; el resto de DESIGN.md dice 390 px.
- Las fotos de los avatares son marcadores (degradado más iniciales): en la app irán de la cuenta, con iniciales como respaldo.
- La tabla de proyectos privados por equipo no está dibujada. Los comentarios, las notificaciones y la actividad (v2 del ADR-038) están en §6g.

## 6g · Comentarios, notificaciones y actividad (aprobado por Martin el 24 nov 2026; Pen E76–E79)

v2 del ADR-038 (apartado 4), en `design/lightwake.pen` junto a E70–E75. Pantallas: E76a–c (comentarios en el lienzo: oscuro, estados y casos, claro), E77a–b (hilo anclado a un campo de la ficha de plano y de sitio), E78a–d (notificaciones: campana y panel en oscuro y en claro, vacío, Ajustes), M78a (móvil, 375 px), E79a (actividad del proyecto) y E79b (resumen con «Actividad reciente»). Datos inventados («Faro de invierno», Lucía Ferrer, Iker Sanz, Nora Vidal, Carla Ortiz, Sergio Lara; el propietario es Mateo Quirós). Aprobado por Martin el 24 nov 2026: si cambia algo, se corrige primero el `.pen` y luego este apartado.

### Hilos de comentarios

- **Un hilo cuelga de una fila del dominio, nunca del lienzo.** Un comentario en un plano o un sitio es del plano o del sitio: el mismo hilo sale en el lienzo (pin en la esquina superior derecha de la tarjeta) y en su ficha (marcador junto al campo). Solo el pin en vacío es del lienzo y lleva la posición. Quitar un nodo del lienzo no borra sus hilos.
- **Pin**: gota de 30 px (esquina inferior izquierda de 3 px) con el color de su autor (`presence-N`) y sus iniciales; el color es solo de la persona, no de estado. El número es el de comentarios del hilo (solo si hay más de uno). Estados por forma, no por color: abierto (iniciales), seleccionado (aro `accent` de 3 px, con la ventana del hilo abierta), sin leer (punto `accent` de 10 px en la esquina), resuelto (gris `surface-2` con `check`) y borrador (discontinuo con `plus`). Un plano con varios hilos lleva una píldora `message-square` «n hilos» (con «n nuevo» y borde `accent` si hay algo sin leer). Con «Pines en el lienzo» apagado no se pintan.
- **Ventana del hilo** (340 px en el lienzo, 276 px junto a una ficha): `surface`, borde `border`, sombra del modal sin velo. Cabecera con `message-square`, el rótulo «HILO · PLANO V2» y el botón de línea «Resolver» (`check`); comentarios con avatar de 28 px, nombre, hora en mono y texto; campo de respuesta con `at-sign`, «⌘↵ envía» y el botón de línea «Responder». Pie con `link-2` que dice dónde está anclado. «Resolver» y «Responder» son de línea: el único primario de la pantalla sigue siendo «Compartir».
- **@menciones**: píldora de 4 px de radio con «@Nombre» en DM Sans 600. De otra persona: `surface-2` y `fg`. **A ti**: `accent-soft` con texto `accent`, porque te piden algo (lo vivo). Al escribir `@` sale la lista de las personas con acceso al proyecto, nunca de fuera. La mención no cambia el color del autor.
- **Resolver y reabrir**: resuelto es `circle-check` en `ok` con el rótulo «RESUELTO» y quién y cuándo; el hilo se queda y se puede reabrir («Reabrir», de línea). Un hilo resuelto no admite respuestas hasta reabrirlo.
- **Panel «Comentarios»** (336 px, a la derecha, bajo la fila de arriba; sustituye al inspector mientras está abierto): cabecera con el número de hilos y `x`, filtros en chips (**Sin resolver**, **Míos**, **Menciones**, con su cuenta; el elegido en `accent-soft` con borde `accent`), lista de hilos con avatar, anclaje en mono («V2 · PLANO», «LIENZO · PARTE 2»), hora, extracto de dos líneas, respuestas, «NUEVO» (punto `accent` y texto) y «TE MENCIONA» (`at-sign`, `accent`). El hilo abierto va en `accent-soft` con filete `accent` de 3 px. Debajo, «RESUELTOS · n» plegable, y el interruptor «Pines en el lienzo». Vacíos: «Sin comentarios» (con la tecla `C`) y «Ningún hilo te menciona» con «Quitar el filtro».
- **Comentar**: herramienta `message-square-plus` en la barra del lienzo (tecla `C`); clic en un plano o en el vacío abre un borrador con el pin discontinuo y «Comentar» (de línea) y «Cancelar» (discreto). En una ficha, cada campo lleva un marcador de 36 px a la derecha: `message-square` con el número, `circle-check` si está resuelto, discontinuo con `message-square-plus` al pasar el ratón por un campo sin hilo. El campo con el hilo abierto lleva borde `accent` de 2 px. Debajo de la imagen, «HILOS EN ESTA FICHA · n» lista los hilos de todos los campos.
- **Botón de la barra**: `message-square` en círculo de 44 px con la cuenta de hilos abiertos; abre el panel.

### Notificaciones

- **Campana** en la barra superior (círculo de 44 px, entre «Comentarios» y la presencia) con la cuenta de no leídas en una píldora `accent` con `accent-fg` en mono. Abierta, el círculo pasa a `accent-soft` con borde `accent`. Sin no leídas no lleva cuenta.
- **Panel** (460 px bajo la campana, con la sombra del modal): «Notificaciones» y «n SIN LEER» en `accent`, «Marcar todo como leído» (discreto, `check-check`), chips Todo, Menciones y Aprobaciones, y dos grupos con rótulo mono: **HOY** y **ANTES**. Pie con «Ajustes de notificaciones» y «Ver toda la actividad» (discretos). Vacío: `bell-off` y «Sin notificaciones», sin frases de ánimo. En móvil es una pantalla (M78a, 375 px) con la misma lista y los botones de aprobación apilados a ancho completo; no hay lienzo, así que una mención del lienzo abre la ficha del plano.
- **Fila**: avatar de 32 px con una insignia de tipo de 18 px (icono), título (600 si no está leída), extracto de una línea o dos en `fg-muted`, meta en mono con icono, tipo y hora, y a la derecha un punto `accent` si no está leída. Leída: título normal y sin punto. Cada tipo lleva icono y rótulo, nunca solo color:

| Tipo | Icono (lucide) | Rótulo | Color |
|---|---|---|---|
| Mención | `at-sign` | MENCIÓN | `fg-muted` |
| Respuesta | `reply` | RESPUESTA | `fg-muted` |
| Petición de aprobación | `circle-dollar-sign` | PENDIENTE | `warn` |
| Acceso concedido | `user-check` | ACCESO | `fg-muted` |
| Propuesta aceptada | `diamond` | PROPUESTA ACEPTADA | `ok` |

- **Petición de aprobación**: «Iker pide aprobar Música · 0,90 $», con el botón primario «Aprobar y generar · 0,90 $» y «Rechazar» (de línea) dentro de la fila, solo para el propietario. El coste va en el botón (§1) y el importe de los diseños lleva «VALORES DE EJEMPLO». Es el único primario del panel. Quien la pidió ve su petición con «pendiente», nunca los botones. Las aprobaciones solo las recibe el propietario del espacio (ADR-038, apartado 2).
- **Cuenta › Notificaciones** (E97d; antes en Ajustes, E90m): tabla con una fila por tipo y dos interruptores, **En la app** y **Por correo**, cada uno con «Sí» o «No» además del color. Las peticiones de aprobación van siempre a la app (interruptor bloqueado con `lock`). Sin servidor de correo configurado, la columna de correo queda apagada. Se guarda al cambiar.

### Actividad

- **Es por proyecto** y sale del registro de auditoría del proyecto (ADR-038, `/events`): quién hizo qué, agrupado por día, con la hora en mono. Cada fila: hora, avatar, frase («Iker Sanz cambió el objetivo de V4»), enlace a la entidad (píldora `surface-2` con su icono y `arrow-up-right`; abre la ficha o el lienzo encuadrado), detalle opcional (diferencia en mono «OBJETIVO 35 mm → 50 mm» o cita del comentario) y a la derecha el tipo con icono y rótulo (PLANO, SITIO, COMENTARIO, HILO RESUELTO, GASTO, ACCESO, PROPUESTA, LIENZO).
- **Filtros**: selector de persona (con pila de avatares), chips de tipo con su cuenta, selector de periodo y «Cargar 20 más» al final. Los días van con rótulo mono y filete («HOY · 24 NOV»).
- **Nunca se muestran las conversaciones del asistente de nadie**, solo las propuestas que se aceptan (ADR-038, apartado 2). Una petición de gasto pendiente va en `warn`.
- **Bloque «Actividad reciente»** del resumen (E79b): cinco filas de una línea (avatar de 24 px, icono de tipo, texto, hora relativa) y «Ver toda» que lleva a la página. «Actividad» es un elemento nuevo de la barra bajo «Tablero», junto a «Resumen».

### Decidido por el dueño (v2, 24 nov 2026; detalle en el ADR-038 v2)

- **Qué pasa con los hilos al borrar la fila** (plano, sitio, permiso, parte, persona o texto): **se archivan** («archivado»), nunca se pierden ni bloquean el borrado, y siguen a la instantánea y a la restauración.
- **Quién comenta**: cualquiera con acceso al proyecto, lectores incluidos; los clientes no.
- **Resolver y reabrir**: quien abrió el hilo, los editores del proyecto y el propietario.
- **Mención en un plano que no ves**: la lista `@` solo ofrece a quien tiene acceso; si alguien escribe a mano a alguien sin acceso, la mención se ignora (no se avisa) y el comentario se guarda.
- **Peticiones de aprobación**: siempre a la app (interruptor bloqueado); por correo solo si la persona lo activa, y el envío por correo todavía no existe (se guarda la preferencia).
- **Retención de las notificaciones**: 90 días, con una limpieza diaria en el worker.
- **Preferencias de notificación**: son de cada persona; se muestran en la sección «Notificaciones» de Cuenta (`/cuenta/notificaciones`; `/ajustes/notificaciones` redirige) y valen solo para quien las cambia.
- **Actividad**: es el registro de auditoría del proyecto, nunca las conversaciones del asistente, y respeta el acceso al proyecto.

### Aún sin decidir

- **Color del pin**: usa el color de persona fuera del alcance aprobado en §2 y §6f. En el código es el color por hash del id del autor (nunca el de la conexión), y por eso dos personas pueden coincidir.
- **Agrupar** varias menciones seguidas en una sola notificación.
- **Acento para la mención a ti y para lo no leído**: se usa `accent` en la mención a ti, el punto de no leído, la cuenta de la campana y el filtro elegido. Si parece demasiado acento, el punto de no leído pasaría a un trazo `fg`.
- El icono «hilo resuelto» de la píldora de un plano es `circle-check` (lucide no tiene `message-square-check`).

### Diferencias de la implementación con el diseño

- Un tipo de notificación más, «Respuesta a tus peticiones» (`approval_result`), para avisar a quien pidió cuando el propietario aprueba o rechaza.
- Un tipo más de actividad, «Proyecto» (datos, instantáneas, exportaciones, montaje), para lo que no es plano, sitio, comentario, gasto, acceso, propuesta ni lienzo.
- «Tú» va detrás del nombre («Mateo Quirós (tú) guardó planos») en lugar de reescribir cada frase en segunda persona.
- La hoja de un sitio no es un formulario: sus hilos se listan bajo la ficha con un marcador junto a cada campo.
- El pin de un plano sale solo si el plano está en el lienzo; los hilos de otros anclajes (sitio, permiso...) están en el panel y en su ficha.

## 6h · Imprescindibles y brief (aprobado por Martin, opciones A; Pen E80a–d, M80a–c, E81a–e y E82)

En `design/lightwake.pen`. Decisiones: el marcador de imprescindible es **bandera + palabra «Imprescindible» en tokens neutros** (no el acento); el Brief es una **página propia del proyecto, en la barra justo encima de «Planos»**, y su nodo vivo del lienzo enseña objetivo, tres puntos clave y entregables; el plan del día sigue siendo una lista por tramos de luz; la guía móvil pone lo pendiente primero y «Si da tiempo» plegado.

- **Marcador** (E80a, E80d): `Flag` de 14–16 px y la palabra, en `fg-muted` con peso medio; nunca solo color. En la ficha es una casilla con su título y su ayuda (`aria-describedby`), no una etiqueta suelta.
- **Contador** (E80a–c): dentro de la cabecera oscura del plan, «Imprescindibles» con la bandera, «X de Y rodados» en mono, una barra (`progressbar` con `aria-valuenow`) y una línea de qué falta. **Filtro**: dos enlaces con `aria-current` («Todos los planos N», «Solo imprescindibles N»), el activo con borde y peso; no hay interruptor oculto.
- **Guía móvil** (M80a–c): bloque con borde de 2 px (`ink`), tic de 44 px (`aria-pressed`; relleno `done` al rodar), «Rodados · N» y «Si da tiempo · N planos» como `details` con «Ver / Ocultar»; con todo rodado, «Lo imprescindible está rodado. El resto, a tu ritmo.». La **tarjeta del brief** va arriba, plegada, de solo lectura («Solo lectura. Edítalo en el ordenador.»).
- **Página del brief** (E81a–e): encabezado con el conmutador «Encargo de cliente / Encargo propio»; sin contenido, una caja de línea discontinua para pegar el texto y a la derecha «Los 11 campos del brief»; con propuesta, una cabecera «N propuestas del asistente» («Aceptar las N propuestas» / «Descartar todas») y, por campo, una caja discontinua de acento con «Propuesta», «Aceptar» y «Descartar» (con «Ahora: …» si ya había valor); los campos sin nada que proponer dicen «El texto no menciona …» y «Por escribir»; aceptados, «Aplicada». Con contenido es un documento de once bloques con un lápiz por bloque. El botón enseña el coste estimado («Ordenar con el asistente · 0,03 $») y la columna derecha trae el brief original, «Proponer partes y planos desde el brief» y «Poner el brief en el lienzo».
- **Nodo del lienzo** (E82): vista viva «VISTA VIVA · Brief» con cliente, objetivo, hasta tres puntos clave, entregables como chips, «Abrir el brief» y «editado …».

### Diferencias de la implementación con el diseño

- El diseño de la ficha (E80d) dice «7 de 11 planos del día son imprescindibles»; la ficha no conoce el día, así que ese contador no está (queda en el plan del día).
- La frase «La luz de V9 acaba a las 17:41» sale de las ventanas de luz del plan del día; la guía exportada no las tiene y no la lleva.
- En la guía exportada el progreso vive en `localStorage`; sin progreso guardado, el móvil arranca con lo que la app ya tiene como rodado, y los planos descartados no cuentan.

## 6i · Ajustes y Referencias (aprobado por Martin, opciones A; Pen E90a–r, M90a–c, E91a–g y M91a–b)

En `design/lightwake.pen` (la alternativa B de navegación lateral se descartó). Decisiones: la navegación de Ajustes son **pestañas arriba en dos niveles** (desde el 14 dic 2026, opción B de Martin): una fila con los tres grupos (Rodaje · IA y gasto · Equipo y plan) y, debajo, las pestañas del grupo activo. Equipo y plan existe desde el 13 dic 2026, regla de navegación: Personas, Equipos, Invitaciones, Acceso y SSO y, en Cloud para el dueño, Plan y facturación son pestañas propias, a dos clics desde cualquier pantalla. En una sola fila, las once o doce pestañas ya no cabían a 1440 (1113 px de 1064); en dos niveles la fila más ancha es un grupo (cinco pestañas, 639 px a 1280 y 1440, 599 de 654 a 1024), sin menú interior; lo personal salió a Cuenta (§6j, E97a–j, M97a–c), así que desaparece el grupo Acceso, y los grupos ya no se separan con una raya vertical sino con espacio; la **insignia de estado en minúscula** con icono y palabra (`Insignia estado`) es un componente compartido; las etiquetas de la barra lateral de la app no cambian; el contenido de Ajustes no tiene tope de ancho a la izquierda (E90t, E90q): el ancho lo decide el contenedor (ver «Page body» arriba), también a 1920, con la raya de los grupos a todo el ancho; solo la prosa corrida conserva una medida legible (`max-w-4xl`). Los avisos legales van al pie de la página, no pegados al contenido. Listas plantilla: E90g (por defecto), E90r (cambios sin guardar: solo entonces aparece la barra de guardar y «Aplicar» se desactiva), E90s (listas vacías con ejemplo).

- **Pestañas** (`SettingsShell.astro`): dos `nav` con su propio nombre accesible. Arriba, los **grupos** (44 px de alto, el activo en `fg` con una raya de acento de 2 px sobre el filete que cruza el contenedor); cada grupo enlaza a su primera pestaña visible para quien mira, y un grupo sin ninguna no se dibuja. Debajo, las **pestañas del grupo** (36 px, 0,8125 rem; la actual con fondo `surface-2` y `aria-current="page"`; el grupo activo lleva `aria-current="true"`). Una entrada que la persona no ve (un miembro que abre la pestaña Equipos del dueño) enciende igual su grupo. Cuenta tiene un solo grupo, así que solo dibuja la fila de pestañas, con la raya de acento como antes. La pestaña Invitaciones lleva una **insignia** con las pendientes (`accent-soft`, cifra en mono, texto accesible «1 invitación pendiente»); la cuentan las páginas que ya las leen o que son solo del dueño (`/ajustes/equipo`, `/ajustes/plan`), sin una llamada más en el resto de Ajustes. Una sección por URL (`/ajustes?s=`, `/ajustes/equipo`); al volver de un checkout (`/ajustes?checkout=`) se llega a `/ajustes/plan` con Equipo y plan y su pestaña a la vista. El mismo `SettingsShell` y el mismo `SettingsHub` sirven a Ajustes y a Cuenta: se les pasa el área (`lib/settingsAreas.ts`). La columna lateral (17,6 rem) es opcional y baja debajo del contenido por debajo de `@3xl`. **En el móvil no hay pestañas**: `/ajustes` es el índice (`SettingsHub.astro`, M90a) con los apartados en sus tres grupos (hasta doce: Cloud y dueño) y una línea de resumen cada uno («3 listas», «1 sin clave» con icono de aviso, «38,40 $ de 120 $»); cada sección abre con una flecha de vuelta y su título.
- **Insignia de estado** (`StatusBadge.tsx`): píldora con borde y texto de un solo color de estado (`ok`, `info`, `warn`, `destructive`, `fg-muted`), icono de 14 px y una palabra en minúscula; `busy` gira el icono. Nunca solo color: cada tono tiene su glifo.
- **Integraciones** (antes «Claves de IA»; la URL sigue siendo `?s=keys`) (E96b–f, M96a–e, aprobados por Martin el 2 dic 2026; ADR-047): las tarjetas salen de `GET /v1/integrations`, agrupadas por categoría (texto e imagen · voz, música y sonido · referencias visuales · drones), con las capacidades como etiquetas mono y, **solo para el propietario**, un interruptor por espacio. Una tarjeta por integración (inicial, nombre, sitio en mono, para qué sirve, insignia e interruptor) con un pie de estado. **Encender abre en la tarjeta el campo «Clave de API» vacío** con «Probar conexión» (desactivado hasta pegar algo): `POST /v1/integrations/{id}/test` prueba lo pegado con el proveedor y **solo lo guarda si responde bien**; entonces el pie dice «····4e1c · probada hoy a las 12:41» con «Probar conexión», «Cambiar clave» y «Quitar» (discreto, destructivo). Si falla, nada se guarda: una franja bajo la cabecera dice por qué con el estado del proveedor («Clave rechazada: ElevenLabs respondió 401», roja; «Sin respuesta», ámbar) y el campo sigue abierto con lo pegado y «Probar de nuevo». Insignias: Sin probar, Probando, Conectada, Error, Sin respuesta, Apagada (conserva la clave), «Lo pone tu instancia» (interruptor fijo), No se usa y Aún no disponible. Solo el primer campo abierto lleva el botón primario. Sin ninguna encendida, una nota mono arriba. Con la red de IA apagada no se puede probar: el campo ofrece «Guardar sin probar». Lo que sirve la instancia **sale de lo que dice la API** («vía LiteLLM», o «vía Vertex AI» con proyecto y región). El lector ve qué funciones están listas, nunca el final de la clave. En el móvil las acciones ocupan todo el ancho. Columna lateral: gasto del mes contra el tope y cómo se guardan las claves.
- **Gasto** (E90e–f): el mes contra el tope (barra con `progressbar`, aviso con icono cerca del tope), la regla de quién aprueba (tres opciones con su texto), los topes de hoy por persona, y en la columna lateral el tope mensual (campo con unidad) y las peticiones pendientes con «Aprobar · 0,63 $» y «Rechazar». El lector ve «Tu tope de hoy», la regla y el tope del espacio.
- **Listas plantilla** (E90g): tres tarjetas con una fila por línea (asa, texto, quitar) y «Añadir una línea»; una lista vacía dice qué va en ella («baterías, tarjetas…») en vez de solo «0 líneas». «Guardar listas» y «Descartar cambios» **solo existen mientras hay cambios** (con «Tienes cambios sin guardar en las listas.» a la izquierda; guardado, la línea «Guardado» se queda y los botones se van). «Aplicar a un proyecto ya creado» es un bloque aparte, **después** de guardar, y aplica la plantilla **guardada**: con cambios sin guardar queda desactivado con su aviso. Se reordena arrastrando el asa o con Alt+↑/↓. **Sol** (E90h): la banda de cinco franjas como leyenda (no es una escala) y los cuatro límites con su unidad. **Mareas** (E90i): la fuente con su insignia y, al lado, dos ejemplos marcados como tales. **Asistente** (E90j): el interruptor guarda al mover, los usos al día por especialista (la unidad solo aparece con valor) y el precio del modelo en la columna lateral. **Tokens** (E90k–l, ahora en Cuenta → «Tokens del MCP»): crear, la lista con el último uso (icono y palabra), «Recién creado» y revocar confirmado dentro de la fila; la columna lateral trae la dirección del MCP y el comando. **Notificaciones** (E90m, ahora en Cuenta) y **Colaboradores** (E90n–o) siguen §6g y §6f; desde el 13 dic 2026 los chips de Colaboradores (Personas · Equipos · Invitaciones · Acceso) son pestañas de Ajustes del grupo «Equipo y plan» (`/ajustes/equipo?tab=`), y Equipos e Invitaciones solo las ve el dueño; el idioma y el tema salieron de Colaboradores a Cuenta → Preferencias (`/ajustes/equipo?tab=language` redirige).
- **Referencias** (E91a–g, M91a–b): cabecera con título, subtítulo y las acciones («Añadir referencia» en línea, «Buscar referencias» en primario; en el móvil solo iconos), pestañas Biblioteca (con su número) y Buscar con raya de acento, barra de filtros (búsqueda, fuente, proyecto, plano, orden) y chips de etiqueta con su cuenta, línea mono del resultado con «Quitar los filtros». **Rejilla por contenedor**: 2 columnas en el móvil, 4 a 1440, 6 a 1920. La tarjeta es `Tarjeta de referencia`: imagen de 176 px, la fuente como píldora oscura translúcida (fija: debe leerse sobre cualquier foto), título a dos líneas, «Autor · Licencia» y los chips de proyecto y plano **con sus nombres reales** (nunca `project:` ni `shot:` crudos). Las tres acciones redondas (abrir, ir al plano, quitar) salen al pasar el ratón y con el foco dentro, y siempre en pantallas táctiles; quitar se confirma en la tarjeta. Buscar: fuentes como chips con marca de activa («Pexels · sin clave» con su enlace a Ajustes), recuento por fuente, y el **panel de detalle** a la derecha (en el móvil, una hoja inferior) con fuente, autor, licencia, atribución con «Copiar» y «Guardar en el plano / en la biblioteca». Los avisos (sin resultados, falta clave, bloqueo, límite, red apagada, rol de solo lectura) son tarjetas con icono y palabras.

### Diferencias de la implementación con el diseño

- **Topes por persona**: la API tiene un único tope diario por persona para todo el espacio (ADR-038 §2), no uno por persona ni por equipo; la tabla enseña a cada editor con ese tope y lo que gastó hoy (`GET /v1/spend/today`, nuevo). Editar un tope por persona o por equipo queda pendiente (necesita un modelo nuevo y su migración).
- **Colaboradores**: no hay API para quitar a una persona (solo cambiar su rol), ni estado de rebote en las invitaciones, ni «Registro abierto» ni dominios permitidos; esas filas del diseño no están.
- **Referencias de la biblioteca**: `GET /v1/references` no devuelve autor ni licencia (solo id, imagen, título, origen y etiquetas); la tarjeta enseña la nota o el sitio de origen. Los resultados de búsqueda sí traen autor y licencia. El filtrado de la biblioteca es en el cliente sobre lo cargado. Quitar una referencia usa `DELETE /v1/references/{id}` (nuevo; la imagen sigue en sus planos).
- **Integraciones frente a E96b–f**: quien no es propietario no ve interruptor; la línea «N sin clave» del índice móvil sigue contando con `provider_keys`.
- **Móvil**: en Integraciones, la tarjeta del gasto va arriba y la de «Cómo se guardan» abajo.
- Los ejemplos de Mareas y Sol son ilustrativos y están marcados («Ejemplo»): no se enseña ningún dato de realidad inventado.


## 6j · Cuenta (lo personal, fuera de Ajustes)

Ajustes es del **espacio** (listas plantilla, sol, mareas, asistente, integraciones, gasto, equipo y, en Cloud, el plan); Cuenta es de la **persona**: lo que cambia solo lo que ve o recibe quien lo toca. Se llega desde la fila «Cuenta» del pie de la barra lateral, encima de «Salir» (en el móvil, desde el menú del avatar). Mismas piezas que Ajustes (`SettingsShell`, `SettingsHub`; un solo código, dos configuraciones): pestañas en un contenedor ancho, índice con flecha de vuelta en el móvil (el índice es `/cuenta` a secas; el perfil es `/cuenta?s=perfil`, como Ajustes con su primera sección). En la barra lateral se resalta la fila «Cuenta», no «Ajustes» (E97b, ahora con la barra del Lienzo, E40a/b). El asistente usa la pantalla `settings`: una pantalla nueva sería un cambio de la API. El contacto para pedir el borrado sale de `CONTACT_EMAIL` de la instancia. «Plan y facturación» (E97h–j), solo en Cloud y solo para el dueño, vive desde el 13 dic 2026 en Ajustes → Equipo y plan (`/ajustes/plan`; `/cuenta/plan` redirige con su `?checkout=`), porque el plan es del espacio y no de la persona.

**Soporte (E103a–e, M103a/c)**: última pestaña de Cuenta, para todo papel desde lector (un cliente no tiene campana). `/cuenta/soporte` lista las consultas de la persona (tabla en ancho, tarjetas en el móvil; punto y fondo de acento si hay respuesta sin leer); «Escribir a soporte» va arriba a la derecha (ranura `actions` de `SettingsShell`) y encabeza la lista en el móvil. `/cuenta/soporte/nueva` (E103b: tipo, asunto con contador de 120, mensaje y el contexto que se envía a la vista) y `/cuenta/soporte/{id}` (E103c: abrirlo marca leídas las respuestas; «Te han contestado» sale de que el último mensaje sea del equipo). Sin mostrador (Comunidad) las tres enseñan `CONTACT_EMAIL`. La ayuda pública (E101f) ofrece «Mis consultas» y «Escribir a soporte» con `SUPPORT_DESK=true`; sin sesión pasan por Entrar y vuelven. En la campana (E103d), `announcement` lleva el megáfono con el color de su gravedad (información azul, aviso ámbar, crítico rojo) y «AVISO · LIGHTWAKE»; `support_reply`, el salvavidas en acento y lleva al hilo.

- **Perfil** (`/cuenta`): avatar, nombre y correo, **solo lectura**: vienen de la cuenta con la que se entra (Google, por ejemplo) y `PATCH /v1/me` no acepta nombre (solo idioma y tema). Al lado, un bloque tranquilo «Borrar tu cuenta»: todavía no existe `DELETE /v1/me`, así que no hay botón; el texto dice que pronto se podrá y que, hasta entonces, se escribe a la dirección de contacto desde el correo de la cuenta; si la instancia monta una política de privacidad, se enlaza debajo. «Plan y facturación» ya no está en Cuenta: es una pestaña de Ajustes › Equipo y plan (solo Cloud y solo el dueño).
- **Preferencias** (`/cuenta/preferencias`): idioma y tema, en dos tarjetas de una rejilla; mismo control que la pantalla de entrada (`PrefsSwitcher`, cookie + `PATCH /v1/me`).
- **Notificaciones** (`/cuenta/notificaciones`): §6g.
- **Tokens del MCP** (`/cuenta/mcp`): los tokens son de cada usuario (`mcp_tokens.user_id`); columna lateral con la dirección y el comando.
- **Redirecciones** (301): `/cuenta/plan` → `/ajustes/plan`, `/ajustes?s=tokens` → `/cuenta/mcp`, `/ajustes/notificaciones` → `/cuenta/notificaciones`, `/ajustes/equipo?tab=language` → `/cuenta/preferencias`. Los enlaces de los correos de aviso ya apuntan a `/cuenta/notificaciones`.
- Pendiente: el Pen (`design/lightwake.pen`) no tiene los frames de Cuenta ni refleja el cambio de Ajustes.

## 6j · Plantillas y primeros pasos (aprobado por Martin el 28 nov 2026; Pen E93a–d y M93a–b)

Sale de la fase 7 (README §11): que un proyecto vacío no intimide. Capturas en `design/capturas/e93/`.

- **Primera vez** (E93a): espacio sin proyectos. Saludo en mono con acento, titular «Prepara tu primer rodaje», una entradilla de dos líneas y **tres caminos** en tarjetas iguales: «Con una plantilla» (recomendado, borde de acento y botón primario), «Explora un ejemplo» (el proyecto inventado *Marea baja*, que se puede restaurar) y «Cuéntaselo al asistente». Debajo, el camino de un proyecto en cinco pasos numerados con una raya superior (Idea, Planos, Sonido, Rodaje, Montaje) y la pista del MCP. La barra lateral oculta los apartados de proyecto mientras no hay ninguno.
- **Galería de plantillas** (E93b, `/nuevo`): filtros Todas · Vídeo · Foto; rejilla de tarjetas con la **estructura** de la plantilla dibujada como barras por parte (color de parte, alto variable), nombre, una línea y la meta en mono («VÍDEO · 5 PARTES · 24 PLANOS»); la elegida lleva borde de acento y «✓ Elegida». Fila aparte «O empieza de otra forma»: En blanco, Desde una frase, Importar. A la derecha, **vista previa** fija: partes con su tiempo y número de planos, «Qué trae» con casillas (brief, planos de ejemplo, criterios, «antes de salir», lienzo colocado, textos de voz), nombre del proyecto y «Crear proyecto».
- **Primeros pasos** (E93c): tarjeta encima de las cifras del resumen con progreso («2 de 6 · unos 20 minutos…»), barra, «Ocultar» y seis pasos en fila (hecho en verde con ✓, actual con borde de acento, pendiente atenuado). Debajo, el paso actual explicado en una frase con dos acciones. Se oculta para siempre al cerrarlo o al completar los seis.
- **Estados vacíos** (E93d): cada página vacía dice para qué sirve y ofrece el siguiente paso (icono en círculo, título, dos líneas, primario + línea). Nunca «No hay datos». Los **planos de ejemplo** llevan la píldora «EJEMPLO» y el título atenuado hasta que se editan («✓ Cambiado por ti»); un aviso en acento suave cuenta los que quedan y ofrece «Borrar los N». No salen en la guía ni en el dosier.
- **Móvil** (M93a–b): la galería es una lista con radio y la acción «Crear proyecto» fija abajo; los primeros pasos, una lista vertical con el paso actual desplegado y su botón a todo el ancho.

## 7 · Componentes (en `design/lightwake.pen`, marco «00 · Sistema de diseño»)

| Componente | Variantes | Uso |
|---|---|---|
| Botón | primario, secundario, línea, enlace, discreto y peligro | Acciones |
| Insignia de realidad | `estado`: seguro, permiso, comprobar y cambiado | Fichas, tabla, lienzo, mapa |
| Chip de permiso | — | Entidad y estado del permiso |
| Tarjeta de plano | — | Lienzo, tablero, búsquedas |
| Mini sol | — | Barra del día con sus tramos y las horas de salida, mediodía y puesta |
| Etapa | `estado`: lista, actual y pendiente | Cadena guiada, resumen, proyectos |
| Botón copiar (marco «00c») | `estado`: reposo, copiado y error | Claves, tokens, enlaces, comandos y código. En código, `ui/copy-button.tsx`; nunca un `writeText` suelto |

Hay patrones repetidos que no son componentes del `.pen` pero tienen que serlo en código: la barra lateral del proyecto, la barra superior con miga, la fila de dato (clave en mono y valor), la tarjeta de cifra, la fila de tabla y el diálogo de presupuesto.

## 8 · La guía de rodaje: temas por proyecto

La guía (M1–M5) **no usa los tokens de la app**: cada proyecto tiene su tema. Las reglas comunes son estas:

- Una serif para lo narrativo y una sans para los datos.
- Las tipografías van incrustadas en el HTML (ADR-012), porque en el rodaje no hay cobertura.
- Hay un acento por tema.
- El estado de realidad lleva un filete de 3 px a la izquierda, el color del estado y un glifo (✓, ◆, ▲ o ↻).

| Tema | Fondo y tinta | Acento | Familias |
|---|---|---|---|
| **Mar de invierno** | hondo `#0F2A33`, sal `#E2E6E2`, papel `#F8F9F6`, tinta `#13232A`, gris `#5B6B70`, hilo `#CFD6D2` | boya `#E3A823` (voz `#86B9C6`, rodado `#3F9B74`) | Spectral (cita y títulos) y Archivo (datos) |
| **Neutro** (por defecto) | `#F4F4F4`, `#FFFFFF`, `#111111` | `#0E6B75` | Space Grotesk y DM Sans |

## 8b · Idiomas, accesibilidad y producto abierto

- **Ni un texto fijo en un componente**: todo va por catálogo, en español y en inglés (ADR-021). Los diseños están en español, pero los componentes tienen que aguantar textos un 30 % más largos sin romperse, como pasa con el alemán.
- **Los formatos van con el idioma**: «0,21 $» frente a «$0.21», «25 nov» frente a «Nov 25», y la hora en 24 h o en 12 h.
- **Selector de idioma y de tema** en la pantalla de entrar (E1) y por usuario en Colaboradores (E27).
- **Contraste AA en los dos temas.** El acento claro (`#0E6B75`) y el oscuro (`#4FB6BF`) pasan sobre su fondo.
- **Marca propia, nunca ajena.** La única marca es Arco (§5). Nada de logos ni textos de terceros: Storyflow es solo una referencia funcional.

**El lienzo completo** (E22–E26, README §6.3) añade tres patrones:

- **Nodo propuesto**: borde discontinuo 6/4 en `accent`, fondo `#0F2A2D` al 55 % y etiqueta «PROPUESTA» en `accent` sobre `accent-fg`.
- **Barra «Pide al lienzo»**: abajo, con la ficha de su contexto (la selección), sombra de desplazamiento 10 y desenfoque 30, y atajo ⌘K.
- **Vista viva**: tarjeta `surface` con la cabecera «VISTA VIVA · …» y un icono en `accent`.

Las aristas REFERENCIA van en morado `#B48CFF`, el mismo que el marcador de título. El resto de reglas de las aristas está en §6, «Aristas del lienzo».

## 9 · Antipatrones

- ❌ El acento como decoración o como color de estado.
- ❌ Un estado pintado solo con color, sin icono ni rótulo.
- ❌ Un dato inventado para rellenar: marea, coordenadas, horario o coste.
- ❌ Una acción de pago sin el coste en el botón y sin aprobación.
- ❌ Decir «puedes rodar» o conceder un permiso.
- ❌ Un hexadecimal a pelo en un componente (salvo los colores fijos del §2).
- ❌ Tarjetas dentro de tarjetas sin función estructural.
- ❌ Una cuadrícula de puntos u otra decoración en el lienzo.
- ❌ Lienzo o 3D en el móvil: el móvil es de lectura y sencillo.
- ❌ Material personal o privado en diseños, demos o capturas.

## 10 · Dónde vive cada cosa

| Qué | Dónde |
|---|---|
| Diseño aprobado (fuente de verdad visual) | `design/lightwake.pen` (se abre solo con el MCP `pencil`) |
| Documento vivo en Pencil | `~/.pencil/documents/…/storyflow.pen` (se renombra cuando haya nombre) |
| Capturas por pantalla | `design/capturas/` (E1–E28, E8 claro, M1–M7 y el sistema) |
| Imágenes que usa el `.pen` | `design/img/` (viñetas públicas del corto de referencia) |
| Inventario de pantallas | README §6.0 |
| Tokens en código | `apps/web/src/styles/global.css` (fase 1) |

## 11 · Flujo de shadcn

Igual que en el proyecto anterior:

1. Se añaden con `pnpm dlx shadcn@latest add <componente>` desde `apps/web`, con el estilo `radix-nova`, la base `neutral` y `cssVariables: true`.
2. Los componentes caen en `src/components/ui/` y se editan libremente. Antes de escribir interfaz a mano se busca un bloque.
3. Cualquier color crudo se sustituye por un rol del §2.
4. `SHADCNBLOCKS_API_KEY` va en el entorno, nunca en el repositorio.

## 12 · Divergencias respecto al proyecto anterior y Aerset

1. **Un acento** (`accent`, azul petróleo). El proyecto anterior no tiene ninguno y su identidad es solo la escala de grises; aquí hace falta uno para marcar lo vivo en pantallas llenas de imagen.
2. **Oscuro por defecto.** Las viñetas y el lienzo se leen mejor en oscuro, como en DaVinci.
3. **Semántica de realidad.** `ok`, `info`, `warn` y `fg-muted` significan seguro, con permiso, por comprobar y cambiado, siempre con su icono. `info` es además el color de la voz.
4. **Colores fijos del mundo**: los tramos del sol y las pistas de audio, que no cambian con el tema (§2).
5. **Una serif solo en la guía de rodaje**, dentro de su tema por proyecto (§8). La app no usa serif.
6. **Sin P&L ni gráficos de series**: no se portan `--viz-*` ni las reglas de pérdidas y ganancias del proyecto anterior.
7. **Mapas**: OpenFreeMap con ortofoto PNOA, como en Aerset (ADR-045). En el diseño, el mapa es un esquema rotulado como tal.

## Imagen ausente o rota (respaldo cinematográfico)

Donde hay viñeta, portada o miniatura, nunca se ve un cuadro gris ni un icono de imagen rota. Sin imagen, o cuando la derivada no carga (`onError`), sale un **fotograma negro `#0A0A0A`** (en claro y en oscuro: es un fotograma de película) con un rótulo mono en versal espaciado, «SIN VIÑETA · 1.1» (el código del plano), y un viñeteado sutil por CSS. No hay imágenes nuevas. En una caja pequeña (miniatura de la tabla, tira de versiones) el rótulo se queda en el código, y en una muy pequeña desaparece. Rótulos: «Sin viñeta · código» en planos y versiones, «Sin portada» en proyectos, «Sin fotograma · código» en el montaje y «Sin imagen» en referencias y en las imágenes sueltas del lienzo.

- Piezas: `components/ui/FrameImage.tsx` (islas de React, con `onError`) y `components/ui/FrameBox.astro` (páginas del servidor, con `onerror` en línea y el respaldo siempre en el marcado, que el CSS oculta mientras la imagen se ve). El lienzo (`packages/canvas-ui`) lleva su gemelo, `FrameImage.tsx`, en px.
- Sitios: portada y miniatura de proyectos (E2), franja de partes del resumen (E3), tabla de planos (E7), ficha (E8, con la tira de versiones y la comparación), nodos del lienzo, inspector del tablero, montaje (E30), referencias (E91: tarjeta, detalle, búsqueda y panel del lienzo) y la página del cliente (E32).
- **Portada derivada**: un proyecto sin portada fijada enseña la viñeta activa de su primer plano (por parte y orden, sin los descartados) que tenga una. Se calcula al listar (`projects.attach_derived_covers`), no se guarda y no hay migración; fijar o quitar la portada sigue igual (`cover_asset_id` es solo la fijada). Sin viñetas, el respaldo «Sin portada».

## 6g · Landing pública (ADR-050; dirección D «De la foto al plano», aprobada por Martin el 1 dic 2026; Pen, página «Landing»)

La landing es la única página que no sigue el tema del sistema: es **siempre oscura**, porque todo el texto va sobre una fotografía. Vive en `apps/web/src/styles/landing.css`, con clases `lw-` bajo `.landing`, y no toca el resto de la web.

- **Una fotografía, una cámara, nueve momentos** (00 inicio … 08 empezar). En escritorio con ratón, WebGL2 y sin «reducir movimiento», la foto se vuelve una escena con profundidad y el desplazamiento mueve la cámara. En móvil, con «reducir movimiento», con ahorro de datos o sin WebGL2 no hay 3D: cada momento es una imagen fija con su texto. La página se sirve así (`.no-3d`) y se lee entera sin JavaScript; three.js solo se descarga cuando la escena va a arrancar.
- **Colores fijos** (además de los del §2): fondo `#050505`, texto sobre la imagen `#FAFAFA` (apoyo al 84 % y al 74 %), bandas de cine `#000000` y la línea del visor `#FFF4DC` (rótulos, guías y retícula sobre la foto). Los paneles son vidrio oscuro (`#0A0A0A` al 64 %) con filete blanco al 14 %. El acento y `warn` son los del sistema: `warn` marca lo que está por comprobar (la marea).
- **La luz de la escena** (noche, hora azul, primera luz, hora dorada) la pone el etalonaje del sombreador, no la interfaz. Sus tintes son fijos y solo existen dentro del lienzo 3D (`lib/landing/world.ts`): alba `#9FB4FF`, cálido `#FFB36B`, dorado `#FFCF8F` y el destello del sol `#FFD9A0`.
- **Datos honestos también aquí**: el ejemplo es inventado y lo dice («Ejemplo · …»). El sol es el calculado; la marea no tiene fuente y el rótulo dice «compruébalo».
- **Precios**: ni una cifra en la base. Los planes llegan del servicio de planes (`CLOUD_URL`); sin él, el momento 07 es «Código abierto» y no hay lista de espera.
- **Arranque**: donde va a haber escena 3D, la fotografía fija no se enseña nunca: la página abre sobre negro y la escena entra con un fundido corto. Foto y escena no coinciden en encuadre ni en etalonaje, y el paso de una a otra se ve. Un enlace a un capítulo abre ya en ese capítulo: la portada no asoma antes.
- **La cámara no enseña el final de la fotografía**: el campo se ajusta como `object-fit: cover` (una ventana más ancha que la foto pierde por arriba y por abajo, no ve más a los lados) y los movimientos son cortos: de lado, la foto se estira.
- **Idioma**: español e inglés, como el resto de la web. El menú lleva el selector `ES · EN` en mono (el actual, subrayado con el acento); `?lang=es|en` fija el idioma y lo recuerda. Cuando el estudio vive bajo el dominio de la landing, la elección vale en los dos.
- **Rótulos del visor**: siempre enteros dentro de la pantalla, con 16 px de margen a cada lado; si el punto que señalan se acerca al borde, la caja se desliza y la guía sigue en su punto. Un rótulo nunca queda sobre el texto del capítulo que se está leyendo: si lo toca, se apaga con un fundido y vuelve cuando deja de tocarlo.
- **Menú sobre imágenes fijas** (móvil y sin escena): la página se desplaza por debajo, así que el menú lleva fondo propio (`#050505` al 96 %, desenfoque y filete inferior). Con escena no lleva fondo.
- **Sonido** (aprobado por Martin el 2 dic 2026): nunca suena nada sin que la persona lo pida, y el audio no se descarga hasta entonces. Con escena, el menú lleva el interruptor «SONIDO» a la izquierda del idioma: apagado (por defecto) con barras planas y texto al 55 %; activado, con barras y subrayado en el acento; la elección se recuerda en ese navegador. Solo suena en «Voz, música y sonido»: una pieza de 24 s (voz, música que baja bajo la voz y ambiente real) que entra con un fundido al llegar al capítulo y sale al dejarlo. Con el sonido activado, bajo el texto aparece la tira «Suena ahora» en vidrio oscuro, con tres carriles en los colores fijos de las pistas (§2), el cabezal en el acento y el tiempo en mono. Sobre imágenes fijas (móvil, «reducir movimiento») no hay interruptor: el capítulo lleva el botón «Escuchar el plano 1.1 · 0:24» con los mismos carriles, sin cabezal; suena una vez y se puede parar. El audio es una mezcla ya hecha por idioma que vive fuera del repositorio (`LANDING_AUDIO_URL`); sin ella no hay ni interruptor ni botón. Mientras la mezcla no tenga voz (`LANDING_AUDIO_VOICE=false`), el carril de voz no se dibuja y la música es un solo clip: la página nunca enseña una pista que no suena.
- **Imágenes**: `public/landing/photo.jpg` es generada, no personal. El mapa de profundidad y la versión desenfocada salen de ella con `scripts/landing_depth.py`; los `poster-N.jpg` son capturas de la escena en cada momento.
