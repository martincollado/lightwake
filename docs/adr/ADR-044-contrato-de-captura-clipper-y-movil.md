# ADR-044 — Contrato de captura: «mándalo a mis referencias» desde el navegador y el móvil

- **Estado**: propuesto (28 nov 2026)
- **Fecha**: 2026-11-28
- **Ampliado por**: ADR-049 (la app nativa recibe `lightwake:mobile`, que incluye la captura; la extensión sigue con `lightwake:capture`)
- **Relacionado**: ADR-026 (referencias), ADR-010 y ADR-028 (medios y derivadas), ADR-006 (MCP y OAuth 2.1), ADR-038 (roles y acceso por proyecto), ADR-005 (Better Auth)

## Contexto

Martin quiere dos clientes que no son la web: una **extensión del navegador** (clipper) y una **app móvil** (Expo, con hoja de compartir de iOS y Android) para «mandar esto a mis referencias, o a un proyecto o plano». Los dos necesitan el mismo contrato de servidor: una autenticación que no guarde secretos de larga vida en el cliente, un formato de carga y un destino.

Lo que hay hoy, comprobado en el código:

- La web usa cookies de Better Auth (`better-auth.session_token`). Un cliente nativo o una extensión no comparten esa sesión de forma fiable.
- El token personal `rdj_` solo llega a `/v1/runner/*` y a la lectura de un asset (`auth.runner_scope`). **No se amplía.**
- El servidor OAuth 2.1 del MCP (`apps/mcp/.../oauth`) ya hace: clientes **públicos** con registro dinámico (RFC 7591), **solo PKCE S256**, URI de retorno exactas (https o bucle local), códigos de un solo uso (60 s), tokens de acceso JWT de 15 min y **tokens de refresco rotativos de un solo uso, con detección de reutilización** (reutilizar uno revoca todo el permiso, `grant`), alcances recortados por el rol **actual** de la persona en el consentimiento, en cada refresco y en cada petición, y `POST /oauth/revoke` (RFC 7009).
- El inicio de sesión web conserva el `redirect_uri` a través de la redirección: `/oauth/authorize` manda a `/entrar?next=<la consulta completa>` y la web vuelve a ella tras entrar. Es la trampa que Aerset sufrió con `launchWebAuthFlow` y aquí ya está resuelta en el servidor.
- Las referencias son filas de `references` con un `asset_id` obligatorio; a un proyecto o plano se enlazan **con etiquetas** (`project:<slug>`, `shot:<código>`), igual que «guardar un resultado de búsqueda» (ADR-026). El activo es de espacio, no de proyecto.

## Decisión

### 1. Autenticación: el servidor OAuth existente con un alcance nuevo y estrecho

**Opción elegida:** `lightwake:capture`, para clientes públicos con PKCE, emitido por el mismo servidor OAuth.

- **Alcance aparte de la escalera** (`read < write < admin`): no implica nada ni lo implica nada, no se concede nunca por defecto (quien no pide alcance, no lo recibe), **no se puede combinar** con otros (`invalid_scope`) y solo lo reciben propietario y editor (un lector o un cliente recibe `access_denied`). Se recorta con el rol de hoy en cada refresco y en cada petición, como los demás.
- **Audiencia distinta.** Un permiso solo de captura recibe un JWT con `aud = <origen>/captures`, que el MCP no acepta (su audiencia es `<origen>/mcp`), y el token del MCP no vale en `/v1/captures`. Un token de captura robado no maneja el conector y al revés. La API lo verifica con la misma clave (`MCP_JWT_SECRET`, `MCP_PUBLIC_URL`) en una dependencia propia del router `/v1/captures`; el resto de la API sigue sin conocer estos tokens y `runner_scope` no cambia.
- **Vida del token.** Acceso: 15 min (`MCP_ACCESS_TOKEN_TTL`). Refresco: 30 días **rotativo** (cada uso da uno nuevo y caduca el viejo), así que una persona que usa el cliente no vuelve a iniciar sesión; si no lo usa en 30 días, sí. Revocar el permiso (`/oauth/revoke`) o quitar al miembro corta el cliente en ≤15 s (caché de la API).
- **Nada de secretos largos en los clientes.** Ni claves de API ni tokens personales: solo el refresco rotativo, guardado en `chrome.storage.local` (extensión) o `expo-secure-store` (móvil).
- **Registro.** Los clientes se registran dinámicamente con su URI de retorno; no hay lista cerrada de clientes en el servidor. Eso mantiene el servidor genérico para la app móvil, que vive en otro repositorio privado.

**Alternativa descartada: un token de captura dedicado** (como el `rdj_`, pegado a mano). Es más simple de construir, pero obliga a copiar un secreto de larga vida al móvil o a la extensión, no caduca, no se recorta con el rol, no se rota ni se detecta su robo, y duplica el modelo de credenciales. El OAuth ya existe, ya está probado y da todo eso gratis.

**Cambios en el servidor OAuth** (mínimos): el alcance y su regla de combinación; `aud` según el alcance; y esquemas **privados** de retorno para apps nativas (RFC 8252 §7.1) con una lista explícita por instancia, `OAUTH_NATIVE_SCHEMES` (vacía por defecto). Hoy solo se admiten `https` y bucle local, y `lightwake://` no pasaría. Con la lista, cada instancia decide qué esquema acepta; la pantalla de consentimiento muestra el esquema cuando no hay host.

### 2. Cómo inicia sesión cada cliente

Todos acaban en el mismo intercambio: **código + PKCE S256 contra `/oauth/authorize` y `/oauth/token`**, `scope=lightwake:capture`.

**Extensión (Chromium y Firefox): abrir una pestaña normal al `authorize` y vigilar la redirección.** La extensión abre una pestaña con la URL de `/oauth/authorize` (su `redirect_uri` es la que da `identity.getRedirectURL()`, de la forma `https://<id>.chromiumapp.org/…` o `https://<hash>.extensions.allizom.org/…`, ambas `https`, que el servidor ya admite), la vigila con `tabs.onUpdated` o `webNavigation`, toma el `code` en cuanto la URL empieza por esa dirección, cierra la pestaña y hace el intercambio con su `code_verifier`.

- Es una pestaña del navegador de verdad, así que **comparte la sesión** de Better Auth: si Martin ya está dentro de Lightwake, solo ve la pantalla de consentimiento; si no, entra y vuelve a ella (el `next` conserva el `redirect_uri`).
- No hace falta tocar `apps/web`, no pasa ningún token por JavaScript de una página y es idéntico en las dos familias de navegador.
- **Pendiente de un prototipo (no comprobado contra la documentación de Chrome):** qué permisos exige vigilar la URL de la pestaña (`tabs` o permiso de host sobre la dirección de retorno), y si la pestaña llega a cargar la dirección `chromiumapp.org` antes de que la extensión la cierre. De Firefox solo se ha comprobado que no tiene `externally_connectable` para páginas web.

**Comparadas:**

| | `launchWebAuthFlow` + PKCE | Pestaña + vigilar la redirección (elegida) | Traspaso por pestaña (`externally_connectable`) |
|---|---|---|---|
| Sesión compartida | No fiable: Aerset la abandonó (reinicio de sesión forzado, «The user did not approve access») | Sí, es una pestaña normal | Sí |
| Cambios en web | Ninguno | Ninguno | Una página nueva que fabrica el token y se lo pasa a la extensión |
| Firefox | Sí, con las mismas pegas | **Sí** | **No**: `externally_connectable` no existe para páginas web (MDN: ni `runtime.connect` ni `runtime.sendMessage`; bug 1319168) |
| Superficie | Estándar | Estándar (PKCE; el código solo vale con el verificador) | Hay que fijar la lista de IDs de extensión, comprobar `sender.origin` y que el token pase por la página |

Se elige la del medio para las dos familias de navegador. El **traspaso por pestaña queda como plan B solo para Chromium** (el camino de Aerset), si la vigilancia de la redirección diera problemas: exigiría una página nueva en `apps/web` que haga la emisión con un permiso ya consentido, `externally_connectable` con `matches` limitado al origen de Lightwake, comprobación de `sender.origin` y de que el `sender.id` sea el de la extensión, y el mismo token de 15 min con refresco. No se construye ahora.

**App móvil (Expo): `expo-auth-session` + `expo-web-browser`** (ASWebAuthenticationSession en iOS, Custom Tabs en Android) con PKCE y esquema propio `lightwake://oauth/callback` (o un enlace universal `https`, que ya sirve sin cambios), tokens en `expo-secure-store`. Para que `lightwake://` pase, la instancia pone `OAUTH_NATIVE_SCHEMES=lightwake`. Cualquier otra app podría registrar el mismo esquema y ver el código, pero **sin el `code_verifier` no vale**, que es para lo que existe PKCE.

**Riesgo del móvil con el refresco rotativo:** si la respuesta de un refresco se pierde por mala cobertura, el reintento usa el token ya gastado y el servidor revoca el permiso entero (es la detección de reutilización, y es lo correcto). El cliente debe (1) refrescar de uno en uno (un solo vuelo), (2) guardar el token nuevo antes de usar el acceso, y (3) si recibe `invalid_grant`, pedir inicio de sesión de nuevo, no reintentar. Un margen de gracia en el servidor (aceptar el token anterior unos segundos) queda como mejora posible; no se hace ahora porque debilita la detección.

### 3. Carga

`POST /v1/captures`, **`multipart/form-data`** (un solo formato para los dos clientes; la extensión usa `FormData`, el móvil sube la foto en el mismo cuerpo). Cabecera opcional `Idempotency-Key`.

| Campo | Notas |
|---|---|
| `url` | Solo `http` y `https`, sin credenciales, ≤2000. Se normaliza (host en minúsculas, sin `#fragmento`, sin `utm_*`, `fbclid`, `gclid`…) y es la clave para detectar duplicados. Sirve también para un enlace a un vídeo corto: se guarda como enlace. |
| `title`, `selection`, `note`, `text` | Título de la página (≤300), texto seleccionado (≤5000), nota de la persona (≤5000) y texto suelto para una nota sin enlace (≤20000). La selección se guarda citada (`> …`) en la nota. |
| `file` | Imagen: JPEG, PNG, WebP o **HEIC/HEIF**. El tipo se decide **por los primeros bytes**, no por el `Content-Type` (el móvil manda `application/octet-stream`). Máximo **25 MiB** (413 con `code: too_large`). |
| `tags` | Separadas por comas, ≤20. Las que empiezan por `project:`, `shot:`, `via:` o la `inbox` están reservadas: no se pueden falsificar. |
| `project_id`, `shot_id` | **UUID, no códigos**: una captura que espera sin conexión puede llegar después de reordenar los planos. Con solo `shot_id`, el proyecto sale del plano. |
| `on_target_missing` | `fail` (por defecto: 404 si el destino ya no existe o no se ve) o `inbox` (si el destino no existe o no se puede escribir, va al buzón y la respuesta dice `rerouted: true`). La cola del móvil usa `inbox` para no perder nada. |
| `captured_at`, `lat`, `lon`, `heading_deg`, `accuracy_m` | Opcionales, pensados para fotos de localización desde el móvil. `captured_at` con zona horaria y no más de un día en el futuro; `lat`/`lon` juntos y en rango; rumbo en [0, 360). Se guardan en `assets.exif.capture`. |
| `client` | `extension`, `mobile` u `other`; deja la etiqueta `via:<cliente>`. |

**No se pide nada a la red desde el servidor**: ni `og:image` ni vídeos. Es un riesgo de SSRF y el interruptor de red está apagado por defecto (ADR-026). **Desviación del encargo:** no hay campo `og:image`; si la extensión quiere la imagen de la página, la descarga ella (con los permisos del navegador) y la sube en `file`. Un campo `image_url` que se guardara sin descargar no aportaría nada a la persona; se puede añadir si el dueño lo quiere.

**HEIC.** Se guarda **el original intacto** (ADR-028, el original es la fuente de verdad) y se encola `derive_asset`: la conversión a AVIF/WebP la hace el worker, nunca la petición. `image/heic` y `image/heif` se añaden a `ALLOWED_MIMES`, pero **no** a `IMAGE_MIMES`, así que no valen como viñeta. Hasta que haya derivada, el navegador no puede mostrar el original. Comprobado: el libvips del worker (`pyvips-binary` 8.18) registra el cargador `.heic`/`.heif`. **Comprobado el 1 dic 2026: el libvips de `pyvips-binary` NO decodifica HEIC de HEVC** (su libheif no trae libde265: «Support for this compression format has not been built in: HEVC»; sí lee AVIF), así que `derive_asset` fallaba con «unreadable original». Corregido: el worker decodifica HEIC/HEIF con `pillow-heif` (rueda con libheif y libde265, LGPL; aplica la rotación del fichero y conserva el perfil ICC) y pasa el resultado a libvips; el original no se toca. Probado en linux amd64 y arm64 con una muestra real (x265) y con fotos de 12 MP en cuadrícula de teselas y giradas 90 grados hechas con el codificador de Apple. Mientras no haya derivada, el original se conserva y no se muestra miniatura. `image/heic` y `image/heif` en `ALLOWED_MIMES` también los admiten `POST /projects/{ref}/assets` y `/references/upload` (sin sniffing, como cualquier otro tipo de la lista); el scouting los sigue rechazando a propósito.

### 4. Destino y quién puede capturar

- **Sin destino → buzón**: referencia de la biblioteca del espacio con la etiqueta `inbox`. No hay tabla nueva: «sin archivar» es una etiqueta, como el resto de la organización de la biblioteca.
- **Proyecto o plano**: etiquetas `project:<slug>` y `shot:<código>`; el activo sigue siendo de espacio (como en ADR-026). Al archivar algo que ya estaba, se **añaden** las etiquetas de destino sin quitar las que tenía.
- **Quien lee referencias** (la lista de la biblioteca, la búsqueda, el dosier, el resumen del encargo) ya las trata por id; el dosier solo incrustaba activos `object` y ahora solo los que son JPEG, PNG o WebP: un enlace capturado o un HEIC salen por título y fuente (con prueba en el worker).
- **Una referencia siempre necesita un activo** (`asset_id` obligatorio): una imagen es el activo; una página sin imagen o una nota son un activo `text/plain` pequeño con el enlace y el texto. Así no hay que hacer nulo el `asset_id` (lo leen muchas consultas) ni migrar `references`. **Consecuencia:** la web tendrá que pintar una tarjeta sin imagen para estas referencias (`mime = text/plain`); no se toca `apps/web` aquí.
- **Roles (ADR-038).** Capturar es escribir: propietario o editor del espacio. Un lector o un cliente reciben 403 (también en `/targets`). Para escribir en un proyecto hace falta ser **editor efectivo** de él (el menor entre el rol del espacio y el del proyecto, `get_project(need=EDITOR)`): un proyecto que no se ve «no existe» (404), uno donde solo se lee es 403. Es la única comprobación; no hay otra regla.
- **Duplicados.** Una imagen con el mismo `sha256`, un enlace con la misma URL normalizada o una nota con el mismo texto devuelven la referencia que ya hay (`outcome: existing`, 200) y le añaden las etiquetas de destino. **Solo cuenta lo que la persona puede ver** (ADR-038): una referencia etiquetada para un proyecto que no ve no se devuelve ni se toca, así que no revela que existe.
- **Licencia y autor se dejan para la persona**: nunca se rellenan. La respuesta incluye `needs_review: ["license", "author"]`.
- **Límite de ritmo**: por persona (espacio + usuario), no por dirección (detrás del proxy web todas serían una): 60 capturas por minuto y 60 consultas de destinos por minuto; 429 con `Retry-After`. Es por proceso, como el resto de límites de la API.

`GET /v1/captures/targets` devuelve el buzón y los proyectos donde la persona es editor efectivo (máximo 200); con `?project=<id>`, los planos de ese proyecto con su `id` (para los selectores). Un proyecto en el que solo lee no sale.

### 5. Errores y sin conexión: clave de idempotencia

- `Idempotency-Key` (8–128 caracteres de `A-Z a-z 0-9 _ . : -`): el móvil la genera al encolar y la reutiliza en cada reintento. **Tabla `capture_receipts`** (única migración, 0051, que va sola en su PR y se apoya en la 0050 de las plantillas, con `workspace_id`, RLS `ENABLE` + `FORCE` y la política estándar): una fila por (espacio, persona, clave) con el hash de la carga **completa (imagen incluida)** y la referencia que produjo (la 0056 le añadió dos columnas para las creaciones de la app, ADR-049 §9). La restricción única es lo que hace seguros dos reintentos simultáneos: el segundo espera al primero y recibe su respuesta.
- Misma clave y misma carga → la respuesta original (`outcome: replayed`, 200). Misma clave y otra carga → **409**. Misma clave con la referencia ya borrada → **410** (no se recrea). Una captura que falla (por ejemplo, destino inexistente) no gasta la clave: la transacción se deshace.
- Los recibos se purgan a los 30 días.
- Códigos: 201 creada, 200 ya existía o repetida, 401 token inválido o revocado, 403 rol o alcance insuficiente, 404 destino que no existe o no se ve, 409 clave reutilizada con otra carga, 410 la referencia se borró, 413 demasiado grande, 422 carga inválida, 429 ritmo. Los errores de dominio (404, 409, 410, 413 y los 422 de la carga) son `problem+json` con `code` estable. Los 401 y 403 de la autenticación, el 429 y los 422 de formato que da FastAPI (un UUID o un número mal escritos) son `{"detail": …}`, como en el resto de la API.
- **Qué reintenta la cola del móvil**: red caída y 5xx, con la misma clave y la misma carga; 429 tras `Retry-After`; 401 una sola vez, tras refrescar el token (si el refresco da `invalid_grant`, pedir inicio de sesión). **No reintentar** 403, 409, 410, 413 ni 422: la carga no cambia. Un 404 de destino se reenvía con `on_target_missing=inbox` (con una clave nueva si la carga cambia).

### 6. Deshacer, «quién soy» y la imagen de la página (2 dic 2026, issue 55 del historial privado)

Al probar la extensión en Chrome y Firefox de verdad se cerraron tres desviaciones del diseño (E94 ya tenía «Deshacer» y las iniciales):

- **`DELETE /v1/captures/{reference_id}`** (204): deshace una captura recién hecha. Solo si un recibo de **esa misma persona** dice que esa captura **creó** la referencia (`outcome = created`), y solo durante **30 minutos** (`UNDO_WINDOW`); después, 409 y se quita desde la biblioteca. Una referencia sin recibo de la persona (de otro, o capturada sin `Idempotency-Key`) es 404: el alcance «solo guardar» no puede borrar nada más de la biblioteca. Una captura que encontró la referencia ya guardada (`existing`) no se deshace así, porque esa referencia ya estaba. Borra la referencia como la papelera de la web (`media.remove_reference`, el activo se queda). El recibo pierde la referencia (`ON DELETE SET NULL`): un reintento con la misma clave recibe 410 y un segundo «Deshacer», 404 (la extensión lo trata como hecho).
- **`GET /v1/captures/me`**: `{"name": …}`, el nombre del miembro en el espacio, solo para las iniciales del botón de cuenta. Nada más de la persona. Las dos rutas nuevas están también en `MOBILE_ROUTES` (el alcance móvil incluye la captura, y toda ruta que acepta tokens de app tiene que estar en esa lista).
- **La imagen de la página (`og:image`) se sube desde la extensión**, en `file` junto al enlace, tal como preveía la sección 3. La extensión la lee primero ella misma (si el servidor de la imagen permite CORS o la persona concedió ese sitio) y si no, desde dentro de la página (sirve cuando la imagen está en el mismo origen). No pide permisos para ello y, si no puede leerla, guarda el enlace como antes.
- **Duplicados con imagen y enlace**: si llegan los dos, se busca la referencia con **el mismo `sha256` y la misma URL**. Antes bastaba la imagen, y la imagen genérica de un sitio (la misma en todas sus páginas) hacía que la segunda página devolviera la referencia de la primera. Una imagen sin enlace (el móvil) sigue deduplicándose solo por `sha256`, y un enlace sin imagen, solo por la URL.
- **Una cita o nota nueva sobre algo ya guardado se añade** a la nota de la referencia (si no estaba ya, y mientras la nota no pase de 20 000 caracteres). Antes se perdía: guardar una selección de una página ya guardada devolvía `existing` sin la cita.

## Consecuencias

- **La API y el MCP comparten la clave de firma** (HS256, `MCP_JWT_SECRET`): el pod de la API podría, en teoría, firmar tokens que el MCP acepta. Es el mismo equipo y el mismo espacio de confianza, y la audiencia limita el uso accidental, no el malicioso. Si se quisiera separar, la alternativa es una clave propia para las audiencias de captura (la API solo verificaría); no se hace ahora.
- **Despliegue**: la API necesita `MCP_PUBLIC_URL` y `MCP_JWT_SECRET` (los mismos del MCP) y el MCP, `OAUTH_NATIVE_SCHEMES=lightwake` si va a haber app. `deploy/compose.yml`, `.env.example` y el overlay `pro` de Kustomize ya los llevan (en pro la API los lee de la ConfigMap `lightwake-config` y de la clave `MCP_JWT_SECRET` del Secret `lightwake-secrets`, que el MCP ya usa; `optional: true`, así que sin la clave la API arranca y solo los tokens de captura dan 401). El overlay de stg y los manifiestos vendorizados viven en el repositorio GitOps de cada instancia: hay que volver a ejecutar `deploy/gitops-sync.sh` y comprobar que el Secret y la ConfigMap de stg llevan esas claves. Sin esto, `/v1/captures` solo funciona con la sesión web.
- Dependencia nueva en `lightwake-domain`: `pyjwt` (MIT, con techo `<3`), la misma que ya usa el MCP; la firma y la verificación pasan a `lightwake_domain.oauth_tokens` para que las comparta la API.
- Una migración (0051, `capture_receipts`), en su propio PR y encima de la 0050 de las plantillas de proyecto (ADR-043): el PR del código se fusiona después.
- **Dónde vive cada cliente** (actualizado el 28 nov 2026): la extensión está en este repositorio, en `apps/clipper` (WXT, AGPL como el resto), porque es open source y comparte el contrato; la app móvil vive en otro repositorio privado (`lightwake-mobile`). En los dos casos este ADR y la API son el contrato.

## Preguntas abiertas para el dueño

1. ~~¿Esquema de la app móvil: `lightwake://` con `OAUTH_NATIVE_SCHEMES`, o enlace universal `https`?~~ Decidido el 28 nov 2026: `lightwake://` por ahora.
2. ¿La web mostrará el permiso de captura de cada cliente en Ajustes para revocarlo? El servidor ya tiene `/oauth/revoke`; la pantalla es de la web.
3. ~~¿Confirmar que el worker decodifica HEIC antes de anunciarlo en la app?~~ Resuelto el 1 dic 2026: no lo hacía; ahora sí (ver «HEIC» arriba), la app puede anunciarlo.
4. ¿Plan B del traspaso por pestaña en Chromium solo si hiciera falta?
