# ADR-001 — App nueva, no un módulo de Aerset

- **Estado**: aceptado
- **Fecha**: 2026-11-22

**Qué**: un repositorio y una app propios.

**Por qué**: Aerset está en fase de pulido y es un SaaS de dron con multiempresa, RLS y cuotas. Esta app es open source y autohospedable (ADR-002 y ADR-020), y su núcleo es la narración (texto, ritmo, sonido), no la operación de vuelo.

**Alternativa considerada**: un módulo dentro de Aerset, que ya tiene proyectos, localizaciones, permisos y storyboard. Se descarta porque arrastraría el modelo multiempresa y metería riesgo en un producto que se está puliendo.

**Coste aceptado**: hay conceptos duplicados (localización, permiso). No se comparte código con Aerset. Se copian ideas cuando hagan falta.
