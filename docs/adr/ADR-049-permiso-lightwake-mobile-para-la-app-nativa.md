# ADR-049 — Permiso `lightwake:mobile` para la app nativa

- **Estado**: propuesto (1 dic 2026)
- **Fecha**: 2026-12-01
- **Relacionado**: ADR-044 (contrato de captura; este ADR lo amplía), ADR-006 (MCP y OAuth 2.1), ADR-038 (roles y acceso por proyecto), ADR-008 (el lienzo es solo disposición), ADR-002 (espacios y RLS)

## Contexto

La app nativa «Lightwake» (iOS y Android, repositorio privado `lightwake-mobile`) hoy solo recibe `lightwake:capture` (ADR-044): un token de solo captura, con audiencia `<origen>/captures`, que no se combina con nada y que el resto de la API rechaza. Para el trabajo de campo la app necesita más, con los permisos de la propia persona (su rol en el espacio y en cada proyecto, RLS como siempre) y **solo** esto:

1. Ver sus espacios y proyectos, y los planos y sitios de un proyecto (lectura).
2. Notas: listar, crear, cambiar y borrar las notas libres del lienzo (`NodeKind.NOTE`), con enlace opcional a un plano o a un sitio y una foto adjunta.
3. Bocetos: listar los bocetos de un proyecto con su dibujo, crear uno y guardar su contenido (última escritura gana).
4. Seguir capturando («mándalo a mis referencias»).

Nada de ajustes, miembros, facturación, herramientas del MCP, generación con IA, exportaciones ni borrado de proyectos. Dar a la app un token de `lightwake:write` del MCP habría abierto todo eso y la audiencia del MCP; un permiso a medida mantiene el principio de ADR-044: un token robado de la app no llega a nada más.

## Decisión

### 1. Un alcance nuevo que incluye la captura

`lightwake:mobile`, igual de aparte que `lightwake:capture` (fuera de la escalera `read < write < admin`, no se concede por defecto, no se combina con los alcances del conector), pero **incluye la captura**:

- La app pide `lightwake:mobile` y puede pedir también `lightwake:capture`: el servidor lo normaliza a **un solo permiso** `lightwake:mobile`. Dos permisos (uno de captura y otro de la app) serían dos consentimientos y, sobre todo, **dos tokens de refresco rotativos** en un teléfono, y ADR-044 ya avisa de que el refresco rotativo con mala cobertura es el punto frágil. Un solo token, un solo refresco.
- La extensión del navegador (clipper) **sigue solo con `lightwake:capture`**, sin cambios: su token no llega a `/v1/mobile`.
- Quién puede tenerlo: propietario, editor y **lector** (el lector solo lee; cada servicio rechaza lo que escribe, igual que en la web). Un `client` (que no lee nada) recibe `access_denied`. Se recorta con el rol de hoy en el consentimiento, en cada refresco y en cada petición, como los demás.
- Combinarlo con `lightwake:read|write|admin` da `invalid_scope`.

### 2. Token: audiencia, claims y vida

- Audiencia propia **`<origen>/mobile`** (la de captura es `<origen>/captures`, la del MCP `<origen>/mcp`): el MCP no acepta el token de la app, y la API solo lo acepta en las rutas de la lista de abajo. Misma clave de firma (`MCP_JWT_SECRET`, `MCP_PUBLIC_URL`), mismos 15 min de acceso y 30 días de refresco rotativo con detección de reutilización (ADR-044 §1).
- Los claims llevan, como los de captura, `name`, `email` y `space` (para el avatar y la tarjeta de cuenta de la app), más `scope=lightwake:mobile`, `gid` (el permiso) y `cid` (el cliente). El servidor no se fía de ellos.
- El permiso queda **atado al espacio en que se consintió** (el de la sesión web en ese momento), como todos los del servidor OAuth. Consecuencia que el dueño debe conocer: la app ve un espacio a la vez. `GET /v1/mobile/workspaces` lista todos los espacios de la persona con `connected: true` en el del token; para trabajar en otro, la persona lo activa en la web y vuelve a conectar la app. Soportar varios espacios con un solo permiso exigiría cambiar el modelo del servidor OAuth (permiso por persona, espacio elegido en cada petición) y queda como mejora.
- El actor de la app **nunca pasa de editor** (`min(rol, editor)`; el propietario sigue viendo todos los proyectos, que es una marca aparte): nada de lo que alcanza necesita más.

### 3. Pantalla de consentimiento (es/en)

Lista exactamente lo que permite, una línea por cosa:

- es: «Ver tus espacios, proyectos, planos y sitios» · «Leer, crear, cambiar y borrar las notas del lienzo de tus proyectos (con fotos)» · «Leer, crear y guardar los bocetos de tus proyectos» · «Guardar páginas, imágenes y notas en tus referencias» · «Con tus mismos permisos en cada proyecto. No puede cambiar ajustes, miembros, facturación ni exportaciones, ni usar la IA, ni borrar proyectos.»
- en: «See your workspaces, projects, shots and sites» · «Read, create, change and delete the canvas notes of your projects (with photos)» · «Read, create and save the sketches of your projects» · «Save pages, images and notes to your references» · «With your own permissions in each project. It cannot change settings, members, billing or exports, use AI, or delete projects.»

El cliente se registra dinámicamente (RFC 7591) con `lightwake://oauth/callback` (`OAUTH_NATIVE_SCHEMES=lightwake`, ADR-044) y PKCE S256. **Para este alcance sí hay una restricción** (sustituye a «no hay lista de clientes» de ADR-044 solo aquí): el registro es abierto, así que cualquier cliente llamado «Lightwake» con una dirección de retorno https o de bucle local podría pedirle a una persona el permiso ancho de la app. `lightwake:mobile` solo se emite si el `redirect_uri` de la petición es **exactamente** `lightwake://oauth/callback` (`mcp_oauth.MOBILE_REDIRECT_URI`); con cualquier otra dirección (https, bucle local, otra ruta o con consulta) `/oauth/authorize` responde `invalid_scope` a la dirección ya comprobada y no emite código. Como el código guarda la dirección y el intercambio la exige igual, el permiso no se puede emitir por otro camino. La pantalla de consentimiento muestra siempre a dónde vuelve el navegador como esquema y host (`lightwake://oauth`, `https://<id>.chromiumapp.org`), no solo el nombre del cliente. `lightwake:capture` y los alcances del conector no cambian.

### 4. Revocación y pantalla de conexiones

El permiso aparece en la lista de permisos de apps de la persona (`GET /v1/capture-grants`, que ya existía para el clipper) con `scope` y `kind` (`capture` = extensión, `mobile` = la app), y se revoca con `DELETE /v1/capture-grants/{id}` o `/clients/{client_id}` (también con `/oauth/revoke`, que ahora encuentra el permiso por un token de acceso de la app). Corta el token en ≤15 s en cada réplica y al instante en la que atiende la revocación. El audit de la revocación lleva el alcance. **La pantalla «Cuenta › Conexiones» de la web sigue pendiente de su diseño en Pen** (ADR-044, pregunta 2): este ADR deja los datos listos (`kind` para la etiqueta) y no inventa interfaz. Un token de la app no puede gestionar permisos (403).

### 5. Qué rutas acepta: lista cerrada, el resto 403

El conjunto está en una sola constante, `app_tokens.MOBILE_ROUTES` (método + plantilla de ruta):

| | |
|---|---|
| `GET /v1/mobile/workspaces`, `GET /v1/mobile/projects` | espacios y proyectos de la persona |
| `GET /v1/mobile/projects/{ref}/shots`, `…/sites` | planos y sitios |
| `GET`, `POST /v1/mobile/projects/{ref}/notes`; `PATCH`, `DELETE …/notes/{node_id}` | notas |
| `POST …/photos`, `GET …/images/{asset_id}` | foto de una nota y mostrar fotos del proyecto |
| `GET`, `POST …/sketches`; `GET`, `PUT …/sketches/{node_id}` | bocetos |
| `POST /v1/captures`, `GET /v1/captures/targets` | captura, como hasta ahora |

Mecanismo, en capas (cualquiera de ellas basta, todas fallan cerradas):

1. **Todo lo que resuelve a una persona** (`auth.actor_for` y `session_user`: cualquier ruta con sesión web o token del runner, y el WebSocket) rechaza un token de la app **verificado** con 403 «this token only works for the Lightwake app». Una ruta nueva queda cerrada a la app por defecto. (El token de captura sigue dando 401 ahí, como en ADR-044: no es una sesión.)
2. Las dos únicas dependencias que aceptan el token (`capture_auth.mobile_actor`, solo en `/v1/mobile`, y `capture_auth.capture_actor`, en `/v1/captures`) **comprueban además que `(método, ruta)` está en la lista**; si alguien enchufa la dependencia en otra ruta sin añadirla, da 403.
3. Un test recorre el router: el conjunto de rutas que dependen de esas dos dependencias es **exactamente** `MOBILE_ROUTES`; toda otra ruta que resuelve una persona responde 403 con un token de la app (más de 150 rutas), y todas las rutas WebSocket se enumeran y deben cerrarse como prohibidas (hoy solo `/v1/projects/{ref}/live`; una nueva rompe el test hasta que se clasifique), y toda ruta que no resuelve a nadie debe estar en una lista corta explícita (sondas, la llamada interna de admisión, enlaces públicos de cliente), o el test falla.

Los 403/404 de los servicios son los de siempre: un proyecto que la persona no ve «no existe» (404), uno donde solo lee es 403 al escribir (ADR-038).

### 6. Rutas dedicadas, finas sobre los servicios

Las rutas existentes del lienzo (`/v1/projects/{ref}/canvas…`) son demasiado anchas (colocan cualquier tipo de nodo, mueven, autodisponen, y el PUT del boceto no comprueba que el nodo sea del proyecto de la ruta). Se añade `/v1/mobile` con envoltorios finos: la lógica vive en `lightwake_domain.services` (`notes`, `mobile`), que llaman a los mismos `get_project`, `Actor.write` y servicios del lienzo que la web y el MCP, así que roles, RLS, auditoría y eventos en vivo son idénticos. Sin migración en esta primera entrega (la 0056 de §9 llegó después, solo para la idempotencia).

- **Notas.** Nodos `note` de cualquier lienzo del proyecto (los fantasmas de una propuesta no cuentan); se crean en el primer lienzo, en un hueco libre. Contenido `{text}` más, si procede, `shot`, `site` y `asset` (ids). Los enlaces **van en el contenido y no en las columnas tipadas** `shot_id`/`location_id` del nodo: esas columnas hacen que el lienzo trate el nodo como la tarjeta de ese plano (`view_canvas`, `layout_canvas`) y borran el nodo en cascada. El plano, el sitio y la foto deben ser **del mismo proyecto** (404 si no). La web sigue enseñando el texto de estas notas (`canvasApi.readContent`).
- **Foto.** `POST …/photos` guarda la imagen con el proyecto por el camino de captura (tipo por los primeros bytes: JPEG, PNG, WebP o HEIC; 25 MiB; HEIC se conserva como original y el worker lo convierte, ADR-044 §3), como activo `reference` del proyecto, y devuelve su `asset_id` para `photo_asset_id`. `GET …/images/{asset_id}` sirve (misma negociación de renditions que `/v1/assets/{id}`) **solo** imágenes del proyecto de la ruta que sean activos `reference` (las fotos subidas por `…/photos`; también las que esa ruta no ha adjuntado aún a una nota) o `frame` (fotogramas de plano): ni exportaciones, ni audio, ni referencias de la biblioteca, ni activos de otros proyectos. Las imágenes tienen su propio cubo de ritmo (600/min: una lista de planos carga una por plano). Cambiar o quitar la foto de una nota o borrarla no borra el activo (queda con el proyecto; sin recolector todavía).
- **Bocetos.** `PUT` guarda el dibujo entero y pasa por `validate_sketch_content` (la misma puerta de la web y el MCP); el nodo debe ser un boceto de **este** proyecto. No se puede borrar un boceto desde la app (no se pide).
- **Compatibilidad con la web.** La web muestra el texto de estas notas (y «📷 Foto» si solo llevan foto), pero no sus enlaces ni su foto: si se duplica o se rehace una nota desde la web, esos dos datos pueden perderse. Al cambiar una nota desde la app se conservan las demás claves que tenga su contenido.
- **Tamaño de los cuerpos.** Se cortan en la capa ASGI (`max_body_size` de FastAPI/Starlette): 413 antes de leer el formulario o el JSON y antes de resolver quién llama. 64 KiB por defecto en `/v1/mobile`, 2 MiB para crear o guardar un boceto y 25 MiB más el marco para una foto.
- **Concurrencia.** Última escritura gana, en notas y bocetos (el servidor no ofrece versiones en estas filas).

### 7. Límites y auditoría

- Límite de ritmo por persona (espacio + usuario), como la captura: 120 lecturas/min, 60 escrituras/min y 30 subidas de foto/min (`429` con `Retry-After`). Es por proceso, como el resto.
- Actor de auditoría `mobile:<usuario>` (también en las capturas hechas con un token de la app; las del clipper siguen en `capture:`). Acción nueva `canvas.note_updated` (no sale en la actividad del proyecto, como `canvas.sketch_updated`).

### 8. Migración desde el permiso de captura de la app

Quien ya tenga la app con un permiso `lightwake:capture` lo conserva vivo tras actualizar. Al conectarse con `lightwake:mobile` la app debe revocar el permiso viejo con `POST /oauth/revoke` (con su refresh token anterior) y borrarlo del almacén seguro; si no, quedaría un segundo permiso de captura abierto en la lista de la persona.

### 9. Idempotencia de las creaciones (`Idempotency-Key`)

La app manda `Idempotency-Key` al crear. Sin ella, una creación cuya respuesta se pierde se repite y duplica la nota o el boceto. `POST /v1/mobile/projects/{ref}/notes`, `…/sketches` y `…/photos` la respetan, con **el mismo mecanismo que las capturas** (ADR-044 §5) y no con un almacén nuevo:

- **Cabecera opcional.** Sin clave, el comportamiento es el de siempre. Con clave: 8–128 caracteres de `A-Z a-z 0-9 _ . : -` (la misma regla que en las capturas; otra cosa da 422).
- **Una fila de `capture_receipts` por (espacio, persona, clave).** La migración **0056** (la única de este cambio) es solo aditiva: añade a la tabla de la 0051 dos columnas, `status_code` y `response` (la respuesta que recibió la app, tal cual). La restricción única no cambia, así que los pods con la versión anterior siguen funcionando durante el despliegue o tras una vuelta atrás. La tabla ya tenía `workspace_id`, RLS `ENABLE` + `FORCE` y su política. Las claves son por persona **y** espacio: otra persona con la misma clave tiene la suya. Una clave es una petición: reutilizarla para otra cosa (otro tipo de creación, otro proyecto, una captura) es un 409. El borrado de cuenta ya elimina estas filas (`accounts.py`).
- **Mismo cuerpo, misma respuesta.** El hash cubre el ámbito, el proyecto (`{ref}`) y el cuerpo (JSON de la nota o del boceto; bytes y nombre de la foto). Misma clave y mismo hash devuelve **el mismo estado y el mismo cuerpo** que la primera vez, con la cabecera `Idempotent-Replayed: true`, sin volver a crear nada (tampoco la foto en el almacén) y aunque entretanto se haya borrado lo creado: es lo que la app ya recibió. Misma clave con otro cuerpo, otro tipo de creación, otro proyecto u otra foto: **409**. La repetición se devuelve tal cual, **sin volver a comprobar el rol** de la persona (no puede repetir una creación que no pudo hacer: la clave solo existe si la primera salió bien).
- **Duplicados simultáneos.** La fila se reserva dentro de la transacción de la propia petición y la restricción única hace esperar a la segunda hasta que la primera confirme; entonces lee su respuesta. Si la primera falla (404, 403, 422, caída), la transacción se deshace, la reserva desaparece y la clave queda libre para el reintento: **un error nunca se guarda**. Solo se guardan las creaciones con éxito (201).
- **Retención.** 30 días (≥ 24 h pedidas): cada reserva borra antes las filas de su espacio con más de 30 días. Un boceto de hasta 2 MiB guarda su respuesta ese tiempo en la fila.
- Las otras rutas de `/v1/mobile` no cambian: `PATCH`/`PUT`/`DELETE` ya son idempotentes por construcción (última escritura gana).

## Alternativas descartadas

- **Dos permisos (captura + app).** Dos consentimientos y dos refrescos rotativos en el móvil (ver §1).
- **Un token del MCP con `lightwake:write`.** Abre las herramientas del MCP, la generación con IA y la audiencia del conector.
- **Aceptar el token de la app en las rutas actuales del lienzo.** Ancho de más y sin comprobar que el nodo es del proyecto; habría que revisar cada ruta para decir lo que no.
- **Enlaces de nota en las columnas tipadas o como aristas.** Cascada de borrado y tarjetas fantasma (columnas); exigir que el plano esté en el lienzo (aristas).
- **Un almacén aparte para las claves de la app** (`mobile_receipts`). Mismo molde, otra tabla y otra migración con RLS: se amplió `capture_receipts` con las columnas de la respuesta.
- **Un permiso por persona con espacio elegido por petición.** Mejor producto, pero cambia el modelo del servidor OAuth; se deja a ADR aparte si el dueño lo quiere.

## Consecuencias

- Una app con un token robado lee los proyectos de esa persona y cambia sus notas y bocetos durante ≤15 min (30 días si roba también el refresco, hasta que se revoque o la persona pierda el acceso), pero no llega a miembros, ajustes, facturación, MCP, IA ni exportaciones.
- Sin variables nuevas: la API y el MCP usan las de ADR-044 (`MCP_PUBLIC_URL`, `MCP_JWT_SECRET`, `OAUTH_NATIVE_SCHEMES=lightwake`). Los despliegues que ya sirven `/v1/captures` sirven `/v1/mobile`.
- `/v1/capture-grants` mantiene su nombre por compatibilidad aunque ahora lista también el permiso de la app (`kind`).
- Una migración (0056, §9). Un test nuevo (`apps/api/tests/test_mobile.py`) y su base (`lightwake_test_api_mobile`, en `scripts/test_dbs.sh`).

## Preguntas abiertas para el dueño

1. ¿Un solo espacio por permiso (lo hecho) o permiso por persona con selector de espacio dentro de la app?
2. ¿Hay que poder borrar bocetos y fotos desde la app?
3. Pantalla «Cuenta › Conexiones» en la web: pendiente de diseño en Pen.
