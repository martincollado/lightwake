# ADR-003 — Monolito modular en Python (api, mcp, worker y web, más un dominio compartido)

- **Estado**: aceptado
- **Fecha**: 2026-11-22

**Qué**: la misma forma que un proyecto anterior del autor:

- `apps/api`: FastAPI con Granian. Es dueña de Alembic.
- `apps/mcp`: FastMCP.
- `apps/worker`: trabajos en segundo plano.
- `apps/web`: Astro con islas de React y shadcn.
- `packages/dominio`: entidades, servicios y repositorios.
- `apps/local`: el runner de escritorio para DaVinci y ffmpeg (ADR-011).

**Por qué**: la API y el MCP hablan protocolos distintos pero hacen **las mismas operaciones**. Esas operaciones viven una sola vez, como servicios en `packages/dominio`, y la API y el MCP son capas finas encima. Así un botón de la web y una herramienta del MCP no pueden divergir.

**Alternativa considerada**: montar el MCP como app ASGI dentro de la API. Se descarta por la misma razón que en el proyecto anterior: ciclos de vida y escalado distintos.

**Coste aceptado**: cuatro despliegues en vez de uno, con una imagen base compartida.
