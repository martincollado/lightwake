# ADR-033 — IA por Vertex AI con identidad federada, solo Gemini en esta instancia

- **Estado**: propuesto (23 nov 2026; decisión de Martin). En uso en pro desde la enmienda del 26 nov 2026 (`AI_BACKEND=litellm`); falta la aceptación formal del propietario y la comprobación en vivo que pide su sección «No verificado».
- **Fecha**: 2026-11-23
- **Sustituye a**: —
- **Amplía**: ADR-024 (claves de IA por espacio)
- **Relacionado**: ADR-010 (Workload Identity, nunca claves), ADR-013 (gasto con aprobación), ADR-023 (autohospedaje)

## Contexto y problema

ADR-024 hace que cada espacio ponga sus claves de proveedor. Es lo correcto para quien autohospeda Lightwake, pero una instancia que ya corre en un clúster con Workload Identity Federation y no necesita guardar ni rotar claves de IA: sería un secreto más que custodiar, y CLAUDE.md prohíbe secretos en git, en argv o en ConfigMaps.

Además, Martin decidió usar **solo modelos Gemini** en su instancia, nunca Claude. Vertex AI sirve Gemini con la misma identidad federada que ya usan los pods para el bucket.

## Decisión

1. **Opt-in por instancia, no por espacio.** `AI_BACKEND` vale `keys` (por defecto, ADR-024 intacto) o `vertex`. Con `vertex` hacen falta `VERTEX_PROJECT` y, opcionalmente, `VERTEX_LOCATION` (por defecto `global`). Sin migración de base de datos. Quien autohospeda sigue con sus claves.
2. **Solo Gemini, por Vertex.** Todas las funciones de IA de texto e imagen van a `publishers/google` con `Authorization: Bearer <token>`, sin cabecera de clave:
   - autocompletado de equipo (`GeminiSpecsResearcher`, con Google Search grounding);
   - imagen (`GeminiImage`, modelo `gemini-nano-banana-3` desde el 10 dic 2026, siempre en `global`; antes `gemini-3.1-flash-image`);
   - asistente del lienzo, guionista, «desde una frase» y los demás especialistas, con **function calling** de Gemini (`functionDeclarations`, `toolConfig` AUTO o ANY) y el mismo vocabulario de herramientas y el mismo contrato (`ProposalIn`/`ChangeIn`, `sanitize_changes`) que el adaptador de Claude. Los esquemas JSON se pasan al subconjunto OpenAPI de Gemini (tipos en mayúsculas, enums tipados, sin `pattern`, que pasa a la descripción).
3. **Claude no se usa.** Los adaptadores de Anthropic con clave siguen en el código para quien autohospeda, pero con `AI_BACKEND=vertex` el proveedor `anthropic` aparece como `not_used`, y poner, quitar o probar su clave responde 409 con el código `vertex_managed`. Lo mismo para guardar o quitar la clave de `gemini`: la sirve la identidad de la instancia.
4. **Modelos configurables sin tocar código**: `GEMINI_MODEL_ASSISTANT`, `GEMINI_MODEL_RESEARCH` y `GEMINI_MODEL_WRITER` (todos `gemini-4-argon` por defecto desde la evaluación del 23 nov 2026, abajo), para poder cambiar de modelo sin desplegar código. El especialista guionista usa el modelo `writer`; el resto del asistente, el `assistant`.
5. **Identidad**: la entidad principal federada `principal://iam.googleapis.com/projects/<NUMBER>/locations/global/workloadIdentityPools/<POOL>/subject/system:serviceaccount:lightwake:lightwake-app` tiene el rol personalizado `projects/<PROJECT>/roles/lightwakeVertexPredict`, que solo contiene `aiplatform.endpoints.predict`. Los pods leen `GOOGLE_APPLICATION_CREDENTIALS` (un `external_account`); el token se pide con `google-auth` en un hilo, se guarda en caché y se renueva antes de caducar. Nunca se registra.
6. **Prueba de la clave (E20b)**: con Vertex, «Probar» llama a `:countTokens` de Gemini, que no genera nada ni cuesta. 403 se muestra como `vertex_permission` (la identidad no tiene permiso o el modelo no está activado en Model Garden), 404 como `vertex_model_unavailable` y 429 como `vertex_quota`.
7. **Gasto**: el registro y el tope mensual de la app no cambian. Los precios para presupuestar están en una tabla (`ai/gemini_models.py`), por modelo y fecha; un modelo desconocido cuesta como la fila más cara, de modo que la estimación nunca sale baja. `gemini-4-hydrogen` lleva un precio de salida no verificado. Un precio del espacio (`assistant_price_per_mtok`) manda sobre la tabla.
8. **Lo que no cambia**: ElevenLabs, Pexels y Unsplash siguen con clave por espacio.

## Evaluación (23 nov 2026, 50 llamadas reales, 3,42 USD)

Cinco modelos de Vertex (`gemini-3.8-flash` y los cuatro `gemini-4-*`) sobre el código real de la app: el autorrelleno de siete piezas del equipo de Martin (DJI Mini 3 Pro, DJI Avata, iFlight Nazgul Evoque F5 V3, Nikon Z50 II, Tamron 17-70 f/2.8 Z, DJI Mic 3 y Osmo Pocket 4), contrastado con las fichas oficiales, y tres peticiones al asistente sobre el proyecto inventado.

| Modelo | Respuestas válidas | Mediana (asistente) | Coste total | Lo que pesó |
|---|---|---|---|---|
| `gemini-4-argon` | 9/10 | 18 s | 0,44 USD | Las propuestas más completas, ningún dato de normativa inventado; citaba enlaces de redirección de Google (ya se resuelven a la página real). Un tiempo agotado. |
| `gemini-3.8-flash` | 10/10 | 66 s | 0,42 USD | Fiable, pero inventó una clase **C4** para el Nazgul con «confianza alta» y la portada de iFlight como fuente. |
| `gemini-4-hydrogen` | 10/10 | 36 s | 0,73 USD | Una masa máxima de la Avata sin confirmar; enlaces de redirección. |
| `gemini-4-neon` | 8/10 | 76 s | 1,11 USD | Lento, un tiempo agotado y una petición sin propuesta. |
| `gemini-4-carbon` | 8/10 | 55 s | 0,73 USD | Dos tiempos agotados. |

Decisión: **`gemini-4-argon` para todo** (asistente, guionista y autorrelleno). Con menos tokens de razonamiento, cuesta en la práctica lo mismo que 3.8 Flash. La búsqueda con Google cobra 0,035 USD por consulta y es la mayor parte del coste del autorrelleno.

## Consecuencias

- **A favor**: ni una clave de IA que guardar, rotar o filtrar; el acceso se revoca quitando el rol; el mismo mecanismo que el bucket (ADR-010).
- **En contra**:
  - **El cargo va al proyecto de GCP**, no a una cuenta de proveedor: el tope mensual de la app es el único límite. Un fallo del tope se paga de verdad. Conviene además un presupuesto con alertas en GCP.
  - Los modelos Gemini de Vertex pueden necesitar activación y cuota; hasta entonces «Probar» dice qué falta.
  - Dos implementaciones del asistente (Claude con clave y Gemini) que hay que mantener con el mismo vocabulario de herramientas: un test fija que ambas parten de `TOOLS`.
  - Los precios de la tabla son una estimación a 2026-11-23 (cloud.google.com/vertex-ai/generative-ai/pricing) y cambian: `gemini-3.8-flash` pasa de 0,75/3,75 a 1,50/7,50 USD por millón el 2027-01-01.
- **No verificado**: ninguna llamada real a Vertex desde esta rama. Hay que comprobar con «Probar» en la instancia que la identidad tiene el rol, que los modelos están activos en la región y que Google Search grounding y el function calling responden con el formato esperado, antes de dar el ADR por aceptado. Tampoco se ha verificado en vivo que Vertex acepte los esquemas convertidos.

## Enmienda (26 nov 2026): las llamadas pasan por LiteLLM

**Decisión del autor**: Lightwake llama a los modelos de Google por una pasarela LiteLLM (`http://litellm:4000`, LiteLLM v1.110.0, en el mismo clúster), todo en la UE, y no a Vertex directamente. La configuración de la pasarela no se toca: sus modelos se llaman `vertex_ai/<id>`.

- **Por qué**: un solo sitio con las credenciales de Google, el gasto real por clave virtual y la posibilidad de cortar o cambiar modelos sin tocar la app. Lightwake ya no necesita ningún permiso de Vertex propio.
- **Cómo**: `AI_BACKEND=litellm`. El cuerpo de las peticiones sigue siendo el nativo de Gemini (function calling, grounding con `google_search`, salida de imagen). La credencial es la clave virtual, en `x-litellm-api-key: Bearer <clave>` (cabecera propia de LiteLLM, no se reenvía a Google), del Secret `lightwake-litellm` (`LITELLM_API_KEY`), nunca de un ConfigMap.
  - **Gemini** (`generateContent`, `streamGenerateContent`, `countTokens`): ruta nativa de Gemini de LiteLLM, `{LITELLM_BASE_URL}/v1beta/models/vertex_ai/{modelo}:{método}`. Proyecto y ubicación no van en la URL: los decide la configuración del modelo en la pasarela. Nuestros ids siguen sin prefijo; `LITELLM_MODEL_PREFIX` (por defecto `vertex_ai/`) se antepone.
  - **Lyria** (`predict`): esa ruta no lo sirve (404), así que usa el pass-through de Vertex, `{LITELLM_BASE_URL}/vertex_ai/v1/projects/{VERTEX_PROJECT}/locations/{VERTEX_LOCATION}/publishers/google/models/lyria-002:predict`, con proyecto y ubicación de la pasarela (`VERTEX_PROJECT`, `VERTEX_LOCATION`). Con `vertex_ai/` en el id no se puede direccionar ahí; hace falta que la clave permita `lyria-002` sin prefijo. Si la pasarela lo rechaza (401, 403 o 404), la generación de música falla con un error claro («music is not available: the LiteLLM gateway refuses lyria-002 …») y nada más se rompe.
  - El resto de ADR-033 (solo Gemini, Claude no se usa, sin claves por espacio, `managed_providers`, precios de nuestra tabla fechada) sigue igual; LiteLLM contabiliza el gasto real.
- **Qué sigue en WIF**: solo GCS (el bucket de medios). Los modos `vertex` y `keys` siguen funcionando.
- **Modelos**: `gemini-4-argon`, `gemini-nano-banana-3` (fotogramas desde el 10 dic 2026, solo en `global`; antes `gemini-3.1-flash-image`) y `lyria-002` tienen que estar registrados en LiteLLM y permitidos para la clave.
- **Verificado el 26 nov 2026** desde el pod de la API, con el código de la app y con la clave real: `countTokens` en `gemini-4-argon` (200), una llamada con function declaration en `gemini-4-argon` (200, `functionCall` correcto), una imagen con la clase `GeminiImage` en `gemini-3.1-flash-image` (200, PNG) y un `predict` de Lyria (403: la clave solo permite `vertex_ai/lyria-002`, decisión del dueño). El grounding con búsqueda de Google lo comprobó el coordinador en la ruta nativa.
