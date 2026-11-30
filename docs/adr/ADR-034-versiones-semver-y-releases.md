# ADR-034 — Versiones SemVer y releases con un solo comando

- **Estado**: parcialmente sustituido por ADR-035 (la etiqueta única `vX.Y.Z` y las cuatro imágenes siempre juntas); sigue vigente todo lo demás (SemVer pre-1.0, git-cliff, inmutabilidad, copia previa de CNPG, rollback). Propuesto el 23 nov 2026
- **Fecha**: 2026-11-23
- **Sustituye a**: el contador manual `v0.1.0-lightwake.N`
- **Sustituido en parte por**: ADR-035
- **Relacionado**: ADR-020 (AGPL y publicación), ADR-033 (despliegue con identidad federada)

## Contexto y problema

Hasta la 23 las releases eran artesanales: un contador `v0.1.0-lightwake.N` subido a mano, imágenes construidas con un comando suelto, sin etiquetas git, sin changelog y sin garantía de que una etiqueta de imagen no se pisara. La publicación como código abierto exige versiones con significado.

## Decisión

1. **SemVer antes de 1.0**: `v0.MINOR.PATCH`. Desde la última etiqueta, un `feat` o un cambio incompatible sube MINOR; el resto, PATCH. `1.0.0` será la publicación. La primera con este esquema es `v0.2.0`.
2. **Una etiqueta git anotada** `vX.Y.Z` sobre el commit `chore(release): vX.Y.Z`, y `CHANGELOG.md` generado con git-cliff (`cliff.toml`, versión fijada en el script) desde los commits convencionales.
3. **Imágenes con la misma etiqueta, inmutables**: el script se niega si existe en el registro. Llevan `APP_VERSION` (variable `LIGHTWAKE_VERSION` en ejecución) y las etiquetas OCI `version` y `revision`. La API (`/healthz`, versión de FastAPI) y la web (`/healthz`) la devuelven; el worker y el MCP la escriben al arrancar.
4. **Seguridad de la base de datos**: si cambian migraciones desde la última etiqueta, se crea una copia a demanda de CNPG (`pre-vX-Y-Z`) y se espera a `completed` antes de tocar GitOps.
5. **Despliegue**: el script sube las cuatro etiquetas en el repositorio GitOps, espera el rollout y comprueba la versión desde fuera. **Rollback** = revertir ese commit de GitOps.
6. **Cadencia**: release cuando un lote está fusionado y verificado; los urgentes, como PATCH enseguida.
7. La lógica de versión es un módulo puro (`scripts/next_version.py`) con tests en `make test`.

## Consecuencias

- **A favor**: una release es `make release`; reproducible, trazable (etiqueta, changelog, etiquetas OCI) y con copia previa cuando hay migraciones.
- **En contra**: depende de que los commits sean convencionales (un `feat` mal etiquetado como `fix` sube mal la versión; `VERSION=` lo corrige). El rollback de imagen no deshace migraciones.
- **No verificado**: ninguna release real con este script; solo `DRY_RUN=1`.
