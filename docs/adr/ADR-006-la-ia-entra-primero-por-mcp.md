# ADR-006 — La IA entra primero por MCP

- **Estado**: aceptado
- **Fecha**: 2026-11-22

**Qué**: en la fase 1 la app no llama a ningún modelo. Claude, desde Claude Code o claude.ai, piensa, escribe y genera con sus propios conectores. En el corto de referencia, las viñetas se hicieron con Gemini (Nano Banana) dentro de un flujo de ElevenLabs, igual que la voz, la música y los efectos. Después registra el resultado en la app por MCP. Los botones de generar dentro de la app llegan en la fase 4 (§8.2).

**Por qué**: es como se trabajó en los dos cortos, y funciona. Además el modelo de datos se valida con uso real antes de construir interfaz y adaptadores de proveedores.

**Coste aceptado**: en la fase 1 la app no puede regenerar una viñeta sola. Claude lo hace.

**MCP por usuario**: cada usuario conecta su Claude con su propio token OAuth, y las herramientas respetan su rol.

**Reglas del MCP**, aprendidas en el proyecto anterior (`docs/adr/ADR-002` de aquel repositorio):

- HTTP sin estado (`stateless_http`) desde el principio, para que un despliegue no cuelgue al cliente.
- Servido como ASGI con Granian, no con `mcp.run()`.
- Doble autenticación: OAuth para las sesiones interactivas y una clave de API para agentes.
