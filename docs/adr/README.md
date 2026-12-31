# Decisiones de arquitectura

Una decisión aceptada no se edita: se sustituye con un ADR nuevo que la cita en `Sustituye a`.
Un ADR nuevo nace `propuesto`; pasa a `aceptado` cuando el propietario lo decide y queda la fecha y la
evidencia (PR, comprobación real) que lo respalda. Los estados posibles son `propuesto`, `aceptado`
y `sustituido`.

Los ADR-001 a ADR-024 se copiaron literalmente de la especificación maestra (`README.md`, §1.B);
la especificación sigue siendo la fuente del contexto completo.

## Plantilla

```markdown
# ADR-0NN — Título

- **Estado**: propuesto | aceptado | sustituido por ADR-0MM
- **Fecha**: AAAA-MM-DD
- **Aceptado el / por**: AAAA-MM-DD, propietario (solo si aceptado)
- **Evidencia**: PR o comprobación real que lo respalda (solo si aceptado)
- **Sustituye a**: —
- **Relacionado**: ADR-0XX

## Contexto y problema
## Decisión
## Alternativas descartadas
## Consecuencias
```

## Cuándo hace falta un ADR

Contratos de API y modelo de datos, migraciones, permisos y autenticación, dinero, y cualquier
cambio que toque a varios servicios. Una corrección, un ajuste de interfaz o una subida de
dependencias va por PR directo.

## Índice

| ADR | Tema | Estado |
| --- | --- | --- |
| [001](ADR-001-app-nueva-no-un-modulo-de-aerset.md) | App nueva, no un módulo de Aerset | aceptado |
| [002](ADR-002-una-instancia-por-equipo-y-varios-espacios-por-fases.md) | Una instancia por equipo, y varios espacios por fases | aceptado |
| [003](ADR-003-monolito-modular-en-python-api-mcp-worker-y-web-mas-un-domin.md) | Monolito modular en Python (api, mcp, worker y web, más un dominio compartido) | aceptado |
| [004](ADR-004-solo-postgresql-18-tambien-como-cola-de-trabajos.md) | Solo PostgreSQL 18, también como cola de trabajos | aceptado |
| [005](ADR-005-better-auth-con-sso-y-varios-proveedores.md) | Better Auth con SSO y varios proveedores | aceptado |
| [006](ADR-006-la-ia-entra-primero-por-mcp.md) | La IA entra primero por MCP | aceptado |
| [007](ADR-007-el-plano-es-la-unidad-comun-de-video-y-foto.md) | El plano es la unidad común de vídeo y foto | aceptado |
| [008](ADR-008-un-modelo-y-dos-vistas-el-lienzo-no-es-fuente-de-verdad.md) | Un modelo y dos vistas; el lienzo no es fuente de verdad | aceptado |
| [009](ADR-009-lienzo-con-react-flow-xyflow.md) | Lienzo con React Flow (xyflow) | aceptado |
| [010](ADR-010-donde-viven-los-medios.md) | Dónde viven los medios | aceptado |
| [011](ADR-011-davinci-y-ffmpeg-solo-desde-un-runner-local.md) | DaVinci y ffmpeg solo desde un runner local | aceptado |
| [012](ADR-012-la-guia-de-rodaje-es-un-html-autocontenido.md) | La guía de rodaje es un HTML autocontenido | aceptado |
| [013](ADR-013-nada-de-pago-sin-presupuesto-y-sin-un-si.md) | Nada de pago sin presupuesto y sin un sí | aceptado |
| [014](ADR-014-ids-estables-y-codigo-derivado.md) | Ids estables y código derivado | aceptado |
| [015](ADR-015-versiones-e-instantaneas.md) | Versiones e instantáneas | aceptado |
| [016](ADR-016-tiempo-en-segundos-y-fotogramas-solo-al-exportar.md) | Tiempo en segundos y fotogramas solo al exportar | aceptado |
| [017](ADR-017-python-3-15-y-el-mismo-stack.md) | Python 3.15 y el mismo stack | aceptado |
| [018](ADR-018-primero-el-diseno-en-pen-despues-el-codigo.md) | Primero el diseño en Pen, después el código | aceptado |
| [019](ADR-019-el-lienzo-es-la-superficie-principal-y-la-ia-trabaja-dentro.md) | El lienzo es la superficie principal, y la IA trabaja dentro de él por propuestas | aceptado |
| [020](ADR-020-open-source-con-agpl-3-0.md) | Open source con AGPL-3.0 | aceptado |
| [021](ADR-021-multilingue-desde-el-primer-dia.md) | Multilingüe desde el primer día | aceptado |
| [022](ADR-022-modo-claro-y-oscuro-desde-el-primer-dia.md) | Modo claro y oscuro desde el primer día | aceptado |
| [023](ADR-023-pensada-para-exponerse-a-internet-y-autohospedarse.md) | Pensada para exponerse a internet y autohospedarse | aceptado |
| [024](ADR-024-claves-de-ia-por-espacio-y-presupuesto-por-espacio.md) | Claves de IA por espacio, y presupuesto por espacio | aceptado |
| [025](ADR-025-el-asistente-es-ciudadano-de-primera-un-especialista-por-etapa.md) | El asistente es ciudadano de primera: un especialista por etapa | aceptado |
| [026](ADR-026-buscador-de-referencias-visuales-integrado.md) | Buscador de referencias visuales integrado | propuesto |
| [027](ADR-027-motor-de-sol-propio-con-astral-como-oraculo-de-tests.md) | Motor de sol propio, con astral como oráculo de tests | aceptado |
| [028](ADR-028-originales-intactos-y-derivadas-medidas-en-el-worker.md) | Originales intactos y derivadas medidas, hechas en el worker | aceptado |
| [029](ADR-029-grabar-la-voz-en-el-navegador-sin-perdida.md) | Estudio de voz: takes como en el doblaje español, captura sin pérdida y tomas colocadas donde se dijeron | propuesto |
| [030](ADR-030-corpus-de-cine-con-pgvector-y-embeddings-locales.md) | Corpus de cine en PostgreSQL con pgvector y embeddings locales | propuesto |
| [031](ADR-031-catalogo-de-equipo.md) | Catálogo de equipo: piezas, kits, equipo por plano y papeles del dron | aceptado |
| [032](ADR-032-normativa-de-dron-notas-privadas-y-busqueda-entre-idiomas.md) | Normativa de dron, notas privadas y búsqueda entre idiomas en el corpus de cine | propuesto |
| [033](ADR-033-ia-por-vertex-con-identidad-federada.md) | IA por Vertex AI con identidad federada, solo Gemini en esta instancia | propuesto; en uso en pro por LiteLLM (enmienda del 26 nov 2026), pendiente de que el propietario lo acepte |
| [034](ADR-034-versiones-semver-y-releases.md) | Versiones SemVer y releases con un solo comando | parcialmente sustituido por ADR-035 |
| [035](ADR-035-versionado-independiente-por-servicio.md) | Versionado y releases independientes por servicio | propuesto |
| [036](ADR-036-borrados-con-instantanea-automatica.md) | Borrados de partes, planos, sitios, permisos, personas y textos: instantánea automática y cascada explícita | propuesto |
| [037](ADR-037-fuente-de-mareas.md) | Fuente de mareas: tablas de predicción del IHM | propuesto |
| [038](ADR-038-colaboracion-en-tiempo-real-equipos-y-acceso-por-proyecto.md) | Colaboración en tiempo real, equipos y acceso por proyecto | aceptado |
| [039](ADR-039-musica-y-efectos-generados-con-lyria-y-elevenlabs.md) | Música y efectos generados: Lyria por Vertex y ElevenLabs, con el mismo flujo de aprobación | propuesto |
| [040](ADR-040-asistente-con-pydantic-ai-sobre-litellm.md) | El asistente con Pydantic AI, en formato OpenAI, a través de LiteLLM | aceptado |
| [041](ADR-041-cicd-por-ramas-develop-a-stg-main-a-pro.md) | CI/CD por ramas: develop despliega a stg, main promociona a pro sin reconstruir | aceptado |
| [042](ADR-042-valoracion-detalles-y-guardarrailes-del-asistente-en-la-interfaz.md) | Valoración, detalles y guardarraíles del asistente en la interfaz | propuesto |
| [043](ADR-043-plantillas-de-proyecto.md) | Plantillas de proyecto: galería, planos de ejemplo marcados y borrado en bloque | propuesto |
| [044](ADR-044-contrato-de-captura-clipper-y-movil.md) | Contrato de captura: «mándalo a mis referencias» desde el navegador y el móvil | propuesto |
| [045](ADR-045-builds-y-verificacion-por-push.md) | Despliegue a stg: construir y verificar solo lo que cambia | aceptado |
| [046](ADR-046-ediciones-comunidad-enterprise-y-cloud.md) | Tres ediciones: Comunidad (AGPL), Enterprise (`ee/`) y Cloud (privado) | aceptado |
| [047](ADR-047-integraciones-con-interruptor-y-aerset.md) | Integraciones con interruptor por espacio, y Aerset como integración de drones | aceptado |
| [048](ADR-048-cloud-multiempresa-facturacion-y-backoffice.md) | Lightwake Cloud: multiempresa, facturación con Stripe y backoffice, fuera de la base | aceptado (backoffice sustituido por la consola de Aerset, 3 dic 2026) |
| [049](ADR-049-permiso-lightwake-mobile-para-la-app-nativa.md) | Permiso `lightwake:mobile` para la app nativa (amplía ADR-044) | propuesto |
| [050](ADR-050-landing-publica-y-estudio-en-su-subdominio.md) | Landing pública en el ápex (activada por host) y estudio en su subdominio | propuesto |
| [051](ADR-051-acceso-de-revision-para-las-tiendas.md) | Acceso de revisión para las tiendas (código de un solo uso para la cuenta de pruebas) | aceptado |
| [052](ADR-052-agentes-en-vivo-en-el-lienzo.md) | Agentes en vivo en el lienzo | aceptado |
| [053](ADR-053-voz-de-elevenlabs-por-la-pasarela-litellm.md) | La voz de ElevenLabs por la pasarela LiteLLM; música y efectos, con la clave del espacio | propuesto |
| [054](ADR-054-suspension-de-cuentas-y-espacios.md) | Suspensión de cuentas y espacios | propuesto |
| [055](ADR-055-entradas-de-operador-aprobacion-borrado-y-exportacion.md) | Entradas de operador: aprobación, borrado y exportación | propuesto |
| [056](ADR-056-bun-en-tests-y-tipos-de-la-web.md) | Bun para los tests de la web y los tipos del lienzo; la imagen de la web sigue en Node | propuesto |
| [057](ADR-057-mis-sitios.md) | Mis sitios: biblioteca privada de lugares, copiados a cada proyecto | propuesto |
| [058](ADR-058-locutor-del-proyecto.md) | Una voz para todo el proyecto; el autor no es el narrador | propuesto |
