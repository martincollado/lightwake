# ADR-046 — Tres ediciones: Comunidad (AGPL), Enterprise (`ee/`) y Cloud (privado)

- **Estado**: aceptado (28 nov 2026) en lo que decidió el dueño: las tres ediciones, `ee/` en este repo y Cloud en un repo privado, OIDC en Comunidad, 5 asientos de editor más un add-on, y que habrá CLA (todavía no está en vigor, ver «CLA»). Lo marcado como **propuesta** está pendiente de su visto bueno.
- **Fecha**: 2026-11-28
- **Relacionado**: ADR-002 (una instancia por equipo y espacios por fases), ADR-005 (Better Auth y SSO), ADR-020 (AGPL-3.0), ADR-023 (autohospedable), ADR-024 (claves de IA por espacio), ADR-047 (integraciones), ADR-048 (Cloud)
- **Sustituye en parte**: ADR-002 («no hay cobros, planes ni Stripe en el código») y las reglas de CLAUDE.md que prohibían planes, Stripe, cuotas, back office y multiempresa

## Contexto

Lightwake nació como una herramienta personal, open source y autohospedable, con una regla explícita: nada de planes, Stripe ni multiempresa en el código (ADR-002). El 28 nov 2026 Martin decide convertirla en un producto que escale desde esa base:

- La parte open source sigue siendo para **un solo espacio** y con casi todo dentro, incluidas las claves de IA propias.
- Quien la autohospede en una empresa puede comprar una parte **enterprise** (SSO de empresa y funciones de organización) para tenerla entera en sus servidores.
- Nosotros la desplegamos como **SaaS multiempresa**, con precios, Stripe y un backoffice como el de Aerset.

La base ya lo permite: `workspace_id` y RLS con `FORCE` en todas las tablas desde la primera migración (ADR-002). Lo que falta es decidir **dónde vive cada cosa** y **cómo se enchufa** sin que el código de pago contamine el AGPL ni el AGPL limite el negocio.

## Decisión

### Las tres ediciones

| | Comunidad | Enterprise (autohospedada) | Cloud (lo operamos nosotros) |
|---|---|---|---|
| Licencia | AGPL-3.0 | Licencia comercial Lightwake | Servicio |
| Código | Raíz del repo | `ee/` del mismo repo | Repo privado `lightwake-cloud` |
| Espacios por instancia | 1 | Varios | Varios por cliente |
| Asientos de editor | Hasta 5 gratis; más con el add-on | Según licencia | Según plan |
| Login | Google, GitHub, OIDC genérico, enlace mágico | + SAML, SCIM | Según plan |
| IA | Claves propias | Claves propias | Claves propias o créditos (ADR-048) |
| Otras | Integraciones (ADR-047) | Auditoría, retención, varios espacios, soporte | Alta, facturación, backoffice |

- **Asiento** = propietario o editor. Lectores y clientes no cuentan y son ilimitados en todas las ediciones.
- **El límite de 5 editores es de toda la edición Comunidad**, entre con el método que entre (Google, GitHub, OIDC o enlace mágico), no solo de OIDC.
- **El add-on de asientos** (más de 5 editores en Comunidad) se compra como una licencia; propuesta: la misma clave de licencia que Enterprise, con otro contenido.
- **OIDC genérico es de Comunidad** (decisión del dueño): el SSO básico no se cobra; SAML y SCIM sí.

### Dónde vive el código

1. **Comunidad, en la raíz del repo, AGPL.** Es el producto entero para un espacio. Incluye los **puntos de extensión** (abajo), cada uno con su implementación de Comunidad.
2. **Enterprise, en `ee/` del mismo repo, con licencia comercial** (`ee/LICENSE`): código visible y auditable, pero no libre. Usarlo en producción exige una licencia válida. Patrón de GitLab y Cal.com.
   - Un paquete Python `lightwake_ee` (`ee/packages/…`) y, si hace falta, componentes web en `ee/web/…`.
   - La base **nunca importa** `lightwake_ee`: es `ee/` el que se registra en los puntos de extensión al arrancar si está instalado y hay licencia.
3. **Cloud, en un repo privado `lightwake-cloud`.** Alta de clientes, Stripe, backoffice, créditos de IA, despliegue multiempresa y la información comercial (precios, informes). Usa la base y `ee/` como paquetes y se registra en los mismos puntos de extensión. **Stripe no entra nunca en este repo** (ADR-048).

### Puntos de extensión (en la base; propuesta de diseño)

Interfaces pequeñas en `lightwake_domain` con una implementación de Comunidad por defecto. Se definen cuando haga falta el primer uso, no por adelantado (CLAUDE.md: nada especulativo):

- **`Edition`**: qué edición corre y con qué límites (espacios, asientos, funciones). Comunidad: un espacio, 5 asientos de editor, sin funciones `ee`.
- **`Entitlements`**: «¿este espacio puede usar X?» y «¿cabe un editor más?». Comunidad responde desde `Edition`; Cloud, desde el plan de Stripe; Enterprise, desde la licencia.
- **`AuthProviders`**: qué métodos de login se ofrecen. `ee/` añade SAML y SCIM.
- **`AuditSink`**: dónde va el registro de auditoría. Comunidad: nada. `ee/`: tabla de auditoría.
- **`WorkspaceProvisioning`**: crear un espacio nuevo (la fase B de ADR-002). Comunidad: solo el primero. Recibe quién lo pide (`create_workspace(session, actor, name)`; `actor` es `None` solo en el arranque de la instancia), para que Cloud limite espacios por cuenta y Comunidad solo deje crear a propietarios.

La API y la web preguntan siempre a estos puntos; ningún `if edition == ...` repartido por el código.

**Implementado** (`lightwake_domain.extensions`; contrato y registro desde `ee/` y Cloud en `docs/extension-points.md`): Comunidad = un espacio, 5 asientos de editor, OIDC incluido, auditoría a structlog. El límite se aplica en `workspaces.invite`, `set_role` y `resolve_member` (`SeatLimitError`, 409 `seat_limit`); `ee/` y Cloud se registran por entry point `lightwake.extensions` o por `LIGHTWAKE_EXTENSIONS`.

**Ampliación (límites, funciones y medición de IA)**: `Entitlements` pregunta además `active_project_limit`, `storage_limit_bytes` y `capability` (ids `mcp` y `animatic`), y hay un sexto punto, `UsageMetering` (`charge` y `refund` de la IA de pago, idempotente por generación). Mismo patrón que los asientos: el plugin responde un valor (`Limit`, `Capability`, `Charge`), la base mide, compara y rechaza solo ampliaciones, y lo rechazado llega como `EntitlementDeniedError` (402 con `code` estable y `upgradable`). Un plugin anterior sin los métodos nuevos se trata como «sin límite»; Comunidad no limita ni cobra. La medición va aparte de `Entitlements` porque cobrar escribe, es idempotente y tiene devolución. Detalle y firmas en `docs/extension-points.md`.

**Cambio incompatible (2026-11-29)**: `WorkspaceProvisioning.create_workspace` pasó de `(session, name)` a `(session, actor, name)`. Las implementaciones externas añaden el parámetro y aplican su regla por persona; cómo adaptarse, en `docs/extension-points.md`. Comunidad: solo propietarios, y un tope opcional por instancia (`MAX_WORKSPACES`) que solo puede bajar el límite de la edición.

**Ampliación (preguntar antes de ofrecer crear un espacio, 2026-12-02)**: el provisioning puede tener un método opcional `can_create_workspace(session, actor) -> bool`, fuera del protocolo, para que la web ofrezca «Crear espacio» solo cuando el `POST` lo aceptaría. La base mira primero el tope de la instancia (`limit`, Comunidad o `MAX_WORKSPACES`): si está lleno, no. Después pregunta el método si existe; si no existe, supone que sí. Cloud lo implementa con el plan de la cuenta. Es aditivo y no rompe nada.

**Ampliación (rutas de API desde un plugin y SCIM, 2026-12-01)**: un séptimo punto, `Extensions.api_routers`, deja que `ee/` o Cloud añadan rutas a la API sin que la base los importe: cada entrada es `build(ctx) -> APIRouter` y la API la llama una vez al arrancar con un `ApiContext` (actor, sesión con RLS, fábricas de sesión). El arranque no decide la licencia: cada petición vuelve a preguntar a `Entitlements`. Sobre él, `ee/` implementa SCIM 2.0 (usuarios) detrás de la función `scim`: tokens por espacio guardados con hash (`scim_tokens`), una identidad estable para el proveedor (`scim_users`, migración 0055, con FORCE RLS) y las altas, cambios de rol y bajas pasan por `workspaces` (asientos, auditoría, último propietario). Detalle en `ee/README.md`.

### Clave de licencia (propuesta, pendiente del dueño)

- Un documento firmado (Ed25519) con cliente, edición, asientos de editor, funciones y caducidad, que la instancia comprueba **sin conexión** con la clave pública incluida en `ee/`.
- Sin licencia (o caducada), `ee/` no se activa y la instancia sigue funcionando como Comunidad, con sus datos intactos. Al superar los asientos no se bloquea a nadie que ya esté: no se pueden añadir editores nuevos.
- **Es una frontera legal y comercial, no técnica**: en código AGPL cualquiera puede quitar el límite de asientos. Lo que se vende es el derecho de uso, `ee/`, las actualizaciones y el soporte.

### CLA

Para poder licenciar comercialmente código aportado por otros, **toda contribución externa tendrá que firmar un CLA** (Contributor License Agreement) antes de fusionarse. Está decidido que habrá CLA; **todavía no está en vigor**: no existe `CLA.md`, no hay bot en los PRs y `CONTRIBUTING.md` dice lo mismo. Hoy Martin es el único autor. El texto lo redacta el dueño con revisión legal, y hasta que exista se pide a quien quiera aportar un cambio grande que abra antes una incidencia. Cuando el texto esté listo se añadirá `CLA.md` en la raíz, se activará el bot y se actualizará `CONTRIBUTING.md`; ninguna contribución externa se fusiona sin CLA firmado.

## Alternativas descartadas

- **Enterprise y Cloud juntos en un repo privado.** El código enterprise dejaría de ser auditable para quien lo instala, que en empresa pesa, y habría que sincronizar dos repos para funciones que comparten interfaces.
- **Todo en el repo público** (también Cloud). Expone la lógica de facturación y operación, que no se vende ni aporta a quien autohospeda.
- **Límites de Comunidad solo por configuración.** Lo mismo que la clave de licencia en lo técnico, pero sin frontera legal clara.

## Consecuencias

- **Reglas que cambian en CLAUDE.md**: se permiten planes, Stripe, cuotas, backoffice y multiempresa **solo en Cloud (repo privado)**; en la base, solo los puntos de extensión y sus implementaciones de Comunidad. El registro abierto sigue apagado por defecto en Comunidad.
- ADR-002 queda: fase A = Comunidad; fase B = Enterprise y Cloud, a través de `WorkspaceProvisioning`.
- `ee/` necesita su `LICENSE`, su paquete y su sitio en CI (sus tests corren igual que los de la base).
- Las cabeceras SPDX: `AGPL-3.0-or-later` en la base; `LicenseRef-Lightwake-Commercial` en `ee/`.
- Antes de publicar: el texto de la licencia comercial, el CLA, el IVA de las licencias y la marca necesitan revisión legal y fiscal.

**Ampliación (soporte y avisos del operador, 2026-12-04)**: un octavo punto, `SupportDesk`, deja que una persona escriba al operador de la instancia desde el estudio. La base tiene las pantallas, `/v1/support` y la validación; el mostrador tiene el almacén y quién contesta (Cloud, su consola por la API de operador). Comunidad no tiene mostrador: la web enseña su `CONTACT_EMAIL` y las escrituras dan 409 `support_unavailable`. El ticket es de la PERSONA, no del espacio: la base siempre pregunta con el `user_id` de la sesión y ningún compañero lo ve. Lo abre cualquiera desde lector (un cliente no tiene campana y no vería la respuesta). Compañero opcional `forget(user_id)`, llamado tras borrar una cuenta. Además, dos tipos de notificación que ningún miembro crea, `announcement` y `support_reply`, los escribe el operador con `notifications.broadcast` (sesión dueña, una sentencia, idempotente por referencia, el texto del aviso en es y en); llegan siempre a la app y no son una preferencia. Detalle en `docs/extension-points.md`.

## Preguntas abiertas

1. ¿Dónde se compran y entregan las licencias (add-on de asientos y Enterprise): en la web de Cloud con Stripe y descarga de la clave?
2. ¿Las instancias Enterprise comprueban la licencia solo sin conexión, o también avisan (opcionalmente) para renovar?
