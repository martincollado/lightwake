# ADR-051 — Acceso de revisión para las tiendas

- **Estado**: aceptado
- **Fecha**: 2026-12-03
- **Aceptado el / por**: 2026-12-03, propietario
- **Evidencia**: lightwake#71 y #72; ensayo en stg (código bueno 200, erróneo 401, sexto intento 429; sesión de un día sin renovación; `review_login.sh revoke` efectivo en ≤ 60 s)
- **Relacionado**: ADR-005 (Better Auth), ADR-044 y ADR-049 (captura, extensión y app nativa), ADR-050 (estudio en `studio.`)

## Contexto

Chrome Web Store y App Store revisan la extensión y la app con una cuenta que funcione. En Lightwake no se puede: el alta es cerrada, sin contraseña, y se entra con Google (solo conocidos) o con un enlace mágico que dura 5 minutos y llega por correo. El revisor no tiene ni una cosa ni la otra.

Además, la cuenta del revisor no puede ver datos reales: necesita un espacio propio con datos inventados (el proyecto de ejemplo «Marea baja»).

## Decisión

Un **código de revisión** para UNA cuenta, solo en `apps/web`, apagado por defecto:

1. **Configuración**: `REVIEW_LOGIN_EMAIL`, `REVIEW_LOGIN_CODE_SHA256` y `REVIEW_LOGIN_EXPIRES`, como secretos de la web. Sin las tres (o con alguna mal) no existe nada nuevo. La instancia solo guarda el hash: el código lo genera el operador en su máquina (`scripts/review_login.sh mint`) en un fichero 600 y nunca se imprime.
2. **Pantalla de entrada (E1)**: si en el campo de correo del enlace mágico se escribe ESE correo, en lugar de enviar un enlace aparece el campo «Código de revisión». Nadie más ve nada distinto. Vale igual para la extensión, la app móvil y el conector, porque todos pasan por `/entrar` y su `next` (también `/oauth/authorize`) se respeta.
3. **Endpoints** (plugin de Better Auth): `POST /api/auth/review-login/check` (si a ese correo se le pide código) y `POST /api/auth/review-login/sign-in` (crea la sesión igual que el enlace mágico). Límite de 5 intentos por minuto y dirección; cada intento se registra, nunca el código.
4. **Nunca crea usuarios**: la cuenta tiene que existir (`scripts/review_login.sh create`, que crea la cuenta y su espacio «Estudio de demostración» como propietaria).
5. **Dominio reservado**: el correo tiene que ser `.test`, `.invalid` o `.example`. Ningún correo sale hacia él y nunca puede ser el de una persona real.
6. **Sola en su espacio**: se comprueba al acuñar el código (el rol de base de datos de la web no ve miembros de otros espacios). La API sigue decidiendo pertenencia y rol en cada petición, como para cualquier sesión.
7. **Caducidad y rotación**: el código deja de valer en `REVIEW_LOGIN_EXPIRES`. Un `mint` nuevo lo sustituye en cuanto la web tiene el hash nuevo.
8. **Sesiones cortas y revocables**: la sesión que abre el código dura un día y no se renueva (como «no recordarme»), así que no sobrevive a la caducidad más de un día. `mint` y `revoke` cierran todas las sesiones de la cuenta y revocan sus concesiones OAuth (extensión, app, clientes MCP: sus tokens mueren con la concesión) y sus tokens MCP; `delete` se las lleva con la cuenta. Cuando acaba una revisión se ejecuta `revoke`.
9. **No invita a nadie**: una cuenta de dominio reservado no puede crear invitaciones (por la web, la API ni el MCP), con cualquier rol. En Free el límite de plazas no bastaba: un lector no ocupa plaza, y la invitación se mandaría por correo a una dirección real.

En Cloud el espacio demo queda en el plan Free (un editor, sin créditos de IA). Como propietaria, la cuenta puede invitar y borrarse (Apple exige poder borrar la cuenta); si un revisor la borra o la ensucia, se recrea con `create` y se acuña otro código.

## Alternativas descartadas

- **Contraseña con Better Auth** (`emailAndPassword`): abre un método de entrada general que habría que limitar a un correo, con su flujo de recuperación. Más superficie para lo mismo.
- **Enlace de larga duración**: no se puede escribir dentro del navegador de la app móvil ni del de autorización de la extensión.
- **Cuenta en el espacio del dueño**: el revisor vería datos reales.
- **Credencial en la API**: obliga a una migración y a reconstruir las imágenes de Cloud para algo que solo necesita la web.

## Consecuencias

- Un secreto más en la web de las instancias que lo quieran; nada cambia en las que no.
- El código va en las notas de revisión de cada tienda: se rota antes de cada envío y caduca solo.
- La pantalla E1 gana un estado (campo de código) que solo ve la cuenta de revisión.
