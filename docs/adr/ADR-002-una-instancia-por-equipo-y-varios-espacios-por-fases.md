# ADR-002 — Una instancia por equipo, y varios espacios por fases

- **Estado**: aceptado
- **Fecha**: 2026-11-22

**Qué**: la app es open source y autohospedable. Va por fases:

- **Fase A**: cada instalación es **un espacio** (una persona o un equipo) con varios usuarios y roles: propietario, editor, lector e invitado de cliente. Si Martin hospeda a varios clientes, levanta una instancia por cliente.
- **Fase B**: varios espacios en una misma instancia, con organizaciones, invitaciones y RLS por `espacio_id`, cuando haga falta.

**El modelo lleva `espacio_id` en todas las tablas desde el primer día**, aunque en la fase A solo haya uno. Así pasar a la B no es una migración de datos. **Y el aislamiento ya lo impone PostgreSQL desde la fase A** (RLS con `FORCE` en todas las tablas y una política por `workspace_id`, como Aerset): la fase B solo añade más espacios, no seguridad nueva.

**Por qué**: Martin quiere publicarlo y poder hospedarlo (22 nov 2026). Una instancia por equipo es lo más simple y seguro para empezar. Dejar preparado el `espacio_id` evita la «migración seria» que el diseño anterior aceptaba.

**Lo que sigue fuera**: no hay cobros, planes ni Stripe en el código. Si Martin cobra por hospedar, se hace fuera de la app.

> **Actualizado por ADR-046 y ADR-048 (28 nov 2026)**: la fase A es la edición Comunidad; la fase B llega con Enterprise y Cloud a través del punto de extensión `WorkspaceProvisioning`. Cobros, planes y Stripe siguen fuera de **esta base**: viven en el repo privado `lightwake-cloud`.

**Coste aceptado**: hay roles y permisos desde el principio, una pantalla de equipo y acceso (E27) y tests de autorización.
