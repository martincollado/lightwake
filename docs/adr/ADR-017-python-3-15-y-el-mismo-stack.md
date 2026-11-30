# ADR-017 — Python 3.15 y el mismo stack

- **Estado**: aceptado
- **Fecha**: 2026-11-22

**Qué**: Python 3.15 (decidido el 22 nov 2026), FastAPI, Granian, SQLAlchemy 2 con asyncpg, Alembic, Pydantic v2, FastMCP, structlog y uv con workspaces. En la web, Astro con React, shadcn, Tailwind 4, Better Auth y TanStack Query. Las versiones exactas se fijan al crear el esqueleto. Como referencia, un proyecto anterior del autor usa hoy `fastapi>=0.138`, `granian>=2.7.7`, `sqlalchemy>=2.1.0b2`, `alembic>=1.18.4`, `fastmcp>=3.4.2`, `astro ^7.4`, `react ^19.3`, `better-auth ^1.7` y `tailwindcss ^4.3`.

**Decidido**: 3.15, como el proyecto anterior.
