# ADR-012 — La guía de rodaje es un HTML autocontenido

- **Estado**: aceptado
- **Fecha**: 2026-11-22

**Qué**: el worker genera un único `.html` con los datos en JSON, las imágenes en base64 y la mezcla del animatic aparte o incrustada (pregunta abierta: tamaño). El progreso («rodado») se guarda en `localStorage`. No necesita backend ni cobertura para funcionar. Para eso las **tipografías van incrustadas** (WOFF2 en base64) o se usan las del sistema. La guía del corto de referencia las cargaba de Google Fonts, y sin cobertura cambiaban. Sin conexión lo único que deja de funcionar son los enlaces a Google Maps; las coordenadas se ven siempre como texto.

**Por qué**: en un muelle o un acantilado no hay cobertura, y la guía hecha a mano para el corto de referencia funcionó así. Se puede pasar por AirDrop y abrir sin iniciar sesión.

**Coste aceptado**: el progreso vive en el móvil. Para devolverlo a la app, la guía exporta un código o JSON que la app importa (fase 5). Sincronizar en vivo queda fuera.
