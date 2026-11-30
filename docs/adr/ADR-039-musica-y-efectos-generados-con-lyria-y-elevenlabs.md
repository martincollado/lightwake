# ADR-039 — Música y efectos generados: Lyria por Vertex y ElevenLabs, con el mismo flujo de aprobación

- **Estado**: propuesto (24 nov 2026)
- **Fecha**: 2026-11-24
- **Relacionado**: README fase 5, ADR-013 (presupuesto y sí explícito), ADR-024 (claves por espacio), ADR-033 (Vertex con identidad federada), ADR-028 (originales intactos)

## Decisión

1. **Los mismos pasos que imagen y voz**: presupuestar (solo estima), aprobar (el sí explícito, con el tope mensual y la política de gasto), ejecutar y registrar. El MCP solo presupuesta (`budget_generation` acepta `music` y `sfx`); aprobar y ejecutar es de la app.
2. **Lyria 2 (`lyria-002`) por Vertex** con la identidad de la instancia, sin claves. Proveedor `gemini`, tipo `music`; solo existe con `AI_BACKEND=vertex`. Genera **un fragmento instrumental fijo de unos 30 s** (WAV 48 kHz estéreo); no hay parámetro de duración, y el texto debe ir en inglés de EE. UU. La respuesta trae `bytesBase64Encoded` (sin `mimeType`) y su cabecera WAV declara el doble de datos del real, así que la duración se calcula con los bytes.
3. **Región de Lyria aparte** (`VERTEX_MUSIC_LOCATION`, `us-central1` por defecto): la documentación lista `global` pero su ejemplo usa `us-central1`; el 24 nov 2026 `global` no dio respuesta en 180 s (error de red de httpx, sin saber si llegó a facturarse) y `us-central1` sí.
4. **ElevenLabs** con la clave del espacio: efectos (`POST /v1/sound-generation`, 0,5–30 s) y música (`POST /v1/music`, 3–600 s). La duración es obligatoria para que la estimación sea exacta.
5. **Precios** en `ai/music_models.py`, con fecha y fuente. Las estimaciones van en USD (el tope mensual solo compara USD) y se eligen para no quedar nunca por debajo: Lyria 0,002 USD/s sobre el clip más largo documentado (32,8 s); ElevenLabs, la cifra creíble más alta de las que se contradicen. Todas marcadas como no verificadas.
6. **Qué se crea al terminar**: la música es una **pieza nueva** (con un segmento sobre todo el clip si se conoce su duración); solo queda activa si el proyecto no tenía ninguna. Un efecto **nunca sustituye** el archivo del cue (puede ser una grabación real): queda como candidato (`target.cue_id`) hasta que se pulsa «Usar este» (`PUT /audio/cues/{id}/asset`). El enlace lo hace una sola función de dominio (`link_generated`) para la ejecución en la API y para la descarga del worker. El objetivo se valida al presupuestar y antes de gastar.
7. **Gusto del dueño en la interfaz**: el sonido real es lo preferido. El diálogo de efectos recomienda grabarlo con el DJI Mic y avisa de que los sonidos generados de niños y gente suenan falsos.

## Permisos de IAM

El rol `lightwakeVertexPredict` tiene solo `aiplatform.endpoints.predict`, que es el permiso del método `predict` de los modelos de editor. Lyria se llama con `:predict` sobre `publishers/google/models/lyria-002`, así que debería bastar; la documentación de Lyria no cita ningún permiso. No se ha podido comprobar con esa identidad (la prueba se hizo con la cuenta personal del dueño, con más permisos).
