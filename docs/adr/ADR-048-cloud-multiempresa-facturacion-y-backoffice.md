# ADR-048 — Lightwake Cloud: multiempresa, facturación con Stripe y backoffice, fuera de la base

- **Estado**: aceptado (28 nov 2026) en lo que decidió el dueño: Cloud multiempresa en un repo privado, Stripe y backoffice solo allí, e IA con créditos (la clave propia solo en Comunidad por ahora, ver «IA en Cloud»). **El backoffice propio de Cloud se retiró el 3 dic 2026**: lo sustituye la consola común de Aerset (ADR-064 de Aerset), ver «Backoffice». Lo marcado como **propuesta** está pendiente de su visto bueno.
- **Fecha**: 2026-11-28
- **Relacionado**: ADR-002 (espacios por fases y RLS), ADR-013 (nada de pago sin un sí), ADR-024 (claves de IA por espacio), ADR-040 (LiteLLM), ADR-041 (CI/CD), ADR-046 (ediciones), ADR-047 (integraciones), ADR-064 de Aerset (consola común; sustituye al backoffice de este ADR)

## Contexto

ADR-046 decide que Lightwake se ofrece también como SaaS multiempresa que operamos nosotros (**Cloud**), con precios, Stripe y un backoffice, y que ese código vive en un repo privado `lightwake-cloud`. Aerset ya resolvió lo mismo y funciona en producción:

- Catálogo de precios sincronizado con Stripe por script.
- El webhook de Stripe es el único que escribe el plan.
- Permisos por plan centralizados, con 402 y «se puede mejorar».
- Prueba sin tarjeta e IVA con Stripe Tax.
- Backoffice como servicio aparte para el personal.

## Decisión

### Qué es Cloud

- **El mismo artefacto de la base** (imágenes de api, mcp, worker y web) más el paquete `lightwake_cloud`, que se registra en los puntos de extensión de ADR-046 (`Entitlements`, `WorkspaceProvisioning`, `AuthProviders`, `AuditSink`) y añade sus rutas: alta, facturación, créditos y la API de operador (`/operator/v1`) que usa la consola común de Aerset.
- **Multiempresa = varios espacios por instancia**, con el aislamiento que ya existe (RLS con `FORCE` y `workspace_scope`). Cloud no añade seguridad nueva a la base; añade la creación de espacios y su ciclo de vida.
- Incluye `ee/` (ADR-046), así que los planes altos de Cloud tienen SAML, SCIM y auditoría.

### Facturación (solo en `lightwake-cloud`)

Se copia el patrón de Aerset:

- Catálogo de planes, precios y add-ons definido en el repo privado y sincronizado con Stripe por script, en seco por defecto.
- Checkout y portal de cliente de Stripe; webhook firmado, idempotente y **único escritor** del plan del espacio.
- `Entitlements` de Cloud lee el plan: asientos de editor, proyectos, almacenamiento, créditos de IA y funciones. La API responde 402 con `upgradable` y la web avisa antes de chocar.
- Prueba sin tarjeta, IVA con Stripe Tax y cuentas separadas de test y live.
- **Las cifras de precios no están en este repo**: viven en `lightwake-cloud` (la investigación de pricing del 28 nov 2026 es el punto de partida).

### IA en Cloud: créditos hoy, clave propia como dirección futura

**Lo que hay hoy (corregido el 2026-12-03).** La clave propia del espacio (BYOK) solo funciona en Comunidad, con `AI_BACKEND=keys`. En Cloud, con `AI_BACKEND=litellm`, la IA la sirve la instancia por LiteLLM (ADR-040) y `refused_providers` (`packages/shared-domain/src/lightwake_domain/ai/endpoints.py`) rechaza la clave Gemini del espacio con 409 `vertex_managed`. Es decir: hoy en Cloud la IA va con créditos y **no hay BYOK**. Este ADR decía antes que cada espacio elegiría entre su clave y los créditos; eso no está implementado.

**Dirección futura (sin implementar, sin fecha).** La intención sigue siendo ofrecer las dos, pero con otro diseño: la clave propia va **directa al proveedor**, sin pasar por LiteLLM ni consumir créditos, y LiteLLM queda **solo para los créditos**. Es el mismo criterio que se está diseñando para Aerset. Cuando se haga, cada espacio elegirá por integración (ADR-047) entre su clave y los créditos de Lightwake, y `refused_providers` dejará de rechazar la clave del espacio en ese camino. Hasta entonces, este ADR no promete BYOK en Cloud.
- **Propuesta** (sale de la investigación de pricing, sin aprobar): los créditos van con el plan como cuota mensual que caduca, más packs de recarga que no caducan.
- **Medir antes de cobrar**: cada generación ya queda registrada con su coste estimado y real (CLAUDE.md, «Gasto en IA»). El consumo de créditos se calcula desde ahí, por espacio, con tope de gasto y aviso antes de agotarlo.
- Se mantiene ADR-013: ninguna generación de pago sin el sí del usuario, también con créditos.

### Backoffice: sustituido por la consola común de Aerset

**Lo que hay hoy (corregido el 2026-12-04).** Cloud ya no tiene backoffice propio. El esqueleto que se llegó a desplegar (`cloud-backoffice`: solo lectura, login OIDC del personal, dos rutas GET y sin HTTPRoute) se retiró el 3 de diciembre de 2026, por decisión del dueño (ADR-064 de Aerset).

- **La consola común de Aerset es el backoffice de Lightwake Cloud.** Lo que pedía este apartado (espacios y su plan, usuarios, cortesías y cupones, consumo de créditos, ingresos y salud) se construye allí.
- **Entra solo por la API de operador** (`/operator/v1` en `lightwake-cloud`), nunca por la base de datos.
- **La autenticación es de máquina a máquina:** un JWT corto firmado por la consola con su propia clave asimétrica. Cloud guarda solo las claves públicas.
- **Las escrituras quedan auditadas** y son idempotentes. Se mantiene lo de este ADR: todo lo que cambia queda en un registro de auditoría.
- **Retirado:** el servicio, sus manifiestos y sus ajustes `BACKOFFICE_*` en `lightwake-cloud`, su despliegue en stg y pro, y el secreto con la lista de correos del personal.
- **Sigue igual la propuesta** de no suplantar usuarios.

Lo que decía antes este apartado, como registro:

> **Backoffice (solo en `lightwake-cloud`)**
>
> - Servicio aparte (API y web) para el personal: espacios y su plan, usuarios, cortesías y cupones, invitaciones, lista de espera, consumo de créditos, ingresos y salud.
> - Acceso por lista de correos del personal y su propio login; se conecta como dueño de la base, sin contexto de espacio, y **todo lo que cambia queda en un registro de auditoría**.
> - **Propuesta**: sin suplantación de usuarios en la primera versión.

### Despliegue

- **Propuesta**: Cloud es un tercer entorno además de stg y pro de la instancia de Martin, con su propia base y sus secretos, en el mismo clúster o en otro (se decide al montarlo).
- El flujo de ADR-041 se mantiene: el repo privado construye sus imágenes encima de las de la base y promociona el mismo artefacto verificado.

## Alternativas descartadas

- **Facturación dentro de la base con un interruptor.** Mete Stripe en el código AGPL, que es justo lo que ADR-046 evita.
- **Una instancia por cliente** (lo que decía ADR-002 para hospedar). Sirve para Enterprise gestionado, pero no escala para un plan gratuito o barato: Cloud es multiempresa.
- **Solo créditos o solo claves propias.** El dueño quiere las dos a medio plazo: las claves propias quitan fricción a quien ya tiene cuenta y los créditos a quien no. Hoy solo están los créditos en Cloud (ver «IA en Cloud»).

## Consecuencias

- Se crea el repo privado `lightwake-cloud` (cuando se empiece Cloud, no antes).
- La base necesita, antes de Cloud, los puntos de extensión de ADR-046 y la creación de espacios (fase B).
- Habrá que medir el coste real de la IA por Vertex o LiteLLM antes de fijar el tamaño de los créditos.
- Revisión legal y fiscal (condiciones del servicio, privacidad, IVA) antes de cobrar al primer cliente.
