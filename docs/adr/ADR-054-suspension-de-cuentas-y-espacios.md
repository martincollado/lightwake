# ADR-054 · Suspensión de cuentas y espacios

- **Estado**: propuesto (11 dic 2026). Lote 2 del operador: poder suspender y reactivar una persona o un espacio, y cortar el acceso en un incidente, sin borrar nada.
- **Relación**: usa los puntos de extensión del ADR-046 (la consola del operador es de Cloud, ADR-048; la base solo trae los servicios de dominio, la comprobación y la migración 0065). Respeta el ADR-002 (varios espacios por instancia) y el ADR-038 (acceso por proyecto).

## Contexto

Hasta ahora lo único que se podía hacer con una persona o un espacio problemáticos era borrarlos (`accounts.delete_account`) o quitarles la pertenencia a mano. Un operador de Cloud necesita parar el acceso al momento, conservar los datos para poder investigar o reactivar, y dejar rastro de quién lo hizo y por qué.

## Decisión

### 1. Esquema (migración 0065, aditiva)

`user.suspended_at` y `user.suspended_reason`, y `workspaces.suspended_at` y `workspaces.suspended_reason`, todas nulas. Nula significa activo. No se rellena nada: todos empiezan activos.

### 2. Servicios (`lightwake_domain.services.suspension`)

Reciben una sesión que se salta el RLS (rol dueño), una etiqueta de operador `operator:<id>` (se recorta a los 64 caracteres de `audit_log.actor`, como hace Cloud con el correo) y un motivo obligatorio (3 caracteres como mínimo). El llamador confirma la transacción. En la base **no hay ninguna ruta HTTP** que los exponga: la superficie del operador es de Cloud.

- `suspend_user` / `reactivate_user`: marcan o limpian las columnas. Al suspender **borran todas las sesiones** de Better Auth de la persona (queda fuera al instante) y escriben una fila `user.suspend` / `user.reactivate` en **cada espacio del que es miembro** (destino: su correo, recortado a 120; **sin el motivo**, ver 4). Idempotentes: si ya estaba así devuelven `{"changed": false}` y no tocan nada. Una persona sin ningún espacio se suspende sin fila de auditoría (el registro es por espacio), y el resultado lo dice (`workspaces_audited: 0`).
- `suspend_workspace` / `reactivate_workspace`: igual, con filas `workspace.suspend` / `workspace.reactivate` en ese espacio.
- `revoke_access(workspace_id | user_id, what, ...)`: para un incidente. **Irreversible** (ver 5).
- Los tres avisan al hub en directo (`access_changed`): cada réplica de la API olvida sus actores en caché y las conexiones en directo se cierran.

### 3. Cumplimiento (falla cerrado, los datos se quedan)

Una sola comprobación, `suspension.ensure_active(session, user_id=, workspace_id=)`, que lanza `AccountSuspendedError` (código `account_suspended`) o `WorkspaceSuspendedError` (`workspace_suspended`), ambos 403 con `problem+json`. Primero la persona. Se llama desde los puntos donde una identidad se convierte en `Actor`, no desde cada ruta:

- `workspaces.resolve_member` (sesión web de la API, sesión del MCP, consentimiento OAuth) y `workspaces.member_in` (concesiones OAuth, cambio de espacio).
- `mcp_tokens.verify` (tokens `rdj_`, también el runner), `space_keys.verify`, `mcp_oauth.actor_for_grant` (OAuth del MCP, la app móvil y el clipper) y la clave de instancia `MCP_API_KEY` (espacio de la instancia).
- `auth.session_user` (cuenta) y `auth.session_still_valid` (los sockets en directo caen).
- SCIM de `ee/` no provisiona en un espacio suspendido (403).

Efectos por caso:

- **Persona suspendida**: sin sesiones; el correo de acceso no se envía (el hook de la web), `/internal/auth/admission` dice `allowed: false`, y cualquier sesión nueva (por ejemplo, entrar con Google) recibe 403 `account_suspended` en todas las rutas; la web la cierra y enseña «Cuenta suspendida».
- **Espacio suspendido**: nadie actúa en él (API, MCP, claves de espacio, tokens, concesiones); los enlaces de cliente responden **404** (no se revela que existe, ni como «caducado»); la cola no coge sus trabajos (`claim_next` filtra por una subconsulta, así que se quedan `pending` y siguen donde estaban al reactivar). Los datos no se tocan.
- **Sin sustituto**: una sesión fijada en un espacio suspendido recibe 403 `workspace_suspended` en toda ruta de trabajo; **no cae al siguiente espacio** (una pestaña vieja crearía cosas donde la persona no eligió). Quedan abiertas solo `GET /v1/me`, `GET /v1/workspaces` y `POST /v1/workspaces/active`, que resuelven con un actor «indulgente» (nunca entra en la caché de actores): lo justo para listar y cambiar. `/v1/me` devuelve `workspace.suspended`. Elegir el suspendido a propósito da 403 `workspace_suspended`; cambiar a otro activo funciona y desde ahí todo va. La persona sin fijación, o cuya fijación ya no es un espacio suyo (la quitaron), cae en su primer espacio **activo**: eso no cambia. Si **todos** están suspendidos, 403 en las rutas de trabajo. El selector los lista con `suspended: true`.
- **Web**: con `workspace.suspended` el middleware lleva a `/suspendido?motivo=espacio`, que además de la explicación **muestra sus otros espacios** para cambiar (`SuspendedSwitcher`); los suspendidos salen deshabilitados.
- **Caché**: la API y el MCP guardan al actor hasta 15 s. La API lo olvida al instante con el evento de acceso (lo envía el servicio al confirmar, así que llega aunque la llamada venga del proceso de Cloud); **el MCP no escucha ese evento**, de modo que una suspensión puede tardar hasta 15 s en alcanzar una conexión MCP ya autenticada con sesión (los tokens `rdj_` y las concesiones se comprueban en cada llamada o a los 15 s).
- **Web**: página `/suspendido` (es/en) con la línea de contacto de `CONTACT_EMAIL`, la misma que usa la ayuda; sin esa variable, un texto genérico. El diseño en Pen no la incluye: es un texto provisional.

### 4. Privacidad del motivo

El motivo es del operador: vive en `user.suspended_reason` / `workspaces.suspended_reason` (nunca se serializa por la API) y en el registro de acciones de Cloud. **No se escribe en `audit_log`** (`user.suspend`, `user.reactivate`, `workspace.suspend`, `workspace.reactivate`, `access.revoke`), que conservan acción, destino y operador. Comprobación: el feed de actividad (`activity.list_activity`) y el historial de Studio solo leen acciones de proyecto (lista blanca `FEED_ACTIONS`, `studio.%`), así que ninguna pantalla enseña estas filas; pero la RLS deja leerlas a los miembros del espacio y el `AuditSink` (SIEM de Enterprise) recibe el detalle, así que se quita en origen.

### 5. `revoke_access` es irreversible

Pone `revoked_at` en los tokens personales (`mcp_tokens`), en las concesiones OAuth (Claude, la app móvil y el clipper cuelgan de ellas), en las claves de espacio y en los enlaces de cliente, y borra las sesiones. **Un token, concesión, clave o enlace revocado no vuelve**: reactivar una suspensión no los restaura; la persona o el espacio tienen que crear otros. Borrar sesiones solo cierra la sesión (se puede entrar otra vez). Qué admite cada destino:

| Destino | `what` válido | Qué corta |
|---|---|---|
| persona | `sessions`, `mcp_tokens`, `space_keys` | sus sesiones; sus tokens personales y sus concesiones OAuth en todos los espacios; las claves de espacio que creó |
| espacio | `mcp_tokens`, `space_keys`, `shares` | tokens y concesiones atados a ese espacio; sus claves; sus enlaces de cliente |

Lo que no encaja con el destino se rechaza (un espacio no tiene sesiones propias; una persona no tiene enlaces). Las concesiones OAuth van dentro de `mcp_tokens`. El resultado trae los recuentos de filas vivas que se revocaron y escribe una fila `access.revoke` por espacio afectado.

## Consecuencias a tener presentes

- Una persona con varios espacios nunca ve «Espacio suspendido» mientras le quede otro activo: cae en él. Una pestaña abierta en el espacio suspendido que cree algo a nivel de espacio lo creará en el otro.
- Una persona suspendida solo ve «Cuenta suspendida» tras entrar de nuevo con un proveedor social; con el enlace mágico no se le envía nada y la sesión borrada la lleva a la pantalla de entrada. Tampoco puede borrar su propia cuenta mientras esté suspendida.
- Volver a suspender a quien ya lo está no repite el borrado de sesiones (para eso, `revoke_access`). El resultado de `revoke_access` trae las concesiones OAuth bajo la clave `oauth_grants`, aparte de `mcp_tokens`.
- Los sockets en directo se cierran con 4403 (la sesión caída, con 4401).

## Alternativas descartadas

- **Rutas HTTP en la base para suspender**: la consola del operador es de Cloud; en la base solo hay servicios.
- **Un espacio suspendido con solo lectura para todos**: ver pregunta (a).
- **Comprobar en cada ruta**: se olvidaría una. La comprobación vive donde nace el `Actor`.

## Preguntas abiertas para el dueño

(a) ¿El propietario de un espacio suspendido debe conservar acceso de solo lectura (por ejemplo, para exportar sus datos)? **Hoy no entra nadie.** Hacerlo exigiría distinguir lectura de escritura en el `Actor`, y que un propietario suspendido por abuso pudiera seguir leyendo.

(b) ¿Qué texto debe enseñar la página de suspendido? Hoy: «Cuenta suspendida / Un administrador ha suspendido esta cuenta. Tus datos se conservan…» y «Espacio suspendido», con la línea «Si crees que es un error, escribe a <CONTACT_EMAIL>». No revela el motivo (queda en el registro de acciones de Cloud). Falta decidir el tono, si se muestra el motivo, y un plazo o procedimiento de apelación.

(c) (menor) Si todos los espacios de una persona están suspendidos, la web cierra su sesión solo en el caso de la cuenta; en el del espacio la mantiene para que pueda reintentar. ¿Prefieres cerrarla también?
