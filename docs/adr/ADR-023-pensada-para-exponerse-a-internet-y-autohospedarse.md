# ADR-023 — Pensada para exponerse a internet y autohospedarse

- **Estado**: aceptado
- **Fecha**: 2026-11-22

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
