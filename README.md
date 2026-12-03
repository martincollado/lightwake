# Lightwake

**Lightwake** es una plataforma **open source (AGPL-3.0)** para preparar rodajes de vídeo y de foto con IA, con un lienzo donde la IA conoce todo el proyecto. **Autohospedable**: cada equipo instala la suya o se la hospeda alguien (Martin, por ejemplo). Nace como la herramienta de Martin, y él es el primer usuario y quien decide.

> Este documento es la especificación maestra. Recoge la intención del producto, las decisiones de arquitectura, el modelo de dominio, el despliegue y la hoja de ruta. Léelo entero antes de escribir código. Para el día a día está `CLAUDE.md`.

> **Licencias**: todo el repositorio es AGPL-3.0 salvo `ee/` (edición Enterprise), que lleva una licencia comercial provisional (`ee/LICENSE`, texto definitivo tras la revisión legal) y no es AGPL.

---

## Índice

0. [Contexto del proyecto](#0-contexto-del-proyecto)
1. [Decisiones de arquitectura (estilo ADR)](#1-decisiones-de-arquitectura-estilo-adr) · [1.A Punto de partida](#1a-punto-de-partida-no-se-empieza-de-cero)
2. [Modelo de dominio](#2-modelo-de-dominio)
3. [Arquitectura del sistema](#3-arquitectura-del-sistema)
4. [Sol, mareas y scouting](#4-sol-mareas-y-scouting)
5. [Servidor MCP](#5-servidor-mcp)
6. [Vistas: cadena guiada, lienzo y guía de rodaje](#6-vistas-cadena-guiada-lienzo-y-guía-de-rodaje) · [6.0 Pantallas para Pen](#60-inventario-de-pantallas-para-diseñar-en-pen-fase-0b)
7. [Librería del lienzo: evaluación](#7-librería-del-lienzo-evaluación)
8. [IA](#8-ia)
9. [Exportaciones: guía de rodaje y animatic para DaVinci](#9-exportaciones-guía-de-rodaje-y-animatic-para-davinci)
10. [Despliegue](#10-despliegue)
11. [Hoja de ruta](#11-hoja-de-ruta)
12. [Arranque](#12-arranque)
13. [Preguntas abiertas](#13-preguntas-abiertas)

---

## Estado actual: 28 de noviembre de 2026

**En producción** en `https://studio.lightwake.app` (público desde el 26 nov 2026 en el ápex; desde el 3 dic 2026 el estudio vive en `studio.` y `lightwake.app` es la landing, ADR-050): api 1.13.0, web 1.11.1, mcp 0.22.0 y worker 0.22.1 (versión por servicio, ADR-035). Colaborativa desde la 0.9.0 (ADR-038). El asistente corre sobre Pydantic AI a través de LiteLLM (ADR-040) y sus trazas van a Lens por la misma pasarela (adenda de ADR-040), con valoración y guardarraíles visibles en la interfaz (ADR-042). El detalle y lo pendiente están en [Estado al 28 nov 2026](#estado-al-28-nov-2026).
---

## 0. Contexto del proyecto

### Por qué existe

La cadena nació de rodajes reales hechos a mano, con ayuda de Claude, y salieron bien. La cadena que se siguió fue esta:

| Paso | Lo que se hizo a mano | Fichero en el corto de referencia |
|---|---|---|
| Visión y estilo | Visión de director y biblia visual | `00_GUION/VISION-DIRECTOR.md`, `BIBLIA-VISUAL.md` |
| Texto | Fuentes en dominio público y fragmentos literales cotejados | `textos-fuente/`, `TEXTOS-CANDIDATOS.md`, `GUION-VOZ.md` (bloques V1–V11) |
| Ritmo | Partes, tiempos y qué suena en cada tramo | `MAPA-RITMO.md` |
| Planos | 34 planos en 5 partes, cada uno con sitio, cámara, luz, sonido, permiso y estado de realidad | `planos.json` |
| Viñetas | Una imagen por plano con un estilo común (Nano Banana dentro de un flujo de ElevenLabs) | `storyboard/*.png`, `generaciones.json` |
| Realidad | Cada sitio comprobado: seguro, con permiso, por comprobar o cambiado a un sitio real | `planos.json` → `realidad`; versión anterior en `planos.antes-realidad.json` |
| Sol | Salida, puesta, azimut y elevación por fecha | script del sol, reutilizado del otro corto |
| Voz | Bloques de voz con varias voces de prueba, colocados en su hueco | `04_AUDIO/VOZ/`, `recolocar-voz.py`, `voz-colocada.json` |
| Música | Pieza de ElevenLabs troceada por segmentos y con bajadas bajo la voz | `arreglo-musica.py`, `cama-musica.py`, `colocar-musica.py` |
| Sonido | Ambientes y efectos nivelados a LUFS y colocados en pistas | `bajar-sfx.py`, `clips-sonido.py`, `sonido-colocado.json` |
| Stock | Clips de Envato con un LUT que los iguala a su viñeta | `igualar-stock.py`, `colocar-stock.py` |
| Animatic | Viñetas con movimiento lento, voz, música y sonido en un timeline de DaVinci Resolve | `hacer-animatic.py`, `montar-resolve.py`, `mezcla-animatic.py` |
| Guía de rodaje | Un HTML autocontenido para el móvil: animatic, tira, fichas, permisos y lista de sonidos | `web/construir-web.py`, `web/guia.html` |

Son 13 scripts y un JSON que hacen de base de datos. Funciona, pero cada corto obliga a copiar los scripts y a cambiar a mano constantes que en realidad son datos: segmentos de música, tramos sin música, LUFS objetivo, clips de stock, marcadores, momentos, sonidos que grabar, permisos y lista de antes de salir. **La plataforma convierte esa cadena en datos y herramientas**: Claude construye el proyecto por MCP, la app lo guarda y lo enseña, y las exportaciones (guía y animatic) salen de los datos y no de scripts hechos para un solo corto.

### Qué la hace distinta

La referencia funcional es storyflow.so: un lienzo libre con una IA que conoce todo el tablero y un servidor MCP. **Es solo eso, una referencia.** No se copian su nombre, sus textos ni su aspecto. Storyflow no tiene nada de rodaje real. Lo que tiene esta plataforma y Storyflow no:

- Cada plano está atado a un **sitio real** con mapa, hora de sol, marea, permiso y **estado de realidad** (seguro, con permiso, por comprobar, cambiado).
- **Sonido por plano** y por tramo: voz, música, ambientes y efectos, con su mezcla.
- **Animatic exportable a DaVinci Resolve** con la misma disposición de pistas que el corto de referencia.
- **Guía de rodaje** autocontenida para el móvil, que funciona sin cobertura.
- **Scouting desde fotos**.
- **Vídeo y foto** con el plano como unidad común.

### El método que inspira el producto

Martin admira cómo trabaja Reilín Joey (Outline). En su vídeo sobre el rodaje del lanzamiento de la Sony FX5 cuenta su sistema. Lo que la app tiene que hacer posible sale de ahí (resumen propio del vídeo, sin citarlo):

1. **Reunir todo en un lienzo abierto**: ideas, conceptos, músicas, citas y lo que inspire.
2. **Tirar de un archivo de referencias**: capturas de anuncios, cortos y documentales con ideas de plano, transiciones y paletas.
3. **Elegir un ángulo o tema central** que guíe las decisiones mientras se rueda, para no volver con veinte horas de material suelto. En Marruecos fue luz y oscuridad, en Japón libre albedrío frente a sociedad, y en la Sony, el tiempo lento frente al rápido.
4. **Una lista esqueleto** con los planos sin los que el corazón de la película no existe. Si todo lo demás cae (sitio, equipo, personajes), con los ingredientes reunidos la película sigue funcionando. Así sobrevivió a cambiar Bolivia por Perú con 48 horas de margen.
5. **Planificar solo el 40–50 % de los personajes** y construir el resto de escenas alrededor de los principales. Un buen contacto local lo cambia todo, y hay que estar listo para improvisar.
6. **Escenas como unidad de avance**: «llevamos 4 de 7».
7. **Equipo elegido por las opciones que da**: un mismo sitio, en uno o dos minutos, cubierto en plano general, medio, retrato, primer plano y detalle.
8. **Contraste a propósito**: lo silencioso junto a lo ruidoso, lo luminoso junto a lo oscuro, lo natural junto a lo mecánico. Nada parece lento hasta que se pone al lado de algo rápido.
9. **Grabar el sonido del sitio** y construir con él la banda sonora.
10. **En el montaje, volver al lienzo**: capturas de las mejores secuencias, movidas a mano, hasta que aparecen las conexiones entre metáforas visuales (la fábrica es la prisa, el telar la paciencia, los colibríes el tiempo). La estructura sale de ahí.
11. **La voz llega al final** y a veces sale de lo personal.
12. **Un look propio** en el color.
13. **Del tablero a un dosier** para el cliente.

**Qué añade esto a la plataforma** (§2 y §6):

- **Ángulo del proyecto** como campo propio y criterio que la IA respeta.
- **Plano esencial** (lista esqueleto) y avance por escena (parte).
- **Personas**: personajes, contactos y guías, planificados o encontrados, con su autorización de imagen.
- **Biblioteca de referencias** del espacio, compartida entre proyectos y etiquetada (plano, transición, paleta, sonido).
- **Cobertura por escena**: la IA avisa si una escena no tiene general, medio y detalle.
- **Criterio de contraste**.
- **Biblioteca de sonidos de campo** por sitio.
- **Lienzo de montaje**: fotogramas de las mejores tomas, con metáforas visuales, para encontrar la estructura después del rodaje y llevar el orden a DaVinci (fase 6).

### Reglas de contenido

- **Un corto real hecho a mano es el ejemplo.** Sus ficheros son la cadena real y el banco de pruebas de la fase 1 (§11). Su `planos.json` se importa sin perder nada. Esos ficheros no están en el repositorio.
- **El material personal no entra.** Nunca se usa como ejemplo, demo, fixture ni captura, y sus rutas no se escriben en el repositorio.
- Las referencias visuales de Martin (`REFERENCIAS/` del proyecto y `_WORKFLOW/REFERENCIAS/`) se consultan, pero nunca se publican ni se usan como material.

### El nombre

El nombre es **Lightwake** (decidido el 22 de noviembre de 2026; ver `docs/naming.md`). La búsqueda de marca está pendiente.

---

## 1. Decisiones de arquitectura (estilo ADR)

### 1.A Punto de partida

Lightwake parte de la estructura, los ficheros base y las buenas prácticas de dos proyectos anteriores del autor (una aplicación personal de un solo usuario y Aerset, un SaaS multiempresa): una sola dueña del esquema (Alembic, también para las tablas de Better Auth), aislamiento por RLS de PostgreSQL desde el primer día con un rol de aplicación `NOBYPASSRLS` y cerrado por defecto, `packages/shared-domain`, i18n tipado y los tests contra Postgres real. Se copian ficheros y se ajustan nombres a `lightwake_*`; no se importa código de otros repositorios. Lo que se decidió para este proyecto está en cada ADR de `docs/adr/` (un fichero por decisión).

### 1.B Decisiones

Cada decisión dice **qué**, **por qué**, **alternativa considerada** y **coste aceptado**.

### ADR-001: App nueva, no un módulo de Aerset

**Qué**: un repositorio y una app propios.

**Por qué**: Aerset está en fase de pulido y es un SaaS de dron con multiempresa, RLS y cuotas. Esta app es open source y autohospedable (ADR-002 y ADR-020), y su núcleo es la narración (texto, ritmo, sonido), no la operación de vuelo.

**Alternativa considerada**: un módulo dentro de Aerset, que ya tiene proyectos, localizaciones, permisos y storyboard. Se descarta porque arrastraría el modelo multiempresa y metería riesgo en un producto que se está puliendo.

**Coste aceptado**: hay conceptos duplicados (localización, permiso). No se comparte código con Aerset. Se copian ideas cuando hagan falta.

### ADR-002: Una instancia por equipo, y varios espacios por fases

**Qué**: la app es open source y autohospedable. Va por fases:

- **Fase A**: cada instalación es **un espacio** (una persona o un equipo) con varios usuarios y roles: propietario, editor, lector e invitado de cliente. Si Martin hospeda a varios clientes, levanta una instancia por cliente.
- **Fase B**: varios espacios en una misma instancia, con organizaciones, invitaciones y RLS por `espacio_id`, cuando haga falta.

**El modelo lleva `espacio_id` en todas las tablas desde el primer día**, aunque en la fase A solo haya uno. Así pasar a la B no es una migración de datos. **Y el aislamiento ya lo impone PostgreSQL desde la fase A** (RLS con `FORCE` en todas las tablas y una política por `workspace_id`, como Aerset): la fase B solo añade más espacios, no seguridad nueva.

**Por qué**: Martin quiere publicarlo y poder hospedarlo (22 nov 2026). Una instancia por equipo es lo más simple y seguro para empezar. Dejar preparado el `espacio_id` evita la «migración seria» que el diseño anterior aceptaba.

**Lo que sigue fuera**: no hay cobros, planes ni Stripe en el código. Si Martin cobra por hospedar, se hace fuera de la app.

> **Actualizado por ADR-046 y ADR-048 (28 nov 2026)**: lo que aquí se descarta (planes, Stripe, cuotas, back office, multiempresa) sigue fuera de **la base**, pero se retoma en Lightwake Cloud, en el repo privado `lightwake-cloud`, siguiendo el patrón de Aerset.

**Coste aceptado**: hay roles y permisos desde el principio, una pantalla de colaboradores (E27) y tests de autorización.

### ADR-003: Monolito modular en Python (api, mcp, worker y web, más un dominio compartido)

**Qué**: la misma forma que un proyecto anterior del autor:

- `apps/api`: FastAPI con Granian. Es dueña de Alembic.
- `apps/mcp`: FastMCP.
- `apps/worker`: trabajos en segundo plano.
- `apps/web`: Astro con islas de React y shadcn.
- `packages/shared-domain` (se importa como `lightwake_domain`): entidades, servicios y repositorios.
- `apps/local`: el runner de escritorio para DaVinci y ffmpeg (ADR-011).

**Por qué**: la API y el MCP hablan protocolos distintos pero hacen **las mismas operaciones**. Esas operaciones viven una sola vez, como servicios en `packages/shared-domain`, y la API y el MCP son capas finas encima. Así un botón de la web y una herramienta del MCP no pueden divergir.

**Alternativa considerada**: montar el MCP como app ASGI dentro de la API. Se descarta por la misma razón que en el proyecto anterior: ciclos de vida y escalado distintos.

**Coste aceptado**: cuatro despliegues en vez de uno, con una imagen base compartida.

### ADR-004: Solo PostgreSQL 18, también como cola de trabajos

**Qué**: una base de datos para el dominio, las sesiones, la caché (sol y mareas) y la cola de trabajos. La cola es una tabla `trabajos` con `FOR UPDATE SKIP LOCKED`. No hay Redis ni broker.

**Por qué**: una instancia por equipo genera poca carga, es una pieza menos que operar y es más fácil de autohospedar: un `docker compose up` sin un Redis aparte.

**Alternativa considerada**: Redis con arq o Celery. Se descarta porque la única razón sería la costumbre.

**Coste aceptado**: el worker sondea la tabla cada pocos segundos, con `LISTEN/NOTIFY` para despertar antes.

### ADR-005: Better Auth con SSO y varios proveedores

**Qué**: Better Auth en Astro con sesiones en PostgreSQL, y la API valida el token de sesión con una consulta SQL. **El esquema de Better Auth lo crea Alembic** (migración 0001), como en Aerset; Better Auth solo lee y escribe. Los proveedores son **configurables por instancia**:

- Google y GitHub.
- **SSO empresarial** por OIDC genérico (Keycloak, Authentik, Okta, Azure AD/Entra) y SAML, con el plugin de SSO de Better Auth *(comprobar en sus docs el soporte exacto de SAML al implementar)*.
- Enlace mágico por correo, opcional, si la instancia tiene SMTP.

Cómo se entra:

- El **primer usuario** que entra es el propietario.
- Después se entra **por invitación** o por **dominio permitido** (por ejemplo `@outline.global`). El registro abierto está apagado por defecto.
- La instancia de Martin sigue con su lista de permitidos.
- En local, `DEV_AUTH_BYPASS=true`, que nunca se enciende fuera de local.

**Por qué**: un servicio expuesto a internet y autohospedado por otros tiene que encajar en el login de cada equipo.

### ADR-006: La IA entra primero por MCP

**Qué**: en la fase 1 la app no llama a ningún modelo. Claude, desde Claude Code o claude.ai, piensa, escribe y genera con sus propios conectores. En el corto de referencia, las viñetas se hicieron con Gemini (Nano Banana) dentro de un flujo de ElevenLabs, igual que la voz, la música y los efectos. Después registra el resultado en la app por MCP. Los botones de generar dentro de la app llegan en la fase 4 (§8.2).

**Por qué**: es como se trabajó en los dos cortos, y funciona. Además el modelo de datos se valida con uso real antes de construir interfaz y adaptadores de proveedores.

**Coste aceptado**: en la fase 1 la app no puede regenerar una viñeta sola. Claude lo hace.

**MCP por usuario**: cada usuario conecta su Claude con su propio token OAuth, y las herramientas respetan su rol.

**Reglas del MCP**, aprendidas en el proyecto anterior (`docs/adr/ADR-002` de aquel repositorio):

- HTTP sin estado (`stateless_http`) desde el principio, para que un despliegue no cuelgue al cliente.
- Servido como ASGI con Granian, no con `mcp.run()`.
- Doble autenticación: OAuth para las sesiones interactivas y una clave de API para agentes.

### ADR-007: El plano es la unidad común de vídeo y foto

**Qué**: un `Proyecto` tiene `tipo` VIDEO o FOTO. Los dos usan partes, planos, localizaciones, permisos, realidad, viñetas, sol y guía de rodaje. **Solo el vídeo** usa tiempos en pantalla, voz, música, cues de sonido y animatic. En foto, un plano es una foto de la lista (shot list) y lleva campos propios opcionales: orientación, cuántas tomas y objetivo de entrega.

**Por qué**: Martin lo decidió así, y el 80 % de la preparación es igual en los dos.

**Coste aceptado**: hay columnas que en foto quedan vacías (`inicio_s` y `fin_s`). Es mejor eso que dos modelos.

### ADR-008: Un modelo y dos vistas; el lienzo no es fuente de verdad

**Qué**: el lienzo es **una capa de disposición** (tablas `lienzos`, `nodos_lienzo` y `aristas_lienzo`). Un nodo **referencia** una fila del dominio (plano, localización, bloque de voz, parte) o es libre: nota, imagen suelta, enlace o grupo. Mover un nodo no cambia el plano. Editar un plano desde el lienzo llama al mismo servicio que la cadena guiada o el MCP. Una nota libre puede **promoverse** a plano.

**Por qué**: así la cadena guiada, el lienzo, el MCP y las exportaciones leen lo mismo, y Claude puede colocar cosas en el lienzo sin romper nada. Además el modelo sirve a las dos vistas desde la fase 1, aunque el lienzo llegue en la fase 2.

**Alternativa considerada**: guardar el documento del lienzo como fuente de verdad, como hacen tldraw o Excalidraw. Se descarta: el plano acabaría existiendo dos veces.

**Coste aceptado**: hay que sincronizar en la interfaz. Si se borra una fila, sus nodos se borran en cascada. Si se borra un nodo, la fila no se toca.

### ADR-009: Lienzo con React Flow (xyflow)

**Qué**: `@xyflow/react`, licencia MIT, como isla de React. El razonamiento completo está en el §7.

**Por qué, en una línea**: el lienzo de esta app son **tarjetas tipadas atadas a filas del dominio** que Claude coloca por MCP, no dibujo a mano alzada. React Flow está hecho para exactamente eso, y su licencia no tiene condiciones.

### ADR-010: Dónde viven los medios

**Qué** (propuesta, pendiente de Martin): hay dos clases de medios.

- **Ligeros y propios del proyecto**: viñetas, tomas de voz, música, efectos, fotos de scouting, LUT y la guía exportada. Van a **Google Cloud Storage** (decisión del dueño el 22 nov 2026: nada de S3), o una carpeta local para quien autohospede en un solo servidor. Cada uno se guarda con su `sha256` y la app es su dueña.
- **Pesados y de cámara**: RAW, proxies, ProRes del animatic y stock de Envato. **Se quedan en el SSD.** La app solo guarda su ruta como `RUTA_LOCAL` y nunca los sube.

**Por qué**: los medios de cámara pesan cientos de GB y el flujo de montaje vive en el Mac (Fototeca, DaVinci y el SSD). Las viñetas y las voces, en cambio, tienen que verse desde la web y desde la guía en el móvil.

**Coste aceptado**: un asset `RUTA_LOCAL` solo existe con el SSD montado, y la app lo marca como «no disponible» cuando el runner no lo ve. Está en las preguntas abiertas.

### ADR-011: DaVinci y ffmpeg solo desde un runner local

**Qué**: el scripting API de Resolve y el ffmpeg sobre medios del SSD **solo funcionan en el Mac**. La app no toca Resolve. Genera un **paquete de exportación**: un manifiesto JSON con planos, tiempos, pistas, cues, segmentos de música, marcadores y referencias a assets. El runner `apps/local` (CLI `lightwake-local`, nombre provisional) lo descarga y ejecuta en el Mac: render de clips, cama de música, nivelado, montaje del timeline y mezcla de referencia.

**Por qué**: es la única forma honesta de hacerlo, y además separa los datos (la app) de la ejecución (el Mac).

**Alternativa considerada**: un worker que monte el timeline. Es imposible: Resolve no corre en el clúster. Generar un `.py` por proyecto para pegarlo a mano se descarta porque vuelve al problema de los scripts copiados.

**Coste aceptado**: hay un componente más que versionar e instalar en el Mac (con `uv tool install`).

### ADR-012: La guía de rodaje es un HTML autocontenido

**Qué**: el worker genera un único `.html` con los datos en JSON, las imágenes en base64 y la mezcla del animatic aparte o incrustada (pregunta abierta: tamaño). El progreso («rodado») se guarda en `localStorage`. No necesita backend ni cobertura para funcionar. Para eso las **tipografías van incrustadas** (WOFF2 en base64) o se usan las del sistema. La guía del corto de referencia las cargaba de Google Fonts, y sin cobertura cambiaban. Sin conexión lo único que deja de funcionar son los enlaces a Google Maps; las coordenadas se ven siempre como texto.

**Por qué**: en un muelle o un acantilado no hay cobertura, y la guía hecha a mano para el corto de referencia funcionó así. Se puede pasar por AirDrop y abrir sin iniciar sesión.

**Coste aceptado**: el progreso vive en el móvil. Para devolverlo a la app, la guía exporta un código o JSON que la app importa (fase 5). Sincronizar en vivo queda fuera.

### ADR-013: Nada de pago sin presupuesto y sin un sí

**Qué**: toda generación de pago (imagen, voz, música o efectos) pasa por estos estados: `PRESUPUESTADA → APROBADA → EN_CURSO → COMPLETADA/FALLIDA`. Martin aprueba de forma explícita. La app guarda el coste estimado y el real. Ningún trabajo se lanza solo, ni por un horario ni por una cascada.

En la fase 1 la regla la cumple Claude: hace `estimate_only` en ElevenLabs, pide el OK y luego registra la generación con su coste por MCP. En la fase 4 la cumple la propia app.

**Por qué**: es la norma de Martin con ElevenLabs y con Gemini, y no le gustan las sorpresas de precio. El coste real ha salido por debajo del estimado (35 s de música costaron 531 créditos), pero eso no cambia la norma.

### ADR-014: Ids estables y código derivado

**Qué**: el `id` de un plano en el corto de referencia es `"1.1"`, que mezcla parte y orden. Aquí cada fila tiene un `UUID` estable, y el **código** visible (`1.1`, `V4`) se calcula a partir de la parte y el orden. Reordenar renumera los códigos sin romper vínculos (lienzo, viñetas, cues). Los ficheros exportados usan el código (`storyboard/1.1.png`), como hasta ahora.

### ADR-015: Versiones e instantáneas

**Qué**: En el corto de referencia hubo `planos.antes-realidad.json`, `planos.antes-tren.json` y `storyboard/antes-*`. Aquí:

- Las **viñetas tienen versiones**: muchas por plano y una activa. Las antiguas se conservan.
- Las **tomas de voz también**: varias voces por bloque (en el corto de referencia, dos voces) y una activa.
- Hay **instantáneas de proyecto**: el JSON completo con etiqueta, creado a mano o por MCP antes de un cambio grande («antes de la realidad»). Restaurar una instantánea crea una nueva, no machaca.

### ADR-016: Tiempo en segundos y fotogramas solo al exportar

**Qué**: en el dominio, los tiempos son segundos (`NUMERIC(9,3)`). Los fotogramas solo aparecen en el paquete para Resolve, con los `fps` del proyecto (25 por defecto). Las horas de rodaje son `timestamptz`, y cada localización tiene su zona horaria IANA, que en España es `Europe/Madrid`.

**Por qué**: el script del sol suma una hora fija («CET, UTC+1»), y eso falla en horario de verano. Con `zoneinfo` no pasa.

### ADR-017: Python 3.15 y el mismo stack

**Qué**: Python 3.15 (decidido el 22 nov 2026), FastAPI, Granian, SQLAlchemy 2 con asyncpg, Alembic, Pydantic v2, FastMCP, structlog y uv con workspaces. En la web, Astro con React, shadcn, Tailwind 4, Better Auth y TanStack Query. Las versiones exactas se fijan al crear el esqueleto. Como referencia, un proyecto anterior del autor usa hoy `fastapi>=0.138`, `granian>=2.7.7`, `sqlalchemy>=2.1.0b2`, `alembic>=1.18.4`, `fastmcp>=3.4.2`, `astro ^7.4`, `react ^19.3`, `better-auth ^1.7` y `tailwindcss ^4.3`.

**Decidido**: 3.15, como el proyecto anterior.

### ADR-018: Primero el diseño en Pen, después el código

**Qué**: antes de escribir una línea de código de la app, **cada pantalla se diseña entera en un fichero `.pen`** (la herramienta Pencil, a través del MCP `pencil`). El fichero es un único fichero, `design/lightwake.pen`, con todas las pantallas (nunca un `.pen` aparte por pantalla o por funcionalidad; está fuera de git porque lleva material del corto de referencia, así que se edita en el checkout principal, no en un worktree). Hay copias de seguridad fuera del repositorio. Martin lo aprueba pantalla a pantalla. Hasta que el diseño esté aprobado no se escribe código: ni la API, ni el MCP, ni la web. La implementación sigue lo aprobado. Si al implementar algo no encaja, se cambia primero el diseño y después el código.

**Por qué**: es como quiere trabajar Martin («primero va pen, diseño y luego implementación»). Además el diseño completo pone a prueba el modelo de datos: cada campo que una pantalla enseña tiene que existir en el §2, y cada campo del §2 tiene que verse en algún sitio.

**Cómo**:

- Hay un marco por pantalla. Escritorio a 1440 px, móvil a 390 px donde aplique, y los estados vacío, con datos, cargando y error donde cambian algo.
- Los tokens salen de `DESIGN.md`, que se escribe a la vez.
- Los datos de ejemplo son **inventados** (`fixtures/example`). Nunca material personal.
- Como referencia de estilo de trabajo hay diseños `.pen` de otros proyectos del autor. Se abren **solo con las herramientas del MCP `pencil`**, nunca leyendo el fichero, porque está cifrado.
- El inventario está en el §6.0.

**Coste aceptado**: el código empieza más tarde, a cambio de no rehacer pantallas.

### ADR-019: El lienzo es la superficie principal, y la IA trabaja dentro de él por propuestas

**Qué**: el lienzo deja de ser una vista más. Es donde Martin trabaja, y la IA (Claude por la API, con las herramientas del MCP) actúa dentro de él. Lo que la IA crea o cambia llega como **propuesta** (`PropuestaIA`) y solo se aplica al aceptarla (§6.3.2).

**Por qué**: es lo que más le interesa a Martin y lo que hace especial a la referencia. Las propuestas mantienen dos reglas de la casa: nada se escribe sin un sí, y la realidad no se inventa.

**Alternativa considerada**: que la IA escriba directamente y se deshaga si no gusta. Se descarta porque mezcla lo comprobado con lo propuesto y porque las generaciones cuestan dinero.

**Coste aceptado**: hace falta una tabla de propuestas y una forma de pintar nodos fantasma. El asistente con contexto pasa de la fase 4 a la fase 2, solo para texto y estructura; los botones de pago siguen en la fase 4.

### ADR-020: Open source con AGPL-3.0

**Qué**: el repositorio será público con licencia **AGPL-3.0**. Lleva `LICENSE`, `CONTRIBUTING.md`, `SECURITY.md`, `CODE_OF_CONDUCT.md`, cabeceras SPDX en el código, plantillas de issues y una política de versiones (SemVer, con cambios de esquema anunciados).

**Por qué**: cualquiera puede usarlo y autohospedarlo, pero quien lo ofrezca como servicio tiene que publicar sus cambios. Es el modelo de Plausible, Cal.com o Immich.

**Reglas que trae**:

- Nada de secretos, rutas personales ni datos privados en el repositorio.
- Ninguna dependencia con licencia incompatible con la AGPL. Se revisa con el techo de dependencias (Aerset ADR-022). tldraw queda doblemente fuera.
- Telemetría: ninguna por defecto.
- Los proveedores de IA son adaptadores enchufables: no hay un único proveedor obligatorio.
- **El repositorio se publica cuando haya nombre, marca comprobada y fase 1 estable.** Hasta entonces sigue local.

**Coste aceptado**: hay que cuidar la documentación pública, en inglés, y revisar cada dependencia.

### ADR-021: Multilingüe desde el primer día

**Qué**:

- **La interfaz**, todos los textos, va por catálogos, con español e inglés desde la fase 1. El idioma se elige por usuario y, si no, sale del navegador.
- **Los enumerados del dominio** (estados de realidad, tipos de plano, criterios) tienen traducción, no texto fijo.
- **La guía de rodaje** se exporta en el idioma del proyecto.
- **La IA** contesta en el idioma del usuario.
- **Las fechas, horas y números** van con el formato del idioma: «0,21 $» frente a «$0.21».

**Herramientas**: se elige al implementar, entre la i18n de Astro con Paraglide y i18next para las islas React. Lo que no se negocia es que no hay ni una cadena de interfaz escrita a mano en un componente.

**Por qué**: es open source y se hospedará para otros. Añadir el i18n después obliga a tocar cada pantalla.

### ADR-022: Modo claro y oscuro desde el primer día

**Qué**: los dos temas tienen sus tokens (DESIGN.md §2). Se puede elegir oscuro, claro o «como el sistema», por usuario. El oscuro es el de por defecto. Las pantallas se diseñan en oscuro y se comprueban en claro: el `.pen` lleva E8 en claro como prueba. Los colores fijos (sol, pistas) no cambian.

### ADR-023: Pensada para exponerse a internet y autohospedarse

**Qué**:

- **Autohospedaje en una línea**: `docker compose up` con postgres, api, mcp, worker, web y almacenamiento (GCS o carpeta), con un `.env` documentado. Imágenes publicadas en un registro público.
- **Producción en Kubernetes**: los manifiestos de Kustomize del proyecto anterior para la instancia de Martin. Un chart de Helm para la comunidad, si se pide, en `deploy/helm` y mantenido aparte de la regla de Kustomize de la casa.
- **Seguridad de servicio público**:
  - Cabeceras y CSP, con las islas montadas por nosotros (Aerset ADR-025 y ADR-040).
  - Límites de peticiones en el login, en el MCP y en las llamadas a la IA.
  - Registro de auditoría: quién cambió qué y qué propuestas aceptó.
  - Copias de seguridad documentadas, de PostgreSQL y de los objetos.
  - Comprobación de salud y métricas en `/metrics`.
- **El runner local** (DaVinci y ffmpeg) se conecta a cualquier instancia con su token, no solo a la de Martin.

### ADR-024: Claves de IA por espacio, y presupuesto por espacio

**Qué**: cada espacio pone **sus claves** de proveedor (Anthropic para el asistente, Gemini o ElevenLabs para imagen, voz y sonido), cifradas en la base de datos con una clave de la instancia. El tope de gasto y las aprobaciones (ADR-013) van por espacio, y por usuario si el propietario lo quiere.

**Por qué**: en un servicio autohospedado, el gasto es de quien lo usa, no de quien lo instala.

---

## 2. Modelo de dominio

Los esquemas de Pydantic v2 viven en `packages/shared-domain/src/lightwake_domain/schemas.py`. El ORM de SQLAlchemy está en `persistence/`. Las tablas van en snake_case y en plural, con `created_at` y `updated_at`. Todo cuelga del proyecto, y el `ON DELETE CASCADE` desde el proyecto es correcto porque es un solo usuario y el proyecto es la unidad de borrado.

### ADR-025: El asistente es ciudadano de primera (aceptado)

Patrón de Hovercue (su ADR-069 y ADR-070), adaptado al rodaje. Hay un especialista por etapa (Guionista, Director, Localizador, Director de arte, Montador de sonido y Ayudante de dirección), y cada uno es un perfil sobre el mismo agente. Se ve igual en todas las pantallas: insignia, avisos anclados y panel bajo demanda con la tecla `A`. Las cifras salen de funciones deterministas, el filtro de salida impide los veredictos («puedes rodar» o «permiso concedido») y los cambios llegan como tarjetas que se aceptan una a una. El progreso va en vivo por NDJSON, y hay tope diario por especialista. Detalle en `docs/adr/ADR-025-…`.

### 2.1 Mapa de entidades

```
Proyecto ─┬─ Documento* (visión, biblia visual, guion, mapa de ritmo, fuentes, notas)
          ├─ Parte* ── Plano* ─┬─ Viñeta* (versiones) ── Asset
          │                    ├─ PlanoLocalizacion* ── Localizacion ── FotoScouting* ── Asset
          │                    ├─ PlanoPermiso* ── Permiso
          │                    └─ UsoStock* ── Asset (clip y LUT)            [vídeo]
          ├─ BloqueVoz* ── TomaVoz* ── Asset                                [vídeo]
          ├─ CueSonido* ── Asset                                            [vídeo]
          ├─ PiezaMusical* ── SegmentoMusica*                               [vídeo]
          ├─ TramoMezcla* · Marcador* · AjustesMezcla                       [vídeo]
          ├─ ItemLista* (antes de salir, sonidos extra, permisos generales)
          ├─ Generacion* ── Asset*
          ├─ Lienzo* ── NodoLienzo* · AristaLienzo*
          ├─ Instantanea*
          └─ Exportacion* ── Asset
Localizacion y Permiso pertenecen al proyecto. Una localización puede copiarse de otro proyecto.

Espacio ─┬─ Pieza* (equipo) ─┬─ Mantenimiento*                         [ADR-031]
         │                   └─ PlanoEquipo* ── Plano
         ├─ Kit* ── KitPieza* ── Pieza
         └─ Papel* (registro de operador, certificados, seguros) ── Pieza?
El equipo es del espacio, no del proyecto: la misma cámara sirve para todos.
```

#### 2.1.1 Catálogo de equipo (ADR-031)

- **Pieza**: cámara, objetivo, dron, batería, tarjeta, micrófono, grabadora, trípode, gimbal, luz, filtro o accesorio. Lleva:
  - Nombre, marca, modelo, número de serie, estado, fecha de compra, notas y foto (con derivadas, ADR-028).
  - Ficha técnica (`specs`): focal, apertura, montura, rosca de filtro, capacidad…
  - En columnas, lo que miran las reglas: clase EASA y peso del dron, registro de aeronave, ciclos de batería y su límite, firmware y fecha en que se comprobó, y próxima revisión.
- **Kit**: una maleta reutilizable. Al asignarse a un plano añade sus piezas; el plano no guarda el kit.
- **PlanoEquipo**: con qué piezas se rueda el plano, en orden. La ficha del plano enseña la focal y la apertura del objetivo.
- **Mantenimiento**: el historial de la pieza. El firmware y las revisiones mueven la pieza.
- **Papel**: registro de operador, certificado A1/A3 o A2, y seguro, con su caducidad. Puede cubrir toda la operación o una sola pieza.
- **Calculado al leer, nunca guardado**:
  - El régimen del dron (A1, A2 o A3), que sale de la clase y el peso, como en Aerset.
  - Los avisos de mantenimiento.
  - La lista «Antes de salir», que sale del equipo de los planos del día.
  - Los conflictos de equipo y de papeles en el plan del día.
- **Alta rápida**: desde el catálogo semilla de modelos (DJI, Sony, Canon, Rode y Zoom, con specs públicas y su fuente) o pegando una lista con vista previa.
- **ModeloEquipo** (`gear_models`, ADR-031 §6 bis): el catálogo de modelos de la instancia.
  - Cada ficha es propuesta, aceptada o rechazada, y cada campo lleva su valor, su fuente, si la fuente es oficial y la confianza.
  - Nace de una búsqueda con IA (una `Generacion` de tipo `gear_specs`, con presupuesto, aprobación y tope) o de una propuesta por MCP.
  - Martin la revisa campo a campo. Peso, MTOM y clase en rojo si no tienen fuente oficial.
  - Una ficha aceptada se reutiliza sin gastar y guarda el firmware vigente con su fecha.

### 2.2 Entidades

```python
class Espacio:  # ADR-002: uno por instancia en la fase A
    id: UUID
    nombre: str
    idioma_defecto: str = "es"
    ajustes: dict  # proveedores de login, dominios permitidos, tope de gasto


class Usuario:  # gestionado por Better Auth, más lo propio
    id: UUID
    correo: str
    nombre: str
    idioma: str | None  # ADR-021
    tema: Tema  # OSCURO, CLARO, SISTEMA (ADR-022)


class Miembro:
    espacio_id: UUID
    usuario_id: UUID
    rol: Rol  # PROPIETARIO, EDITOR, LECTOR, CLIENTE (solo ve lo compartido con él)


class Invitacion:
    espacio_id: UUID
    correo: str
    rol: Rol
    caduca: datetime


# Todas las tablas del dominio llevan espacio_id (ADR-002). Se omite abajo para no repetir.


class Proyecto:
    id: UUID
    titulo: str  # «Título del proyecto»
    subtitulo: str | None  # «corto de referencia»
    slug: str
    tipo: TipoProyecto  # VIDEO, FOTO
    privacidad: Privacidad  # PUBLICO, PRIVADO. Un PRIVADO nunca sale como ejemplo, demo ni fixture
    duracion_objetivo_s: Decimal | None  # 360 en el corto de referencia (solo vídeo)
    fin_contenido_s: (
        Decimal | None
    )  # 345 en el corto de referencia: aquí acaban la música, la mezcla y el timeline;
    # de 345 a 360 va el título (Marcador TITULO)
    fps: int = 25
    resolucion: str = "3840x2160"
    estilo_vinetas: str  # prompt base común a todas las viñetas (`estilo_vinetas` de planos.json)
    angulo: (
        str | None
    )  # tema central que guía las decisiones (§0, el método): «el tiempo lento frente al rápido»
    contrastes: list[str]  # pares buscados a propósito: «silencio / ruido», «natural / mecánico»
    idioma: str = "es"  # el de la guía exportada y el de la IA en este proyecto
    zona_horaria: str = "Europe/Madrid"
    fecha_rodaje_desde: date | None
    fecha_rodaje_hasta: date | None
    estado: EstadoProyecto  # IDEA, PREPARACION, RODAJE, MONTAJE, TERMINADO, ARCHIVADO
    etapa_actual: Etapa  # etapa de la cadena guiada (§6.2)
    nota: str | None  # `nota` de planos.json
    ruta_local: str | None  # carpeta del proyecto en el SSD (Projects Active/<nombre>)
    proyecto_resolve: str | None  # «Título del proyecto - Resolve»


class Brief:  # uno por proyecto (`project_briefs`, migración 0047); lo vacío es «por escribir» (§6.5)
    id: UUID
    proyecto_id: UUID  # único
    cliente: str | None  # sin cliente: `encargo_propio` (self_initiated)
    producto: str
    tipo_de_pieza: str
    fecha_entrega: date | None
    fecha_lanzamiento: date | None
    presupuesto: tuple[Decimal, str] | None  # importe y moneda (opcional)
    objetivo: str
    puntos_clave: list[str]
    publico: str
    tono: str
    referencias: list[UUID]  # ids de la biblioteca; una referencia borrada desaparece al leer
    restricciones: dict  # {duracion_max_s, formatos, obligatorios}
    entregables: list[dict]  # {nombre, formato, duracion_s, orientacion}
    texto_original: str | None  # lo pegado, tal como llegó


class Documento:  # las etapas escritas de la cadena guiada
    id: UUID
    proyecto_id: UUID
    tipo: TipoDocumento  # VISION, BIBLIA_VISUAL, TEXTOS_CANDIDATOS, GUION_VOZ, MAPA_RITMO, FUENTE, NOTA
    titulo: str
    cuerpo_md: str
    fuente: (
        dict | None
    )  # para FUENTE: autor, obra, edición, URL o archivo, licencia («dominio público»)
    orden: int


class Parte:
    id: UUID
    proyecto_id: UUID
    orden: int  # → código «1», «2»…
    nombre: str  # «Llegar»
    subtitulo: str | None  # «El tren entra por el agua»
    inicio_s: Decimal | None  # `t` de la parte (solo vídeo)


class Plano:
    id: UUID
    proyecto_id: UUID
    parte_id: UUID
    orden: int  # dentro de la parte → código «1.1» (ADR-014)
    inicio_s: Decimal | None  # `t[0]` (solo vídeo)
    fin_s: Decimal | None  # `t[1]`
    grupo: str | None  # `lugar`: «Tren», «Puerto», «Dron». Es el filtro «Dónde estás» de la guía
    que: str  # qué se ve
    texto: str | None  # la cita o la palabra que el plano contesta
    se_dice: bool  # si `texto` suena en la voz o solo inspira
    bloque_voz_id: UUID | None  # `voz`: «V1»
    sitio: str  # el detalle del sitio en prosa, con plan A y plan B
    camara: str  # «Z50II · Tamron 100-400 a 400 mm, trípode» (texto libre en la fase 1)
    altura: str  # «a ras de agua, desde la orilla de enfrente»
    luz: str  # «primera luz, antes del sol»
    sonido: str  # qué grabar en el sitio
    cuando: str  # condición en prosa: «amanecer despejado, en pleamar…»
    ventana: VentanaRodaje | None  # la misma condición, estructurada para calcularla (§4)
    realidad: Realidad  # estado y nota
    porque: str | None  # la intención: por qué dura y suena así
    prompt_vineta: str  # `prompt`: lo propio del plano, sin el estilo común
    estado_rodaje: EstadoRodaje  # PENDIENTE, RODADO, DESCARTADO
    esencial: bool = False  # de la lista esqueleto: sin él, el corazón de la película no existe
    personas: list[UUID]  # Persona que aparece
    # vocabularios heredados de Aerset (storyboard.py), opcionales
    tamano_plano: TamanoPlano | None  # GENERAL, CONJUNTO, MEDIO, PRIMER_PLANO, DETALLE…
    movimiento: Movimiento | None  # FIJO, PANEO, TRAVELLING, ORBITA, CENITAL…
    desde: FuentePlano | None  # MANO, TRIPODE, DRON, COCHE, CAMARA_DE_ACCION
    # solo foto (todo opcional)
    orientacion: Orientacion | None  # HORIZONTAL, VERTICAL, CUADRADA
    tomas_objetivo: int | None
    destino_entrega: (
        DestinoEntrega | None
    )  # WEB, IMPRESION, INSTAGRAM_FEED, INSTAGRAM_STORY… (migración 0039)
    entrega: str | None  # tamaño o formato opcional: «4:5», «30×40»


class Realidad:  # valor embebido en Plano
    estado: EstadoRealidad  # SEGURO, CON_PERMISO, POR_COMPROBAR, CAMBIADO
    nota: str | None  # «Sitio público. La C2F pasa por el puente, de 5:30 a 21:15.»
    comprobado_en: date | None


class VentanaRodaje:  # opcional: lo que el motor de sol y mareas sabe evaluar
    luz: list[CondicionLuz]  # ANTES_DEL_SOL, HORA_AZUL_MANANA, HORA_DORADA_MANANA, DIA,
    # HORA_DORADA_TARDE, HORA_AZUL_TARDE, NOCHE, CUALQUIERA
    marea: CondicionMarea | None  # PLEAMAR, BAJAMAR, SUBIENDO, BAJANDO (± minutos)
    sol_a_la_espalda: bool | None  # con `rumbo_camara_grados`: el sol detrás de la cámara
    rumbo_camara_grados: int | None
    fechas: list[date] | None  # días candidatos
    dias_semana: list[int] | None  # «día de mercado», «jornada de trabajo de la lonja»
    nota: str | None


class Localizacion:
    id: UUID
    proyecto_id: UUID
    nombre: str  # «Dársena del puerto, barrio del puerto»
    consulta_mapa: str | None  # `mapa` original: la búsqueda de Google Maps
    lat: Decimal | None  # NUMERIC(9,6). Sin coordenadas no hay sol ni marea exactos
    lon: Decimal | None
    zona_horaria: str  # IANA
    publica: bool  # sitio público o privado
    acceso: str | None
    estacion_mareas: str | None  # referencia a la estación o puerto de la fuente de mareas (§4.2)
    notas: str | None


class PlanoLocalizacion:
    plano_id: UUID
    localizacion_id: UUID
    rol: RolLocalizacion  # PRINCIPAL, ALTERNATIVA (plan B)
    orden: int


class Persona:  # personajes, contactos y guías (§0, el método)
    id: UUID
    proyecto_id: UUID | None  # None si es un contacto del espacio, como un guía local reutilizable
    nombre: str
    papel: PapelPersona  # PERSONAJE, CONTACTO, GUIA, EQUIPO, CLIENTE
    planificada: bool  # planificada antes o encontrada en el rodaje
    contacto: str | None
    autorizacion_imagen: EstadoPermiso
    notas: str | None


class Referencia:  # biblioteca de referencias del espacio, compartida entre proyectos
    id: UUID
    asset_id: UUID  # captura o fotograma
    fuente: str | None  # obra, autor o enlace
    etiquetas: list[str]  # PLANO, TRANSICION, PALETA, LUZ, SONIDO, más libres
    nota: str | None
    # se unen a planos o partes con aristas REFERENCIA del lienzo; no se publican


class Permiso:
    id: UUID
    proyecto_id: UUID
    entidad: str  # «Autoridad Portuaria», «Cofradía», «Astillero», «ENAIRE (dron)»
    alcance: str  # «muelles del puerto y lonja»
    tipo: TipoPermiso  # LUGAR, DRON, DERECHOS_IMAGEN, OTRO
    contacto: str | None  # «942 209 100»
    estado: EstadoPermiso  # SIN_PEDIR, PEDIDO, CONCEDIDO, DENEGADO, NO_HACE_FALTA
    fecha: date | None
    notas: str | None


class PlanoPermiso:
    plano_id: UUID
    permiso_id: UUID


class Asset:  # cualquier fichero
    id: UUID
    proyecto_id: UUID
    tipo: TipoAsset  # VINETA, VOZ, MUSICA, SFX, FOTO_SCOUTING, STOCK, LUT, REFERENCIA,
    # MEZCLA, GUIA, PAQUETE_RESOLVE
    almacenamiento: Almacenamiento  # OBJETO (bucket) o RUTA_LOCAL (SSD, ADR-010)
    clave: str  # clave en el bucket o ruta absoluta en el SSD
    sha256: str | None
    mime: str
    bytes: int | None
    ancho: int | None
    alto: int | None
    duracion_s: Decimal | None
    lufs: Decimal | None  # medido al registrar el audio (caché del nivelado)
    exif: dict | None  # fotos de scouting: GPS, fecha, rumbo, focal
    origen: OrigenAsset  # GENERADO, SUBIDO, LOCAL
    generacion_id: UUID | None
    licencia: str | None  # stock: proveedor y número de licencia


class Vineta:
    id: UUID
    plano_id: UUID
    version: int
    asset_id: UUID
    prompt_plano: str  # copia de `Plano.prompt_vineta` al generar
    prompt_estilo: str  # copia de `Proyecto.estilo_vinetas` al generar
    activa: bool  # única activa por plano (índice parcial)
    generacion_id: UUID | None
    nota: str | None


class BloqueVoz:  # [vídeo] V1, V2…: un bloque cubre uno o varios planos
    id: UUID
    proyecto_id: UUID
    orden: int  # → código «V1»
    texto: str  # literal, con «[…]» en los cortes
    autor: str | None  # «Nombre del autor»
    nota: str | None  # «los marineros que rezaban antes de embarcar»
    adelanto_s: Decimal | None  # corte J: entra antes de su hueco (V4: 4 s, V9: 1 s)
    duck_db: Decimal | None  # bajada de música propia (V9: −16 dB). Si no, la del proyecto
    alternativa_de_id: UUID | None  # V6-B es una alternativa a V6


class TomaVoz:
    id: UUID
    bloque_id: UUID
    voz: str  # «Voz A», «Voz B»
    asset_id: UUID
    duracion_s: Decimal
    activa: bool
    generacion_id: UUID | None


class CueSonido:  # [vídeo] ambiente o efecto en la línea de tiempo
    id: UUID
    proyecto_id: UUID
    tipo: TipoCue  # EFECTO (A2), AMBIENTE (A3/A5), ROOM_TONE
    nombre: str  # «amb-vagon», «ola-golpe»
    asset_id: UUID | None  # el sonido provisional (Eleven). Vacío si aún no existe
    inicio_s: Decimal
    fin_s: Decimal
    lufs_objetivo: Decimal  # −36, −28…
    tope_subida_db: Decimal = 12  # para no destapar el soplido (TOPE)
    fundido_entrada_s: Decimal
    fundido_salida_s: Decimal
    plano_ancla_id: UUID | None  # para listarlo «por plano». El tiempo manda (§13)
    grabar_real: bool  # entra en «Sonidos que grabar»
    nota: str | None


class PiezaMusical:  # [vídeo]
    id: UUID
    proyecto_id: UUID
    nombre: str
    asset_id: UUID
    activa: bool


class SegmentoMusica:  # [vídeo] la tabla SEG de arreglo-musica.py
    id: UUID
    pieza_id: UUID
    origen_inicio_s: Decimal
    origen_fin_s: Decimal
    inicio_s: Decimal  # en la línea de tiempo
    ganancia_db: Decimal
    fundido_entrada_s: Decimal
    fundido_salida_s: Decimal
    nota: str | None  # «parte 1: intro íntima»


class AjustesMezcla:  # [vídeo] uno por proyecto (cama-musica.py)
    proyecto_id: UUID
    duck_db: Decimal = -11
    rampa_antes_s: Decimal = 2.5
    rampa_despues_s: Decimal = 3.0
    rampa_fuera_entrada_s: Decimal = 2.0
    rampa_fuera_salida_s: Decimal = 2.5
    limitador: Decimal = 0.89
    voz_lufs: Decimal | None  # nivel común de las tomas de voz (paso 2b)
    loudness_mezcla_lufs: Decimal = -16
    true_peak_db: Decimal = -1.5


class TramoMezcla:  # [vídeo] FUERA y `real` de la guía
    id: UUID
    proyecto_id: UUID
    tipo: TipoTramo  # SIN_MUSICA, SOLO_SONIDO_REAL, SILENCIO
    inicio_s: Decimal
    fin_s: Decimal
    nombre: str | None  # «Nombre del documento»


class Marcador:  # [vídeo] marcadores de Resolve y «momentos» de la guía
    id: UUID
    proyecto_id: UUID
    tiempo_s: Decimal
    tipo: TipoMarcador  # PARTE, MOMENTO, TITULO, NOTA
    color: str  # color de Resolve: Blue, Yellow, Red, Purple…
    nombre: str
    nota: str | None
    destacado: bool  # sale en «Cómo respira» de la guía con `texto_largo`
    texto_largo: str | None


class UsoStock:  # [vídeo] colocar-stock.py e igualar-stock.py
    id: UUID
    plano_id: UUID
    asset_id: UUID  # el clip (RUTA_LOCAL)
    inicio_en_clip_s: Decimal
    inicio_s: Decimal
    fin_s: Decimal
    lut_asset_id: UUID | None  # LUT que iguala el clip a su viñeta. Si no, el LUT general
    fotograma_guia_asset_id: UUID | None  # img-stock/<código>.jpg para la guía


class ItemLista:  # «Antes de salir» y extras de «Sonidos que grabar» y «Permisos»
    id: UUID
    proyecto_id: UUID | None  # None = plantilla global (la lista de antes de salir de siempre)
    lista: TipoLista  # ANTES_DE_SALIR, SONIDOS, PERMISOS
    texto: str
    orden: int


class Generacion:  # sustituye a generaciones.json
    id: UUID
    proyecto_id: UUID
    proveedor: str  # «elevenlabs-flow», «gemini»…
    modelo: str | None  # «gemini-3.1-flash-image»
    tipo: TipoGeneracion  # IMAGEN, VOZ, MUSICA, SFX
    destino: dict  # {"plano": uuid} o {"bloque_voz": uuid} o {"cue": uuid}
    parametros: dict  # prompt final, tamaño, voz, duración…
    ids_externos: dict  # {"flow": "b73o…", "generation": "wzfK…"}
    coste_estimado: Decimal | None
    coste_real: Decimal | None
    unidad_coste: str  # «créditos», «USD»
    estado: EstadoGeneracion  # PRESUPUESTADA, APROBADA, EN_CURSO, COMPLETADA, FALLIDA, DESCARTADA
    aprobada_en: datetime | None
    error: str | None


class Lienzo:
    id: UUID
    proyecto_id: UUID
    nombre: str  # un proyecto puede tener varios: «Ideas», «Planos por sitio»
    viewport: dict  # x, y, zoom


class NodoLienzo:
    id: UUID
    lienzo_id: UUID
    tipo: TipoNodo  # dominio: PLANO, PARTE, LOCALIZACION, BLOQUE_VOZ, DOCUMENTO, PERMISO
    # libres: NOTA, IMAGEN, FICHERO, ENLACE, BOCETO, GRUPO
    # vistas vivas: VISTA (contenido.vista: STORYBOARD, MAPA,
    #   LINEA_TIEMPO, TABLERO_RODAJE, TABLA)
    ref_id: UUID | None  # fila del dominio. None en los libres y las vistas
    origen: OrigenNodo  # MANUAL, IA, MCP
    propuesta_id: UUID | None  # si viene de una propuesta aún sin aceptar, se pinta como fantasma
    x: float
    y: float
    ancho: float | None
    alto: float | None
    padre_id: UUID | None  # nodo GRUPO
    contenido: dict | None  # texto de la nota, URL, asset de la imagen
    estilo: dict | None


class AristaLienzo:
    id: UUID
    lienzo_id: UUID
    origen_id: UUID
    destino_id: UUID
    tipo: TipoArista  # LIBRE, SECUENCIA, INSPIRA, ALTERNATIVA, REFERENCIA
    etiqueta: str | None
    propuesta_id: UUID | None


class PropuestaIA:  # lo que la IA quiere hacer, sin aplicar (ADR-019)
    id: UUID
    proyecto_id: UUID
    lienzo_id: UUID | None
    pedido: str  # lo que escribió Martin en «Pide al lienzo»
    contexto: dict  # TABLERO, SELECCION (ids) o PARTE
    cambios: list[dict]  # operaciones de servicio: crear o actualizar filas y nodos, con su porqué
    criterios: list[str]  # criterios de director en que se apoya
    coste_estimado: Decimal | None  # si incluye generaciones de pago
    estado: EstadoPropuesta  # PENDIENTE, ACEPTADA, PARCIAL, DESCARTADA
    instantanea_id: UUID | None  # la instantánea creada al aceptar
    origen: str  # «lienzo», «mcp»


class Criterio:  # criterio de director (§6.3.4)
    id: UUID
    nombre: str  # «Respirar»
    explicacion: str
    regla: dict | None  # comprobación sobre el proyecto, por ejemplo voz <= 50 % de la duración
    activo: bool


class Instantanea:
    id: UUID
    proyecto_id: UUID
    etiqueta: str  # «antes de la realidad»
    datos: dict  # el proyecto entero en el formato de exportación (§9.3)
    creada_por: str  # «web», «mcp»


class Exportacion:
    id: UUID
    proyecto_id: UUID
    tipo: TipoExportacion  # GUIA_HTML, PAQUETE_RESOLVE, PLANOS_JSON
    parametros: dict
    asset_id: UUID | None
    estado: EstadoTrabajo
```

Todo lo **calculado** no se guarda como fuente de verdad: códigos, sol, colocación de la voz, «Sonidos que grabar» (el `sonido` de cada plano más los cues `grabar_real` más los extras) y la lista de permisos agregada. La posición del sol y las mareas se cachean (§4).

### 2.3 Del `planos.json` del corto de referencia al modelo

El importador `importar_planos_json` (por MCP y por CLI) tiene que cargar el corto de referencia **sin perder nada**. Ese es el criterio de aceptación de la fase 1.

| `planos.json` | Modelo |
|---|---|
| `proyecto` | `Proyecto.titulo` y `subtitulo` (separados por « · ») |
| `duracion` | `Proyecto.duracion_objetivo_s` |
| (en los scripts: `345`) | `Proyecto.fin_contenido_s`, el final de la música, la mezcla y el timeline. La tira de la guía dibuja el título de 345 a 360 |
| `nota` | `Proyecto.nota` |
| `estilo_vinetas` | `Proyecto.estilo_vinetas` |
| `partes[].n / nom / sub / t` | `Parte.orden / nombre / subtitulo / inicio_s` |
| `planos[].id` («1.1») | `Plano.parte` y `orden`. El código se recalcula y tiene que coincidir |
| `t` [a, b] | `inicio_s`, `fin_s` |
| `lugar` | `grupo` |
| `sitio` | `sitio` |
| `que`, `texto`, `se_dice`, `camara`, `altura`, `luz`, `sonido`, `cuando`, `porque` | mismos nombres |
| `voz` («V1») | `bloque_voz_id`. El bloque se crea si no existe, y su texto sale de `GUION-VOZ.md` |
| `permiso` («Astillero») | `Permiso` por `entidad` (deduplicado) más `PlanoPermiso` |
| `prompt` | `prompt_vineta` |
| `realidad.estado` | `seguro → SEGURO`, `permiso → CON_PERMISO`, `comprobar → POR_COMPROBAR`, `cambiado → CAMBIADO` |
| `realidad.nota` | `Realidad.nota` |
| `mapa` | `Localizacion.consulta_mapa`, sin coordenadas: quedan por resolver, por MCP o a mano |

**Ficheros que acompañan** (importación opcional por ruta):

- `storyboard/<id>.png` → `Vineta` v1 activa, y `storyboard/antes-*/` como versiones anteriores.
- `generaciones.json` → `Generacion` con sus `ids_externos`. Hay un segundo `generaciones.json` en `04_AUDIO/SFX/eleven/` (id → nombre del sonido) para los efectos.
- `animatic/voz-nivel/` → las tomas niveladas de la voz activa. Ninguno de los 13 scripts las produce: se hicieron a mano, y por eso el runner añade un paso de nivelado (§9.2).
- `04_AUDIO/VOZ/V*.mp3` y `voz-*/` → `TomaVoz`.
- Los `*.md` de `00_GUION` → `Documento`.
- Las constantes de los scripts (`SEG`, `DUCK`, `FUERA`, `REAL` y `AMB`, `USO` y los marcadores `M`) → `SegmentoMusica`, `AjustesMezcla`, `TramoMezcla`, `CueSonido`, `UsoStock` y `Marcador`. Para el corto de referencia se cargan con un fixture escrito a mano, porque no están en ningún JSON.
- Las listas de `construir-web.py` (`momentos`, `sonidos`, `permisos`, `antes`) → `Marcador` destacados e `ItemLista`.

Lo que sale del corto de referencia:

- 34 planos en 5 partes y 11 bloques de voz, más la alternativa V6-B.
- Realidad: 13 planos seguros, 12 con permiso, 6 por comprobar y 3 cambiados.
- 20 planos con permiso y 16 con voz.

### 2.4 Índices y restricciones destacados

```sql
-- una sola viñeta, toma o pieza activa
CREATE UNIQUE INDEX uq_vineta_activa ON vinetas(plano_id) WHERE activa;
CREATE UNIQUE INDEX uq_toma_activa   ON tomas_voz(bloque_id) WHERE activa;
-- orden único y diferible para poder reordenar en una transacción
ALTER TABLE planos ADD CONSTRAINT uq_plano_orden UNIQUE (parte_id, orden) DEFERRABLE INITIALLY DEFERRED;
ALTER TABLE partes ADD CONSTRAINT uq_parte_orden UNIQUE (proyecto_id, orden) DEFERRABLE INITIALLY DEFERRED;
-- en vídeo, fin > inicio
ALTER TABLE planos ADD CONSTRAINT ck_tiempos CHECK (inicio_s IS NULL OR fin_s > inicio_s);
-- cola de trabajos
CREATE INDEX idx_trabajos_pendientes ON trabajos(prioridad, created_at) WHERE estado = 'PENDIENTE';
-- caché de sol y mareas: UNLOGGED, se recalcula si se pierde
CREATE UNLOGGED TABLE cache_mareas (estacion text, fecha date, datos jsonb, expira timestamptz, PRIMARY KEY (estacion, fecha));
```

No hace falta PostGIS: dos `NUMERIC` bastan para unos cientos de sitios por espacio.

---

## 3. Arquitectura del sistema

### 3.1 Componentes

```
┌──────────────────────────────────────────────────────────────────────────┐
│ EXTERNO   Google OIDC   Fuente de mareas (§4.2)   Proveedores IA (fase 4) │
└──────┬───────────────────────┬───────────────────────────┬───────────────┘
       │                       │                           │
┌──────▼──────────┐   ┌────────▼──────────────────────────▼───────────────┐
│ apps/web        │   │ apps/worker (singleton, sin HTTP de negocio)       │
│ Astro + React   │   │  cola `trabajos` (SKIP LOCKED + LISTEN/NOTIFY):     │
│ shadcn          │   │   generar_guia · preparar_paquete_resolve          │
│ Better Auth     │   │   descargar_generacion · procesar_foto_scouting    │
│ React Flow      │   │   medir_audio (duración, LUFS) · refrescar_mareas  │
│ :3000           │   │   generar (fase 4, solo con aprobación)            │
└──────┬──────────┘   └────────┬───────────────────────────────────────────┘
       │ cookie                │ servicios de packages/shared-domain
┌──────▼──────────┐   ┌────────▼───────────┐   ┌───────────────────────────┐
│ apps/api        │   │ PostgreSQL 18      │   │ apps/mcp                  │
│ FastAPI+Granian │◄─►│ dominio + sesiones │◄─►│ FastMCP, HTTP sin estado  │
│ dueña de Alembic│   │ + cola + cachés    │   │ ASGI con Granian · :8001  │
│ :8000           │   └────────────────────┘   └────────────▲──────────────┘
└──────┬──────────┘                                         │ OAuth / API key
       │ API (descarga paquetes, sube resultados)           │
┌──────▼───────────────────────────────┐        ┌───────────┴──────────────┐
│ apps/local (en el Mac de Martin)     │        │ Claude (Code o claude.ai)│
│ CLI lightwake-local: ffmpeg + scripting│        │ + conectores propios      │
│ de Resolve + SSD. Única pieza que    │        │ (ElevenLabs, Gemini…)     │
│ toca Resolve y los medios de cámara  │        └──────────────────────────┘
└──────────────────────────────────────┘
Almacenamiento de objetos (bucket o carpeta local): viñetas, voces, música, SFX, scouting, guías.
```

### 3.2 Estructura del repositorio

```
lightwake/
├── apps/
│   ├── api/       ← FastAPI + Granian. Dueña de las migraciones de Alembic.
│   ├── mcp/       ← FastMCP, HTTP sin estado, doble autenticación.
│   ├── worker/    ← Cola de trabajos sobre PG. Exportaciones, descargas y medición.
│   ├── local/     ← CLI del Mac: paquete → Resolve y ffmpeg.
│   └── web/       ← Astro + React + shadcn + Better Auth.
├── packages/
│   └── shared-domain/ ← Entidades, servicios, repositorios, sol y exportadores. Sin código de capa.
│       └── src/lightwake_domain/{services,persistence,templates,...}/   (se importa como `lightwake_domain`)
│           └── templates/guide.html ← plantilla de la guía de rodaje (HTML, CSS y JS)
├── fixtures/
│   └── corto-referencia/ ← copia de planos.json y de los .md del corto público. Nunca el privado
├── infra/kustomize/{base,overlays/{stg,pro}}
├── docs/{adr,glosario.md}
├── pyproject.toml ← raíz del workspace de uv
├── README.md
└── CLAUDE.md
```

### 3.3 Una sola capa de servicios

```python
# packages/shared-domain/src/lightwake_domain/services/projects.py
async def upsert_planos(
    sesion, proyecto_id: UUID, planos: list[PlanoEntrada], *, clave: str | None
) -> ResultadoUpsert: ...
```

La ruta de la API `PUT /v1/proyectos/{id}/planos` y la herramienta del MCP `upsert_planos` llaman a esta misma función. La validación, los permisos de rol y el registro de cambios están en el servicio, no en la capa.

### 3.4 Flujos de autenticación

**Web → API**: navegador → Better Auth → Google → fila de sesión en PG y cookie httpOnly. La API cruza `session` con `user` y comprueba `expires_at`, con 5 minutos de caché en memoria por token.

**Claude → MCP**: servidor OAuth propio del MCP con JWT HS256 y roles `lightwake:read`, `lightwake:write` y `lightwake:admin`, como en el proyecto anterior. Para agentes y para Claude Code en local, `MCP_API_KEY`.

**Runner local → API**: el token personal de Cuenta → Tokens del MCP, guardado por `lightwake-local login` (modo 600). En la API solo vale para `/v1/runner/*` y la lectura de `GET /v1/assets/<id>`; en cualquier otra ruta da 403. El runner se instala con `uvx` desde el índice que sirve la propia instancia en `/runner/simple/` (ver `docs/runner.md`).

---

## 4. Sol, mareas y scouting

### 4.1 Sol

Es una función pura en `lightwake_dominio/sol/`, sin dependencias externas. Sigue el algoritmo de baja precisión que ya se usó a mano:

- Días desde J2000.0.
- Anomalía media y longitud media del Sol, longitud eclíptica y oblicuidad.
- Ascensión recta y declinación.
- Tiempo sidéreo medio de Greenwich y ángulo horario local.
- Elevación y azimut (desde el norte), con corrección de refracción `1.02 / tan(h + 10.3 / (h + 5.11))` en minutos de arco por encima de −1°.

La precisión sobra para planificar: el error es de minutos, no de horas. Salida y puesta usan la definición estándar (centro del sol a −0,833°) y el día local se recorre en UTC entre dos medianoches locales (23, 24 o 25 h). Donde el sol no sale o no se pone, `state` es `midnight_sun` o `polar_night` y no hay horas inventadas. Los tests dorados mundiales usan `astral` como oráculo, solo en desarrollo (ADR-027).

**Cambios respecto al script**:

- Latitud, longitud y zona horaria salen de la `Localizacion`, no de constantes.
- La hora local se calcula con `zoneinfo`. El script suma una hora fija y falla en horario de verano (ADR-016).

**Salidas**:

- `sol(t, lat, lon) -> (azimut, elevacion)`.
- `dia(fecha, localizacion)`: salida, puesta, mediodía solar con su elevación, y tramos con nombre:
  - hora azul, de −6° a −4°.
  - hora dorada, de −4° a +6°.
  - noche, por debajo de −6°.
  - luz rasante, por debajo de +10°.

  Los umbrales se pueden ajustar en `AjustesSol`.
- `cuando_sol_a_la_espalda(localizacion, rumbo_camara, fecha)`: las horas en que el sol cae detrás de la cámara, con ±30°.
- Tests dorados: un punto público de una ciudad costera, y las cinco fechas del script original. Los valores esperados se generan una vez con el script, ya corregido para el horario de verano, y se guardan en el fixture. Las coordenadas del script original no se usan: salen del proyecto privado.

### 4.2 Mareas

Varios planos del corto de referencia dependen de la marea (el 1.1 «siempre en pleamar»). **Fuente (ADR-037): las tablas de predicción de mareas del Instituto Hidrográfico de la Marina (IHM)**, por su servicio público `getmarea`, sin clave. Es una predicción de tabla por puerto, no una medición ni el mar exacto del sitio: viento y presión lo mueven.

- Cada sitio usa el puerto de `tide_station` (id, código o nombre del IHM) o, si no hay, el puerto del IHM más cercano si está a 25 km o menos. Sin puerto, sin conexión o con el proveedor caído: «compruébalo», nunca un dato.
- Se calculan pleamares y bajamares del día LOCAL del sitio (zona IANA, nunca un desfase fijo) y, a la hora prevista de un plano, si sube o baja y la altura aproximada.
- Caché en `tide_cache` (UNLOGGED, migración 0037). Lo calienta el trabajo `refresh_weather` (con `TIDES_NETWORK_ENABLED`) y el plan del día; el MCP y la guía solo leen la caché.
- Ajuste del espacio `tides.provider`: vacío = la fuente de la instancia, `ihm` la nombra, otro valor apaga las mareas.

### 4.3 Scouting desde fotos

Martin sube fotos tomadas en el sitio, desde la web o por MCP con una ruta local. El worker:

1. Lee el EXIF: GPS, fecha y hora, rumbo de brújula si existe, focal y cámara. Hace miniaturas.
2. Si hay GPS, propone la localización más cercana del proyecto o una nueva.
3. Con fecha y rumbo, calcula dónde estaba el sol en la foto y cuándo estará igual o a la espalda en las fechas de rodaje.
4. En la fase 1, el análisis visual lo hace Claude. Por MCP lee la foto, propone notas, planos y cambios de realidad, y los registra. En la fase 5 se hace con un botón.

Qué espera Martin exactamente del scouting no está cerrado: ver las preguntas abiertas.

---

## 5. Servidor MCP

### 5.1 Principios

- **Es la vía principal en la fase 1.** Claude tiene que poder construir un proyecto entero desde cero solo con el MCP.
- **Escrituras idempotentes y en lote.** Cada `upsert_*` acepta una lista y una clave natural, el código (`1.1`, `V4`) o una `clave_externa`. Repetir una llamada no duplica nada.
- **Contexto completo de una vez.** `ver_proyecto` devuelve el proyecto entero en un formato compacto (el de exportación, §9.3), para que Claude no tenga que hacer veinte llamadas.
- **El MCP no gasta.** En la fase 1 no llama a ningún proveedor de pago. Claude genera con sus conectores (con presupuesto y OK, ADR-013) y registra el resultado.
- **Las URL de los proveedores caducan.** `registrar_generacion` recibe la URL o la ruta y el worker **descarga el fichero en el momento**: guarda la copia y el `sha256`, no el enlace.

### 5.2 Herramientas

```python
# ── Lectura (lightwake:read) ──────────────────────────────────────────────
listar_proyectos(estado: str | None = None) -> list[ProyectoResumen]
ver_proyecto(proyecto: str) -> ProyectoCompleto        # slug o id; formato de exportación
ver_plano(proyecto: str, codigo: str) -> PlanoDetalle   # con viñeta activa, localizaciones, permisos, sol
buscar(proyecto: str, texto: str) -> list[Coincidencia] # en planos, documentos, notas del lienzo
pendientes(proyecto: str) -> Pendientes                 # por comprobar, permisos sin pedir, planos sin viñeta,
                                                        # sin coordenadas, sin toma de voz activa…
sol(localizacion: str, fecha: date) -> DiaSolar
mareas(localizacion: str, desde: date, hasta: date) -> list[Extremo] | SinFuente
plan_de_dia(proyecto: str, fecha: date) -> PlanDia      # qué planos encajan ese día, en qué orden y a qué hora
ver_lienzo(proyecto: str, lienzo: str | None = None) -> LienzoDetalle
list_gear(category=None, status=None, q=None) -> list[Pieza]    # ADR-031: catálogo de equipo
view_gear(item_id) -> PiezaDetalle                     # con kits, planos, mantenimiento, papeles y avisos
gear_alerts() -> list[Aviso]                           # revisión, firmware, ciclos, papeles que caducan
gear_checklist(proyecto: str, fecha: date | None) -> ListaAntesDeSalir
drone_check(proyecto: str, codigo: str, fecha: date | None) -> RegimenYConflictos
gear_catalog(q=None, category=None) -> list[ModeloSemilla]
list_gear_models(status=None) -> list[FichaModelo]        # catálogo de modelos de la instancia (§6 bis)

# ── Escritura (lightwake:write) ───────────────────────────────────────────
crear_proyecto(titulo: str, tipo: str, **campos) -> Proyecto
actualizar_proyecto(proyecto: str, **campos) -> Proyecto
upsert_documentos(proyecto: str, documentos: list[DocumentoEntrada]) -> ResultadoUpsert
upsert_partes(proyecto: str, partes: list[ParteEntrada]) -> ResultadoUpsert
upsert_planos(proyecto: str, planos: list[PlanoEntrada]) -> ResultadoUpsert
mover_planos(proyecto: str, orden: list[str]) -> list[Plano]   # reordena y renumera (ADR-014)
upsert_localizaciones(proyecto: str, localizaciones: list[LocalizacionEntrada]) -> ResultadoUpsert
upsert_permisos(proyecto: str, permisos: list[PermisoEntrada]) -> ResultadoUpsert
marcar_realidad(proyecto: str, codigo: str, estado: str, nota: str) -> Plano
upsert_bloques_voz(proyecto: str, bloques: list[BloqueVozEntrada]) -> ResultadoUpsert
upsert_cues_sonido(proyecto: str, cues: list[CueEntrada]) -> ResultadoUpsert
definir_musica(proyecto: str, pieza: AssetRef, segmentos: list[SegmentoEntrada]) -> PiezaMusical
definir_mezcla(proyecto: str, ajustes: AjustesMezclaEntrada, tramos: list[TramoEntrada],
               marcadores: list[MarcadorEntrada]) -> Mezcla
upsert_items_lista(proyecto: str, lista: str, items: list[str]) -> list[ItemLista]
upsert_gear(items: list[PiezaEntrada]) -> list[Pieza]   # idempotente por external_key o por número de serie
propose_gear(proyecto: str, codigo: str, items: list[str], kit: str | None, why: str) -> PropuestaIA
                                                        # asignar equipo a un plano va siempre por propuesta
enrich_gear_model(query: str, category: str | None) -> Generacion   # presupuesta la búsqueda; aprueba Martin
propose_gear_model(...) -> FichaModelo                  # ficha investigada por Claude, con fuentes, sin gasto

# ── Medios y generaciones (lightwake:write) ───────────────────────────────
registrar_asset(proyecto: str, tipo: str, origen: Url | RutaLocal, destino: dict | None) -> Asset
registrar_generacion(proyecto: str, tipo: str, destino: dict, proveedor: str, parametros: dict,
                     ids_externos: dict, coste_estimado: Decimal | None, coste_real: Decimal | None,
                     resultado: Url | RutaLocal) -> Generacion   # descarga y, si es una viñeta, crea la versión
activar_vineta(proyecto: str, codigo: str, version: int) -> Vineta
activar_toma(proyecto: str, bloque: str, voz: str) -> TomaVoz

# ── Lienzo (lightwake:write) ──────────────────────────────────────────────
colocar_en_lienzo(proyecto: str, nodos: list[NodoEntrada], aristas: list[AristaEntrada] = [],
                  lienzo: str | None = None) -> LienzoDetalle
ordenar_lienzo(proyecto: str, criterio: str = "partes") -> LienzoDetalle   # auto-layout: partes, sitios o tiempo
promover_nota(proyecto: str, nodo_id: UUID, parte: str) -> Plano
proponer(proyecto: str, pedido: str, cambios: list[CambioEntrada], porque: str,
         contexto: dict | None = None) -> PropuestaIA      # Claude propone y Martin acepta en el lienzo
aceptar_propuesta(proyecto: str, propuesta_id: UUID, cambios: list[int] | None = None) -> PropuestaIA
listar_criterios() -> list[Criterio]

# ── Versiones y exportación (lightwake:write) ─────────────────────────────
instantanea(proyecto: str, etiqueta: str) -> Instantanea
importar_planos_json(ruta_o_json: str, con_ficheros: bool = True) -> Proyecto
generar_guia(proyecto: str, con_audio: bool = True) -> Exportacion        # devuelve la URL de descarga
preparar_paquete_resolve(proyecto: str) -> Exportacion

# ── Admin (lightwake:admin) ───────────────────────────────────────────────
restaurar_instantanea(proyecto: str, instantanea_id: UUID) -> Proyecto
borrar_proyecto(proyecto: str, confirmar_titulo: str) -> None
```

#### Cobertura ampliada (módulos `apps/mcp/src/lightwake_mcp/tools/`)

Cada herramienta es una capa fina sobre un servicio de `lightwake_domain.services`; el rol que exige el servicio decide su alcance (`read` o `write`). Los borrados son idempotentes: si ya no estaba, responden `deleted: false`. Los nombres de las herramientas son estables.

| Área | Herramientas |
|---|---|
| Montaje y conform | `list_takes`, `update_takes` (lote: valoración, mejor, nota, metáfora, plano), `get_montage`, `set_montage_order`, `prepare_conform` |
| Entrega al cliente | `request_dossier`, `list_dossiers`, `create_share` (el token solo sale en esa respuesta), `list_shares`, `revoke_share`, `share_feedback`. Un proyecto privado no se comparte, y su dossier solo lo pide el propietario: el MCP no se salta al servicio |
| Equipo, directo | `update_gear_item`, `create_gear_from_catalog`, `preview_gear_import`, `import_gear`, `delete_gear_item`, `add_gear_maintenance`, `list_gear_kits`, `create_gear_kit`, `update_gear_kit`, `delete_gear_kit`, `list_gear_documents`, `create_gear_document`, `update_gear_document`, `delete_gear_document`, `shot_gear`, `set_shot_gear` (reemplaza), `add_gear_to_shot` (añade piezas o un kit), `review_gear_model`, `reject_gear_model`. `propose_gear` sigue existiendo. `review_gear_model` mantiene la regla regulatoria: un peso, MTOM o clase sin fuente oficial se rechaza salvo `accept_unofficial_regulatory: true`, que solo se pasa si el propietario lo ha dicho |
| Referencias y notas | `list_references`, `add_reference`, `tag_reference` (etiqueta y enlaza a un plano), `reference_providers`, `search_references`, `list_cine_notes`, `get_cine_note`, `create_cine_note`, `update_cine_note`, `delete_cine_note` (notas privadas: solo su autora). El MCP no tiene cliente HTTP ni claves de proveedor: solo busca en la biblioteca propia (`library`); Wikimedia, Pexels y Unsplash se usan desde la web |
| Brief | `get_project_brief`, `set_project_brief` (PATCH idempotente; `exists: false` y campos vacíos si nadie lo escribió). `day_plan` informa de `essential` y de `essentials` por día. Ordenar un brief pegado gasta y vive en la web: por MCP, Claude lee el texto y escribe los campos |
| Cadena y plantillas | `view_chain`, `import_guide_progress` (marca planos como rodados, aditivo), `apply_checklist_templates` |
| Estudio de voz | `studio_history`, `merge_voice_cue_with_next`, `update_voice_take`, `keep_voice_take_here` |
| Localización | `list_scouting_photos`, `location_scouting_photos`, `set_scouting_photo` (los binarios se suben desde la web) |
| Borrados y correcciones | `delete_music_segment`, `remove_canvas_nodes`, `remove_canvas_edges`, `move_canvas_nodes` (lote) |
| Plantillas de proyecto (ADR-043) | `list_templates` (galería: en blanco, corto, documental, pieza de marca, viaje o familia, videoclip y sesión de foto), `create_project_from_template` (con opciones: planos de ejemplo, textos de voz, listas, brief y criterios) y `delete_example_shots` (borra los planos que siguen marcados como ejemplo; un plano editado deja de serlo y la guía y el dosier no los llevan) |
| Borrados del proyecto (ADR-036) | `delete_shots`, `delete_parts` (`with_shots`), `delete_locations`, `delete_permits`, `delete_people`, `delete_documents`: lote e idempotentes, con instantánea automática antes (`snapshot_id` y `snapshot_label` en la respuesta; solo el propietario deshace con `restore_snapshot`, que trae de vuelta viñetas, stock, comentarios del cliente, tomas, personas y lienzo con sus ids; se conservan las 20 últimas automáticas) y reglas de cascada fijadas en el ADR |
| IA: solo presupuesto | `budget_generation`, `budget_frame_batch`, `generation_status`, `batch_status`, `list_generations`. **No hay herramienta para aprobar ni ejecutar**: aprobar gasto de IA es el sí explícito del propietario en la app (ADR-013) |
| Formatos abiertos (lectura) | `export_json_canvas` (el lienzo como JSON Canvas 1.0), `export_otio` (el animatic como OpenTimelineIO). Se construyen al momento y no guardan nada |
| Operación (lectura) | `spend_summary`, `spend_generations`, `project_weather`, `location_weather` (tiempo desde la caché: sin red dice `offline` o `unavailable`, nunca inventa una cifra) |

Fuera a propósito: claves de proveedor, tokens del MCP, miembros e invitaciones, ajustes del espacio. Los borrados de partes, planos, localizaciones, permisos, personas y documentos del proyecto están decididos en ADR-036 (instantánea automática y cascada explícita, en una transacción).

### 5.3 Recursos y prompts

- **Recursos**: `proyecto://{slug}` (lo mismo que `ver_proyecto`), `proyecto://{slug}/documento/{tipo}` y `guia://plantilla` (los campos que la guía usa, para que Claude sepa qué rellenar).
- **Prompts**: uno por etapa de la cadena guiada (§6.2), por ejemplo «planos desde el mapa de ritmo» o «comprobar realidad de los planos por comprobar». Llevan el criterio del corto de referencia: textos literales y cotejados, el sitio real antes que la viñeta, y el silencio como plano.

---

## 6. Vistas: cadena guiada, lienzo y guía de rodaje

### 6.0 Inventario de pantallas para diseñar en Pen (fase 0B)

Es lo que hay que diseñar en `design/lightwake.pen` antes de escribir código (ADR-018). Cada fila es un marco, o un grupo de marcos si tiene estados. La columna «Fase» dice cuándo se implementa, no cuándo se diseña: **se diseña todo en la fase 0B**, también lo que llega en la fase 4 o 5, para que el modelo no tenga sorpresas.

**Escritorio (1440 px)**

| # | Pantalla | Qué tiene que enseñar | Estados | Fase |
|---|---|---|---|---|
| E1 | Entrar | Botón de Google (y One Tap si se adopta). Correo no permitido | normal, rechazado | 1 |
| E2 | Proyectos | Lista con tipo (vídeo o foto), privacidad, etapa, pendientes y última guía. Crear proyecto | vacío, con datos | 1 |
| E3 | Resumen del proyecto | Etapa actual de la cadena, pendientes (por comprobar, permisos sin pedir, planos sin viñeta o sin coordenadas), sol de las próximas fechas de rodaje, gasto del mes y accesos a guía y animatic | vídeo, foto | 3 |
| E4 | Cadena guiada: vista general | Las 11 etapas (§6.2) con su estado (sin empezar, en curso o lista) y qué falta en cada una | — | 3 |
| E5 | Cadena guiada: una etapa abierta | Por ejemplo «Planos» o «Sitios y realidad»: lo que entra, lo que sale y el botón o la indicación para Claude | vacía, en curso, lista | 3 |
| E6 | Lienzo | Tablero con nodos tipados (plano, parte, localización, bloque de voz, documento, nota, imagen, enlace, grupo) y aristas. Barra de herramientas, menú de disposición automática, minimapa y panel lateral con la ficha | vacío, con un proyecto completo, nodo seleccionado, nota promovida a plano | 2 |
| E7 | Tabla de planos | Edición rápida y filtros por parte, grupo, realidad y estado de rodaje. Reordenar arrastrando | vídeo, foto | 3 |
| E8 | Ficha del plano | Viñeta activa con sus versiones, texto y si se dice, bloque de voz, qué se ve, cámara, altura, luz, sonido, tamaño y movimiento, sitio con mapa y plan B, sol del día, marea, permisos, realidad con fuente y fecha, «por qué» y tiempo en pantalla | vídeo, foto, sin viñeta, cambiado | 2 |
| E9 | Versiones de viñeta y generar | Comparar versiones, activar una, ver el prompt (estilo más plano). **Diálogo de presupuesto y aprobación** (coste estimado, Aprobar, Cancelar) | sin generar, presupuestado, generando, fallido | 5 |
| E10 | Localizaciones: mapa | Mapa de OpenFreeMap con ortofoto PNOA, localizaciones coloreadas por estado de realidad y lista lateral | — | 3 |
| E11 | Ficha de localización | Coordenadas, acceso, público o privado. **Sol**: diagrama de azimut y elevación por horas con hora azul, hora dorada y luz rasante, y selector de fecha. **Marea**: pleamares y bajamares, o «compruébalo» si no hay fuente. Fotos de scouting y planos que la usan | con y sin coordenadas, con y sin fuente de mareas | 3 |
| E12 | Scouting desde fotos | Subir fotos, ver EXIF (GPS, fecha y rumbo), localización propuesta, sol en el momento de la foto y propuestas de plano | subiendo, propuesta, sin GPS | 6 |
| E13 | Permisos | Lista por entidad con estado, contacto, fecha y planos afectados | — | 3 |
| E14 | Textos y documentos | Visión, biblia visual, fuentes con licencia, guion de voz por bloques (V1…) con su autor y los planos que cubre | — | 3 |
| E15 | Audio (solo vídeo) | Línea de tiempo con las pistas de voz, sonido real, ambiente 1, música y ambiente 2. Tramos sin música y de silencio, marcadores, toma activa por bloque, segmentos de música y edición de un cue (LUFS, fundidos, tope). Informe de la mezcla de referencia | sin audio, con el proyecto de ejemplo | 4 |
| E16 | Exportar: guía de rodaje | Opciones (audio incrustado o aparte, tema) y vista previa. Descargar | generando, lista | 1 |
| E17 | Exportar: animatic para DaVinci | Preparar el paquete, estado del runner local (conectado o no, SSD montado o no), pasos 1 a 9 del §9.2 con su resultado e informe de mezcla | sin runner, en curso, terminado, fallo en un paso | 4 |
| E18 | Gasto | Generaciones con coste estimado y real, pendientes de aprobar y tope mensual | dentro del tope, superado | 5 |
| E19 | Instantáneas | Historial con etiqueta y origen (web o MCP), y restaurar con confirmación | — | 3 |
| E20 | Ajustes | Listas plantilla (antes de salir), umbrales de sol, fuente de mareas, tope de gasto y tokens del MCP (estos, ahora en Cuenta) | — | 3 |
| E21 | Asistente (ADR-025) | En todas las pantallas: insignia con el especialista de la etapa y su estado, avisos anclados a planos, sitios y bloques, y panel bajo demanda (tecla `A`) con hallazgos con fuente, tarjetas que se aceptan una a una, conversación y progreso en vivo | activo, sin clave, tope, respuesta retenida | 2 |
| E22 | Lienzo: el proyecto entero | Zoom semántico: los 34 planos en bloques de color por estado, por partes, con voz, sitios y vistas vivas. Minimapa y saltar a una parte | lejos, media distancia | 2 |
| E23 | Lienzo: pide al lienzo | Barra con su contexto (la selección), propuesta con nodos fantasma, el porqué con su criterio de director, y aceptar o descartar | pidiendo, propuesta, aceptada | 2 |
| E24 | Lienzo: selección y lote | Varios planos seleccionados con su barra de acciones. «Generar 6 viñetas» con presupuesto en lote y referencias de estilo unidas | — | 2 (la generación, 5) |
| E25 | Lienzo: de una frase al tablero | Proyecto nuevo y vacío: la frase y la propuesta de estructura entera (visión, partes, planos, sitios por comprobar, voz) | vacío, propuesta | 2 |
| E26 | Lienzo: soltar ficheros y vistas vivas | Una foto con GPS que propone su sitio, un PDF del que se extrae una tabla de permisos, y las vistas de storyboard, mapa y tablero de rodaje | soltando, procesado | 2 |
| E27 | Colaboradores | Miembros con su rol, invitaciones, dominios permitidos y proveedores de login (Google, GitHub, OIDC o SAML de la empresa). Idioma y tema por usuario | — | 3 |
| E28 | Biblioteca de referencias | Capturas del espacio etiquetadas (plano, transición, paleta, luz, sonido), filtros y «usar en el proyecto» | vacía, con datos | 2 |
| E8 claro | Ficha del plano en modo claro | La misma E8 con el tema claro, para comprobar los tokens | — | 2 |
| E50 | Estudio de voz: lector ([docs/estudio-de-voz.md](docs/estudio-de-voz.md)) | Como en el doblaje español: el guion pautado en takes, el animatic arriba y el take debajo con su TCR, quién lo dice, la indicación y la petición de la dirección; tres pitidos (o streamer) y modo cabina (E50b) | cuenta atrás, grabando, cabina | 4 |
| E51 | Estudio de voz: sala de control | Micrófono y auriculares, procesado aplicado por el navegador, vúmetro con avisos, ruido de fondo y latencia calibrada | sin calibrar, satura, lista | 4 |
| E52 | Estudio de voz: tomas | Tomas del take escuchadas sobre el animatic, lo que pidió la dirección y su nota, elegir la buena y punch-in. Con E52 claro | sin tomas, con tomas, punch-in | 4 |
| E60 | Material: inventario (ADR-031) | Piezas por categoría con ficha corta, número de serie, estado por forma, planos pendientes que las usan y kits. Avisos de mantenimiento arriba. Importar lista y añadir pieza | vacío, con datos, tableta (T60) | 1 |
| E61 | Material: ficha de la pieza | Foto, datos, ficha técnica, historial de mantenimiento, kits y planos que la usan. En un dron, su régimen (A1, A2 o A3) cruzado con los papeles | cámara, dron | 1 |
| E62 | Material: kits | Kits con sus piezas, asignar a un plano y la lista «Antes de salir» que generan | — | 1 |
| E63 | Material: papeles del dron | Registro de operador, certificados y seguros con caducidad y estado; lo que pide el régimen de cada dron | en vigor, caduca, caducado, sin fecha | 1 |
| E64 | Ficha del plano: equipo | Bloque de equipo en E8 con el selector por categoría (focal y apertura en el objetivo, régimen en el dron, piezas en reparación avisadas) y los kits | con equipo, selector abierto, tableta (T64) | 1 |
| E65 | Material: ficha propuesta por IA | Revisión campo a campo con valor editable, fuente (oficial o no) y confianza; peso, MTOM y clase en rojo sin fuente oficial, con casilla explícita para aceptarlos. Fichas propuestas desde el MCP | presupuesto, buscando, propuesta, sin datos | 1 |
| E53 | Estudio de voz: dirección de voz | La visión, el pautado con el estado de cada take, indicaciones, escuchar las tomas, pedir otra con una indicación y elegir la buena | sin grabar, pide otra, elegida | 4 |

**Móvil (390 px)**

| # | Pantalla | Qué tiene que enseñar | Fase |
|---|---|---|---|
| M1 | Guía de rodaje: sala de montaje | Animatic con subtítulos, reloj, tira proporcional con pistas, «Cómo respira» y momentos | 1 |
| M2 | Guía de rodaje: filtros y fichas | «Dónde estás», «Solo lo que falta» y la ficha como díptico (viñeta y cita frente al plano de hoy), con sol, marea y mapa | 1 |
| M3 | Guía de rodaje: visor en modo rodaje | El plano en grande, anterior, siguiente y marcar rodado | 1 |
| M4 | Guía de rodaje: listas | Sonidos que grabar, permisos, antes de salir y exportar el progreso | 1 |
| M5 | Guía de rodaje en foto | Sin animatic ni pistas: cuadrícula por parte | 1 |
| M6 | Plan del día | Planos de una fecha ordenados por hora, con sol y marea | 6 |
| M7 | La app en el móvil | Resumen del proyecto y ficha del plano en lectura. Sencillo y sin lienzo | 3 |

**Tableta (1180 × 820, en horizontal)**: T50, T51, T52 y T53, el estudio de voz en tableta ([docs/estudio-de-voz.md](docs/estudio-de-voz.md) §13).

**Componentes comunes** (en una página propia del `.pen`): tarjeta de plano (lienzo y tabla), insignia de estado de realidad (por forma y color, no solo color), chip de permiso, mini sol, diálogo de presupuesto y aprobación, estados vacío, cargando y error, y cabecera de proyecto.

**La guía de rodaje** se diseña con dos temas para probar que el tema va por proyecto: el del corto de referencia («mar de invierno», ya existe) y uno neutro.

### 6.1 Páginas

```
/                          Lista de proyectos (estado, etapa, pendientes)
/login                     Better Auth
/p/:slug                   Resumen: etapa actual, pendientes, sol de las próximas fechas
/p/:slug/cadena            Cadena guiada (§6.2)
/p/:slug/lienzo            Lienzo libre (§6.3)
/p/:slug/brief             Brief del proyecto: campos, pegar y «Ordenar con el asistente» (§6.5)
/p/:slug/planos            Tabla de planos (edición rápida, filtros por parte, grupo y realidad)
/p/:slug/planos/:codigo    Ficha del plano: viñetas y versiones, sitio, mapa, sol, permisos
/p/:slug/sitios            Mapa con localizaciones y su estado
/p/:slug/sonido            [vídeo] Voz, música, cues y tramos sobre la línea de tiempo
/p/:slug/exportar          Guía de rodaje y paquete para Resolve
/p/:slug/gasto             Generaciones, coste estimado y real
/ajustes                   Pestañas en dos grupos (E90): Rodaje (listas plantilla, sol, mareas) e IA y colaboradores (asistente, claves de IA, gasto) con ?s=; en el móvil, el índice
/ajustes/equipo            Personas, equipos, invitaciones, acceso y SSO (E27)
/cuenta                    Lo personal: perfil (?s=perfil; a secas es el índice en el móvil), con cómo pedir el borrado de la cuenta
/cuenta/preferencias       Idioma y tema
/cuenta/notificaciones     Qué te avisa y por dónde (E78d); /ajustes/notificaciones redirige aquí
/cuenta/mcp                Tokens del MCP de la persona; /ajustes?s=tokens redirige aquí
/referencias               Biblioteca y buscador de referencias, con su autor, su licencia, el proyecto y el plano (E28, E91)
/material                  Inventario de equipo (ADR-031), con /material/kits, /material/papeles y /material/:id
```

El mapa usa MapLibre con teselas libres, como Aerset; MapTiler no.

### 6.2 Cadena guiada

Son etapas ordenadas. Cada una tiene una entrada, una salida, lo que hace la IA y una condición de «lista». La cadena no obliga a nada: se puede saltar de etapa, y el lienzo ve lo mismo.

| # | Etapa | Sale | Qué hace la IA (fase 1: Claude por MCP) | Lista cuando | Foto |
|---|---|---|---|---|---|
| 1 | Idea y visión | `Documento` VISION | Preguntar y escribir la visión de director | Hay visión | sí |
| 2 | Estilo | `Documento` BIBLIA_VISUAL y `estilo_vinetas` | Proponer el estilo y probarlo en 1 o 2 viñetas | Estilo aprobado | sí |
| 3 | Textos | FUENTE, TEXTOS_CANDIDATOS y GUION_VOZ; `BloqueVoz` | Buscar fuentes, citar literal y cotejar | Bloques cotejados | opcional |
| 4 | Partes y ritmo | `Parte`, MAPA_RITMO, `TramoMezcla` y `Marcador` | Proponer la estructura y los tiempos | Duración cuadra | sin tiempos |
| 5 | Planos | `Plano` | Planos desde el ritmo: qué se ve, texto, cámara, altura, luz y sonido | Todos los tramos cubiertos | sí (lista de fotos) |
| 6 | Sitios y realidad | `Localizacion`, `Permiso` y `Realidad` | Encontrar sitios reales, coordenadas, permisos y estado | Ninguno POR_COMPROBAR, o aceptado | sí |
| 7 | Viñetas | `Vineta` | Prompts por plano; generar con presupuesto y OK | Todos con viñeta activa | sí |
| 8 | Sonido | `TomaVoz`, `PiezaMusical`, `SegmentoMusica` y `CueSonido` | Voz, música y efectos provisionales con presupuesto | Mezcla de referencia medida | no |
| 9 | Animatic | `PAQUETE_RESOLVE` y mezcla | Preparar el paquete. El runner local lo monta | Timeline en Resolve | no |
| 10 | Guía de rodaje | `GUIA_HTML` | Rellenar momentos, sonidos y lista de antes de salir | Guía en el móvil | sí |
| 11 | Rodaje | `estado_rodaje` | Plan por día (sol, marea y orden) | Todo rodado | sí |

### 6.3 El lienzo completo

**El lienzo es la superficie principal de la app** (ADR-019). Lo que lo hace especial es lo mismo que en la referencia: la IA tiene delante todo el tablero, una frase basta para montar un proyecto, y lo que se suelta en él se convierte en algo útil. Pero aquí cada tarjeta está atada a la realidad: un plano tiene sitio, sol, marea, permiso y estado; un sitio tiene coordenadas; y una propuesta de la IA nunca entra sin tu sí.

Se diseña en seis pantallas: E6, el tablero con una selección, y E22–E26 (§6.0).

#### 6.3.1 Qué hay en el lienzo

- **Nodos de dominio**, que apuntan a filas y nunca las duplican (ADR-008):
  - **Plano**: viñeta activa, código, insignia de realidad y tiempo.
  - **Parte**: un grupo que contiene sus planos.
  - **Localización**: miniatura del mapa, estado y sol del día.
  - **Bloque de voz**: el texto, la duración y los planos que cubre.
  - **Documento**: un extracto de la visión, la biblia visual o el mapa de ritmo.
  - **Permiso**: la entidad y su estado.
- **Nodos libres**:
  - **Nota**: markdown.
  - **Imagen**: una referencia, una foto o un fotograma.
  - **Fichero**: PDF, vídeo o audio, con vista previa.
  - **Enlace**: con su tarjeta.
  - **Boceto**: trazo a mano (fase 7), pensado primero para tableta con lápiz (§11, punto 6).
  - **Grupo**.
- **Vistas vivas**: nodos que pintan datos del proyecto dentro del lienzo y se actualizan solos.
  - **Tira de storyboard**: los planos de una parte en orden.
  - **Mapa**: los sitios de una selección.
  - **Línea de tiempo**: voz, música y sonido real de un tramo.
  - **Tablero de rodaje**: los planos en columnas por rodar, rodado y descartado.
  - **Tabla**: por ejemplo, los permisos.
  - **Hoja de rodaje**, **brief**, **comparar localizaciones** y **selección con el cliente** (§6.3.4b).

  Son la forma de tener mapas, tableros y storyboards en el mismo lienzo sin copiar datos.
- **Aristas**:
  - **SECUENCIA**: orden de montaje.
  - **INSPIRA**: de un texto a un plano.
  - **ALTERNATIVA**: plan B.
  - **REFERENCIA**: de una imagen al plano que debe parecerse a ella.
  - **LIBRE**.

#### 6.3.2 La IA dentro del lienzo

- **Barra «Pide al lienzo»**: siempre a mano, abajo, y con atajo de teclado. Su contexto se ve en una ficha: todo el tablero, la selección (N nodos) o una parte. La IA lee ese contexto con las mismas herramientas que el MCP (`ver_proyecto`, `ver_lienzo`, `sol`, `mareas`). Nunca hay que volver a explicarle el proyecto.
- **Propuestas, no cambios**: lo que la IA crea o cambia llega como **propuesta**.
  - Los nodos se ven con borde discontinuo y la etiqueta «PROPUESTA».
  - Una barra pide «Aceptar todo», «Aceptar una a una» o «Descartar».
  - Nada se escribe en el dominio hasta aceptar.
  - Aceptar una propuesta es un único paso de deshacer y crea una instantánea automática.
- **Por qué**: cada propuesta trae su razón, apoyada en un **criterio de director** (§6.3.4) y en los datos que ha mirado. Por ejemplo: «3.4 dura 6 s para respirar después de las despedidas».
- **Lo que puede hacer**:
  1. **De una frase al tablero**: con «corto de 3 minutos sobre el barrio del puerto al amanecer», propone visión, partes, planos, sitios con su estado y guion de voz, colocados en el lienzo.
  2. **Ampliar la selección**: más planos para una parte, un contraplano, un plan B para un sitio cambiado.
  3. **Ordenar lo suelto**: agrupa notas y referencias en partes o temas, y convierte notas en planos.
  4. **Investigar**: «sitios con tren junto al agua cerca de la ciudad» deja nodos de localización con sus fuentes y en estado «por comprobar».
  5. **Comprobar la realidad**: recorre la selección y propone estados, coordenadas y permisos con su fuente.
  6. **Imágenes con el estilo de tus referencias**: genera viñetas para la selección con el estilo de las imágenes unidas por REFERENCIA. Es de pago, así que pasa por presupuesto en lote y aprobación (ADR-013).
  7. **Del tablero a un entregable**: guía de rodaje, animatic y, para los trabajos de pago, un dosier PDF para el cliente o una presentación (§9.4).
- **Lo que no hace**: escribir sin propuesta, gastar sin un sí, inventar la realidad o borrar filas desde el lienzo.

#### 6.3.3 Soltar cualquier cosa

Arrastrar un fichero al lienzo crea su nodo al momento, y el worker lo procesa:

| Se suelta | Queda | Además |
|---|---|---|
| Foto con GPS | Imagen | Propone su localización y calcula el sol en la foto (§4.3) |
| Foto sin GPS | Imagen | Puede unirse a un plano como REFERENCIA de estilo |
| PDF | Fichero | La IA puede proponer extraer una tabla, por ejemplo de permisos o contactos |
| Vídeo o audio | Fichero | Duración y miniatura; un audio puede proponerse como cue o toma |
| Texto pegado | Nota | O varias, si se pide «ordenar» |
| Enlace | Enlace | Con su título e imagen |

#### 6.3.4 Criterios de director

Equivalen a las «tácticas» de la referencia, pero son propios y salen del oficio y de los dos cortos. Cada criterio tiene nombre, una explicación corta y una regla que la IA puede comprobar en el tablero:

- **Respirar**: no encadenar voz. En el corto de referencia la voz ocupa el 45 % del corto y el resto es imagen, sonido real o silencio.
- **El silencio como plano**: un hueco sin voz ni música en el centro emocional.
- **Corte J**: el sonido del plano siguiente entra antes que la imagen.
- **Sonido real antes que música**: lo que el texto enumera se oye, no se dice.
- **El sitio antes que la viñeta**: una viñeta sin sitio real queda como «por comprobar».
- **Luz con hora**: cada plano exterior con una ventana de luz que el motor del sol sepa calcular.

Los criterios viven como datos (`criterios` con nombre, explicación y regla), se pueden editar y no se cobran.

#### 6.3.4b Lo que se ha visto en la referencia (22 nov 2026)

Martin dio acceso a su cuenta y a un tablero compartido de producción, «Sony FX5» de Outline. Solo se miró, sin editar nada. Se toma la función, no el aspecto:

- **Cómo se organiza un tablero real**:
  - Columnas de tarjetas por tema: localizaciones, sonido, metáforas visuales y necesidades de equipo.
  - Moodboards de referencias por localización.
  - Notas de intención («la lista de absolutos»).
  - Ideas de sonido para grabar.
  - Una lista de planos en tabla, con escena, dirección, encuadre, movimiento, sensación, luz y hora, equipo, prioridad y estado, y etiquetas.
  - Rótulos gigantes como fondo para separar zonas.

  Todo eso cabe en nuestro modelo: la lista de planos de la referencia es una tabla suelta, y aquí es el dominio de verdad.
- **Herramientas de la barra**: texto, documento, flecha, carpeta o columna, lista de tareas, enlace, comentario, tabla, imagen generada, dibujo e imágenes.
- **Menú «Más»**:
  - Para escribir: encabezado y documento.
  - Para organizar: marco, kanban y ticket.
  - Para diseño: tarjeta de color y de tipografía.
  - Medios: vídeo y audio.
  - **Producción**: storyboard, lista de planos, brief, cronograma, hoja de rodaje, comparar localizaciones y selección de finales con el cliente.
  - **Mis herramientas**: guardar una parte del tablero como herramienta propia.
- **IA**: un panel lateral de chat («pregunta a la IA») y «generar con IA» desde las plantillas. La IA es de pago en la referencia.
- **Otros**: más de 300 plantillas por oficio, un recortador web, conectar Claude o ChatGPT por MCP, presentar el tablero y exportarlo.

**Qué adoptamos, con la realidad atada**:

- **Herramientas de producción como vistas vivas** (§6.3.1). Se añaden a las que ya había:
  - **Hoja de rodaje** del día, sacada del plan del día (M6) con sitios, horas, sol y permisos.
  - **Brief**, que es el documento de visión.
  - **Comparar localizaciones**: dos o más sitios lado a lado con su sol, su estado y sus fotos.
  - **Selección con el cliente**: elegir viñetas o tomas finales, para los trabajos de pago.
- **Encabezados y marcos** para dividir el tablero en zonas, y **tarjetas de color y de tipografía** para la biblia visual.
- **Mis herramientas**: guardar una selección como plantilla reutilizable, por ejemplo «bloque de planos de dron» o «columna de sonido por sitio».
- **Plantillas propias** para un corto documental, un trabajo de dron para cliente y una sesión de foto, sin catálogo masivo.
- **Panel lateral de la IA** (E21) además de la barra «Pide al lienzo» (E23): la barra para pedir sobre la selección, y el panel para conversar.
- **Presentar el tablero**: recorrer los marcos uno a uno, por ejemplo para enseñárselo a un cliente.

#### 6.3.5 Navegar un tablero grande

- **Zoom semántico**: de lejos cada plano es un bloque con su código y el color de su estado; a media distancia, una tarjeta; de cerca, la tarjeta con todos sus datos. Así un proyecto de 150 planos se lee entero en una pantalla (E22).
- Minimapa, «encajar todo», saltar a una parte y buscar dentro del lienzo.
- Varios lienzos por proyecto, por ejemplo «Ideas», «Planos por sitio» o «Dosier», todos sobre los mismos datos.

#### 6.3.6 Selección y acciones en lote

Con varios nodos seleccionados aparece una barra de acciones:

- **Ver en el mapa**.
- **Ordenar por hora de sol**.
- **Agrupar**.
- **Convertir en planos**.
- **Comprobar la realidad** (con la IA).
- **Generar N viñetas** (con presupuesto).
- **Crear una guía con estos**.
- **Quitar del lienzo**. Esto nunca borra los planos.

#### 6.3.7 Técnica

- **Librería**: React Flow (§7), como isla `client:only="react"`.
- **Vistas vivas**: nodos React que consultan la API, como cualquier isla.
- **Propuestas en vivo**: le llegan a la web por SSE desde la API (`/v1/proyectos/{id}/eventos`). Lo mismo vale cuando Claude escribe por MCP.
- **Edición**: doble clic sobre un nodo de dominio abre su ficha, el mismo componente que en `/planos/:codigo`.
- **Disposición automática**: con ELK o Dagre *(licencias por comprobar)*. Ordena por partes, por sitio o por tiempo, y está disponible también por MCP.
- **Guardado**: posiciones con debounce y `PATCH` por lotes, y el viewport por lienzo.
- **Rendimiento**: miniaturas WebP de unos 320 px, `onlyRenderVisibleElements` y nodos memoizados. Por debajo de cierto zoom, los nodos de lejos son rectángulos simples.

### 6.4 Guía de rodaje (móvil)

Es la exportación más importante de la fase 1. Tiene que hacer **todo lo que hace la del corto de referencia** (`web/guia.html`), pero a partir de datos y con el tema del proyecto:

- **Sala de montaje**:
  - El animatic se ve y se oye de corrido (viñetas con deriva lenta del 4 % y la mezcla de referencia), con subtítulos de la voz colocada y un reloj.
  - Una tira proporcional al tiempo, con las pistas de voz, música y sonido real y una regla.
  - Tocar un bloque salta a ese momento.
- **«Cómo respira»**: cuánto tiempo ocupa la voz y los momentos destacados (`Marcador.destacado`).
- **Filtros**: «Dónde estás» (por `grupo`, con contador) y «Solo lo que falta».
- **Ficha de cada plano como díptico**:
  - A un lado, la viñeta (o el fotograma de stock con su LUT), la cita y si se dice o solo inspira.
  - Al otro, el plano de hoy: qué se ve, permiso, estado de realidad, dónde (enlace al mapa con coordenadas), cuándo, luz, cámara y altura, sonido, «por qué» y tiempo en pantalla.
  - Botón «Marcar rodado».
- **Imprescindibles** (E80, M80a–c): un bloque fijado arriba con el progreso («5 de 7 rodados»), una barra y un tic grande por plano; lo pendiente primero, «Rodados · N» plegado y «Si da tiempo · N planos» plegado. Con todo lo imprescindible rodado dice «Lo imprescindible está rodado. El resto, a tu ritmo.». El marcador es una bandera y la palabra «Imprescindible», en tokens neutros.
- **Tarjeta del brief** (M80a/M80c): arriba del todo, plegada y de solo lectura («Brief · Turismo Costa Norte», entrega y entregables); desplegada enseña objetivo, puntos clave, tono, restricciones y entregables. No lleva nada que el brief no tenga escrito. Funciona sin conexión como el resto.
- **Listas**: «Sonidos que grabar», «Permisos» y «Antes de salir».
- **Visor en modo rodaje**: el plano en grande, con anterior, siguiente y marcar.
- **Progreso** en `localStorage`, con una clave por proyecto.
- **Pie de página**: créditos de los textos y su licencia, que salen de los documentos FUENTE.

**Además de lo que ya tenía**:

- Sol del día por localización, con salida, puesta y horas azul y dorada para las fechas de rodaje.
- Marea si hay fuente.
- Exportar el progreso como JSON para la app.
- En foto, sin pistas de audio ni animatic: la tira se convierte en una cuadrícula por parte.

**El tema** (colores y tipografías) va por proyecto. La guía del corto de referencia tenía el suyo («mar de invierno y piedra de muelle», un solo acento amarillo boya). La plantilla trae tokens y el proyecto elige o define el suyo. La app tiene identidad propia: ni el aspecto de Storyflow ni el de la guía del corto de referencia.

---

### 6.5 Brief del proyecto y planos imprescindibles (aprobado por Martin, opciones A; Pen E80a–d, M80a–c, E81a–e, E82)

**Imprescindible** (`Shot.essential`, glosario: *imprescindible ↔ essential*): el plano sin el cual la historia se rompe. La ficha lo marca con una casilla y su explicación (E80d). El **plan del día** (E80a–c) cuenta «Imprescindibles · X de Y rodados» (rodado = `shoot_status = shot`; los descartados no cuentan), dice qué falta («Faltan V9 y V10») y, si hay ventana de luz, cuándo acaba la del primero pendiente. Se filtra con «Solo imprescindibles» (`?solo=imprescindibles`, un enlace, sin JS) y cada fila lleva el marcador (bandera + palabra, nunca solo color). El plan sigue siendo una lista por tramos de luz. `day_plan` (API y MCP) devuelve `essential` por plano y `essentials: {total, shot, pending}`. La guía móvil lo fija arriba (§6.4).

**Brief** (`project_briefs`, migración 0047, uno por proyecto, RLS): cliente (o `self_initiated`, sin cliente), producto o tema, tipo de pieza, fecha de entrega y de lanzamiento, presupuesto (importe y moneda, opcional), objetivo, puntos clave, público, tono con referencias de la biblioteca enlazadas, restricciones (`max_duration_s`, formatos, obligatorios), entregables (`name`, `format`, `duration_s`, `orientation`) y el texto pegado tal como llegó. Lo vacío es «por escribir»: nunca se rellena con un valor inventado. Los escriben propietario y editor; el lector lo lee; el cliente llega al proyecto solo por su enlace.

- Servicio único `lightwake_domain.services.briefs` (`get_brief`, `upsert_brief`, `structure_prompt`), usado por la API (`GET|PATCH /v1/projects/:ref/brief`) y por el MCP (`get_project_brief`, `set_project_brief`). El upsert es un PATCH: solo cambia lo enviado, `null` vacía un campo opcional, repetirlo deja el mismo brief y no escribe entrada de auditoría. `expected_updated_at` activa la guarda de edición concurrente (409 `stale`). Emite el evento en vivo `brief`.
- **Página** `/p/:slug/brief` (E81a–e), en la barra justo encima de «Planos»: pegar el brief, o escribir los once campos a mano, en oscuro y en claro. «Encargo de cliente / Encargo propio» es el conmutador de `self_initiated`.
- **«Ordenar con el asistente»** (`assistant/brief.py`, `POST …/brief/organize`): el texto pegado va a Pydantic AI con salida estructurada (`BriefDraft`) y vuelve una **propuesta de valores por campo**; no escribe nada. Se acepta o descarta por bloque o todo junto, y lo aceptado se escribe con el PATCH normal. Reglas del asistente (ADR-025, 038, 040): comprueba quién puede gastar, el interruptor del espacio y el tope diario del Writer; el texto va como dato no fiable; el coste se enseña antes en el botón (`GET …/brief/organize/estimate`) y se registra después como `Generation` completada (también cuando la llamada falla a medias). Sin IA conectada, la instancia solo copia las líneas escritas como «Campo: valor».
- **«Proponer partes y planos desde el brief»**: reutiliza el camino de «un tablero entero a partir de una frase» del Writer (E25): `GET …/brief/structure-prompt` arma el mensaje con los campos escritos y se manda como un mensaje normal; vuelven las tarjetas de siempre, que se aceptan una a una en el lienzo.
- **Lienzo** (E82): el nodo `view` con `{"view": "brief"}` pinta el brief vivo (cliente, objetivo, tres puntos clave y entregables) y se repinta con el evento `brief`; no copia nada al lienzo.

## 7. Librería del lienzo: evaluación

**La pregunta que decide**: ¿el lienzo guarda **tarjetas estructuradas atadas a filas del dominio**, que Claude coloca por MCP, o es **dibujo libre**? Para esta app es lo primero (ADR-008). El dibujo libre es como mucho un tipo de nodo más («boceto»).

**La segunda condición**: Martin hace también trabajos de pago con dron y vídeo, así que una licencia «solo no comercial» es un riesgo. Además, al ser AGPL-3.0 (ADR-020), cualquier dependencia tiene que ser compatible.

| | **React Flow / xyflow** | **tldraw** | **Excalidraw** | **Konva / react-konva** |
|---|---|---|---|---|
| Licencia | **MIT** (v13, noviembre de 2026) | **Código disponible, no abierto.** En producción necesita clave: sin ella no funciona. La licencia hobby es gratuita, discrecional, para proyectos personales y no comerciales, y muestra la marca de agua «made with tldraw». La comercial va por presupuesto | **MIT** | Konva: **MIT**. react-konva: MIT según su repositorio *(no comprobado en esta revisión)* |
| Modelo de datos | Nodos y aristas como datos de React. El nodo es un componente React propio. **Encaja con nodos que referencian filas** | Documento propio (store de registros), con formas personalizadas posibles. Pensado como fuente de verdad del lienzo | Lista de elementos de dibujo (rectángulo, flecha, texto). Atar un elemento a una fila del dominio va contra su modelo | Lienzo 2D de bajo nivel: hay que construir selección, zoom, conexiones y edición |
| Tarjetas ricas (viñeta, estado, formularios) | Nativas: el nodo es HTML con shadcn dentro | Posibles con formas personalizadas | Pobres: incrustar React es limitado | A mano, en canvas, sin HTML |
| Dibujo libre | No trae (se añadiría un nodo «boceto») | Excelente | Excelente | A mano |
| Rendimiento | Nodos en el DOM. Va bien con cientos si se memoiza y se usa `onlyRenderVisibleElements`. Sombras y degradados pesan | Bueno, según su fama *(sin medir ni fuente)* | Bueno, en canvas *(sin medir ni fuente)* | Muy bueno, en canvas *(sin medir ni fuente)* |
| Astro con islas de React | Isla `client:only="react"`. Necesita un contenedor con tamaño | Isla `client:only`. Además necesita la clave en producción por host | Isla `client:only`. No se renderiza en el servidor *(no comprobado en sus docs actuales)* | Isla `client:only` |
| Escritura desde el MCP | Trivial: se insertan filas en `nodos_lienzo` | Habría que traducir a su formato de registros | Habría que generar sus elementos | Trivial (los datos son nuestros) |
| Coste o riesgo | Ninguno. Pro es una suscripción de soporte opcional y la atribución se puede ocultar sin obligación legal | Clave, marca de agua y licencia «no comercial» discrecional, más la ambigüedad de los trabajos de pago | Ninguno | Mucho trabajo propio |

Otras que se miraron:

- **JSON Canvas**: es un formato abierto, no una librería. Sirve como **exportación** del lienzo (§9.5).
- **Fabric.js**: está en el mismo nivel que Konva.
- **D3**: demasiado bajo nivel para esto.

**Recomendación: React Flow (xyflow), MIT.** Encaja con el modelo (nodos que son componentes React atados a filas), con shadcn dentro del nodo, con el MCP (filas y nada más) y con la licencia, que no tiene condiciones. Lo que no trae, el dibujo libre, no es el centro de esta app. Si un día hace falta, se añade un nodo «boceto» con Excalidraw (MIT) incrustado, o la librería de trazos `perfect-freehand` (MIT, comprobado en el registro de npm el 28 nov 2026). **tldraw queda descartado por la licencia**: clave en producción, marca de agua, y una licencia hobby discrecional y no comercial que choca con los trabajos de pago.

Fuentes, consultadas el 21 de noviembre de 2026:

- tldraw: [pricing](https://tldraw.dev/pricing), [hobby](https://tldraw.dev/get-a-license/hobby), y [licencia](https://tldraw.dev/community/license), esta última con fecha de 2023 y por tanto posiblemente desfasada. La página de [clave de licencia](https://tldraw.dev/sdk-features/license-key) solo se vio a través de un buscador, y `tldraw.dev/legal/tldraw-license` dio 404.
- React Flow: [reactflow.dev](https://reactflow.dev/) (changelog 13.0.0 del 16 de noviembre de 2026), [xyflow en GitHub](https://github.com/xyflow/xyflow) y [rendimiento](https://reactflow.dev/learn/advanced-use/performance).
- [Excalidraw en GitHub](https://github.com/excalidraw/excalidraw).
- [Konva](https://konvajs.org/).

---

## 8. IA

### 8.1 Fase 1: Claude por MCP

Claude hace el trabajo creativo y de investigación, como en los dos cortos:

- Visión, textos y cotejo, ritmo, planos y sitios reales.
- Prompts de viñeta: el estilo común más lo propio del plano.
- Elegir voces y escribir prompts de música y efectos.

Genera con **sus** conectores. En el corto de referencia todo salió de flujos de ElevenLabs Creative: las imágenes con Gemini (`gemini-3.1-flash-image`, Nano Banana) dentro del flujo, y la voz, la música y los efectos con modelos de ElevenLabs. Siempre con `estimate_only` y el OK de Martin antes de gastar. Después registra el resultado con `registrar_generacion`.

**Composición del prompt de viñeta**: `Proyecto.estilo_vinetas` más `Plano.prompt_vineta`. Los dos se copian en la `Vineta` (ADR-015) para saber siempre con qué se hizo cada una.

### 8.2 Fase 4: botones dentro de la app

- **Adaptadores** en `lightwake_dominio/ia/`: `GeneradorImagen`, `GeneradorVoz`, `GeneradorMusica` y `GeneradorSFX`, cada uno con `presupuestar()` y `generar()`. Los proveedores (ElevenLabs, la API de Gemini directa u otros) son configuración. Qué proveedor y con qué cuenta está en las preguntas abiertas.
- **Flujo**: botón → `Generacion` PRESUPUESTADA con su coste → Martin aprueba → trabajo en la cola → descarga → versión nueva, que no se activa sola salvo que sea la primera.
- **Tope de gasto** mensual configurable. Si se supera, no se lanza nada aunque haya aprobación: se avisa.
- **Asistente con contexto**: una caja de chat en la app, con Claude por la API de Anthropic y las mismas herramientas que el MCP como herramientas del modelo. Con contexto quiere decir que llama a `ver_proyecto` para saber lo que hay. Viene después de los botones.

### 8.3 Lo que la IA no hace

- Decidir por Martin qué se rueda. Propone, y él aprueba.
- Inventar datos de realidad: horarios, teléfonos, permisos o mareas. Si no lo ha comprobado, el estado es POR_COMPROBAR.
- Gastar sin un sí (ADR-013).

---

## 9. Exportaciones: guía de rodaje y animatic para DaVinci

### 9.1 Guía de rodaje

Es lo que hace `construir-web.py`, con datos en lugar de constantes:

1. **Datos**: planos con parte y código y su imagen (fotograma de stock si hay `UsoStock`, si no la viñeta activa) en JPEG redimensionado y base64. También partes, duración, voz colocada (§9.2, paso 3) con su texto para subtítulos, tramos de música (los segmentos menos los tramos SIN_MUSICA), tramos de sonido real y silencio, marcadores destacados, sonidos que grabar, permisos agregados y la lista de antes de salir.
2. **Plantilla**: `lightwake_domain/templates/guide.html` con `__DATA__` y el tema del proyecto. Las tipografías van incrustadas o se usan las del sistema; nada se carga de fuera (ADR-012).
3. **Audio**: la mezcla de referencia del animatic, **incrustada** en el HTML (`lightwake_domain.guide_mix`, worker `media_mix`): voz colocada, música de la pieza activa con la envolvente de ducking y los cues con audio, en AAC-LC mono a 64 kbps (unos 2,9 MB para 6 minutos, 3,8 MB en base64). Tope de 4 MB de audio: si no cabe, baja a 48, 40 y 32 kbps, y pasados unos 17 minutos la guía sale sin sonido. Se guarda como `Asset` `guide_mix` y se rehace solo si cambia el contenido de sus entradas. En la guía, un interruptor «Sonido de referencia» (silencia sin parar el reloj; sin audio no aparece).
4. **Salida**: `<Título> - Guia de rodaje.html` como `Asset` GUIA, descargable y, si hay `ruta_local`, copiada por el runner a `00_GUION/web/`.

**Aceptación**: para el corto de referencia, la guía generada tiene los 34 planos, las 5 partes, los mismos datos por ficha, las tres listas, los tres momentos y el animatic. Se comprueba al lado de la hecha a mano.

### 9.2 Animatic para DaVinci Resolve

El paquete (`PAQUETE_RESOLVE`) es un manifiesto JSON más las referencias a los assets. El runner local ejecuta los pasos que hoy hacen los scripts, en este orden. Cada paso es idempotente y se puede lanzar solo (`lightwake-local resolve <paso>`).

| Paso | Hoy | Qué hace |
|---|---|---|
| 1. Clips de viñeta | `hacer-animatic.py` | Cada viñeta activa pasa a ProRes 422 Proxy 1080p con `zoompan` del 4 %, alternando hacia dentro y hacia fuera, y dura lo que el plano más 2 s de cola para ajustar el corte |
| 2. Voz | `hacer-animatic.py` | Tomas activas → WAV a 48 kHz en estéreo |
| 2b. Nivelar la voz | (a mano en el corto de referencia: `voz-nivel/`) | Cada toma a un LUFS común (`AjustesMezcla.voz_lufs`), para que la mezcla no dependa de cómo vino cada bloque |
| 3. Colocar la voz | `recolocar-voz.py` | El hueco de un bloque va del mínimo inicio al máximo fin de sus planos. Entra en `hueco.inicio + max(0, (hueco − duración) / 3)`, o en `hueco.inicio − adelanto_s` si tiene corte J. Se guarda como «voz colocada». Propuesto (ADR-029): una toma grabada en el estudio con desfase (`slot_offset_s`) no usa la regla: va donde se dijo, relativa a su hueco, y su voz colocada es su ventana de voz |
| 4. Arreglo de música | `arreglo-musica.py` | Segmentos: recorte, ganancia, fundidos y `adelay`, mezclados hasta `fin_contenido_s` (345 en el corto de referencia, no los 360 de `duracion`) |
| 5. Cama de música | `cama-musica.py` | Envolvente a 1 kHz: baja `duck_db` (o la del bloque) bajo cada voz colocada, con rampas en coseno antes y después, y se va del todo en los tramos SIN_MUSICA. Después un limitador |
| 6. Clips de sonido | `clips-sonido.py` | Cada cue se nivela a su LUFS objetivo con la subida limitada por `tope_subida_db`, en bucle si es más corto, con sus fundidos. Los EFECTO van a A2. Los AMBIENTE alternan entre A3 y A5 cuando se solapan |
| 7. Stock | `igualar-stock.py`, `colocar-stock.py` | LUT 3D de 33 puntos que iguala el clip a su viñeta (transferencia de media y desviación en Lab, fuerza 0,9, ratio entre 0,45 y 1,6). Clips en V2 con su LUT y color naranja |
| 8. Montaje | `montar-resolve.py`, `colocar-musica.py` | Importa la plantilla `_PLANTILLA Pro 4K25.drp` si el proyecto no existe, crea carpetas en el media pool y el timeline «Animatic vN», nombra las pistas y añade los clips y los marcadores |
| 9. Mezcla de referencia | `mezcla-animatic.py` | Voz contra el resto: mide la diferencia por bloque y el LUFS de los tramos con nombre, y saca un MP3 con `loudnorm` a −16 LUFS y −1,5 dB TP para la guía. **El informe se sube a la app** |

**Pistas fijas** (las del corto de referencia):

- Vídeo: V1 Viñetas y V2 Stock.
- Audio: A1 Voz, A2 Sonido real, A3 Ambiente 1, A4 Música y A5 Ambiente 2.

**Trampas conocidas de la API de Resolve**, comprobadas contra Resolve Studio 21.2 (26 nov 2026; detalle y razones en `docs/runner.md`):

- Las fotos añadidas al timeline ignoran `endFrame`. Por eso se convierten antes en clips ProRes con el movimiento ya hecho.
- **`endFrame` es exclusivo**: `startFrame=0, endFrame=49` coloca 49 fotogramas. Los scripts pasaban `round(d * FPS) - 1` y cada clip salía un fotograma corto (la nota de Cabárceno tenía razón). Está en `plan.end_frame`, con un test contra Resolve real (`LIGHTWAKE_REAL_RESOLVE=1`) y otro de `FakeResolve` con las mismas cifras.
- Los fotogramas de origen cuentan a la frecuencia propia del clip, y Resolve los pasa a fotogramas del timeline **redondeando hacia abajo**. Los WAV cuentan a la frecuencia que dicen tener (la del proyecto al importarlos), no a la del timeline.
- **Dos clips no se apilan en una pista**: el que se solapa pierde la cabeza, y uno que cae entero dentro de otro se pierde en silencio. Por eso el clip de viñeta se coloca solo con la duración del plano (la cola de 2 s queda como margen de origen, no en el timeline) y lo que se solapa (la toma de corrección sobre su toma madre, dos efectos) va a una pista extra (A6, A7… y V3…).
- El volumen de un clip no se puede tocar por la API. Por eso los WAV se premezclan con la ganancia y los fundidos ya aplicados.
- `SetLUT` solo acepta LUT dentro de la carpeta de LUT de Resolve: el runner copia los de fuera a `LUT/Lightwake/` y refresca la lista.
- `AddTrack("audio")` crea pistas mono: se piden estéreo. `AddSubFolder` cambia la carpeta actual, así que el media pool se rellena con `SetCurrentFolder`. Importar dos veces la misma ruta duplica el clip: se busca antes en el pool. `SetSetting("timelineFrameRate")` del proyecto solo vale mientras no hay timelines; después, el timeline pide `useCustomSettings`.

Los LUT de Martin («Martin - Caracter») y la plantilla DRP son **rutas de configuración del runner**, no del proyecto.

### 9.3 Formato de intercambio (`planos.json` v1)

Es el JSON del proyecto entero, versionado (`"formato": "lightwake/2"`; desde la 2 lleva, si se pide, los hilos de comentarios con sus personas por nombre y, para editores, correo; se importa con `POST /import/project` y la 1 se sigue leyendo). Sirve para tres cosas:

- Es lo que devuelve `ver_proyecto`.
- Es el contenido de las instantáneas.
- Es una exportación para tener una copia fuera de la base de datos.

Es compatible hacia atrás con el `planos.json` del corto de referencia: si se importa uno y se exporta con `compat=v0`, sale el mismo contenido (salvo el orden de las claves). Ese es el test de ida y vuelta de la fase 1.

---

### 9.4 Del tablero a un entregable (fase 4)

Para los trabajos de pago (dron y vídeo para clientes): un **dosier PDF** o una **presentación** generados desde un lienzo («Dosier»). Llevan visión, partes, viñetas, sitios con su mapa y el plan de rodaje con sol, sin notas internas ni costes. Se renderiza con la misma tubería de HTML a PDF que use la guía.

Decidido al construirlo (fase 5):

- **Dosier PDF**: HTML autocontenido (`lightwake_domain.dossier`, tema de la guía) que el worker pasa a PDF con **WeasyPrint** (BSD-3-Clause, fijado `>=70,<71`, solo en el worker; la imagen lleva Pango y una fuente). El trabajo es `generate_dossier` y el `Export` es `dossier_pdf`. Lleva portada, enfoque, partes con viñetas activas, sitios con coordenadas y ventanas de sol (sin mapa incrustado: no hay teselas sin red), permisos (sin contactos), personas (sin contactos) y referencias elegidas a mano, marcadas «Solo referencia». Una lista blanca de campos: nunca notas internas, porqués, prompts ni costes. Un proyecto privado también puede tener dosier, pero solo para el propietario y con «Privado» en cada página.
- **Selección con el cliente**: enlace firmado, de solo lectura y con caducidad (máximo 90 días), `/c/[token]`. Solo se guarda el hash (prefijo, sal y sha256) y se resuelve con el rol dueño; todo lo demás va con RLS. Se revisa la caducidad, la revocación y la privacidad en cada petición. El cliente marca favoritos y deja un comentario corto por plano, atribuido al enlace. Los proyectos privados no pueden tener enlace.

### 9.5 Formatos abiertos: JSON Canvas y OTIO (fase 6)

Dos copias que se generan al momento desde los datos actuales (sin `Export`, sin trabajo y sin guardar nada), en `lightwake_domain.services.open_exports`. Mismo permiso que la guía: lector o superior, nunca un cliente; un proyecto privado no tiene aquí una restricción extra porque el fichero va a quien lo pide, no a un enlace.

- **JSON Canvas 1.0** (jsoncanvas.org, MIT; `.canvas`, lo abre Obsidian). `GET /v1/projects/{ref}/exports/json-canvas` y la herramienta `export_json_canvas`. Las partes y los grupos son `group` (la especificación no tiene padre: un grupo contiene lo que cae dentro de su caja, y van primero porque el orden es el z-index); los planos son `text` en Markdown con código, qué y realidad (color 1 a 4 según la realidad); localización, documento, permiso, nota y vista en vivo son `text`; los enlaces `http(s)` son `link` y las imágenes y ficheros son `file` con ruta relativa `assets/<id>.<ext>`; las aristas llevan el tipo como etiqueta y un color de los seis predefinidos. Se omiten los nodos fantasma de propuestas pendientes. Geometría en enteros, con las medidas por defecto de la disposición por partes. Es solo disposición: no se importa de vuelta.
- **OpenTimelineIO** (`.otio`). `GET /v1/projects/{ref}/exports/otio` y la herramienta `export_otio`. Una pista de vídeo con los planos con tiempos, otra con el material de archivo si lo hay, y pistas de audio de voz, música y sonidos (solo las que tienen clips). Sale del mismo manifiesto que el paquete para Resolve, así que la voz colocada, las tomas de corrección y los segmentos de música no se recalculan. Los segundos pasan a fotogramas **solo aquí** (ADR-016): cada frontera se redondea por separado (mitad hacia arriba) a los fotogramas del proyecto y la duración es la diferencia entre fronteras, para que el redondeo no se acumule; los huecos son `Gap.1` y lo que se solapa (correcciones sobre su toma, música que se pisa) pasa a una pista extra. Los medios se enlazan por nombre (`media/<nombre>`, o `file://` si el fichero vive en el Mac). Se escribe a mano (`Timeline.1`, `Stack.1`, `Track.1`, `Clip.2`, `Gap.1`, `Marker.2`, `ExternalReference.1`, `MissingReference.1`, `RationalTime.1`, `TimeRange.1`) en vez de añadir `opentimelineio`, que es una dependencia con ruedas nativas para una docena de registros; se comprobó una vez contra `opentimelineio` 0.18 y la lee sin avisos. Sale del animatic (planos con inicio y fin), no del orden de montaje de las tomas.

En la web están en `/p/:slug/exportar` («Formatos abiertos»).

---

## 10. Despliegue

Hay tres formas de desplegar (ADR-023):

1. **Desarrollo**: `docker compose` en el Mac, con postgres, api, mcp, worker, web y el emulador de GCS (fake-gcs-server). Claude Code se conecta al MCP por `localhost`.
2. **Autohospedaje** (cualquiera): `docker compose -f deploy/compose.yml up` con imágenes publicadas, un `.env` documentado y un proxy TLS a elección (Caddy o Traefik, con el ejemplo incluido). Basta un servidor pequeño.
3. **La instancia de Martin y las que hospede**: Kubernetes con Kustomize, como un proyecto anterior del autor:
   - `base` y `overlays`, una por instancia.
   - ArgoCD sobre un repositorio GitOps de cada instancia.
   - PostgreSQL con copia diaria y bucket para los medios.
   - **Dónde**: la instancia del autor corre en un clúster Kubernetes propio, con ArgoCD sobre un repositorio GitOps privado, PostgreSQL gestionado con copia diaria, secretos por External Secrets e identidad de Google por Workload Identity Federation, sin claves. Esos valores son de cada instancia y no están en este repositorio: la overlay `deploy/kustomize/overlays/example` es la plantilla.
   - **Cómo se despliega (ADR-041)**: Push a `develop` → imágenes candidatas `vX.Y.Z-rc.N-<sha>` y stg; merge de `develop` en `main` → la promoción vuelve a etiquetar **la misma imagen** que verificó stg y fija pro, sin reconstruir. Esos workflows viven en un repositorio privado de la instancia; aquí quedan los scripts de planificación. Detalle y vía manual (`task release`) en `docs/releases.md`.

Común a todas:

- **Imágenes**: `api`, `mcp`, `worker` y `web` (más `local`, el runner, como paquete de uv), multiarquitectura (amd64 y arm64). El CMD de la API y del MCP es Granian.
- **Worker**: una réplica, con estrategia Recreate. **MCP**: sin estado y escalable.
- **Configuración**: solo por variables de entorno documentadas. Los secretos van en el gestor de cada cual; en la instancia de Martin, sealed-secrets o external-secrets y Workload Identity, nunca claves de cuenta de servicio.
- **Copias**: un `pg_dump` programado más el almacenamiento de objetos, con su guía de restauración.
- **Recursos orientativos**: la API y el MCP con 100m y 256Mi; el worker con 200m y 512Mi; la web con 50m y 128Mi.

---

## 11. Hoja de ruta

### Fase 0A: especificación (este documento)

- [x] README, CLAUDE.md y AGENTS.md.
- [ ] Martin revisa, elige el nombre y contesta las preguntas abiertas.
- [x] ADR iniciales en `docs/adr/`, un fichero por decisión (hay hasta el ADR-033).

### Fase 0B: diseño completo en Pen

**Objetivo**: todas las pantallas del §6.0 diseñadas y aprobadas por Martin. **Hasta entonces no se escribe código de la app.**

- [x] `DESIGN.md` a partir del del proyecto anterior, con su sección de divergencias (§1.A).
- [x] Diseño completo (22 nov 2026): el sistema de diseño y sus componentes, E1 a E21 y M1 a M7, con datos de ejemplo. El documento vivo está en Pencil (`storyflow.pen`), con copia en `design/lightwake.pen` y capturas en `design/capturas/`.

**Lo que ha salido del diseño y hay que llevar al modelo o validar**:

- **El permiso no siempre es una entidad.** En `planos.json`, el permiso del plano 1.5 es un párrafo entero (ENAIRE y el Parque Natural de las Dunas de Liencres). El importador tiene que separar la entidad de la nota, y un plano puede tener varias entidades.
- **El estado de una localización** se muestra como el peor de sus planos: el barrio del puerto sale «por comprobar» por el 5.3. Es una propuesta; pendiente de validar.
- **«Antes de salir» con casillas** en la guía, guardadas en el móvil como lo rodado. Es nuevo respecto a la guía hecha a mano.
- **Plan del día (M6)**: necesita que los planos tengan la `VentanaRodaje` estructurada y una regla de choques, por ejemplo dos planos que piden la misma hora en sitios distintos.
- **Generaciones importadas sin coste.** Las del corto de referencia entran desde `generaciones.json` sin importe, porque entonces no se apuntaba.
- **Valores de ejemplo** en el diseño: el gasto y el tope, el proyecto de foto, las fotos de scouting y las coordenadas de la Plaza de la Esperanza (aproximadas). Todo lo demás son datos reales del corto.
- [ ] Repaso cruzado con el modelo: cada campo de una pantalla existe en el §2 y cada campo del §2 se ve en alguna pantalla. Lo que no cuadre se corrige aquí, antes del código.
- [x] **Diseño aprobado por Martin el 22 de noviembre de 2026.**
- [x] **Ampliación aprobada por Martin el 22 de noviembre de 2026**: el lienzo completo (E22–E26), equipo y acceso (E27), biblioteca de referencias (E28), E8 en claro, la entrada con SSO e idioma (E1) y el ángulo en el resumen (E3).

**Criterio de salida**: Martin aprueba el diseño completo.

### Fase 1: datos, MCP y guía de rodaje

Empieza cuando el diseño está aprobado. El esqueleto **se copia** del proyecto anterior (§1.A), no se escribe desde cero.

**Objetivo**: Claude construye un proyecto entero por MCP, y la app genera la guía de rodaje.

**Entregables**:

- [x] Esqueleto del monorepo copiado del proyecto anterior: workspace de uv, `Makefile` (migrado después a Task, ADR-045), `ruff.toml`, ratchet de ty, pre-commit, `docker-compose`, CI y `.env.example` (§1.A).
- [x] `packages/shared-domain` con entidades, servicios, repositorios y enums. Migración inicial con **todo el modelo**, también lienzo y sonido, para que sirva a las dos vistas desde el principio.
- [x] Motor de sol con tests dorados (§4.1).
- [x] Importador del `planos.json` v0 y de sus ficheros, probado con un fichero **sintético** de la misma forma (`fixtures/example`). Nada del corto de referencia ni del vídeo privado en el repositorio.
- [x] `apps/mcp` con lectura, escritura, medios y generaciones, lienzo (solo datos), instantáneas e importación. Incluye `tides` (sin fuente configurada responde «compruébalo»), `register_asset`, `promote_note`, `prepare_resolve_package`, `list_criteria` y `generate_guide` real.
- [x] `apps/worker` con la cola, `descargar_generacion`, `medir_audio` y `generar_guia`.
- [x] Plantilla de la guía (`lightwake_domain/templates/guide.html`) con tema por proyecto, sala del animatic (M1) y variante de foto (M5). Con el carril de música (segmentos de la pieza activa menos los tramos SIN_MUSICA) y los créditos del pie (documentos FUENTE y música que suena, con su licencia).
- [x] `apps/api` mínima: salud, auth, descargas de exportaciones y lo que necesite el MCP.
- [x] `apps/web` mínima según el diseño aprobado: E1, E2 y E16, y la guía M1 a M5.
- [x] Stack local con `docker compose`.

**Criterios de aceptación**:

1. Importar un `planos.json` v0 sintético con todos los campos sin perder nada: exportar con `compat=v0` da el mismo fichero. En local, si el SSD está montado, un test opcional hace lo mismo con el corto real (y en la CI se salta).
2. La guía generada para el proyecto de ejemplo tiene todas las secciones de la hecha a mano (§9.1), funciona a 390 px y no carga nada de la red. En local se compara también con la del corto de referencia.
3. Claude crea desde cero un proyecto de prueba (público e inventado) **solo por MCP**, con partes, planos, sitios con coordenadas, permisos, realidad y viñetas registradas, y saca su guía.
4. El sol coincide con el script original en las fechas de prueba y acierta el horario de verano.

**Estado de los criterios** (22 nov 2026):

- CA1, ida y vuelta de `planos.json`: hecho con el fixture inventado; el test opcional con un fichero real se activa con `LIGHTWAKE_REAL_PLANOS_JSON=<ruta>` y se salta si no existe.
- CA2, guía: tests de todas las secciones del §9.1, del tema por proyecto, de 390 px y de que no carga nada de la red, con comprobaciones estáticas del HTML (sin navegador sin cabeza en el repo). La comparación con la guía del corto de referencia queda para local.
- CA3, proyecto de prueba solo por MCP: hecho.
- CA4, sol: motor propio validado contra astral en todo el mundo (ecuador, hemisferio sur, sol de medianoche, noche polar, cambios de hora y línea de cambio de fecha); ya no depende del script del corto (ADR-027).

### Fase 2: el lienzo completo (lo primero, decidido el 22 nov 2026)

Contrastado con el código el 23 nov 2026: marcada solo la casilla que existe y funciona.

- [x] Lienzo completo (§6.3): 14 tipos de nodo (`packages/canvas-ui`), vistas vivas, zoom semántico (la ficha se reduce a código y color por debajo de 0,45), soltar ficheros, selección en lote (`BatchBar`) y SSE (`GET /v1/projects/{ref}/canvas/events`).
- [x] «Pide al lienzo» y panel de la IA con propuestas (`PropuestaIA`), criterios de director y aceptación por cambios. Asistente con contexto: Claude por la API con las claves del espacio, un especialista por etapa, hallazgos anclados y respuesta NDJSON (ADR-019, ADR-024, ADR-025). De una frase al tablero entero (E25) y lote de viñetas con referencias de estilo (E24).
- [x] Ángulo del proyecto (en el resumen E3), planos imprescindibles (`essential` en el plano, §6.5), personas y biblioteca de referencias con buscador visual integrado (`/referencias`, ADR-026).
- [x] Ficha del plano y edición sobre los mismos servicios (`ShotSheet`, inspector del lienzo, versiones de viñeta).
- [x] Logo Arco (barras laterales, entrada, iconos y cabecera de la guía), con tamaños ópticos de 16, 32 y maestro; y escala de la interfaz con un único ajuste en `rem` (`DESIGN.md` §3).

### Fase 3: cadena guiada, páginas, colaboradores

- [x] Páginas `/p/:slug`, `/cadena`, `/planos`, `/sitios` (MapLibre, ficha de sitio y scouting), `/permisos`, `/textos`, `/instantaneas`, `/exportar`, `/dia` y `/gasto`.
- [x] Colaboradores (E27): miembros, roles, invitaciones y entrada configurable (Google con One Tap, GitHub, OIDC y enlace mágico). SAML aparcado (24 nov 2026): solo haría falta si otra organización autohospeda la plataforma.
- [x] Fuente de mareas (ADR-037, migración 0037): tablas del IHM por puerto, con `TIDES_NETWORK_ENABLED`; sin fuente sigue el «compruébalo». Falta que el dueño verifique las horas contra una tabla impresa.
- [x] Claves de IA por espacio (E20b, ADR-024): cifradas, con prueba gratuita de lectura. Ajustes del espacio E20, tokens MCP por persona y OAuth 2.1 del MCP.
- [x] Plan del día (M6) con choques y tiempo, e importación del progreso de la guía.
- [x] Catálogo de equipo (ADR-031, migración 0036, `/material`): modelos, piezas, kits, equipo por plano, lista «antes de salir», mantenimiento y autorrelleno de la ficha técnica con IA (E65).
- [x] Normativa de dron, notas privadas y búsqueda entre idiomas (ADR-032, migración 0035): permiso de dron, piloto y seguro validados por régimen.
- [x] Corpus de cine y «Saber de cine» (ADR-030, migración 0033): pgvector con embeddings locales, `/saber-de-cine`, fuentes oficiales y `search` por MCP.

### Fase 4: sonido y animatic

- [x] `/sonido`: voz, tomas, música con segmentos, cues, tramos y marcadores sobre la línea de tiempo (E15), con la envolvente de ducking.
- [ ] `apps/local` con los pasos 1 a 9 del §9.2 y la plantilla DRP (`--template`): `RealResolve` probado de punta a punta contra Resolve Studio 21.2 el 26 nov 2026 (animatic, montaje y marcadores de clip); `FakeResolve` modela lo medido. Falta que Martin vea el animatic en Resolve a ojo.
- [x] Mezcla de referencia en la guía: la guía lleva el `<audio>` sincronizado con el animatic. Con el carril de música (segmentos de la pieza activa menos los tramos SIN_MUSICA) y los créditos del pie (documentos FUENTE y música que suena, con su licencia).
- [x] Estudio de voz como en el doblaje español: takes pautados, dirección de voz, grabar en el navegador sin pérdida (OPFS y entrada sobre una toma), sala de control y tomas ([docs/estudio-de-voz.md](docs/estudio-de-voz.md), ADR-029). Construido y fusionado; diseño E50 a E53 aprobado por Martin el 24 nov 2026.
- [x] Originales intactos y derivadas medidas en el worker (ADR-028, migración 0031).

### Fase 5: generar y entregar

- [x] Adaptadores de proveedores con presupuesto, aprobación, tope por espacio y la página `/gasto`: imagen (Gemini), voz, música y efectos (ElevenLabs; música también con Lyria por Vertex, ADR-039). Falta la prueba en vivo de música y efectos con una clave de espacio real, y que Lyria esté permitido en la pasarela (hoy 403).
- [x] Botones de viñeta, voz, música y efecto, y viñetas en lote con el estilo de las referencias: viñeta (E9), lote (E24), voz por el estudio, música y efecto desde `/sonido` (ADR-039).
- [x] Dosier PDF, presentación y selección con el cliente (§9.4): worker `dossier`, enlace `/c/<token>` y panel de exportación. Falta que lo revise el dueño.

### Fase 6: scouting, vuelta del rodaje y montaje

- [x] Scouting desde fotos (§4.3) con botón (`POST /projects/{ref}/scouting`, `/sitios/scouting`).
- [x] Importar el progreso de la guía y el plan por día afinado (`ProgressImport`, `/dia/<fecha>`).
- [ ] **Lienzo de montaje**: pantalla `/montaje`, tomas con puntuación y metáfora, orden en `shot_takes` (migración 0030), `rushes` y `conform` en el runner. Falta probarlo con rushes y un Resolve reales.
- [x] Exportación a JSON Canvas y a OTIO (§9.5), con botones en `/exportar`.
- [x] Campos propios de foto (migración 0039): orientación, tomas (1 a 99), destino de entrega y tamaño, en la ficha, el lienzo, la guía, el dosier, el plan del día y el MCP; los proyectos de vídeo los ignoran.

#### Lienzo de montaje: especificación (construido; `DESIGN.md` §6c lo da por aprobado el 22 nov, **Martin debe confirmarlo**)

Recorrido: el runner saca de los rushes (una carpeta, o los marcadores de DaVinci) **un fotograma por toma** y lo sube con los datos de la toma; en `/p/<slug>/montaje` se puntúan las tomas, se marcan las mejores, se ordenan arrastrando y se anota la metáfora visual de cada una; «Preparar conformado» congela el orden en un paquete y da el comando con el que el runner construye en Resolve un timeline en ese orden.

- **Dominio**: `ShotTake` (tabla `shot_takes`, con `workspace_id` y RLS). Una fila por toma de vídeo: plano (opcional, por código), referencia de origen tal como la informa el runner (`source_ref`, nombre de clip o ruta), nombre del clip, entrada y salida en segundos (`NUMERIC(9,3)`), puntuación 0 a 5, marca de «mejor», nota, metáfora, miniatura (`Asset`) y posición en el montaje. La clave de idempotencia es `(proyecto, source_ref, entrada, salida)`: volver a subir el mismo informe actualiza el fotograma y no pisa lo que Martin puso a mano (puntuación, mejor, notas).
- **Orden del montaje**: columna `montage_pos` de `shot_takes` (nulo = fuera del montaje). Se descarta guardarlo en el lienzo: el orden alimenta el conformado de Resolve, es un dato y no una disposición, y en una columna no puede apuntar a una toma borrada ni quedar desfasado. El lienzo sigue siendo solo disposición. Marcar una toma como mejor la añade al final; quitar la marca, la saca.
- **Privacidad de rutas**: la ruta de origen no sale por ninguna lectura web ni MCP (solo `clip_name`). La recibe únicamente el runner, al pedir el paquete de conformado (editor o propietario, dentro del espacio por RLS). De los rushes solo se sube el fotograma que el propio runner saca, nunca el vídeo; y las tomas no se comparten con el cliente (`/c/<token>` y el dosier no leen tomas), ni salen de un proyecto privado.
- **Runner** (`apps/local`, dry-run por defecto, `--execute` para escribir):
  - `rushes --package <id|manifiesto> (--folder DIR | --markers FICHERO.json | --resolve)`: lista las tomas, saca un fotograma con ffmpeg (lista de argumentos, nunca shell) en el medio de la toma, y sube fotogramas y datos a `PUT /v1/runner/rushes/<proyecto>`. El plano se deduce del código al principio del nombre del fichero (`1.1_toma2.mov`) o del marcador.
  - `conform --package <id|manifiesto> [--timeline NOMBRE]`: pide el paquete de conformado (congelado al pulsar «Preparar conformado») y construye el timeline en Resolve por el `ResolveAdapter`, en el orden del montaje. Los fotogramas de origen salen de la frecuencia de cada clip (se mide con ffprobe al ejecutar) y los de grabación de la del timeline; la toma conserva su sonido. `endFrame` es exclusivo (medido, `plan.end_frame`); `RealResolve`, incluida la lectura de marcadores de clip (`--resolve`, relativos al inicio del clip), está probado contra Resolve Studio 21.2. El cursor sigue lo que Resolve coloca de verdad (un clip de otra frecuencia cae en fotogramas enteros), y los marcadores van donde empieza cada toma.
- **API**: `PUT /v1/runner/rushes/{proyecto}` (multipart), `GET /v1/projects/{ref}/takes`, `PATCH /v1/projects/{ref}/takes/{id}` (puntuación, mejor, nota, metáfora), `GET` y `PUT /v1/projects/{ref}/montage`, `POST /v1/projects/{ref}/montage/conform` (congela el paquete) y `GET /v1/runner/conform/{id}` (lo lee el runner).
- **Instantáneas**: restaurar una instantánea recrea las partes y los planos, así que las tomas quedan sin plano asignado (conservan puntuación, mejor y orden); las tomas no van en `planos.json`.
- **Web**: pantalla `/p/<slug>/montaje` (borrador en `DESIGN.md` §6c). No es React Flow: una tira ordenable de las mejores tomas, mucho más sencilla de usar y de probar; si Martin prefiere verla como nodos del lienzo, se añade un nodo «toma» de solo lectura después.

### Fase 7: entrada fácil y capturar desde cualquier sitio (decidida el 28 nov 2026)

Sale de comparar Lightwake con Milanote: allí se empieza en un minuto con una plantilla, se guarda desde cualquier web o desde el móvil, y se dibuja a mano en una tarjeta. Aquí hacemos mucho más, pero un proyecto vacío intimida. **Regla de siempre**: cada pantalla nueva se diseña en `design/lightwake.pen` y Martin la aprueba antes del código. El contenido de ejemplo es inventado, nunca material personal.

Orden propuesto (Martin puede cambiarlo):

1. [ ] **Responsive de toda la web**: barrido de todas las páginas (unas 40) a 375, 768, 1024 y 1440 px, con la lista de fallos y los arreglos. No hace falta diseño nuevo: se corrige contra el aprobado (`DESIGN.md`). Los anchos los decide el contenedor y en el móvil la información va en 2D y sencilla.
2. [ ] **Curva de entrada y plantillas** (misma superficie, el proyecto vacío): galería de plantillas al crear un proyecto (corto, documental, anuncio, vídeo familiar, sesión de foto, videoclip…), cada una con brief, partes, planos de ejemplo, criterios, lista «antes de salir» y lienzo colocado; un recorrido de primeros pasos que se puede saltar; estados vacíos que dicen qué hacer en cada página; y un proyecto de ejemplo para explorar sin miedo. Primero comprobar si el importador y `fixtures/example` pueden servir de motor.
3. [ ] **Contrato de captura** (ADR nuevo): un único punto autenticado, «manda esto a mis referencias o a un proyecto» (enlace, imagen, texto, vídeo corto), que usan el clipper y la app móvil. Decide el acceso (OAuth del MCP o un token propio de captura, nunca el de runner), los límites y el destino (bandeja de entrada del espacio o referencias de un proyecto o plano).
4. [ ] **Clipper del navegador**: extensión de Chrome y Firefox para guardar la página, una imagen o un fragmento en Referencias, con proyecto y plano opcionales. Reutiliza lo aprendido con la extensión de Aerset (el login dentro de `launchWebAuthFlow` no comparte sesión: conservar `redirect_uri`).
5. [ ] **App móvil de captura (Expo, iOS y Android)**: compartir desde cualquier app (Instagram, fotos, Safari) a Lightwake, foto de scouting con GPS y rumbo, nota de voz rápida, y ver la guía de rodaje sin conexión. Sencilla, sin 3D. Necesita build nativo (dev client), no Expo Go, y dependencias en su última versión estable. Pendiente de Martin: nombre e identificador de la app, cuentas de Apple, Google y EAS, y si vive en este repositorio público.
6. [ ] **Boceto a mano en el lienzo**: un tipo de nodo nuevo para dibujar con ratón, lápiz o dedo (trazos vectoriales guardados como datos, exportables a PNG y a JSON Canvas), útil para encuadres y planos de planta. Antes de dimensionarlo, revisar lo que toca un tipo de nodo nuevo: modelo, API, tiempo real, exportaciones, MCP y guía.
   - **Hecho**: nodo `sketch` con trazos vectoriales en `content` (versión 1; puntos `x, y, presión` enteros en un espacio de 1000 de ancho; colores como NOMBRE de token; límites 400 trazos, 1500 puntos por trazo y 20000 en total, validados por Pydantic en `lightwake_domain.sketch`), `perfect-freehand` (MIT) para pintar, lápiz, goma, deshacer y cuatro tintas. Tableta primero: presión del Apple Pencil, muestras fusionadas y predichas, rechazo de palma (con un lápiz a la vista el tacto mueve el lienzo en vez de dibujar), botones de 44 px abajo en pantalla táctil; el móvil (menos de 768 px con dedo) dibuja a pantalla completa (Pen M99a-c, barra de dos filas abajo, exportar como hoja inferior) e ignora un segundo dedo mientras dura el trazo. El editor web guarda con `PATCH /canvas/nodes/{id}/sketch` solo lo que cambió (trazos y textos añadidos o borrados, conocidos por su valor; título, papel y alto si cambian) y el servidor lo fusiona con lo guardado en ese momento, con la fila bloqueada: dos personas dibujando a la vez conservan sus trazos, la goma solo quita lo que su persona vio, deshacer solo deshace lo propio y lo que otro guarda entra en la página abierta. `PUT` (el dibujo entero, gana la última escritura) sigue para la app nativa y clientes viejos. Avisa por el canal en vivo y el MCP lo lee y lo crea con `place_on_canvas`.
   - **JSON Canvas 1.0 no tiene nodo de dibujo y la exportación es un solo JSON sin ficheros al lado**, así que el boceto sale como nodo `text` («Boceto: título (n)», con n = número de trazos). Exportar a PNG y SVG y el texto dentro del boceto ya están en el editor. Pendiente: los planos que enlaza el boceto («V1 · V4» del diseño) y la guía.

Ya existe la búsqueda de Pexels dentro de Referencias (E91), así que la parte «stock» de capturar ya está cubierta.

### Publicación open source (cuando haya nombre y fase 1 estable)

- [ ] Nombre y marca comprobados, dominio y repositorio público con AGPL-3.0. Hay `LICENSE`, cabeceras SPDX y `docs/naming.md`; falta la búsqueda de marca (la hace Martin).
- [ ] **Quitar lo personal antes de publicar**: la especificación usa el corto de referencia como ejemplo y tiene que pasar a usar el proyecto inventado (o publicarse sin el §0 ni los ejemplos). El diseño se rehace con datos inventados. **Antes de publicar, el repositorio público sale de un historial limpio**: un nuevo `git init` o un squash, porque el reflog local aún guarda el primer commit con las viñetas. Sin hacer.
- [ ] Documentación pública en inglés: instalación (`docs/self-hosting.md`), configuración y copias (`docs/backup-restore.md`), más `CONTRIBUTING`, `SECURITY` y `CODE_OF_CONDUCT`, hechos. Falta la guía de SSO paso a paso.
- [ ] `deploy/compose.yml` probado en un servidor limpio, e imágenes publicadas: `scripts/smoke_deploy.sh` lo prueba en una pila desechable, por HTTP y en loopback. Faltan el servidor limpio y las imágenes públicas (`ghcr.io/OWNER`).
- [ ] Fase B de espacios (varios por instancia, con RLS) solo si hace falta. Todo lleva `workspace_id` y RLS desde el principio; falta el selector de espacios.

### Estado al 28 nov 2026

Producción en `https://lightwake.app`: **api 1.13.0, web 1.11.1, mcp 0.22.0, worker 0.22.1**. SemVer por servicio desde la 1.0.0: patch para arreglos, minor para funciones, major para lo incompatible (`!` en el commit).

**Lo que hay** (además de lo de las fases 1 a 3 y 6):

- **Brief e imprescindibles** (§6.5, 0047, E80–E82): tabla `project_briefs`, página del brief, «Ordenar con el asistente» con propuesta por campo y coste registrado, nodo vivo del lienzo, tarjeta en la guía móvil, y el contador y el filtro de imprescindibles en el plan del día y en la guía. En producción desde la 1.8.0.
- **Colaboración** (ADR-038): acceso por proyecto y equipos (0043), regla de gasto, Compartir y Equipos (E72–E74), presencia en el lienzo y en las fichas con cambio ajeno (E70–E71, E75), comentarios con @menciones, notificaciones con «Aprobar y generar» y actividad (0044, E76–E79), «Reconectado · N cambios nuevos» y correo por SMTP (apagado hasta configurar `SMTP_URL`/`SMTP_FROM`).
- **IA**: asistente redimensionable con Markdown, herramientas de lectura, hilos, `/` y `@` guardados (0042, 0045), cifras siempre de las herramientas; música con Lyria en Vertex y efectos con ElevenLabs (ADR-039), con presupuesto y aprobación.
- **Producción**: portada de proyecto (0040), campos de foto (0039), foto del material por fichero o enlace, sitios completos con mareas y plan del día por sitio, sonido que se escucha, mezcla de referencia subida por el Mac, runner con `uvx` desde `/runner/simple/`.
- **Asistente sobre Pydantic AI** (ADR-040, 1.7.0): formato OpenAI contra LiteLLM (`/v1/chat/completions`), metadatos por petición (proyecto, especialista, persona) para LiteLLM y Lens, errores de guardrail con texto propio.
- **Dominio y acceso** (1.9.0): `lightwake.app` público; `www`, `app` y el host antiguo redirigen. Alta cerrada a desconocidos (propietario, invitación o dominio permitido) y límites en `/api/auth` y `/oauth`.
- **Calidad**: `task verify` (y el CI) cubren Python y la web (biome, tipos y tests).
- **Desde el 26 nov** (api 1.10–1.13, web 1.9–1.11, mcp y worker 0.19–0.22): trazas del asistente en Lens con enlace desde cada respuesta para el propietario; prompts y guardarraíles gestionados en LiteLLM (enmascarado de datos personales, bloqueo de secretos sin guardar el texto rechazado); pulgares con nota, menú de detalles y página de calidad (ADR-042); rediseño de Ajustes y Referencias; entrada con Google arreglada en el móvil; y memoria del worker contenida (jemalloc, renders en un proceso aparte, libvips a 2 hilos: pico de 442 MB con una imagen de 6000x4000, antes 1,6–1,9 GB), con el pod a 256Mi de reserva y 1Gi de límite.

**Pendiente, por orden de importancia**:

1. **Fase 7** (entrada fácil y captura): responsive de toda la web, plantillas y primeros pasos, contrato de captura, clipper, app móvil y boceto a mano, en ese orden.
2. **Probar contra el mundo real**: rushes con tarjeta y ffmpeg, `RealResolve` (ver el animatic a ojo y el conformado del lienzo de montaje) y la skill de sincronización con Resolve.
3. **Correo**: credenciales SMTP y remitente verificado (SPF, DKIM y DMARC). Sin ellos, invitaciones y avisos solo se ven dentro de la app.
4. **Generación en vivo**: música y efectos con una clave de espacio real, y permitir `lyria-002` en la pasarela (hoy 403).
5. **Mareas**: contrastar con una tabla impresa (ADR-037).
6. **Publicación**: historial limpio, quitar lo personal, imágenes públicas, servidor limpio, guía de SSO y selector de espacios (fase B).

**Depende de Martin**: probar en vivo lo nuevo, la primera invitación real, la clave de ElevenLabs en Ajustes, la marca (`docs/naming.md`), revisar el dosier, confirmar el diseño del lienzo de montaje, ver el animatic en Resolve y dar el sí antes de cualquier gasto de IA.

---

## 12. Arranque

```bash
uv sync --all-packages && pnpm install
cp .env.example .env
task up                      # solo la infraestructura: postgres (127.0.0.1:5440) y el emulador de GCS
task migrate                 # alembic upgrade head (como rol dueño)
uv run python -m lightwake_api.scripts.import_v0 fixtures/example/planos.json   # opcional: proyecto de ejemplo
task run-api                 # API en http://127.0.0.1:8100
task run-mcp                 # MCP en http://127.0.0.1:8101/mcp
task run-worker              # worker de trabajos
task run-web                 # web en http://localhost:4321
```

La importación necesita que la instancia ya tenga propietario (entra una vez en la web, o usa `DEV_AUTH_BYPASS=true`, que crea el usuario de desarrollo al primer acceso). Corre con el rol de aplicación dentro del espacio de trabajo, así que el RLS se aplica.

Para levantar todo en contenedores (api, mcp, worker y web, con la base ya migrada): `task up-full`, que equivale a `docker compose --profile full up -d --build`. `task down` lo para. `task up` no arranca los servicios de la aplicación a propósito: en el día a día corren en el anfitrión con `task run-*`.

Las URL son: web en `http://localhost:4321`, API en `:8100` y MCP en `:8101/mcp`. Para Claude Code:

```bash
claude mcp add --transport http lightwake http://localhost:8101/mcp --header "Authorization: Bearer $MCP_API_KEY"
```

Las órdenes usan [Task](https://taskfile.dev) (`brew install go-task`; `task --list` las enseña todas). Calidad: `task verify` (ruff, ty, pytest y el typecheck de la web) es igual que la CI; `task test-dbs` crea las bases de test locales (una por checkout/worktree, con sufijo; `task test-dbs-prune` borra las de worktrees desaparecidos).

---

## 13. Preguntas abiertas

1. ~~**Nombre**~~ **Decidido**: Lightwake (ver la 19).
2. ~~**Python**~~ **Decidido**: 3.15, como el proyecto anterior.
3. ~~**Medios**~~ **Decidido** (ADR-010, ADR-028): lo ligero va a Google Cloud Storage con los originales intactos y derivadas medidas en el worker; los medios de cámara se quedan en el SSD y el runner local los referencia. Pregunta original (ADR-010): ¿te vale que viñetas, voces y scouting vayan a un bucket y los medios de cámara se queden en el SSD, referenciados por ruta?
4. ~~**Despliegue**~~ **Decidido**: en el clúster desde el principio; con stg y pro por ramas (ADR-041) y público en `lightwake.app`. Pregunta original: ¿solo local en las fases 1 a 3, o desde el principio en el clúster (namespace del proyecto anterior u otro) para usar el conector de claude.ai y abrir la web desde fuera?
5. ~~**Anclaje del sonido**~~ **Decidido**: manda el tiempo; `/sonido` coloca voz, música, cues, tramos y marcadores sobre la línea de tiempo y el plano es un ancla para listar. Pregunta original: pediste el sonido «por plano», pero en el corto de referencia los ambientes cruzan planos (`amb-vagon` va de 13 a 56 s) y la música va por segmentos. La propuesta es que el **tiempo mande** y que el plano sea solo un ancla para listar. ¿De acuerdo?
6. ~~**Mareas**~~ **Decidido** (ADR-037): tablas del IHM por puerto; falta contrastarlas con una tabla impresa. Pregunta original: ¿qué fuente? Hay que investigar Puertos del Estado y el Instituto Hidrográfico (API, condiciones y cobertura). ¿Basta con la costa o necesitas más?
7. **Scouting desde fotos** (construido según el §4.3: EXIF, sitio más cercano, sol y propuestas con un botón; falta que Martin lo valide con fotos reales): ¿qué esperas? Solo situar la foto (GPS, sol y localización), también que la IA proponga planos desde la foto, o comparar la foto con la viñeta.
8. ~~**Proveedor de imágenes**~~ **Decidido**: Gemini a través de LiteLLM y Vertex, con presupuesto, aprobación y tope por espacio (`/gasto`). Pregunta original: ¿seguimos por flujos de ElevenLabs como en el corto de referencia o usamos la API de Gemini directa? ¿Con qué tope de gasto al mes?
9. ~~**Equipo**~~ **Decidido** (ADR-031): catálogo en `/material` con kits, equipo por plano y lista «antes de salir». Pregunta original: ¿la cámara y la óptica siguen como texto libre o quieres un catálogo (Z50II, Tamron 100-400, Osmo Pocket 4, drones…) que alimente la lista de antes de salir?
10. **Material personal**: ¿se importa a la app como proyecto PRIVADO, o se queda fuera? En los dos casos nunca sale como ejemplo.
11. ~~**Progreso de la guía**~~ **Decidido por ahora**: vive en el móvil y se importa (`ProgressImport`); la sincronización queda para cuando haga falta. Pregunta original: ¿basta con que viva en el móvil y se importe a mano (fase 5), o quieres sincronizarlo, lo que exige estar desplegado y tener cobertura?
12. **Audio de la guía**: ¿la mezcla va incrustada (un solo fichero de unos 6 a 10 MB) o junto al HTML (dos ficheros)? Resuelta al construirla: incrustada, y mono a 64 kbps para que sean ~3 MB (§9.1).
13. **Foto**: ¿qué campos propios necesitas en un plano de foto, más allá de orientación, tomas y entrega? Mejor decidirlo con el primer proyecto de foto real.
14. ~~**Aspecto de la app**~~ **Decidido el 21 de noviembre de 2026**: la base del proyecto anterior (neutros, Space Grotesk 600, DM Sans y JetBrains Mono) más un solo acento propio, azul petróleo, reservado a lo vivo. La app va en oscuro por defecto. El nombre provisional era «Rodajes»; el definitivo es Lightwake (docs/naming.md).
15. ~~**Idioma del código**~~ **Decidido**: inglés en el código, la API, el MCP y los commits; la interfaz, en español e inglés.
16. ~~**Ficheros de Aerset**~~ **Ya no aplica**: el esqueleto se copió al arrancar. Pregunta original: ¿cuál es el repositorio vivo del que copiar (un espejo de builds no sirve, y una copia sincronizada en la nube no es fiable)?
17. ~~**Diseño**~~ **Decidido** (24 nov 2026): un solo fichero, `design/lightwake.pen`, en el checkout principal y fuera de git. Pregunta original: el documento vivo está en Pencil (`~/.pencil/documents/…/storyflow.pen`). Se propone renombrarlo cuando haya nombre, y en el repositorio hay una copia, `design/lightwake.pen`, con sus imágenes y las capturas en `design/capturas/`. ¿Te vale así?
18. ~~**Fixture público**~~ **Decidido (22 nov 2026)**: **nada del corto de referencia entra en el repositorio**, porque es personal. El ejemplo y los fixtures son un **proyecto inventado** (`fixtures/example`). Los tests contra el corto real leen del SSD solo si está montado y se saltan en la CI. El diseño (`design/`) se queda fuera de git porque usa sus viñetas.
19. ~~**Nombre**~~ **Decidido el 22 de noviembre de 2026: Lightwake** (docs/naming.md); la marca y los dominios los comprueba Martin. Antes: ahora corre más prisa, porque va a ser público. Hay que comprobar dominio y marca antes de publicar (§0).
20. ~~**Hospedar para otros**: si cobras, ¿lo haces fuera de la app, con factura aparte? El código no llevará pagos (ADR-002).~~ **Decidido el 28 nov 2026** (ADR-046, ADR-047 y ADR-048): tres ediciones (Comunidad AGPL, Enterprise en `ee/` y Cloud multiempresa en un repo privado), integraciones con interruptor por espacio (Aerset incluida) y facturación con Stripe solo en Cloud.
