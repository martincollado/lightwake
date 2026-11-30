# ADR-018 — Primero el diseño en Pen, después el código

- **Estado**: aceptado
- **Fecha**: 2026-11-22

**Qué**: antes de escribir una línea de código de la app, **cada pantalla se diseña entera en un fichero `.pen`** (la herramienta Pencil, a través del MCP `pencil`). El fichero es un único fichero, `design/lightwake.pen`, con todas las pantallas (nunca un `.pen` aparte por pantalla o por funcionalidad; está fuera de git porque lleva material del corto de referencia, así que se edita en el checkout principal, no en un worktree). Hay copias de seguridad fuera del repositorio. Martin lo aprueba pantalla a pantalla. Hasta que el diseño esté aprobado no se escribe código: ni la API, ni el MCP, ni la web. La implementación sigue lo aprobado. Si al implementar algo no encaja, se cambia primero el diseño y después el código.

**Por qué**: es como quiere trabajar Martin («primero va pen, diseño y luego implementación»). Además el diseño completo pone a prueba el modelo de datos: cada campo que una pantalla enseña tiene que existir en el §2, y cada campo del §2 tiene que verse en algún sitio.

**Cómo**:

- Hay un marco por pantalla. Escritorio a 1440 px, móvil a 390 px donde aplique, y los estados vacío, con datos, cargando y error donde cambian algo.
- Los tokens salen de `DESIGN.md`, que se escribe a la vez.
- Los datos de ejemplo son **inventados**. Nunca material personal.
- Como referencia de estilo de trabajo están diseños `.pen` de otros proyectos del autor. Se abren **solo con las herramientas del MCP `pencil`**, nunca leyendo el fichero, porque está cifrado.
- El inventario está en el §6.0.

**Coste aceptado**: el código empieza más tarde, a cambio de no rehacer pantallas.
