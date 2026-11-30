# ADR-013 — Nada de pago sin presupuesto y sin un sí

- **Estado**: aceptado
- **Fecha**: 2026-11-22

**Qué**: toda generación de pago (imagen, voz, música o efectos) pasa por estos estados: `PRESUPUESTADA → APROBADA → EN_CURSO → COMPLETADA/FALLIDA`. Martin aprueba de forma explícita. La app guarda el coste estimado y el real. Ningún trabajo se lanza solo, ni por un horario ni por una cascada.

En la fase 1 la regla la cumple Claude: hace `estimate_only` en ElevenLabs, pide el OK y luego registra la generación con su coste por MCP. En la fase 4 la cumple la propia app.

**Por qué**: es la norma de Martin con ElevenLabs y con Gemini, y no le gustan las sorpresas de precio. El coste real ha salido por debajo del estimado (35 s de música costaron 531 créditos), pero eso no cambia la norma.
