# CLAUDE.md

> Reglas del proyecto para Claude Code. Léelo entero antes de tocar código. La especificación maestra está en `README.md`.

## Identidad

- **Nombre**: **Lightwake** (decidido por Martin el 22 nov 2026; ver docs/naming.md). Paquetes `lightwake_*`. La marca y los dominios están pendientes de comprobar por Martin.
- **Dueño**: Martin Collado (SRE sénior y desarrollador Python sénior).
- **Qué es**: una plataforma personal para preparar rodajes de vídeo y de foto con IA. Lleva proyecto, partes y planos con sitio real, sol, marea, permiso y estado de realidad; viñetas; voz, música y sonido; un lienzo y una cadena guiada; un servidor MCP; la guía de rodaje para el móvil; y el animatic para DaVinci Resolve.
- **Open source (AGPL-3.0) y autohospedable** (README ADR-002, ADR-020 y ADR-023). Va por fases. En la fase A, una instancia es un espacio con varios usuarios y roles. En la fase B, varios espacios por instancia con RLS. Martin es el primer usuario y quien decide. **Tres ediciones** (ADR-046): Comunidad (AGPL, esta base, un espacio, hasta 5 editores), Enterprise (`ee/`, licencia comercial) y Cloud (SaaS multiempresa en el repo privado `lightwake-cloud`, ADR-048). **Pagos, planes y Stripe solo en Cloud, nunca en la base.**
- **Idioma** (decidido el 22 nov 2026): la conversación con Martin y la especificación interna van en español. El código, los identificadores, la API, las herramientas del MCP, los comentarios y los **commits** van en inglés, porque es open source. La interfaz va en español e inglés por catálogos (ADR-021). El glosario del dominio (español ↔ inglés) está en `docs/glossary.md`.

## Estado

Diseño en Pen aprobado (22 de noviembre de 2026). Todavía no hay código. El diseño aprobado está en `design/lightwake.pen` y sus reglas en `DESIGN.md`, y manda en la implementación. El orden es fijo:

1. **Especificación** (`README.md`), revisada por Martin.
2. **Diseño completo de cada pantalla en Pen** (MCP `pencil`, en un único fichero, `design/lightwake.pen`, con todas las pantallas (nunca un `.pen` aparte por pantalla o por funcionalidad; está fuera de git porque lleva material de referencia personal, así que se edita en el checkout principal, no en un worktree)), siguiendo el inventario del README §6.0, junto con `DESIGN.md`. Martin lo aprueba pantalla a pantalla.
3. **Implementación**, siguiendo el diseño aprobado. No se escribe código de la app (API, MCP, worker ni web) hasta que el diseño esté aprobado. Si al implementar algo no encaja, se cambia primero el diseño.

Los `.pen` (los de este proyecto y los de otros proyectos del autor) se abren **solo con las herramientas del MCP `pencil`**, nunca con Read ni con grep, porque están cifrados.

## No se parte de cero

**La referencia principal es Aerset** (decidido por Martin el 22 nov 2026): es el proyecto bien hecho al que hay que parecerse en estructura, tests, seguridad (RLS) e i18n. Un proyecto anterior del autor queda como segunda fuente. Antes de escribir un fichero base (`Taskfile.yml`, `ruff.toml`, CI, `docker-compose`, `auth.ts`, servidor OAuth del MCP), mira primero si ya existe allí.

- Para copiar ficheros se usa un checkout vivo de Aerset, nunca una carpeta sincronizada en la nube (corrompe los repositorios).
- En la base (AGPL) no entran planes, Stripe, cuotas ni back office: viven en `lightwake-cloud` (ADR-048). La base solo tiene los puntos de extensión de ADR-046 (`Edition`, `Entitlements`, `AuthProviders`, `AuditSink`, `WorkspaceProvisioning`) con su implementación de Comunidad. El registro abierto sigue apagado por defecto. Varios espacios por instancia llegan por `WorkspaceProvisioning` (fase B de ADR-002).

## Modelo mental

- La cadena que se hizo a mano en un corto real (13 scripts y un `planos.json`) es lo que la app automatiza. Cuando dudes de cómo debe comportarse algo, mira cómo se hizo allí (solo leer, nunca copiar sus datos al repositorio): la copia local del dueño de ese corto, que no está en el repositorio.
- **La IA entra primero por MCP.** En la fase 1, Claude piensa y genera con sus propios conectores, y la app guarda y enseña. Los botones de generar llegan en la fase 4.
- **Un modelo y dos vistas.** La cadena guiada y el lienzo leen las mismas filas. El lienzo es solo disposición: sus nodos apuntan a filas del dominio y **nunca son la fuente de verdad**.
- **El plano es la unidad común de vídeo y foto.** Voz, música, cues de sonido, tiempos y animatic son solo de vídeo.

## Stack (no negociable sin un ADR)

```
Backend:     Python 3.15 (decidido el 22 nov 2026), uv con workspaces
Web API:     FastAPI + Granian (ASGI)
ORM:         SQLAlchemy 2 + asyncpg; Pydantic v2; Alembic solo en apps/api
MCP:         FastMCP, HTTP sin estado, servido como ASGI con Granian (no mcp.run())
Worker:      cola de trabajos en PostgreSQL (FOR UPDATE SKIP LOCKED + LISTEN/NOTIFY)
Runner:      apps/local, el CLI del Mac. Es el ÚNICO que toca DaVinci Resolve, ffmpeg sobre el SSD y medios de cámara
Frontend:    Astro + islas de React + shadcn (vendorizado) + Tailwind 4 + TanStack Query
Lienzo:      React Flow (@xyflow/react, MIT), como isla client:only="react"
Mapas:       MapLibre + teselas libres (sin MapTiler)
Auth:        Better Auth + Google, con lista de permitidos OWNER_EMAIL y sesiones en PG (Kysely)
Datos:       PostgreSQL 18. Sin Redis
Logs:        structlog (JSON en producción)
Deploy:      Docker multietapa → Kustomize (base + stg/pro) → ArgoCD (cuando se despliegue)
```

Las versiones se fijan al crear el esqueleto. Se toma como referencia el repositorio un proyecto anterior del autor del autor (en local) (sus `pyproject.toml` y `package.json`), no su README, que está desfasado.

## Estructura

```
apps/{api,mcp,worker,local,web}   packages/shared-domain (import lightwake_domain)   lightwake_domain/templates/guide.html   fixtures/example (inventado)
infra/kustomize   docs/{adr,glosario.md}
```

## Reglas duras

### Dominio
- `packages/shared-domain` no importa nada de `apps/*`.
- **Una sola capa de servicios.** La API y el MCP son capas finas que llaman a los mismos servicios de `lightwake_domain.services`. Nada de lógica de negocio en rutas ni en herramientas.
- Cada fila tiene un UUID estable. Los códigos visibles (`1.1`, `V4`) se calculan a partir de la parte y el orden, y nunca se guardan como clave.
- Los tiempos del montaje van en segundos (`Decimal`, `NUMERIC(9,3)`), y los fotogramas solo al exportar. Las horas de rodaje van en `timestamptz` con la zona IANA de la localización (`zoneinfo`). Nunca se suma un desfase fijo.
- No se guarda lo calculado como fuente de verdad: sol, códigos, voz colocada, «Sonidos que grabar» y permisos agregados.
- Las viñetas, las tomas de voz y las piezas de música tienen versiones, y solo una está activa. Antes de un cambio grande se hace una instantánea del proyecto.

### Open source, espacios, idiomas y temas
- **Todo lleva `espacio_id`** desde la primera migración, aunque en la fase A solo haya un espacio. Todo servicio comprueba el rol del usuario: propietario, editor, lector o cliente.
- **Ni una cadena de interfaz escrita a mano**: todo texto visible va por el catálogo de i18n (español e inglés desde la fase 1). Los enumerados del dominio también se traducen. Fechas y números con el formato del idioma.
- **Claro y oscuro** con los tokens de `DESIGN.md`. Ningún color fuera de los tokens salvo los fijos que ese fichero lista.
- **Login configurable por instancia**: Google, GitHub, OIDC genérico y enlace mágico en Comunidad; SAML y SCIM en `ee/` (ADR-046). El primer usuario es el propietario, y después se entra por invitación o por dominio permitido.
- **Repositorio pensado para ser público**: sin secretos, rutas personales ni datos privados. Cabeceras SPDX `AGPL-3.0-or-later` (en `ee/`, `LicenseRef-Lightwake-Commercial`). Toda contribución externa firma el CLA (ADR-046). La base nunca importa `lightwake_ee` ni nada de Cloud. Toda dependencia nueva, con licencia compatible y techo de versión. Se publica cuando haya nombre y fase 1 estable; hasta entonces es local.
- **Claves de IA por espacio**, cifradas. El gasto es de cada espacio. Cada proveedor es una integración del registro con interruptor por espacio (ADR-047); el código pregunta por capacidades, no por nombres de proveedor.

### Contenido y privacidad
- **El material personal no entra en el repositorio** (decidido el 22 nov 2026): los fixtures y ejemplos son un proyecto inventado (`fixtures/example`), y los tests contra el corto real leen del SSD solo si existe. Sigue siendo la referencia de cómo se hizo la cadena a mano. Otro material personal es privado: nunca sale como ejemplo, demo, fixture, captura ni texto del repositorio, y su ruta no se escribe aquí.
- Los proyectos con `privacidad=PRIVADO` no salen en nada que se comparta.
- Las referencias visuales de Martin se consultan, pero no se copian ni se publican.
- Storyflow es solo una referencia funcional: no se copian su nombre, sus textos ni su aspecto.

### Gasto en IA
- **Nada de pago sin presupuesto y sin un sí explícito de Martin.** Con ElevenLabs, primero `estimate_only`. Con Gemini, se da el precio por imagen y se empieza con UNA de prueba.
- Toda generación queda registrada como `Generacion`, con su coste estimado y real.
- Ningún trabajo genera contenido de pago por sí solo: ni por horario ni en cascada.
- Las URL de los proveedores caducan: se descarga el resultado al registrarlo.

### Realidad
- No se inventan datos de realidad: horarios, teléfonos, permisos, mareas ni coordenadas. Si no está comprobado, el estado es `POR_COMPROBAR`, y lo que no se sabe se dice.
- Sin fuente de mareas configurada, se muestra «compruébalo», nunca un dato.

### MCP
- HTTP sin estado desde el primer día.
- Escrituras en lote e idempotentes, por código o por `clave_externa`.
- Doble autenticación: OAuth (JWT) para sesiones interactivas y `MCP_API_KEY` para agentes y Claude Code en local. Roles `lightwake:read`, `lightwake:write` y `lightwake:admin`.

### Base de datos
- Una sola base de datos compartida. Las migraciones viven solo en `apps/api/alembic/` y **son dueñas de todo el esquema, también de las tablas de Better Auth**. Cada migración va sola en su PR.
- **RLS siempre**: toda tabla con `workspace_id` lleva `ENABLE` y `FORCE ROW LEVEL SECURITY` y su política (`lightwake_domain.persistence.rls`). Las peticiones van con el rol `lightwake_app` (`NOBYPASSRLS`) dentro de `workspace_scope`. El rol dueño solo se usa para migrar y para resolver el inicio de sesión. Nunca se conecta la app como `POSTGRES_USER`, porque se salta el RLS.
- Snake_case, tablas en plural y `created_at` y `updated_at` con zona horaria.
- Las cachés recalculables (sol y mareas) son tablas `UNLOGGED`, y la migración explica por qué.

## Convenciones

- **Python**: tipos en toda función pública, `async` por defecto y funciones puras síncronas (el sol es puro). Las excepciones de dominio están en `lightwake_domain/errors.py`. Las rutas devuelven `problem+json`.
- **Tipos**: se usa ty, no mypy. **Calidad**: `task verify` es igual al check de CI (ruff, ty, pytest y el typecheck de la web). No se fusiona en rojo.
- **Tests**: pytest y pytest-asyncio, con integración contra un PostgreSQL real (testcontainers). Son obligatorios:
  - Tests dorados del sol.
  - El test de ida y vuelta del `planos.json` del corto real de referencia.
  - La colocación de la voz.
  - La envolvente de ducking.
  - Bases de datos de test: `lightwake_domain.testing` decide la base (`lightwake_test_<paquete>[_<módulo>]`; host `TEST_DB_HOST`, por defecto `localhost:5440`; la CI usa `localhost:5432`; `TEST_DATABASE_URL`/`TEST_OWNER_DATABASE_URL` mandan si están) y la deja limpia con `DROP SCHEMA public CASCADE` antes de cada suite. En local cada checkout/worktree tiene SUS bases: el nombre acaba en `_<sufijo>` (`TEST_DB_SUFFIX` si existe; si no, `w` + 8 hex del hash de la ruta raíz del repo; sin sufijo en CI ni con las URLs `TEST_*` puestas; máximo 63 bytes, `database_name` falla si se pasa), así que varios agentes en paralelo no se pisan y no hace falta ningún candado. `task test-dbs` las crea (`task test` lo hace solo salvo en CI) y `task test-dbs-prune` borra las de worktrees que ya no existen (`DRY_RUN=1` para solo listar). Las suites de Python corren en paralelo, cada paquete y módulo con su base: un test con base propia la añade a `scripts/test_dbs.sh`. Nunca `Base.metadata.drop_all` ni nombres de base escritos a mano en un test (siempre `database_urls`/`database_name`).
- **Web**: Astro renderiza en el servidor por defecto. Las islas solo cuando hace falta, y el lienzo con `client:only="react"`. Se mira primero si hay un bloque de shadcn que sirva antes de escribir interfaz a mano.
- **Lo visual** se juzga como lo vería un extraño, en el navegador y en el móvil, antes de darlo por bueno.

## Git

- Ramas largas `develop` (stg) y `main` (pro). Flujo: rama de funcionalidad → PR a `develop` (despliega a stg) → PR de `develop` a `main` (promociona a prod el mismo artefacto verificado en stg, sin reconstruir). Solo merge commit. Detalle en `docs/releases.md` y ADR-041.
- `main` y `develop` están protegidas: el check `verify` es obligatorio y no se permiten force-push ni borrado. Cuando `verify` pasa en un push a `develop` se despliega stg; en un push a `main` se lanza la promoción (por ahora, en simulacro).
- Commits convencionales en inglés: `feat(domain):`, `fix(mcp):`, `docs:`. El tipo y los caminos tocados deciden la versión de cada servicio (ADR-035).
- **Nunca se añade «Co-Authored-By» ni ninguna línea de atribución en los commits.** El mensaje termina con su texto.
- Se commitea solo cuando Martin lo pide. Una rama por cambio lógico.

## Qué no hacer

- ❌ Meter Redis, Celery ni un broker. La cola está en PostgreSQL.
- ❌ Llamar a la API de Resolve o procesar medios del SSD desde el worker o la API. Eso solo lo hace `apps/local`.
- ❌ Guardar el lienzo como documento fuente de verdad, o duplicar en él datos del plano.
- ❌ Usar tldraw. Su licencia exige clave en producción, pone marca de agua y la licencia hobby es no comercial (README §7).
- ❌ Meter planes, Stripe, cuotas o backoffice en la base: van en `lightwake-cloud` (ADR-048). Nada de `if edition == …` repartido por el código: se pregunta a los puntos de extensión (ADR-046).
- ❌ Gastar créditos de IA sin presupuesto y aprobación.
- ❌ Poner claves de cuenta de servicio en producción (usar Workload Identity) o secretos en git, en argv o en ConfigMaps.
- ❌ Escribir código especulativo «por si acaso».
- ❌ Escribir código de la app antes de que el diseño en Pen esté aprobado.
- ❌ Escribir desde cero un fichero base que ya existe en el proyecto anterior o en Aerset.

## Cuando dudes

1. Lee el `README.md`, sobre todo el modelo (§2), las pantallas (§6.0) y las preguntas abiertas (§13).
2. Mira cómo se hizo a mano en el corto real de referencia, y cómo lo resuelven el proyecto anterior y Aerset.
3. Si sigue sin estar claro, pregunta a Martin con una propuesta concreta (opción A u opción B), no con una pregunta abierta.
