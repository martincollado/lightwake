# ADR-045 — Despliegue a stg: construir y verificar solo lo que cambia

- **Estado**: aceptado (28 nov 2026): los tres puntos; el 3 con Task en vez de Make y, tras medirlo en CI, con la opción B (matriz) en la CI y el paralelismo de Task solo en local
- **Fecha**: 2026-11-28
- **Relacionado**: ADR-035 (versiones por servicio), ADR-041 (ramas, stg y pro; candidatos rc)

## Contexto

Cada push a `develop` lanza `deploy-stg.yaml`: verifica (llama a `ci.yaml`), planifica (`scripts/ci_pipeline.py stg-plan`), construye un candidato `vX.Y.Z-rc.<run>-<sha7>` por servicio y fija los tags en el overlay de stg del repositorio GitOps. La cola es `concurrency: deploy-stg` sin cancelar: los despliegues van de uno en uno.

Lo que hay hoy, medido el 28 nov 2026 (despliegue de #35, ejecución 46183353885):

| Fase | Duración |
|---|---|
| Verificación de Python (`make test`, pytest de cada paquete en serie) | **~10 min** (los tests, 9 min 11 s) |
| Verificación de la web | 1 min 44 s, en paralelo |
| Plan | 10 s |
| Builds (los cuatro en paralelo) | 1–3 min |
| Fijar tags en GitOps | 34 s |

Y lo que hace ya el plan, comprobado en `plan_stg`:

- **Por servicio.** Cada servicio tiene sus rutas en `release.toml`. Un servicio sin commits desde su último tag de release se queda en ese tag (`pin`).
- **Reutiliza.** Si el candidato que corre en stg tiene la misma versión y `git diff` entre su commit y `HEAD` no toca las rutas del servicio, se vuelve a fijar el mismo tag (`reuse`) sin construir.

Esa tarde, con cuatro merges seguidos (#35, #36, #37, #34), se reconstruyeron casi todas las imágenes porque **cada merge tocaba de verdad** `packages/shared-domain` (que entra en api, mcp y worker) o la web: no por un fallo del plan. Solo #34 (clipper, que toca `pnpm-lock.yaml`) debía construir solo la web, y así lo decide el plan cuando stg ya corre el merge anterior.

Así que el coste no está en los builds, sino en **volver a pasar la batería entera de Python en `develop` (~10 min) después de haberla pasado ya en el PR**, con los despliegues en fila detrás.

## Propuesta

Tres cambios independientes, de más a menos ahorro. Se pueden aprobar por separado.

### 1. No repetir la verificación si el árbol ya se verificó en el PR

La CI de un PR prueba `refs/pull/N/merge`, el merge con la base de ese momento. Si `develop` no se movió entre esa CI y el merge, el merge commit tiene **el mismo árbol** que lo probado, byte a byte.

**Cuidado:** la API de Actions da como `head_sha` de una ejecución de `pull_request` la punta de la rama del PR, no el merge probado. Buscar ejecuciones verdes por `head_sha` habría saltado la verificación de merges sobre un `develop` que ya se había movido. Por eso no se busca por commit, sino por árbol:

- El job final `verify` de `ci.yaml`, solo si Python y web pasaron, sube un artefacto mínimo `verified-tree-<árbol>` con el árbol que ha probado (`git rev-parse HEAD^{tree}`), con retención corta.
- En el push a `develop`, un job `precheck` lee el árbol de `github.sha` y busca ese artefacto exacto (no caducado). Si está, se salta `verify` y el despliegue pasa en ~4 min en vez de ~14.
- Cualquier error, respuesta vacía o artefacto caducado cuenta como «no verificado» y se verifica como hoy. Un `workflow_dispatch` siempre verifica.
- La decisión es una función pura de `scripts/ci_pipeline.py` con tests, como el resto del plan.

Riesgo: ninguno sobre lo verificado, porque se exige el mismo árbol, no el mismo mensaje ni la misma rama. Lo que se pierde es la red de seguridad contra una CI no determinista (un test que falla a veces): hoy la segunda pasada puede cazarlo; con esto, no.

### 2. Los tests no cuentan como cambio de una imagen

`.dockerignore` ya deja fuera `**/tests`, `docs`, `fixtures` y `design`: un cambio solo en tests no cambia la imagen. Pero `release.toml` incluye `packages/shared-domain` entero, así que `source_unchanged` ve diferencia y se reconstruyen api, mcp y worker.

- La exclusión se define en un solo sitio y se aplica **igual** a la selección de commits (`git log -- rutas` de `next_version.py`), al `git diff` de `source_unchanged` y a `services_for_paths`. Si solo la aplicara el diff, un `fix:` que toque solo tests haría que stg reutilizara el candidato viejo mientras `plan_promote` exige una versión nueva, y la promoción fallaría.
- También se excluyen los `Taskfile.yml` de cada paquete (punto 3), que están dentro de las rutas de los servicios pero no entran en ninguna imagen.

Ahorro: pequeño y ocasional (PRs que solo tocan tests), pero evita imágenes idénticas con tag nuevo.

### 3. Tests de Python en paralelo

`make test` corre pytest paquete a paquete en serie. Cada paquete ya tiene su propia base de test (`lightwake_test_<paquete>`, ADR de tests en `CLAUDE.md`), así que pueden ir a la vez.

- Opción A: lanzar los paquetes en paralelo en el mismo job. **Implementada con Task (taskfile.dev) en vez de Make y MEDIDA MÁS LENTA en CI**: el paso Tests tardó 11 min 49 s frente a ~530 s en serie (contención en los 4 vCPU del runner). El `Makefile` se sustituyó por un `Taskfile.yml` en la raíz y uno por paquete, con los mismos nombres de tarea (`task verify`, `task test`, `task promote-backup`…). `task test` sigue lanzando los paquetes en paralelo, con la salida prefijada, **solo en local**.
- Opción B: una matriz de GitHub con un job por paquete; cada uno con su Postgres de servicio. **Es la que usa la CI**: un job `lint` (ruff y ty, sin base de datos), el job `python` en matriz (shared-domain, api, mcp, worker, local, scripts; el emulador de GCS solo en shared-domain, Pango y ffmpeg solo en worker, ffmpeg en local) y `web`; el job `verify` depende de todos.

Detalles de la implementación: `lightwake_domain.testing` toma el host de `TEST_DB_HOST` (por defecto `localhost:5440`; la CI usa `localhost:5432`) y la CI ya no fija `TEST_DATABASE_URL` ni `TEST_OWNER_DATABASE_URL` (siguen mandando si alguien las define). `scripts/test_dbs.sh` es la única lista de bases de test, en local y en la CI (variable `PSQL` para apuntar a un Postgres de servicio). Para ir en paralelo, cada paquete (y cada base por módulo) usa su propia base de test, como ya pasa en local: hoy la CI fuerza una sola (`TEST_DATABASE_URL`) y las suites se borrarían el esquema entre ellas. A es lo mínimo y no cambia el número de jobs; B escala mejor pero repite el arranque de Postgres, Pango y ffmpeg en cada job (~40 s). Ahorro esperado: de ~9 min al tiempo del paquete más lento. Sirve también a la CI de los PRs.

## Lo que no se propone

- **Construir por diferencia con el push anterior** en vez de con lo que corre en stg: el plan actual compara con stg, que es mejor (cubre despliegues cancelados o en cola).
- **Cancelar despliegues en cola**: con `cancel-in-progress: false` el que espera se queda; un push nuevo sustituye al pendiente (GitHub solo guarda uno pendiente por grupo), así que ya se saltan los commits intermedios.
- Tocar `promote.yaml`: pro sigue promocionando el digest verificado en stg.

## Consecuencias

- Con 1 y 3, un merge normal a `develop` llega a stg en ~4–6 min en vez de ~14, y una tanda de merges no se queda en fila.
- 1 añade un paso con permiso `actions: read` en `deploy-stg.yaml`.
- Los `**/Taskfile.yml` están en `.dockerignore` y `apps/web/Dockerfile.dockerignore`, pero siguen dentro de las rutas de `release.toml`: tocar uno cuenta como cambio del servicio (parche) hasta que el punto 2 los excluya.
- 2 cambia `scripts/next_version.py` y `scripts/ci_pipeline.py`, con sus tests; 3 sustituye el `Makefile` por Taskfiles, instala Task en CI y actualiza la documentación que decía `make …`.
- `docs/releases.md` se actualiza con la regla del árbol.

## Decisión del dueño (28 nov 2026)

Los tres puntos; el 3 con la opción A hecha con Task, migrando el `Makefile` entero. Se implementan en tres PRs separados para poder revertir cada uno por su cuenta, sobre todo el salto de la verificación.
