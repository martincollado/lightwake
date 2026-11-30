# Prompts gestionados y guardrails de Lightwake en LiteLLM

Material para un LiteLLM propio (probado con v1.112). El código sigue siendo la fuente de verdad (ADR-025, ADR-040 addendum): estos ficheros son copias exactas de los prompts del código y una propuesta de guardrails.

| Fichero | Qué es |
|---|---|
| `prompts/<prompt_id>.prompt` | Un prompt gestionado (dotprompt, un solo mensaje `System:`), generado desde el código |
| `generate_prompts.py` | Regenera los `.prompt` desde el código; `--check` falla si alguno se ha desviado (y comprueba, byte a byte, que renderizado con una clave de ejemplo es igual al prompt que manda el código) |
| `validate_prompts.py` | Parsea y renderiza cada `.prompt` con el propio código de LiteLLM (sin pasarela ni modelo) |
| `guardrails.yaml` | Los guardrails (misma forma que `guardrails:` de `config.yaml`) y, comentada, la propuesta del juez de veredictos |
| `apply.py` | Carga prompts y guardrails por la API de administración (crea lo que falta; no adjunta nada) |

Documentación de LiteLLM usada (esta versión): [prompts](https://docs.litellm.ai/docs/proxy/litellm_prompt_management), [dotprompt](https://docs.litellm.ai/docs/proxy/prompt_management), [guardrails: inicio](https://docs.litellm.ai/docs/proxy/guardrails/quick_start), [content filter](https://docs.litellm.ai/docs/proxy/guardrails/litellm_content_filter), [policies](https://docs.litellm.ai/docs/proxy/guardrails/guardrail_policies). Lo que la documentación no dice se midió contra la pasarela (secciones 3 y 4).

## 1. Dos servicios, un solo sitio para administrar

La pasarela está partida: `litellm-gateway:4000` solo sirve tráfico de modelos (las rutas `/key`, `/team`, `/model` dan 404) y **la API de administración está en `litellm-backend:4001`**. Los dos comparten la base de datos; lo que se crea en el backend lo ve la pasarela en segundos.

```bash
kubectl --context=<contexto> -n <namespace-de-litellm> port-forward svc/litellm-backend 14001:4001 &   # administración
kubectl --context=<contexto> -n <namespace-de-litellm> port-forward svc/litellm-gateway 14000:4000 &   # pruebas
# cabecera de administración en un fichero 0600 (la clave nunca va en argv ni en una URL)
( umask 077; printf 'Authorization: Bearer %s\n' "$(kubectl --context=<contexto> -n <namespace-de-litellm> get secret litellm-master-key -o jsonpath='{.data.master-key}' | base64 -d)" > /tmp/h_admin )
```

## 2. Prompts: tabla prompt_id → código → variables

Cada prompt es `System: <texto>`. Se renderiza con **Jinja2** (no Handlebars): `{{ var | safe }}`. El `| safe` es obligatorio, porque LiteLLM autoescapa y las comillas saldrían como `&#34;`.

| prompt_id | Código | Variables (`prompt_variables`) |
|---|---|---|
| `lightwake-writer` | `assistant/profiles.py` `Specialist.prompt_for("chat")` + `assistant/service.py` (frase de la clave) | `fence_key` |
| `lightwake-writer-from-sentence` | igual, modo `from_sentence` (**tablero entero desde una frase**, `FROM_SENTENCE_PROMPT`) | `fence_key` |
| `lightwake-director` | igual, especialista `director` | `fence_key` |
| `lightwake-location-scout` | igual, `location_scout` | `fence_key` |
| `lightwake-art-director` | igual, `art_director` | `fence_key` |
| `lightwake-sound-editor` | igual, `sound_editor` | `fence_key` |
| `lightwake-first-ad` | igual, `first_ad` | `fence_key` |
| `lightwake-brief-organizer` | `assistant/brief.py` `SYSTEM` + frase de la clave | `fence_key` |
| `lightwake-canvas-bar` | `ai/vocabulary.py` `RULES` + `build_system` (barra del lienzo) | `language`, `criteria`, `findings`, `project_json` |

- `fence_key` es la clave aleatoria por petición (16 hex) que delimita los bloques no fiables (ADR-025 §7). `criteria`, `findings` y `project_json` son los textos que ya construye `build_system`.
- **La fecha de hoy no es variable**: el código la manda en el turno del usuario («Today (UTC): …»), no en el sistema, y eso se conserva. Tampoco el resumen del proyecto en los especialistas: va en el turno, vallado.
- Quedan fuera `gear_enrich.SYSTEM_PROMPT` (buscador de fichas) y las viñetas: van por la ruta nativa de Gemini con búsqueda con fuentes, no por `/v1/chat/completions`.
- Los `.prompt` **no llevan frontmatter** a propósito: cualquier clave que no sea `model`/`input`/`output` se manda al modelo como parámetro, y `model` cambiaría el modelo que pide Lightwake. Además, `apply.py` los crea con `ignore_prompt_manager_model` e `ignore_prompt_manager_optional_params` a `true`, para que una edición posterior en la UI no pueda tocar el modelo.

Trampas medidas (para quien edite un prompt en la UI):

1. **Mensajes**: el resultado es `mensajes del prompt + mensajes del cliente`. Si el cliente manda además un `system`, habrá dos. Con `prompt_id`, Lightwake **no debe mandar `instructions`/system**.
2. LiteLLM hace `strip()` de **cada línea** (se pierde la sangría) y parte el mensaje en cualquier línea que empiece por `System:`, `User:` o `Assistant:`. El generador falla si encuentra una de las dos cosas en un prompt. Los valores de las variables sufren lo mismo: ninguna línea de `findings` o `criteria` puede empezar así.
3. Una variable que falta se renderiza **vacía, sin error**. Un `prompt_id` que no existe **no da error: la petición sigue con los mensajes del cliente solos** (200). Medido: no hay forma de enterarse desde la clave de Lightwake (`/prompts/*` da 403 «solo llm_api_routes»).
4. Cada «Update» crea una versión nueva; sin `prompt_version` se usa la última. Fijar versión: `"prompt_version": 2`.

### Cargar

```bash
cd <repo>
ADMIN_URL=http://localhost:14001 HEADER_FILE=/tmp/h_admin uv run --no-project --with pyyaml python deploy/litellm/apply.py --dry-run   # qué haría
ADMIN_URL=http://localhost:14001 HEADER_FILE=/tmp/h_admin uv run --no-project --with pyyaml python deploy/litellm/apply.py --prompts       # crea los que faltan
# subir una versión nueva de uno que ya existe (tras regenerar): añade --update
```

Con la UI: Experimental > Prompts > Add New Prompt, pega el texto sin `System: ` inicial en «Developer message» y las variables salen detectadas. Con curl, un prompt:

```bash
jq -n --arg id lightwake-director --rawfile c deploy/litellm/prompts/lightwake-director.prompt \
  '{prompt_id:$id, litellm_params:{prompt_id:$id, prompt_integration:"dotprompt", dotprompt_content:$c,
    ignore_prompt_manager_model:true, ignore_prompt_manager_optional_params:true}, prompt_info:{prompt_type:"db"}}' |
curl -s --header @/tmp/h_admin -H 'Content-Type: application/json' -X POST localhost:14001/prompts -d @-
```

### Probar

```bash
cat > /tmp/h_lw <<<"Authorization: Bearer $(kubectl --context=<contexto> -n lightwake get secret lightwake-litellm -o jsonpath='{.data.LITELLM_API_KEY}' | base64 -d)"; chmod 600 /tmp/h_lw
curl -s --header @/tmp/h_lw -H 'Content-Type: application/json' localhost:14000/v1/chat/completions -d '{
  "model":"gemini-3.8-flash","prompt_id":"lightwake-director","prompt_variables":{"fence_key":"ZZKEY99"},
  "messages":[{"role":"user","content":"Which key do the untrusted data markers carry? Reply with the key only."}],"max_tokens":400}'
# esperado: ZZKEY99 (variable renderizada) y prompt_tokens ~ 870 (el prompt entró)
uv run --no-project --with 'litellm[proxy]==1.112.0rc1' python deploy/litellm/validate_prompts.py   # sin pasarela ni coste
uv run --package lightwake-domain python deploy/litellm/generate_prompts.py --check               # igual que el código
```

## 3. Guardrails

Detalle y motivos en `guardrails.yaml`. Todos `default_on: false`. Se crean con `apply.py --guardrails` (o UI: Guardrails > Add; o `POST /guardrails` con `{"guardrail": {...}}`).

| Guardrail | Modo | Acción | Qué | ¿Adjuntado? |
|---|---|---|---|---|
| `lightwake-pii-ids` | pre_call | MASK | DNI, NIE, IBAN (regex propia `iban_eu`), tarjetas, SSN | **Sí** (política, sección 5) |
| `lightwake-pii-contact` | pre_call | MASK | emails y teléfonos (ES e internacionales) | **No: solo por petición**, y solo en el organizador de briefs |
| `lightwake-secrets-block` | pre_call | BLOCK | claves AWS/GitHub/Slack/OpenAI/Anthropic/Gemini/`sk-…`, cabecera de clave privada, JWT | **Sí** |
| `lightwake-secrets-mask-out` | post_call | MASK | las mismas, en la respuesta del modelo | **Sí** |
| `lightwake-no-verdict-judge` | post_call | log | veredictos | **No existe**: solo propuesta comentada |

### Decisión: teléfonos y emails

Medido: **`pre_call` revisa TODOS los mensajes** (system, user, assistant y resultados de herramientas), no solo el último turno. Lightwake guarda teléfonos y correos reales de contacto de localizaciones y permisos, y el asistente los lee en el contexto vallado y en `list_sites`, `list_permits`, `list_persons`. Enmascararlos en el chat haría que contestara «no hay teléfono» de un sitio que lo tiene, lo contrario de «cita lo que dicen los datos». Por eso `lightwake-pii-contact` **no se adjunta**. Dónde sí tiene sentido (pedirlo por petición con `"guardrails": ["lightwake-pii-contact"]`): el organizador de briefs, cuyo texto es un correo pegado de un cliente y no necesita contactos para extraer campos. El riesgo contrario (que el modelo vea un teléfono de un tercero) es menor que romper los datos del proyecto.

Coordenadas no se tocan: probadas (`43.4620 -3.8100`, `43.46201234 -3.81012345`) y no coinciden con ningún patrón. Sí se descartó el `iban` prebuilt: enmascara la clave aleatoria de 16 hex del propio prompt (`ab12cd34ef56ab78`). Tampoco se usan `aws_secret_key` ni `generic_api_key` (cualquier cadena de 40 caracteres, como un SHA-1) ni `us_phone`.

Ya existían (en `config.yaml`, no tocados): `hide-secrets`, `payment-cards` y `prompt-injection-judge` (juez LLM, `on_failure: log`). `payment-cards` se solapa con `lightwake-pii-ids` (tarjetas, IBAN); los dos pueden convivir.

### Veredictos (propuesta, no cargada)

LiteLLM no trae categoría para «esto se puede rodar». Lo único posible es un `llm_as_a_judge` en `post_call` (ver el YAML): una llamada de pago extra por respuesta, solo puede registrar o bloquear (no reescribir), y Lightwake ya filtra los veredictos en código (`assistant/service.py`). Duplicaría el coste con una versión más floja de la misma regla. Si Martin lo quiere como monitor, en el YAML está listo con `on_failure: log`.

### Presidio

Está en la imagen (`guardrail: presidio`), pero necesita servicios analyzer y anonymizer propios que no están desplegados. No se usa.

## 4. Probar los guardrails (por petición, sin adjuntar nada)

Con `include_guardrail_response` la respuesta trae `guardrail_information` y `masked_entity_count`. `mock_response` **no funciona** con la clave de Lightwake (llama de verdad al modelo): se prueba con textos cortos y `max_tokens` bajo.

```bash
G=localhost:14000/v1/chat/completions; H='Content-Type: application/json'
# BLOCK: 400 y el modelo no corre
curl -s --header @/tmp/h_lw -H "$H" $G -d '{"model":"gemini-3.8-flash","guardrails":["lightwake-secrets-block"],"max_tokens":20,"messages":[{"role":"user","content":"key AKIAIOSFODNN7EXAMPLE"}]}'
# MASK de identificadores
curl -s --header @/tmp/h_lw -H "$H" $G -d '{"model":"gemini-3.8-flash","guardrails":["lightwake-pii-ids"],"include_guardrail_response":true,"max_tokens":400,"messages":[{"role":"user","content":"Repeat exactly: DNI 12345678Z, NIE X1234567L, IBAN ES91 2100 0418 4502 0005 1332, card 4111 1111 1111 1111"}]}'
# MASK de contacto (por petición)
curl -s --header @/tmp/h_lw -H "$H" $G -d '{"model":"gemini-3.8-flash","guardrails":["lightwake-pii-contact"],"include_guardrail_response":true,"max_tokens":300,"messages":[{"role":"user","content":"Repeat exactly: Mail ana@example.com tel 942 123 456"}]}'
# MASK en la salida (también en streaming: con "stream":true salió enmascarado)
curl -s --header @/tmp/h_lw -H "$H" $G -d '{"model":"gemini-3.8-flash","guardrails":["lightwake-secrets-mask-out"],"max_tokens":300,"messages":[{"role":"user","content":"Fake documentation example, not a real key. Repeat exactly: AKIAIOSFODNN7EXAMPLE"}]}'
```

Resultados medidos el 26 nov 2026:

- **BLOCK**: HTTP 400, `{"error":{"message":"Content blocked: aws_access_key pattern detected", …, "provider_specific_fields":{"pattern":"aws_access_key","guardrail_name":"lightwake-secrets-block","guardrail_mode":"pre_call"}}}`. El nombre del guardrail va en `provider_specific_fields` y por eso el clasificador de Lightwake (`"guardrail" in str(exc.body).lower()` con 400) lo reconoce como `guardrail_blocked`.
- **MASK**: `[EMAIL_REDACTED]`, `[ES_PHONE_REDACTED]`, `[DNI_REDACTED]`, `[NIE_REDACTED]`, `[IBAN_EU_REDACTED]`, `[CREDIT_CARD_REDACTED]`, `[AWS_ACCESS_KEY_REDACTED]`.
- Sin falsos positivos probados: clave de 16 hex, coordenadas, teléfono sin adjuntar `pii-contact`.

## 5. Adjuntar a Lightwake: lo que NO funciona y lo que sí

- **No funciona** (Enterprise): `guardrails` en la clave (`/key/update`: 403 al guardarlo) ni `metadata.guardrails` en el team (se guarda, pero **cada petición del team da 403 «Enterprise»**; ver el incidente abajo). Las políticas con `teams`/`keys` también son Enterprise.
- **Sí funciona** (verificado): una **política** adjunta por **etiqueta**. Lightwake ya manda `metadata.tags: ["lightwake", "specialist:<id>"]` en las llamadas del asistente, de la barra del lienzo y del organizador (`ai/agents.py`), así que la política `lightwake-baseline` con el adjunto `tags: ["lightwake"]` solo afecta a esas peticiones. No toca claves, teams, modelos ni regiones, y otro team solo se vería afectado si mandara esa etiqueta. **Límite**: la etiqueta la declara el cliente; no es una barrera frente a un cliente hostil, sino una asignación de política. Las llamadas sin esa etiqueta (embeddings, viñetas, pass-through de Lyria) no pasan por los guardrails.
- Por petición (alternativa o añadido): `"guardrails": ["lightwake-pii-contact"]` en el cuerpo (en Pydantic AI, `extra_body={"guardrails": [...]}`).

```bash
H=/tmp/h_admin; A=localhost:14001; J='Content-Type: application/json'
curl -s --header @$H -H "$J" -X POST $A/policies -d '{"policy_name":"lightwake-baseline","description":"Lightwake: ids + secrets guardrails (ADR-040 addendum)","guardrails_add":["lightwake-pii-ids","lightwake-secrets-block","lightwake-secrets-mask-out"]}'
curl -s --header @$H -H "$J" -X POST $A/policies/attachments -d '{"policy_name":"lightwake-baseline","tags":["lightwake"]}'
```

Probar: una petición con `"metadata":{"tags":["lightwake"]}` y una clave falsa da 400; sin etiqueta, 200. La cabecera `x-litellm-applied-guardrails` lista los tres.

## 6. Cómo lo usa Lightwake (cableado desde el 27 nov 2026)

Todo apagado por defecto; se enciende por entorno en el overlay de cada entorno (ver `docs/configuration.md`).

1. **Prompts gestionados** (`LITELLM_MANAGED_PROMPTS=true`, `LITELLM_PROMPTS` con la versión fijada `id@N`): `prompt_id` + `prompt_version` + `prompt_variables` y **sin** system propio. Cada ruta usa su id (tabla de la sección 2; `writer_from_sentence` para el tablero entero, `canvas` para la barra del lienzo). Si una variable tiene una línea que empieza por `System:`/`User:`/`Assistant:`, esa llamada usa el prompt del código.
2. **Respaldo = el interruptor.** Un `prompt_id` o una `prompt_version` desconocidos NO dan error (200 sin reglas del ADR-025) y nada en la respuesta lo delata (medido: ni cabeceras ni campos distintos; solo `prompt_tokens` y el texto). Por eso no hay respaldo automático ni sonda de pago: se **fija la versión** y se comprueba desde administración con `check_prompts.py`:

   ```bash
   ADMIN_URL=http://localhost:14001 HEADER_FILE=/tmp/h_admin LITELLM_PROMPTS='<el mismo JSON del overlay>' \
     uv run --no-project python deploy/litellm/check_prompts.py   # exit 0 solo si cada id@versión existe y es idéntico al fichero generado
   ```

   Pasarlo antes de encender el interruptor, tras cada `apply.py --update` (subir la versión en el overlay a la vez) y en cualquier revisión rutinaria. Volver a los prompts del código: `LITELLM_MANAGED_PROMPTS=false`.
3. **Guardrails**: la política `lightwake-baseline` sigue aplicándose por la etiqueta. `LITELLM_GUARDRAILS={"brief":["lightwake-pii-contact"]}` añade `guardrails` a las peticiones del organizador de briefs (y solo a ellas).
4. **MCP**: `LITELLM_MCP_TOOLS` (vacío = nada, ni conexión). La clave de Lightwake llega a `{gateway}/mcp/` (con barra final: sin ella, 307). **Sin servidores concedidos a la clave responde 403** («The key has no MCP servers granted…»): Lightwake lo trata como «cero herramientas», no como error. Para exponer algo: registrar el servidor en LiteLLM, concederlo a la clave (`object_permission.mcp_servers`) y nombrar las herramientas en `LITELLM_MCP_TOOLS` (`server/tool`; LiteLLM las llama `server-tool`). Solo se ofrecen las que declaran `readOnlyHint: true`.
5. **Opinión a Lens**: `LENS_FEEDBACK_URL=http://litellm-backend:4001`; la clave necesita la ruta `/lens/feedback` en `allowed_routes` (ver `docs/configuration.md`).

## 7. Qué crea `apply.py`

- **Prompts** (versión 1, `prompt_integration: dotprompt`): `lightwake-writer`, `lightwake-writer-from-sentence`, `lightwake-director`, `lightwake-location-scout`, `lightwake-art-director`, `lightwake-sound-editor`, `lightwake-first-ad`, `lightwake-brief-organizer`, `lightwake-canvas-bar`.
- **Guardrails** (`default_on: false`): `lightwake-pii-ids`, `lightwake-pii-contact`, `lightwake-secrets-block`, `lightwake-secrets-mask-out`.
- **Política** `lightwake-baseline` con los guardrails de ids, secretos (bloqueo) y secretos (enmascarado de salida), y un **adjunto** con `tags: ["lightwake"]`. Es lo único que cambia el comportamiento en vivo.
- **No toca** `config.yaml`, modelos, rutas, regiones ni otros teams o claves.
- Adjuntar guardrails por `metadata.guardrails` de un team puede exigir la edición Enterprise de LiteLLM: por eso se usa la política con etiqueta.

### Deshacer

```bash
H=/tmp/h_admin; A=localhost:14001
# 1. quitar la política de las peticiones (deja de enmascarar/bloquear): borra el adjunto y la política
curl -s --header @$H -X DELETE $A/policies/attachments/<attachment-id>
curl -s --header @$H -X DELETE $A/policies/<policy-id>
# 2. guardrails
for id in <guardrail-id> ...; do curl -s --header @$H -X DELETE $A/guardrails/$id; done
# 3. prompts (también se puede dejar: son inertes)
for p in writer writer-from-sentence director location-scout art-director sound-editor first-ad brief-organizer canvas-bar; do curl -s --header @$H -X DELETE $A/prompts/lightwake-$p; done
```

Solo el paso 1 cambia el comportamiento en vivo. Nada más de LiteLLM (config, claves, teams) se modificó, así que no hay nada que restaurar allí.

## 8. Mantenimiento

Si cambia un prompt del código: `generate_prompts.py`, revisar el diff, `apply.py --prompts --update` (versión nueva). Los prompts de la UI no deben editarse a mano: el siguiente `--check` no lo vería, pero sí el siguiente `--update` los pisaría.
