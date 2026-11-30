# ADR-004 — Solo PostgreSQL 18, también como cola de trabajos

- **Estado**: aceptado
- **Fecha**: 2026-11-22

**Qué**: una base de datos para el dominio, las sesiones, la caché (sol y mareas) y la cola de trabajos. La cola es una tabla `trabajos` con `FOR UPDATE SKIP LOCKED`. No hay Redis ni broker.

**Por qué**: una instancia por equipo genera poca carga, es una pieza menos que operar y es más fácil de autohospedar: un `docker compose up` sin un Redis aparte.

**Alternativa considerada**: Redis con arq o Celery. Se descarta porque la única razón sería la costumbre.

**Coste aceptado**: el worker sondea la tabla cada pocos segundos, con `LISTEN/NOTIFY` para despertar antes.
