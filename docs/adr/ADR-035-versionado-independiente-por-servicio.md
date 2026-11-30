# ADR-035 — Versionado y releases independientes por servicio

- **Estado**: propuesto (24 nov 2026; decisión del dueño)
- **Fecha**: 2026-11-24
- **Sustituye en parte a**: ADR-034 (el acoplamiento: una sola etiqueta `vX.Y.Z` para `api`, `mcp`, `worker` y `web`). Lo demás de ADR-034 sigue vigente.
- **Relacionado**: ADR-033 (despliegue con identidad federada)

## Contexto y problema

ADR-034 sacaba las cuatro imágenes juntas bajo una etiqueta. Un arreglo de CSS obligaba a reconstruir y redesplegar la API, el MCP y el worker (con sus 470 MB de modelo), y una versión «0.4.0» no decía qué había cambiado en cada pieza. El dueño rechaza ese acoplamiento: cada microservicio debe tener su versión y su cadencia, y la release debe deducir de los cambios qué servicios subir.

## Decisión

1. **Una línea SemVer por servicio** (`api`, `mcp`, `worker`, `web`), pre-1.0 como en ADR-034: `feat` o cambio incompatible sube MINOR; el resto, PATCH. Etiqueta git anotada `<servicio>-vX.Y.Z` (p. ej. `api-v0.3.1`); imagen `<registro>/<servicio>:vX.Y.Z` (cada servicio ya tiene su repositorio de imágenes, por eso la etiqueta de imagen no lleva prefijo).
2. **Qué servicio cambia lo decide el camino**: `release.toml` es el único mapa camino → servicio, comprobado contra los `COPY` de cada Dockerfile. `packages/shared-domain`, `uv.lock` y el `pyproject.toml` raíz afectan a `api`, `mcp` y `worker`; `packages/canvas-ui` y los ficheros de pnpm, solo a `web`; `docs/`, `design/`, `deploy/`, `scripts/` y los `*.md` no lanzan nada. Un servicio sin commits que toquen sus caminos desde su última etiqueta no se publica.
3. **Línea base**: un servicio sin etiqueta propia parte de la última `vX.Y.Z` compartida (`v0.3.0`, las cuatro piezas están en 0.3.0 en producción). No hace falta crear etiquetas para arrancar.
4. **Una sola release, un solo commit**: `chore(release): api-v0.4.0, web-v0.3.1`, con los `apps/<servicio>/CHANGELOG.md` cambiados, y una etiqueta anotada por servicio sobre él. Cada changelog lo genera git-cliff solo con los commits de los caminos del servicio. El `CHANGELOG.md` raíz queda como histórico hasta `v0.3.0`.
5. **Solo se construye y despliega lo publicado**, con el orden `api` → `mcp` → `worker` → `web`. La copia previa de CNPG (`pre-api-vX-Y-Z`) se hace si cambian las migraciones de `api` desde su última etiqueta. Un solo commit de GitOps cambia únicamente los `newTag` de los servicios publicados.
6. **Control de compatibilidad (simple)**: si se publica `web` y `api` tiene cambios sin publicar que no entran en la release, el script avisa en voz alta. Los cambios de contrato de la API salen antes que la web (o con ella). No se bloquea: es una advertencia.
7. **Forzar**: `SERVICES=api,web` publica exactamente esos servicios (sin commits, sube PATCH); `VERSION_<SVC>=x.y.z` fija una versión y añade ese servicio. `VERSION=` a secas desaparece.

## Consecuencias

- **A favor**: una corrección en la web no toca la API ni el worker; las versiones y los changelogs dicen la verdad de cada pieza; menos construcción, menos copias, menos riesgo por release.
- **En contra**: cuatro líneas de versión que seguir (`make release-status` las resume); un `shared-domain` cambiado sigue publicando tres servicios; la compatibilidad web-API es una convención, no una garantía.
- **Nota técnica**: las imágenes de Python copian todo `apps/` (uv necesita el espacio de trabajo completo) pero solo instalan su paquete; por eso un cambio en `apps/mcp` no cuenta para la API. git-cliff solo asocia una etiqueta a un commit que pasa el filtro de caminos, así que los changelogs de servicio no reescriben la historia: cada release antepone su sección con el rango desde la etiqueta base, y lo anterior a `v0.3.0` queda en el `CHANGELOG.md` raíz.
- **No verificado**: ninguna release real por servicio; solo `DRY_RUN=1` y tests del plan.
