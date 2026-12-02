# ADR-047 — Integraciones con interruptor por espacio, y Aerset como integración de drones

- **Estado**: aceptado (28 nov 2026)
- **Fecha**: 2026-11-28
- **Relacionado**: ADR-013 (nada de pago sin un sí), ADR-024 (claves de IA por espacio), ADR-032 (normativa de dron), ADR-039 (música y efectos), ADR-040 (asistente con Pydantic AI y LiteLLM), ADR-046 (ediciones)

## Contexto

Hoy cada proveedor está escrito a mano en varios sitios:

- La tupla `PROVIDERS` de `lightwake_domain/services/provider_keys.py` (Anthropic, Gemini, ElevenLabs, Pexels y Unsplash) y `AI_PROVIDERS` de `apps/api/src/lightwake_api/providers.py`.
- Una tarjeta por proveedor en `Integrations.tsx` (Ajustes → Integraciones) y sus textos en los catálogos.
- Las claves se guardan bien: tabla `provider_keys`, cifradas por espacio con una clave derivada de `SECRETS_KEY`.
- El encendido es global: `AI_NETWORK_ENABLED` y `REFERENCES_NETWORK_ENABLED` por instancia, no por proveedor ni por espacio.
- Cuando la instancia sirve la IA (`AI_BACKEND=vertex|litellm`), el espacio no puede poner su clave de Gemini, pero la interfaz no lo explica como tal.

Martin quiere un sistema de «plugins»: un interruptor por proveedor que, al encenderlo, habilita el campo de su token, y así con todo. Y quiere la primera integración que no es de IA: **Aerset**, su producto de drones, para que quien necesite saber algo de drones lo consulte desde Lightwake poniendo un token de su cuenta de Aerset.

## Decisión

### Registro de integraciones (en el dominio)

Cada integración se declara una vez, en `lightwake_domain.integrations`:

- `id`, nombre y descripción (por catálogo de i18n), categoría (`ai_text`, `image`, `voice`, `music`, `references`, `drones`…).
- **Campos de credencial** con su tipo (secreto, texto, URL), validación y si son obligatorios.
- **Prueba de conexión** (la petición mínima y barata que confirma que la clave vale, como el `key_check_request` de hoy).
- **Capacidades** que aporta (`voice.tts`, `music.generate`, `drones.briefing`…).
- **Origen posible**: `workspace` (el espacio pone su clave) o `instance` (la instancia lo sirve, p. ej. Gemini por LiteLLM o Vertex).
- **Edición mínima** (ADR-046), por si alguna fuera solo de Enterprise o Cloud. Las de hoy son todas de Comunidad.

La API, el worker, el asistente y el MCP **preguntan por capacidades** («¿hay `voice.tts` activo en este espacio?»), no por nombres de proveedor ni variables de entorno. Así el asistente sabe qué puede ofrecer y la interfaz no muestra botones que no funcionarían.

### Estado por espacio

- `provider_keys` se mantiene para el secreto cifrado. Se añade el **interruptor por espacio** (encendida o apagada) y la configuración no secreta, en una migración propia y sola en su PR.
- **Propuesta**: apagar no borra la clave; la deja guardada e inactiva, y «Quitar clave» es una acción aparte.
- Los interruptores globales de la instancia (`AI_NETWORK_ENABLED`, `REFERENCES_NETWORK_ENABLED`) siguen mandando por encima: si la instancia apaga la red, ninguna integración sale, y la pantalla lo dice.
- Solo el propietario enciende, apaga y pone claves, como hoy.

### Pantalla: Ajustes → Integraciones

- Generada desde el registro: una tarjeta por integración con su interruptor; al encenderla aparecen sus campos, «Probar conexión» y el estado.
- Lo que sirve la instancia sale como **«Lo pone tu instancia»**, sin campo de clave.
- **Se diseña antes en Pen** (ADR-018) y Martin la aprueba; sustituye a la sección de claves actual.

### Aerset como integración de drones

- Integración `aerset`, categoría `drones`, capacidad `drones.briefing`: una clave de Aerset del usuario, de solo lectura.
- Aerset expone una API para terceros con token; los detalles (alcance, cupos, autenticación) están en su propio repositorio y no se describen aquí.
- **En Lightwake**: en el plano y en el sitio, «Normativa de dron (Aerset)» con zonas, requisitos, espacio aéreo y meteo para esas coordenadas y fecha; y una herramienta del asistente para consultarlo. Solo se envían coordenadas y fecha, y solo con la integración encendida. La respuesta se muestra con su fuente y su fecha, nunca como dato de realidad comprobado por Lightwake (CLAUDE.md, «Realidad»).
- Lightwake llama a Aerset **desde su servidor** (API o worker), así que no hace falta CORS en Aerset.

La integración `aerset` se activa cuando la API de terceros de Aerset está disponible; hasta entonces, queda declarada pero apagada. Detalles en el repositorio de Aerset.

**Hecho en lightwake-private-history#49 (2026-12-02).** El contrato es `GET /v1/drones/briefing` de Aerset, con una clave `aek_` del estudio:
- **Dos llaves para salir.** El interruptor de la instancia `DRONES_NETWORK_ENABLED` (apagado por defecto) y la integración encendida en el espacio, con su clave. Sin las dos, la ficha no pinta nada y el asistente contesta «compruébalo».
- **Qué sale.** Solo `lat`, `lon` (4 decimales) y `date`. La clave va en la cabecera, nunca en la URL. Lo fija un test sobre la petición exacta.
- **Cupo.** Cada consulta gasta una del cupo mensual del estudio en Aerset. Por eso la respuesta se guarda por espacio, punto y fecha (`drone_briefings`, RLS por espacio) y vale 6 horas. Quien solo ve nunca gasta: ve lo guardado, marcado como «puede haber cambiado», o «sin consultar». Una negativa (clave rechazada, cupo, 429) o una respuesta sin ninguna sección no se guarda.
- **Fecha.** Por defecto, el próximo día de rodaje; sin fechas, hoy, y la ficha lo dice. Una fecha pasada o a más de un año no se consulta.
- **La URL base** es configuración de la instancia (`AERSET_BASE_URL`), nunca del espacio. Así una clave no puede viajar a un servidor elegido por quien la escribe.
- **Probar la clave sin gastar cupo.** Aerset no tiene un «quién soy» gratis para las claves `aek_`. La prueba de Ajustes → Integraciones pide un briefing de 2000-01-01: Aerset comprueba la clave y rechaza la fecha (422 `briefing.date_out_of_range`) antes de contar el cupo. 422 con ese código = clave buena; 401/403 = mala; cualquier otra cosa no prueba nada.

## Alternativas descartadas

- **Plugins cargados en tiempo de ejecución desde paquetes externos.** Superficie de ataque y de soporte que hoy no hace falta: las integraciones viven en el código y se declaran en el registro.
- **Un interruptor solo global por instancia.** No deja que cada espacio decida qué usa y paga (ADR-024).
- **Que Lightwake lea la normativa de drones por su cuenta.** Duplicaría el trabajo de Aerset.

## Consecuencias

- Una migración (interruptor y configuración no secreta por integración), sola en su PR.
- Las rutas de claves (`/settings/provider-keys/…`) pasan a rutas de integraciones (propuesta: mantener las viejas mientras la web migra).
- Cada integración nueva = una entrada en el registro, su prueba de conexión, su implementación (`Generator` o cliente) y sus textos; nada más.
- Diseño en Pen de Ajustes → Integraciones antes de la interfaz.
- Trabajo en Aerset (API de terceros) antes de la integración `aerset`.
