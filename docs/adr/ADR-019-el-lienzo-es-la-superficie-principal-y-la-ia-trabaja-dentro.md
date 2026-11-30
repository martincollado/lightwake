# ADR-019 — El lienzo es la superficie principal, y la IA trabaja dentro de él por propuestas

- **Estado**: aceptado
- **Fecha**: 2026-11-22

**Qué**: el lienzo deja de ser una vista más. Es donde Martin trabaja, y la IA (Claude por la API, con las herramientas del MCP) actúa dentro de él. Lo que la IA crea o cambia llega como **propuesta** (`PropuestaIA`) y solo se aplica al aceptarla (§6.3.2).

**Por qué**: es lo que más le interesa a Martin y lo que hace especial a la referencia. Las propuestas mantienen dos reglas de la casa: nada se escribe sin un sí, y la realidad no se inventa.

**Alternativa considerada**: que la IA escriba directamente y se deshaga si no gusta. Se descarta porque mezcla lo comprobado con lo propuesto y porque las generaciones cuestan dinero.

**Coste aceptado**: hace falta una tabla de propuestas y una forma de pintar nodos fantasma. El asistente con contexto pasa de la fase 4 a la fase 2, solo para texto y estructura; los botones de pago siguen en la fase 4.
