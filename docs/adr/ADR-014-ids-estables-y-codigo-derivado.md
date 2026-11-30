# ADR-014 — Ids estables y código derivado

- **Estado**: aceptado
- **Fecha**: 2026-11-22

**Qué**: el `id` de un plano en el corto de referencia es `"1.1"`, que mezcla parte y orden. Aquí cada fila tiene un `UUID` estable, y el **código** visible (`1.1`, `V4`) se calcula a partir de la parte y el orden. Reordenar renumera los códigos sin romper vínculos (lienzo, viñetas, cues). Los ficheros exportados usan el código (`storyboard/1.1.png`), como hasta ahora.
