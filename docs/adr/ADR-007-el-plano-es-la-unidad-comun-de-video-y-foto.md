# ADR-007 — El plano es la unidad común de vídeo y foto

- **Estado**: aceptado
- **Fecha**: 2026-11-22

**Qué**: un `Proyecto` tiene `tipo` VIDEO o FOTO. Los dos usan partes, planos, localizaciones, permisos, realidad, viñetas, sol y guía de rodaje. **Solo el vídeo** usa tiempos en pantalla, voz, música, cues de sonido y animatic. En foto, un plano es una foto de la lista (shot list) y lleva campos propios opcionales: orientación, cuántas tomas y objetivo de entrega.

**Por qué**: Martin lo decidió así, y el 80 % de la preparación es igual en los dos.

**Coste aceptado**: hay columnas que en foto quedan vacías (`inicio_s` y `fin_s`). Es mejor eso que dos modelos.
