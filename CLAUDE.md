# CLAUDE.md

Lightwake es una plataforma para preparar rodajes de vídeo y de foto con IA. Es open source (AGPL-3.0), autohospedable y este repositorio es **público**. Está en producción en `studio.lightwake.app`. Martin Collado es el dueño y quien decide.

- Especificación y hoja de ruta: [`README.md`](README.md). Decisiones: [`docs/adr/`](docs/adr/).
- Reglas de diseño: [`DESIGN.md`](DESIGN.md). Glosario español ↔ inglés: [`docs/glossary.md`](docs/glossary.md).
- Publicar: [`docs/releases.md`](docs/releases.md). Puntos de extensión: [`docs/extension-points.md`](docs/extension-points.md).

## Idioma

La conversación con Martin y la especificación interna van en español. El código, la API, las herramientas del MCP, los comentarios y los commits van en inglés, porque el proyecto es open source. La interfaz va en los dos idiomas por el catálogo de i18n: ningún texto visible se escribe a mano, tampoco los enumerados.

## Repositorio público

- Sin secretos, rutas personales ni datos privados. El material personal de Martin no sale en fixtures, ejemplos, capturas ni textos: los ejemplos son el proyecto inventado de `fixtures/example`.
- Cabeceras SPDX `AGPL-3.0-or-later`; en `ee/`, `LicenseRef-Lightwake-Commercial`. Una dependencia nueva necesita licencia compatible y techo de versión.
- Hay tres ediciones (ADR-046): Comunidad (esta base), Enterprise (`ee/`) y Cloud (repositorio privado `lightwake-cloud`, ADR-048). La base nunca importa `lightwake_ee` ni nada de Cloud, y no lleva planes, Stripe, cuotas ni back office. En vez de preguntar por la edición con un `if`, se usan los puntos de extensión.

## Diseño antes que código

Una pantalla nueva o un cambio visible se diseña primero en Pen y Martin lo aprueba. Si al implementarlo no encaja, se cambia antes el diseño. Todo está en un único fichero, `design/lightwake.pen`, que está fuera de git porque lleva material personal: se edita en el checkout principal, no en un worktree. Los `.pen` están cifrados y solo se abren con el MCP `pencil`.

Los colores salen de los tokens de `DESIGN.md`, en claro y en oscuro. Antes de escribir interfaz a mano se mira si hay un bloque de shadcn que sirva. El resultado se juzga en el navegador y en el móvil, como lo vería un extraño.

## Reglas del dominio

- La lógica vive en `lightwake_domain.services`. La API y el MCP son capas finas que llaman a esos servicios. `packages/shared-domain` no importa nada de `apps/*`.
- Los códigos visibles (`1.1`, `V4`) se calculan con la parte y el orden. Nunca se guardan como clave, porque cambian al reordenar; cada fila tiene su UUID.
- Los tiempos del montaje van en segundos (`Decimal`) y solo se pasan a fotogramas al exportar. Las horas de rodaje llevan la zona IANA de la localización, sin sumar desfases fijos.
- Lo que se puede calcular no se guarda como fuente de verdad: sol, códigos, voz colocada, permisos agregados.
- El lienzo es solo disposición: sus nodos apuntan a filas del dominio y nunca duplican sus datos. Se usa React Flow; tldraw no, por su licencia.
- No se inventan datos de realidad (horarios, teléfonos, permisos, mareas, coordenadas). Lo que no está comprobado se marca como pendiente de comprobar y se dice.
- Un proyecto privado no sale en nada que se comparta.
- Solo `apps/local` toca DaVinci Resolve, ffmpeg sobre el SSD y los medios de cámara.
- Los mapas usan teselas libres, sin MapTiler, para que cualquiera pueda autohospedarlo sin clave.

## Gasto en IA

Nada de pago sin presupuesto y sin un sí explícito de Martin. Ningún trabajo genera contenido de pago por su cuenta, ni por horario ni en cascada. Toda generación se registra con su coste estimado y real, y el resultado se descarga al momento porque las URL de los proveedores caducan. Las claves de IA son de cada espacio y van cifradas.

## Base de datos

- Las migraciones viven solo en `apps/api/alembic/` y son dueñas de todo el esquema, también de las tablas de Better Auth. Cada migración va sola en su PR.
- Toda tabla con `workspace_id` lleva `ENABLE` y `FORCE ROW LEVEL SECURITY` y su política. Las peticiones usan el rol `lightwake_app` dentro de `workspace_scope`. El rol dueño es solo para migrar y para resolver el inicio de sesión: conectar la app como `POSTGRES_USER` se salta el aislamiento.
- Todo servicio comprueba el rol del usuario en el espacio.
- La cola de trabajos está en PostgreSQL. No entran Redis, Celery ni otro broker; cambiar una pieza del stack necesita un ADR.
- Las escrituras del MCP van en lote y son idempotentes.
- Las cachés que se pueden recalcular (sol, mareas, tiempo) son tablas `UNLOGGED`, y su migración explica por qué.

## Comprobar un cambio

```bash
task up          # servicios locales
task verify      # lo mismo que el check obligatorio del CI: ruff, ty, pytest y la web
task test-dbs-prune DRY_RUN=1   # bases de test de worktrees que ya no existen
```

En la web, pnpm instala y Node ejecuta Astro, vitest y el clipper; Bun 1.5.0 ejecuta los tests de la web y la comprobación de tipos de `canvas-ui` (ADR-056).

Los tests usan un PostgreSQL real. Cada checkout tiene sus propias bases, así que varios agentes pueden probar a la vez. En un test, el nombre y la URL de la base salen de `lightwake_domain.testing` (`database_name`, `database_urls`), nunca escritos a mano; uno con base propia se añade a `scripts/test_dbs.sh`.

Hay cuatro pruebas que no se quitan porque fijan el comportamiento del producto: los valores de referencia del sol, la ida y vuelta de `planos.json`, la colocación de la voz y la envolvente de ducking.

## Git

- Rama de trabajo → PR a `develop` (despliega a stg) → PR de `develop` a `main` (promociona a pro lo mismo que se verificó en stg). Siempre con merge commit, sin squash.
- Commits convencionales en inglés: el tipo y los ficheros tocados deciden la versión de cada servicio (ADR-035).
- Los commits no llevan «Co-Authored-By» ni otra línea de atribución.
- Se commitea cuando Martin lo pide.
- En producción, Workload Identity en vez de claves de cuenta de servicio. Los secretos no van en git, en argv ni en ConfigMaps.
