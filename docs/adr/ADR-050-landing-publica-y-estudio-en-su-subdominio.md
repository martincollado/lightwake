# ADR-050 — Landing pública en el ápex y estudio en `studio.`

- **Estado**: propuesto (1 dic 2026)
- **Fecha**: 2026-12-01
- **Relacionado**: ADR-006 (MCP y OAuth 2.1), ADR-023 (pensada para exponerse a internet), ADR-041 (CI/CD develop → stg, main → pro), ADR-044 y ADR-049 (captura y app nativa), ADR-046 (ediciones), ADR-048 (Cloud)

## Contexto

Hoy una instancia de Lightwake vive en **un solo origen**: la web (Astro y Better Auth), la API bajo `/api/v1`, el MCP en `/mcp` y el servidor OAuth propio en `/oauth/*` y `/.well-known/oauth-*`. En producción ese origen es `https://lightwake.app`; en stg, `https://studio.stg.lightwake.app`. La raíz `/` redirige a `/entrar`: no hay página pública que explique el producto.

Queremos que `lightwake.app` sea la landing pública (diseño aprobado el 1 dic 2026, Pen «Landing», frames L2.0–L2.8) y que el estudio pase a `studio.lightwake.app`.

Lo que condiciona el cambio (comprobado en el código, no supuesto):

1. **El MCP lee la cookie de sesión de Better Auth** en la pantalla de consentimiento (`apps/mcp/.../oauth/routes.py`), y el servicio de Cloud hace lo mismo (`lightwake_cloud/identity.py`). La cookie es **solo del host** (no hay `crossSubDomainCookies` ni dominio de cookie en `apps/web/src/lib/auth.ts`). Web, MCP, OAuth y Cloud tienen que compartir origen.
2. **El emisor OAuth es `MCP_PUBLIC_URL`** y las audiencias derivan de él (`<origen>/mcp`, `/captures`, `/mobile`). Cambiar el origen invalida los tokens emitidos y obliga a reconectar a todos los clientes.
3. **Los correos enlazan a `WEB_ORIGIN`** (worker y API) y los enlaces mágicos a `BETTER_AUTH_URL`.
4. **La extensión y la app móvil llevan `https://lightwake.app` como instancia por defecto** (`apps/clipper/src/lib/config.ts`, `lightwake-mobile/src/config.ts`). Las dos dejan escribir otra instancia.
5. **La base es pública (AGPL) y no puede llevar precios ni Stripe** (ADR-048). Una instancia Comunidad no debe enseñar el marketing de Cloud.
6. En la instancia de referencia, producción corre hoy la **edición base** (Cloud no está desplegado allí) y stg corre la edición **Cloud**.

## Decisión

### 1. Se muda el origen entero, no solo la web

`studio.lightwake.app` pasa a ser el origen único de la instancia: web, `/api/v1`, `/api/auth`, `/mcp`, `/oauth/*`, `/.well-known/oauth-*` y, con Cloud, `/cloud/*` y `/billing/*`. Cambian a ese origen `WEB_ORIGIN`, `BETTER_AUTH_URL`, `MCP_PUBLIC_URL` y `PUBLIC_MCP_URL` (y `BILLING_*_URL` en Cloud).

Se descarta compartir la cookie entre subdominios (`Domain=.lightwake.app`): ampliaría la sesión del estudio al host de marketing y a cualquier subdominio futuro, y no resuelve el emisor OAuth.

Consecuencia asumida: **todo el mundo vuelve a iniciar sesión una vez** y **todos los clientes OAuth se reconectan** (conector de claude.ai, extensión, app móvil, runner del Mac, Claude Code con `MCP_API_KEY`):

- Los tokens de acceso (15 min) llevan `iss` y `aud` del origen antiguo y dejan de validar (`oauth_tokens.py` exige los dos).
- Los permisos y los tokens de refresco guardados en la base no se borran con el cambio. Si un refresco antiguo sigue sirviendo contra el origen nuevo está **por comprobar en stg**; en cualquier caso cada cliente guarda la URL de la instancia y hay que reconectarlo.
- La cookie de sesión del ápex es solo de ese host: el navegador no la envía a `studio.`. Las sesiones antiguas siguen vivas en la base hasta caducar, así que en el corte **se revocan todas** y, en modo landing, la web **borra las cookies de Better Auth** que lleguen al ápex.

### 2. La landing vive en la base y se activa por host

La misma imagen de `apps/web` sirve la landing cuando el `Host` de la petición coincide con `LANDING_HOST` (variable nueva, vacía por defecto):

- **Sin `LANDING_HOST`** (instancia Comunidad o autohospedada): nada cambia; `/` sigue siendo el estudio.
- **Con `LANDING_HOST=lightwake.app`**: en ese host la web solo sirve una **lista blanca**: la landing (`/`), `/lista-de-espera` (envío del formulario y aviso de confirmación), las páginas públicas que ya existen (`/legal/*`, `/ayuda/*`), `/api/prefs` (idioma y tema), sus recursos estáticos y `/healthz`. No se crea sesión en ese host.
- Los botones «Entrar» y las llamadas a la acción de la landing apuntan a `WEB_ORIGIN` (el estudio).
- El idioma sigue la preferencia de siempre (cookie, `Accept-Language`); no hay prefijo `/en/` en esta versión. Un inglés indexable por URL queda como mejora.

La landing no lleva cifras en el código:

- **Precios**: se leen en el servidor de `GET {CLOUD_URL}/cloud/plans` (catálogo de Cloud, neto; `CLOUD_URL` es la dirección del servicio de planes vista desde el servidor de la web, por ejemplo la del servicio dentro del clúster, y es opcional) con `display_tax_rate`/`display_tax_label` (por defecto 0,21 e «IVA»). La landing enseña el precio con el IVA de España incluido y lo dice; fuera de España, Stripe aplica el del país. Sin `CLOUD_URL`, la sección de precios no se pinta: en su lugar la landing presenta el proyecto como código abierto.
- **Lista de espera**: el script de la página envía el correo como JSON a `POST /lista-de-espera` del host de la landing; el servidor de la web llama a `POST {CLOUD_URL}/cloud/waitlist` de Cloud (tabla propia en sus migraciones, doble confirmación por correo, límite por dirección y por IP guardado en PostgreSQL, y Cloudflare Turnstile opcional: la web pinta el widget y reenvía el token con `CF-Connecting-IP`, y lo verifica Cloud, porque su ruta también es pública y un token solo vale una vez) pasando la IP real del visitante desde los proxies de confianza. El correo de confirmación enlaza a `<landing>/lista-de-espera?token=…`; esa página llama a `POST {CLOUD_URL}/cloud/waitlist/confirm` y enseña el resultado. No hay envío de formulario sin JavaScript: detrás del proxy la comprobación de origen del framework lo rechaza (el servidor no conoce su origen público), así que sin JavaScript el formulario se sustituye por una línea que lo dice. Sin `CLOUD_URL`, la base no pinta el formulario y la dirección responde 404.
- Textos por catálogo (`lib/i18n/landing.{es,en}.ts`), español sin prefijo e inglés por la preferencia de idioma de siempre.

La pieza 3D (three.js, MIT, con techo de versión) se carga solo en escritorio con puntero fino, 1024 px o más y WebGL2, después del `load`; en el resto se sirven imágenes fijas del mismo plano. El mapa de profundidad y las imágenes derivadas se generan con un script del repositorio y se versionan como recursos.

### 3. Rutas del estudio que hoy viven en el ápex

Con `LANDING_HOST` activo, en ese host todo lo que **no** esté en la lista blanca se manda al estudio. No se enumeran las rutas del estudio (la lista se quedaría vieja con cada ruta nueva):

| Petición al host de la landing | Respuesta |
|---|---|
| Ruta de la lista blanca | La sirve la landing |
| `/privacidad` (enlace que lleva la app móvil) | **301** a `/legal/privacidad` |
| Cualquier otra ruta con `GET` o `HEAD` | **301** a `WEB_ORIGIN` con la misma ruta y consulta |
| Cualquier otra ruta con otro método (`/mcp`, `/oauth/*`, `/api/*`…) | **308** a `WEB_ORIGIN` con la misma ruta (conserva método y cuerpo) |

Por comprobar en stg: la comprobación de origen del framework para formularios puede responder 403 a un `POST` de formulario sin cabecera `Origin` (por ejemplo a `/oauth/token`) antes de que llegue la redirección. Si es así, ese 308 lo pone el proxy de delante.

El 308 es una ayuda, no una garantía: un cliente OAuth que compruebe que el emisor coincide con la URL que pidió rechazará el documento de descubrimiento redirigido. Por eso la extensión y la app publican antes del corte una versión con `studio.lightwake.app` por defecto, y el runbook dice cómo cambiar la instancia a mano en una versión antigua.

Los enlaces de invitación y de cliente (`/invitacion/<token>`, `/c/<token>`) ya enviados siguen funcionando por el 301.

`app.lightwake.app` deja de redirigir al ápex y redirige al estudio; `www.lightwake.app` sigue yendo al ápex.

### 4. Qué cambia en cada sitio

| Dónde | Cambio |
|---|---|
| Base · `apps/web` | `LANDING_HOST`; rama de host en el middleware (lista blanca y redirecciones); página y componentes de la landing; catálogos |
| Base · `apps/clipper` | `DEFAULT_INSTANCE = https://studio.lightwake.app`; nueva versión en las tiendas (el id de Firefox no cambia) |
| App móvil | Instancia por defecto en el estudio; enlace de privacidad a `/legal/privacidad`; nueva versión |
| Base · docs y scripts | `docs/configuration.md`, `docs/self-hosting.md`, `docs/clipper.md`, `docs/releases.md`; la URL de las comprobaciones pasa a ser el estudio y se añade la del host de la landing (`/` da 200) |
| Cloud | `POST /cloud/waitlist`, su confirmación y su tabla; URL de retorno de la facturación y webhook de Stripe en el origen del estudio |
| Despliegue (repositorio privado del operador) | Ruta del estudio en su host; el ápex se queda con la web y `LANDING_HOST`; variables de origen al estudio; `app.` redirige al estudio; en stg, un host propio para la landing |
| Proveedores de identidad | Añadir la URL de retorno y el origen del estudio (Google con One Tap; GitHub si se usa); quitar los del ápex después del corte |
| DNS y borde | Registro de `studio` como el del ápex |
| Legal | Los textos citan el dominio y el correo de contacto: siguen siendo correctos |

El detalle del operador (nombres de rutas, certificados, consolas y el orden exacto del corte) va en el runbook del repositorio privado de despliegue, no aquí.

CORS no cambia de forma: la API admite `WEB_ORIGIN`, que pasa a ser el estudio; la landing habla con Cloud desde el servidor de la web, no desde el navegador.

### 5. Orden

1. **stg**: landing en `www.stg.lightwake.app` y estudio en `studio.stg.lightwake.app`. Se verifica atravesando la pantalla: landing, entrar con Google, conector MCP (OAuth), extensión, app móvil, Stripe en modo de prueba (`/cuenta/plan`), lista de espera con su correo, y la tabla de redirecciones desde el host de la landing. stg no ensaya la mudanza de origen (su estudio ya está en `studio.`), pero sí el comportamiento de un cliente antiguo: se apuntan la extensión y la app al host de la landing de stg y se mira si siguen el 308 del descubrimiento. De eso depende que la versión nueva sea obligatoria antes del corte.
2. **Extensión y app** con la instancia nueva por defecto, publicadas antes del corte.
3. **Corte de producción**, solo con el visto bueno del dueño, siguiendo el runbook del repositorio privado de despliegue.

## Decisión abierta (antes del corte de producción)

La landing de producción necesita `GET /cloud/plans` y `POST /cloud/waitlist`, y en producción Cloud no está cableado:

- **A**: desplegar el servicio de Cloud en producción con la facturación apagada (sin claves de Stripe, registro cerrado), solo para el catálogo y la lista de espera. Antes de elegirla hay que comprobar qué le pasa al espacio que ya existe al pasar a edición Cloud (plan por defecto, límites y medición de créditos).
- **B**: cortar sin Cloud: la landing sale sin precios ni formulario (solo «Entrar» y GitHub) hasta que Cloud esté desplegado.

## Consecuencias

- Un inicio de sesión y una reconexión de clientes por persona, una sola vez.
- El host de marketing no recibe la cookie del estudio nuevo; las del ápex antiguo se borran y sus sesiones se revocan en el corte.
- Una instancia autohospedada no nota nada si no define `LANDING_HOST`.
- La web gana una dependencia (three.js) que solo se descarga en la landing de escritorio.
- Dos hosts que vigilar en las comprobaciones de despliegue.
