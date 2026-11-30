# Versiones y releases

Decisión en [ADR-035](adr/ADR-035-versionado-independiente-por-servicio.md) (versionado por servicio, sustituye en parte a [ADR-034](adr/ADR-034-versiones-semver-y-releases.md)) y, para el despliegue, en [ADR-041](adr/ADR-041-cicd-por-ramas-develop-a-stg-main-a-pro.md) (CI/CD por ramas).

## Flujo habitual: rama → develop (stg) → main (prod)

Ramas largas: `develop` y `main` (la de producción). Trabajo en ramas de funcionalidad (`feat/…`, `fix/…`), PR a `develop`, y la promoción es un PR de `develop` a `main`. **Solo merge commit** (squash y rebase están desactivados). GitHub Free no da protección de ramas en repositorios privados: no hay nada que impida un push directo, así que no se hace.

1. **PR** (a `develop` o `main`): `ci.yaml` (`verify`: ruff, ty, pytest con Postgres 18 + pgvector, biome, astro check, tests de la web). Sin credenciales de nube.
2. **Push a `develop`** → `ci.yaml` corre `verify` sobre el commit. El despliegue de la instancia oficial **no vive en este repositorio**: un repositorio privado aparte (para que los nombres de la instancia no salgan en los logs públicos de Actions). Cuando `verify` pasa en un push a `develop`, `deploy-dispatch.yaml` le pide desplegar ese commit (solo el sha; el lado privado comprueba que es la cabeza de `develop` y que `verify` está en verde) y entonces planifica con `scripts/ci_pipeline.py stg-plan` (que usa `scripts/next_version.py`), construye una **imagen candidata** por cada servicio con commits sin publicar (`<registro>/<svc>:vX.Y.Z-rc.<run>-<sha7>`, construida con la versión final `X.Y.Z`; nunca se sobrescribe una etiqueta) y la fija en el overlay de stg del repositorio GitOps. Los servicios sin cambios quedan en su última etiqueta de release. ArgoCD despliega y migra stg.
3. **Verificar stg** desde la red del dueño (el runner no llega al clúster): `task stg-status` (imágenes de los pods = etiquetas fijadas, Job de migración, healthz por el gateway interno, líneas de error en los logs).
4. **Si cambian las migraciones de `api`**: `task promote-backup` (copia CNPG `pre-api-vX-Y-Z` del clúster de base de datos de pro y variable `BACKUP_ACK_API`). Sin ella, la promoción se niega a tocar pro.
5. **Merge de `develop` en `main`** → cuando `verify` pasa en ese push, `deploy-dispatch.yaml` pide la promoción al repositorio privado: **no reconstruye**. Para cada servicio, la candidata que corre stg se vuelve a etiquetar `vX.Y.Z` (mismo digest, comprobado), se fija el overlay `pro` y se empuja aquí la etiqueta anotada `<svc>-vX.Y.Z` (sobre el commit con el que se construyó la candidata, que está en `develop`); `release.yaml` de este repositorio, al llegar la etiqueta, crea la GitHub Release con las notas de git-cliff. Las guardas son las de `scripts/ci_pipeline.py promote-plan`: los caminos del servicio en `main` deben ser los de ese commit; la versión debe cuadrar con los commits; nunca se baja de versión; nunca se pisa un `vX.Y.Z` con otro digest.
6. **Rollback**: revertir el commit del repositorio GitOps que fijó pro (ver más abajo).

Los `apps/<servicio>/CHANGELOG.md` solo los actualiza `task release`; con el flujo por ramas, las notas están en las GitHub Releases. Los manifiestos vendorizados (`deploy/gitops-sync.sh`) se sincronizan a mano: el overlay de stg se apoya en `vendor/`, compartido con prod. Si hubiera que sacar una release sin Actions, queda la vía manual (`task release`, más abajo).

## Despliegue propio

Este repositorio no trae workflows de despliegue: cada instancia monta el suyo. Las piezas reutilizables están aquí y tienen tests: `scripts/next_version.py` (versión por servicio), `scripts/ci_pipeline.py` (`stg-plan`, `promote-plan`, `set-tags`, `ar-plan`), `scripts/promote_backup.sh` y `scripts/stg_status.sh`. La instancia oficial las ejecuta desde un repositorio privado con identidad de Google por Workload Identity Federation, sin claves; sus valores concretos no están en este repositorio.

## Esquema

- **Cada servicio tiene su versión**: `api`, `mcp`, `worker` y `web` (SemVer antes de 1.0, `0.MINOR.PATCH`). Desde la última etiqueta **del servicio**, mirando solo los commits que tocan sus caminos:
  - un `feat` o un cambio incompatible (`!` o `BREAKING CHANGE:`) sube **MINOR**;
  - cualquier otra cosa (`fix`, `perf`, `refactor`, `docs`, `chore`…) sube **PATCH**;
  - ningún commit que lo toque, el servicio **no se publica**.
- Etiqueta git anotada **`<servicio>-vX.Y.Z`** (p. ej. `api-v0.3.1`) sobre un único commit de release `chore(release): api-v0.4.0, web-v0.3.1`. Imagen `<registro>/<servicio>:vX.Y.Z`, **inmutable**: el script se niega si ya existe.
- **Línea base**: un servicio sin etiqueta propia parte de la última `vX.Y.Z` compartida. Hoy, `v0.3.0` para los cuatro (las releases `v0.2.0` y `v0.3.0` sacaron todo junto).
- `1.0.0` será la publicación como código abierto.
- Changelog por servicio: `apps/<servicio>/CHANGELOG.md`, generado por git-cliff solo con los commits de los caminos del servicio desde su última etiqueta; cada release añade su sección arriba (`--prepend`) y la primera crea el fichero. No se edita a mano. La historia hasta `v0.3.0` está en el `CHANGELOG.md` raíz. El `CHANGELOG.md` raíz es el histórico hasta `v0.3.0` y ya no se actualiza.
- Las etiquetas `v0.1.0-lightwake.N` eran el esquema antiguo; no se reutilizan y el script las ignora.

## Qué servicio cambia: `release.toml`

Único mapa camino → servicio (el orden del fichero es el orden de despliegue). Un camino es un directorio (todo lo de dentro) o un fichero.

| Servicio | Caminos |
|---|---|
| `api` | `apps/api/**`, `packages/shared-domain/**`, `uv.lock`, `pyproject.toml`, `.dockerignore` |
| `mcp` | `apps/mcp/**`, `packages/shared-domain/**`, `uv.lock`, `pyproject.toml`, `.dockerignore` |
| `worker` | `apps/worker/**`, `packages/shared-domain/**`, `uv.lock`, `pyproject.toml`, `.dockerignore` |
| `web` | `apps/web/**`, `packages/canvas-ui/**`, `pnpm-lock.yaml`, `pnpm-workspace.yaml`, `package.json` |

Los Dockerfile y `Dockerfile.dockerignore` viven dentro de `apps/<servicio>/`, así que cuentan para su servicio. `.dockerignore` (raíz) da forma al contexto de las tres imágenes de Python (la web usa el suyo). `docs/`, `design/`, `deploy/`, `scripts/`, `release.toml`, `cliff.toml` y los `*.md` no lanzan ninguna release. Si cambia un `COPY` de un Dockerfile, hay que cambiar el mapa (el comentario de `release.toml` explica qué copia cada imagen).

## Vía manual de emergencia: `task release`

Solo si Actions no funciona (ver ADR-041, punto 9). Construye en el Mac, etiqueta sobre su propio commit de release y despliega a pro directamente, **sin pasar por stg**. Después hay que subir el commit y las etiquetas a `main` y fusionar `main` en `develop`. `task release-status` y `task release-dry` sirven siempre.

```bash
task release-status          # por servicio: etiqueta actual, commits pendientes, versión propuesta
task release-dry             # igual que DRY_RUN=1 task release: imprime todo, no cambia nada
task release                 # la release de verdad, solo de los servicios que han cambiado
SERVICES=api,web task release          # forzar un subconjunto (sin commits propios sube PATCH)
VERSION_API=0.5.0 task release         # fijar la versión de un servicio (y añadirlo al conjunto)
```

Variables: `SERVICES`, `VERSION_<SVC>` (`VERSION_API`, `VERSION_MCP`, `VERSION_WORKER`, `VERSION_WEB`), `DRY_RUN=1`, `SKIP_VERIFY=1`, `RELEASE_BRANCH` (por defecto `main`), `REGISTRY`, `GCP_PROJECT`, `GITOPS_DIR`, `GITOPS_PRO_FILE`, `KUBE_CONTEXT`, `ARGO_NAMESPACE` (`argocd`), `ARGO_APP` (`lightwake`), `DB_CLUSTER`, `DB_NAMESPACE`, `BUILDER` (`desktop-linux`), `PUBLIC_URL`. Los valores propios de cada instancia (sin valor por defecto) se guardan en `scripts/release.env`, fuera de git (plantilla: `scripts/release.env.example`). `VERSION=` a secas ya no existe (falla con un aviso). El plan lo calcula `scripts/next_version.py` (`plan`, `status`, `paths`).

## Qué hace `scripts/release.sh`, paso a paso

1. **Precondiciones**: árbol limpio, rama correcta y `task verify` en verde (`SKIP_VERIFY=1` lo salta).
2. **Plan**: servicios a publicar y su versión (ver arriba). Sin nada que publicar, lo dice y sale sin error. Si las etiquetas de servicio ya están en `HEAD`, retoma esa release.
3. **Compatibilidad**: si se publica `web` y `api` tiene cambios sin publicar fuera de la release, **avisa en voz alta**. Los cambios de contrato de la API salen antes que la web, o con ella (`SERVICES=api,web`). Es un aviso, no un bloqueo.
4. **Registro**: si la imagen `<servicio>:vX.Y.Z` de algún publicado ya existe, aborta.
5. **Migraciones**: si algo bajo `apps/api/alembic/versions/` cambió desde la última etiqueta de `api` (o no hay etiqueta), se hará copia de seguridad.
6. **Changelogs, commit y etiquetas**: regenera `apps/<servicio>/CHANGELOG.md` de cada publicado (git-cliff con `--include-path` de sus caminos y `--exclude-path` de `[images] exclude`, para que un commit que solo toca tests no salga en las notas, `--tag-pattern` del servicio y el rango desde su etiqueta base), **un** commit `chore(release): api-v0.4.0, web-v0.3.1` y una etiqueta anotada por servicio.
7. **Imágenes**: solo las publicadas, en paralelo (`buildx`, `linux/amd64`), con `--build-arg APP_VERSION` (la versión de ese servicio) y las etiquetas OCI `org.opencontainers.image.version` y `.revision`. Si una falla, falla todo.
8. **Copia de seguridad (solo si cambiaron migraciones de `api`)**: `Backup` de CNPG `pre-api-vX-Y-Z` del clúster de base de datos de pro (`DB_CLUSTER` en `DB_NAMESPACE`; método `plugin`, `barman-cloud.cloudnative-pg.io`); espera `completed` (máximo 15 min; si no, aborta antes de tocar GitOps).
9. **GitOps**: en `GITOPS_DIR`, `git pull --rebase`, cambia solo los `newTag` de los publicados, **un** commit `chore(lightwake): pro api v0.4.0, web v0.3.1` y `git push`.
10. **Verificación**, solo de los publicados y en orden `api` → `mcp` → `worker` → `web`: espera a que ArgoCD aplique la imagen, `rollout status` y comprobación desde fuera:
    - `api`: `/api/healthz` público debe devolver su versión;
    - `web`: `/healthz` público debe devolver su versión;
    - `mcp` y `worker`: no tienen `healthz` público; se comprueba que la imagen en ejecución (`kubectl get deploy -o jsonpath`) lleva la etiqueta `vX.Y.Z` publicada.

El script no sube el commit de release ni las etiquetas al remoto: `git push origin main --follow-tags` después.

Si cambian manifiestos (no solo imágenes), hay que sincronizarlos antes con el script de sincronización de GitOps; la release solo toca las etiquetas de imagen.

## Si la release falla a medias

El commit de release y las etiquetas ya existen. Se arregla la causa y se vuelve a lanzar `task release`: detecta las etiquetas en `HEAD` y retoma la misma release (sin regenerar changelogs ni etiquetas). Las imágenes ya subidas de esa release no se reconstruyen. Si hubo que cambiar código para arreglarlo, se hace un commit nuevo y se saca otra versión (el servicio fallido sube PATCH); las etiquetas del intento fallido no se reutilizan. En una reanudación se ignoran `SERVICES` y `VERSION_<SVC>`.

## Migraciones y copia de seguridad

Una release de `api` con migraciones nuevas siempre tiene una copia a demanda antes de que ArgoCD despliegue. Restaurar desde ella: ver `docs/backup-restore.md`.

## Rollback

En el repositorio GitOps los commits de stg y de pro se intercalan: **no se revierte `HEAD`**. Se localiza el último commit de pro por su mensaje y se revierte ese:

```bash
cd "$GITOPS_DIR" && git pull --rebase
git log --oneline --grep='^chore(lightwake): pro ' -3     # elegir el que fijó la versión mala
git revert <sha> && git push
```

ArgoCD vuelve a las imágenes anteriores (siguen en el registro). Para un solo servicio, editar su `newTag` en `overlays/pro`. Si la release traía una migración de `api`, el rollback de imagen no deshace el esquema: restaurar la copia `pre-api-vX-Y-Z` solo si hace falta y con cuidado.

**Un rollback no es pegajoso.** Con stg por delante de pro y nada pendiente, la promoción vuelve a fijar la versión nueva en el siguiente push a `main` (incluso un merge de documentación). Tras un rollback, no se fusiona nada en `main` hasta que `develop` lleve el arreglo (o el revert), y entonces se promociona de nuevo.

**Si falta una GitHub Release:** la crea `release.yaml` al llegar la etiqueta `<svc>-vX.Y.Z`. Si falló, se vuelve a lanzar ese run, o se crea a mano con `gh release create <svc>-vX.Y.Z --verify-tag` (notas con git-cliff, como en `release.yaml`).

## Limpieza del registro (candidatas `-rc.`)

Decisión en el addendum de ADR-041. Dos capas, ninguna toca una etiqueta `vX.Y.Z` ni un digest etiquetado:

1. **Política de limpieza del propio registro** (`deploy/ar-cleanup-policy.json`, aplicada una vez al repositorio): borra versiones **sin etiqueta** de más de 7 días y mantiene todo lo etiquetado. Se aplica primero con `--dry-run` y se revisa en los registros de auditoría antes de activarla:

   ```bash
   gcloud artifacts repositories set-cleanup-policies <repository> --project=<project> \
     --location=<region> --policy=deploy/ar-cleanup-policy.json --dry-run
   # revisar; luego, sin --dry-run, o: gcloud artifacts repositories set-cleanup-policies ... --no-dry-run
   ```

2. **Limpieza semanal de etiquetas** (en el repositorio privado de despliegue, los domingos; a mano, por defecto en seco): por servicio, quita la **etiqueta** `vX.Y.Z-rc.<run>-<sha7>` si tiene más de 14 días, **no** la fijan los overlays de stg ni de pro en el repositorio GitOps y **no** es de las 3 candidatas más recientes (`scripts/ci_pipeline.py ar-plan`, con tests). Un digest que además lleva `vX.Y.Z` (la promoción añade esa etiqueta al digest de la candidata) conserva la etiqueta de release y sigue vivo; uno que queda sin etiquetas lo recoge la capa 1 a los 7 días. Se niega a borrar si no lee las etiquetas fijadas de los overlays. Necesita permiso para borrar etiquetas (`artifactregistry.tags.delete`) para `lightwake-ci`, solo sobre este repositorio.

Un rollback a una release anterior no se ve afectado: las `vX.Y.Z` no se borran. Las candidatas viejas no promocionadas (nunca fueron prod) sí desaparecen.

## Cadencia

Cada servicio sale cuando su lote está fusionado y verificado, no por cada commit; un arreglo urgente sale enseguida como PATCH de ese servicio, sin tocar los demás.
