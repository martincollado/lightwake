# ADR-042 — Valoración, detalles y guardarraíles del asistente en la interfaz

- **Estado**: propuesto
- **Fecha**: 2026-11-27
- **Sustituye a**: —
- **Relacionado**: ADR-040 (el asistente sobre LiteLLM; no se edita), ADR-025, ADR-038

## Contexto y problema

El diseño aprobado (Pen E92 y M92) pide valorar las respuestas, ver sus detalles, ver qué hace un guardarraíl y una tarjeta «Calidad y trazas» en Ajustes. La valoración ya se guardaba en la respuesta (migraciones 0048 y 0049) y se reenviaba a Lens (ADR-040). Faltaba decidir quién ve qué y qué se guarda de un mensaje que el guardarraíl rechaza.

## Decisión

- **Quién ve qué**. Todos los miembros ven especialista, modelo, tokens, coste y hora de una respuesta, y las cifras de «Calidad y trazas» (conteos de 7 días; sin texto ni personas). Solo el propietario (`actor.owner`) recibe `trace_id`, `lens_url`, «Abrir Lens» y «Instrucciones gestionadas»: se quitan en el servidor.
- **API**: `DELETE /v1/assistant/messages/{id}/feedback` (quitar la valoración; idempotente; no se reenvía) y `GET /v1/assistant/quality`. `POST …/feedback` es idempotente: una valoración por respuesta, la última manda.
- **El texto no se guarda hasta que la pasarela lo acepta.** El mensaje del usuario (y la sustitución del turno que una edición o un reintento reemplaza) se escriben en la misma transacción que la respuesta. Si el guardarraíl bloquea, solo queda una fila `blocked` sin texto («No enviado»); si no pudo revisar (`guardrail_error`) o falla el proveedor sin haber gastado, no queda nada del turno, y una edición rechazada deja intacto el turno anterior y sus propuestas. Un fallo que ya gastó tokens sí guarda el turno (coste y traza). Coste de diferir la escritura: recargar a mitad de turno no muestra aún la pregunta, y un corte tras aceptar la pasarela y antes de guardar la pierde. El evento de error lleva `reason` (`secrets` u `other`), nunca el patrón.
- **Reenvío a Lens**: en segundo plano y en proceso, sin cola. Las valoraciones de una respuesta salen de una en una y cada una envía lo guardado cuando le toca (la última gana; una reemplazada o quitada se salta); el resultado se guarda solo en la valoración de su versión (`feedback_at`). Si el proceso se detiene tras guardar y antes de enviar, `feedback_lens_status` queda vacío o `failed`: es el registro de lo que no llegó, y la valoración no se pierde.
- **Datos enmascarados**: la web convierte los marcadores `[X_REDACTED]` en chips; el organizador de briefs devuelve `redacted` (tipos, nunca valores) y «Aceptar» deja el campo para que lo escriba la persona.

## Alternativas descartadas

- Guardar el texto como `pending` y borrarlo al bloquear: deja una ventana en la que el secreto está confirmado si el proceso se detiene antes de la limpieza.
- Una cola o bandeja de salida para Lens: coste desproporcionado para un dato de calidad que el propio `feedback_lens_status` ya marca como pendiente o fallido.
- Guardar entrada y salida de tokens por separado: pide una migración propia; se enseña el total.

## Consecuencias

- `trace_id` deja de llegar a los miembros (cambio de contrato). `MessageOut.status` admite `blocked`.
- Un turno fallido ya no deja el mensaje del usuario sin respuesta en el hilo ni en el historial del modelo.
