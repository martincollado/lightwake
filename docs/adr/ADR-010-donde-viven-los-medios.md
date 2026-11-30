# ADR-010 — Dónde viven los medios

- **Estado**: aceptado
- **Fecha**: 2026-11-22

**Qué** (propuesta, pendiente de Martin): hay dos clases de medios.

- **Ligeros y propios del proyecto**: viñetas, tomas de voz, música, efectos, fotos de scouting, LUT y la guía exportada. Van a **Google Cloud Storage** (decisión del dueño el 22 nov 2026: nada de S3), o una carpeta local para quien autohospede en un solo servidor. Cada uno se guarda con su `sha256` y la app es su dueña.
- **Pesados y de cámara**: RAW, proxies, ProRes del animatic y stock de Envato. **Se quedan en el SSD.** La app solo guarda su ruta como `RUTA_LOCAL` y nunca los sube.

**Por qué**: los medios de cámara pesan cientos de GB y el flujo de montaje vive en el Mac (Fototeca, DaVinci y el SSD). Las viñetas y las voces, en cambio, tienen que verse desde la web y desde la guía en el móvil.

**Coste aceptado**: un asset `RUTA_LOCAL` solo existe con el SSD montado, y la app lo marca como «no disponible» cuando el runner no lo ve. Está en las preguntas abiertas.
