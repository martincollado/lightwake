# ADR-024 — Claves de IA por espacio, y presupuesto por espacio

- **Estado**: aceptado
- **Fecha**: 2026-11-22

**Qué**: cada espacio pone **sus claves** de proveedor (Anthropic para el asistente, Gemini o ElevenLabs para imagen, voz y sonido), cifradas en la base de datos con una clave de la instancia. El tope de gasto y las aprobaciones (ADR-013) van por espacio, y por usuario si el propietario lo quiere.

**Por qué**: en un servicio autohospedado, el gasto es de quien lo usa, no de quien lo instala.
