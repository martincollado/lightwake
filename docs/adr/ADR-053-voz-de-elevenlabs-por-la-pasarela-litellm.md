# ADR-053 · La voz de ElevenLabs por la pasarela LiteLLM; música y efectos, con la clave del espacio

- **Estado**: propuesto (7 dic 2026). Lo provoca la prueba de punta a punta de Martin en pro con «Vital Alsar - Promo»: la música de ElevenLabs falló con un 404 «no key stored for this provider», que la web enseñó como «No se encontró.» (hallazgo E2E-07), y la voz va siempre por `eleven_multilingual_v2`, que lee en voz alta las etiquetas como `[warmly]` (hallazgo E2E-03).
- **Relación**: amplía el ADR-033 (IA de la instancia por Vertex o por la pasarela) y el ADR-024 (claves por espacio). Respeta el ADR-013 (nada de pago sin presupuesto ni un sí) y el ADR-047 (integraciones con interruptor por espacio).

## Contexto

En una instancia con `AI_BACKEND=litellm` (Cloud en mc-hetzner), Gemini lo pone la instancia: cada espacio llama a la pasarela con su clave virtual (`lightwake:ws:<uuid>`), LiteLLM pone el techo y devuelve el coste real (`x-litellm-response-cost`), y Cloud liquida los créditos con esa cifra. ElevenLabs, en cambio, exige una clave guardada en cada espacio. Sin ella, ni la voz, ni la música, ni los efectos funcionan.

Lo que ofrece LiteLLM 1.112.1 (comprobado en el pod de la pasarela el 7 dic 2026):

- **Voz (texto a voz)**: ruta nativa `/v1/audio/speech` con modelos `elevenlabs/<modelo>`. La clave virtual se acepta como en el resto de rutas (`x-litellm-api-key`). La respuesta lleva `x-litellm-response-cost`. `voice_settings` llega a ElevenLabs dentro de `extra_body`. El mapa de precios de LiteLLM no trae ningún `elevenlabs/eleven_*` de voz, así que sin un precio fijado el coste sería 0.
- **Música (`/v1/music`) y efectos (`/v1/sound-generation`)**: sin ruta nativa ni pass-through propio de ElevenLabs. Lo único sería una pass-through genérica (`general_settings.pass_through_endpoints`), pero exigir la clave virtual en ella (`auth: true`) es Enterprise, y la pasarela corre la edición libre. Sin `auth`, cualquiera que llegue a la pasarela gastaría la clave de ElevenLabs de la instancia, sin techo y sin gasto por espacio.

## Decisión

### 1. La voz la pone la instancia cuando la pasarela la sirve

- Nuevo interruptor `LITELLM_ELEVENLABS_VOICE` (API), apagado por defecto y solo con `AI_BACKEND=litellm`. Encendido significa que la pasarela tiene un `elevenlabs/<modelo>` por cada modelo de `voice_models.MODELS`, con la clave de ElevenLabs de la instancia y un precio fijado.
- La voz va a `{LITELLM_BASE_URL}/v1/audio/speech` con la clave virtual del espacio (el mismo `gateway_scope` que Gemini). El gasto queda en LiteLLM bajo el alias del espacio y la generación se liquida con el coste que devuelve la pasarela.
- **La instancia gana a la clave del espacio para la voz.** Si un espacio guardó su clave, esa clave se sigue usando para música y efectos, pero no para la voz. Así la regla de quién paga es una sola por tipo (Cloud cobra créditos de la voz) y no depende de qué clave haya guardada. Consecuencia: una voz clonada en la cuenta del espacio no está en la cuenta de la instancia. Si hace falta, se revisará cuando llegue la BYOK por la pasarela.
- **El interruptor del espacio (ADR-047) gobierna su clave, no la voz de la instancia.** Con ElevenLabs apagado en el espacio, la voz sigue yendo por la pasarela (igual que Gemini cuando lo pone la instancia), y la música y los efectos se rechazan. Integraciones lo dice en la tarjeta apagada. Lo cubre `test_elevenlabs_gateway_api.py`.
- Los `voice_id` son de la cuenta de ElevenLabs de la instancia: las voces prediseñadas y las que esa cuenta haya añadido. La pasarela no lista voces.

### 2. Música y efectos siguen con la clave del espacio

- Por lo dicho arriba: sin autenticación en la pass-through no hay gasto por espacio ni techo, y abrir la clave de la instancia a todo el clúster no es aceptable. Si la pasarela pasa a Enterprise o LiteLLM añade una ruta nativa de música, se revisa este punto.
- ElevenLabs queda como integración mixta: su origen sigue siendo el espacio (su clave se guarda, se prueba y se enciende como antes) y el estado lleva `instance_capabilities: ["tts"]`. Integraciones dice «Lo pone tu instancia» para la voz y sigue pidiendo la clave para lo demás.
- Internamente, el conjunto `managed` sigue siendo de nombres de proveedor (servido para todo) y lleva además `kinds`, los pares (proveedor, tipo) que la instancia sirve en parte (`endpoints.ManagedAI`, `serves`). `origin_of` lo usa para que la metering de Cloud cobre la voz a la instancia y la música y los efectos al espacio. `backend_info` lo enseña como `instance_kinds: {"elevenlabs": ["voice"]}`.

### 3. Modelo de voz elegible y etiquetas de audio

- `params.model_id` elige el modelo: `eleven_multilingual_v2` (por defecto, para no cambiar lo que ya había), `eleven_v3` o `eleven_v4`. Otro valor es un error de validación. El modelo elegido queda en la generación.
- `eleven_v4` y `eleven_v3` interpretan las etiquetas y `eleven_multilingual_v2` las lee. Con este último se quitan del texto antes de estimar y de enviar (los dos cuentan los mismos caracteres). La estimación lo dice (`audio_tags_removed`) y la herramienta MCP `budget_generation` lo avisa y propone `eleven_v4`.

### 4. Precio

- La estimación sigue en 0,18 USD por 1000 caracteres para los tres modelos, una cifra alta a propósito para que nunca salga baja. En la pasarela se fija el mismo `input_cost_per_character` (0,00018), porque si no LiteLLM daría 0 y la voz saldría gratis en los créditos. Queda pendiente cruzarlo con la primera factura de ElevenLabs y ajustarlo por modelo en los dos sitios a la vez.

## Consecuencias

- En Cloud, un espacio nuevo genera voz sin pegar ninguna clave. La música y los efectos siguen pidiendo la clave de ElevenLabs del espacio, igual que hoy.
- La pasarela guarda una clave más (`ELEVENLABS_API_KEY` en `litellm-env`, desde GSM `services-litellm-elevenlabs`). Mejor una clave de ElevenLabs solo para la pasarela, limitada a texto a voz y con un tope mensual de créditos en la propia cuenta.
- Stg y pro comparten la pasarela, así que el cambio de configuración de LiteLLM afecta a los dos a la vez y el despliegue de su única réplica es un corte breve.
- Comunidad no cambia: sin el interruptor, todo sigue como antes.
