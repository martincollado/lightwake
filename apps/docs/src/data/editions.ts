// SPDX-License-Identifier: AGPL-3.0-or-later
//
// FRONTERA PROVISIONAL, ver issue/decisión del dueño.
// Which edition includes what is STILL BEING DECIDED. This is the ONLY place that says it: pages
// never repeat the table by hand, they render <EditionTable /> (src/components/EditionTable.astro).
// When the boundary changes, change it here and nowhere else.
//
// Rules for filling it in:
//   - The state follows what the public code does today, not what a decision record planned.
//     Example: SAML is a skeleton in ee/, so it is `proximamente`, not `incluido`.
//   - For Cloud (private repository) only what this repository states is `incluido`/`no`; the rest is
//     `consultar` or `proximamente`.
//   - No amounts, plans or prices here: the repository is public. Anything commercial is `consultar`.
//
// Derived from: docs/extension-points.md, ee/README.md, ADR-046 and ADR-047, the registry in
// packages/shared-domain (Edition, Entitlements, MAX_WORKSPACES) and the code of ee/.

export type EditionId = 'community' | 'enterprise' | 'cloud';
export type FeatureState = 'incluido' | 'no' | 'proximamente' | 'consultar';
export type GroupId = 'core' | 'people' | 'access' | 'ai' | 'ops' | 'deploy';

export interface Bilingual {
  es: string;
  en: string;
}

export interface Edition {
  id: EditionId;
  name: Bilingual;
  summary: Bilingual;
  license: Bilingual;
}

export interface Feature {
  id: string;
  name: Bilingual;
  group: GroupId;
  state: Record<EditionId, FeatureState>;
  /** Optional clarification shown under the name. */
  note?: Bilingual;
}

export const editions: Edition[] = [
  {
    id: 'community',
    name: { es: 'Comunidad', en: 'Community' },
    summary: {
      es: 'El producto entero para un espacio, autoalojado.',
      en: 'The whole product for one workspace, self-hosted.',
    },
    license: { es: 'AGPL-3.0-or-later', en: 'AGPL-3.0-or-later' },
  },
  {
    id: 'enterprise',
    name: { es: 'Enterprise', en: 'Enterprise' },
    summary: {
      es: 'Comunidad más funciones de organización, autoalojada con licencia.',
      en: 'Community plus organisation features, self-hosted with a licence.',
    },
    license: { es: 'Licencia comercial (carpeta ee/)', en: 'Commercial licence (ee/ folder)' },
  },
  {
    id: 'cloud',
    name: { es: 'Cloud', en: 'Cloud' },
    summary: {
      es: 'Lightwake operado por nosotros, multiempresa. Repositorios privados.',
      en: 'Lightwake operated by us, multi-company. Private repositories.',
    },
    license: { es: 'Servicio', en: 'Service' },
  },
];

export const groups: Record<GroupId, Bilingual> = {
  core: { es: 'Preparar el rodaje', en: 'Shoot planning' },
  people: { es: 'Espacios y personas', en: 'Workspaces and people' },
  access: { es: 'Acceso', en: 'Sign-in' },
  ai: { es: 'IA', en: 'AI' },
  ops: { es: 'Operación y cumplimiento', en: 'Operations and compliance' },
  deploy: { es: 'Despliegue', en: 'Deployment' },
};

export const states: Record<FeatureState, Bilingual> = {
  incluido: { es: 'Incluido', en: 'Included' },
  no: { es: 'No', en: 'No' },
  proximamente: { es: 'Próximamente', en: 'Coming soon' },
  consultar: { es: 'Consultar', en: 'Ask us' },
};

const all = (state: FeatureState): Record<EditionId, FeatureState> => ({
  community: state,
  enterprise: state,
  cloud: state,
});

export const features: Feature[] = [
  // ---- core
  {
    id: 'projects',
    group: 'core',
    name: {
      es: 'Proyectos, partes y planos con sitio, sol, marea, permiso y estado de realidad',
      en: 'Projects, parts and shots with place, sun, tide, permit and reality status',
    },
    state: all('incluido'),
    note: {
      es: 'En Cloud puede haber límites por plan (proyectos activos, almacenamiento).',
      en: 'On Cloud there may be limits per plan (active projects, storage).',
    },
  },
  {
    id: 'canvas',
    group: 'core',
    name: { es: 'Cadena guiada y lienzo', en: 'Guided chain and canvas' },
    state: all('incluido'),
  },
  {
    id: 'guide',
    group: 'core',
    name: {
      es: 'Guía de rodaje para el móvil y dossier para el cliente',
      en: 'Shoot guide for the phone and client dossier',
    },
    state: all('incluido'),
  },
  {
    id: 'mcp',
    group: 'core',
    name: {
      es: 'Servidor MCP (Claude Code, claude.ai, Claude Desktop)',
      en: 'MCP server (Claude Code, claude.ai, Claude Desktop)',
    },
    state: { community: 'incluido', enterprise: 'incluido', cloud: 'consultar' },
    note: {
      es: 'El acceso al MCP es una capacidad que una edición puede limitar por plan.',
      en: 'MCP access is a capability an edition may restrict per plan.',
    },
  },
  {
    id: 'animatic',
    group: 'core',
    name: {
      es: 'Animatic y conformado en DaVinci Resolve (runner del Mac)',
      en: 'Animatic and conform in DaVinci Resolve (Mac runner)',
    },
    state: { community: 'incluido', enterprise: 'incluido', cloud: 'consultar' },
    note: {
      es: 'Capacidad que una edición puede limitar por plan.',
      en: 'A capability an edition may restrict per plan.',
    },
  },
  // ---- people
  {
    id: 'workspaces-one',
    group: 'people',
    name: { es: 'Un espacio por instancia', en: 'One workspace per instance' },
    state: all('incluido'),
  },
  {
    id: 'workspaces-many',
    group: 'people',
    name: { es: 'Varios espacios por instancia', en: 'Several workspaces per instance' },
    state: { community: 'no', enterprise: 'incluido', cloud: 'incluido' },
    note: {
      es: 'En Comunidad, `MAX_WORKSPACES` solo puede bajar el límite, nunca subirlo.',
      en: 'On Community, `MAX_WORKSPACES` can only lower the limit, never raise it.',
    },
  },
  {
    id: 'seats-five',
    group: 'people',
    name: {
      es: 'Hasta 5 asientos de editor (lectores y clientes sin límite)',
      en: 'Up to 5 editor seats (viewers and clients unlimited)',
    },
    state: { community: 'incluido', enterprise: 'incluido', cloud: 'consultar' },
    note: {
      es: 'Un asiento es un propietario o un editor. En Enterprise los asientos salen de la licencia.',
      en: 'A seat is an owner or an editor. On Enterprise the seats come from the licence.',
    },
  },
  {
    id: 'seats-more',
    group: 'people',
    name: { es: 'Más de 5 asientos de editor', en: 'More than 5 editor seats' },
    state: { community: 'consultar', enterprise: 'incluido', cloud: 'consultar' },
    note: {
      es: 'En Comunidad se prevé como complemento de licencia: sin condiciones publicadas.',
      en: 'On Community it is planned as a licence add-on: no published terms.',
    },
  },
  {
    id: 'collab',
    group: 'people',
    name: {
      es: 'Colaboración en vivo, comentarios, notificaciones, equipos y acceso por proyecto',
      en: 'Live collaboration, comments, notifications, teams and per-project access',
    },
    state: all('incluido'),
  },
  // ---- access
  {
    id: 'auth-basic',
    group: 'access',
    name: {
      es: 'Entrar con enlace mágico, Google, GitHub u OIDC genérico',
      en: 'Sign in with magic link, Google, GitHub or generic OIDC',
    },
    state: { community: 'incluido', enterprise: 'incluido', cloud: 'consultar' },
  },
  {
    id: 'scim',
    group: 'access',
    name: { es: 'Aprovisionamiento SCIM 2.0 (usuarios)', en: 'SCIM 2.0 provisioning (users)' },
    state: { community: 'no', enterprise: 'incluido', cloud: 'consultar' },
    note: {
      es: 'Implementado en `ee/`; requiere licencia con la función `scim`.',
      en: 'Implemented in `ee/`; needs a licence with the `scim` feature.',
    },
  },
  {
    id: 'saml',
    group: 'access',
    name: { es: 'SAML', en: 'SAML' },
    state: { community: 'no', enterprise: 'proximamente', cloud: 'consultar' },
    note: {
      es: 'Hoy es solo un esqueleto en `ee/`.',
      en: 'Today it is only a skeleton in `ee/`.',
    },
  },
  // ---- ai
  {
    id: 'ai-own-keys',
    group: 'ai',
    name: {
      es: 'IA con tus propias claves (modo `keys`, BYOK)',
      en: 'AI with your own keys (`keys` mode, BYOK)',
    },
    state: { community: 'incluido', enterprise: 'incluido', cloud: 'proximamente' },
    note: {
      es: 'En Cloud, en revisión: aún no se describe cómo funciona.',
      en: 'On Cloud, under review: how it works is not described yet.',
    },
  },
  {
    id: 'ai-vertex',
    group: 'ai',
    name: {
      es: 'Gemini por Vertex AI en tu proyecto de Google Cloud (modo `vertex`)',
      en: 'Gemini through Vertex AI in your own Google Cloud project (`vertex` mode)',
    },
    state: { community: 'incluido', enterprise: 'incluido', cloud: 'no' },
    note: {
      es: 'Sin verificar sobre la pila Compose.',
      en: 'Unverified on the Compose stack.',
    },
  },
  {
    id: 'ai-credits',
    group: 'ai',
    name: {
      es: 'IA con créditos que sirve el operador',
      en: 'AI with credits served by the operator',
    },
    state: { community: 'no', enterprise: 'no', cloud: 'consultar' },
  },
  // ---- ops
  {
    id: 'audit-log',
    group: 'ops',
    name: {
      es: 'Registro de auditoría en la base de datos y en el log',
      en: 'Audit trail in the database and the log',
    },
    state: all('incluido'),
  },
  {
    id: 'audit-export',
    group: 'ops',
    name: {
      es: 'Exportación de auditoría (fichero JSONL y webhook firmado)',
      en: 'Audit export (JSONL file and signed webhook)',
    },
    state: { community: 'no', enterprise: 'incluido', cloud: 'consultar' },
    note: {
      es: 'Función `audit_export` de la licencia.',
      en: '`audit_export` feature of the licence.',
    },
  },
  {
    id: 'retention',
    group: 'ops',
    name: { es: 'Políticas de retención', en: 'Retention policies' },
    state: { community: 'no', enterprise: 'proximamente', cloud: 'consultar' },
  },
  {
    id: 'support',
    group: 'ops',
    name: { es: 'Soporte', en: 'Support' },
    state: { community: 'no', enterprise: 'consultar', cloud: 'consultar' },
    note: {
      es: 'Comunidad: incidencias en el repositorio, sin compromiso de respuesta.',
      en: 'Community: issues in the repository, no response commitment.',
    },
  },
  {
    id: 'billing',
    group: 'ops',
    name: {
      es: 'Alta de clientes, facturación y backoffice',
      en: 'Customer sign-up, billing and backoffice',
    },
    state: { community: 'no', enterprise: 'no', cloud: 'incluido' },
    note: {
      es: 'Vive en repositorios privados de la edición Cloud; nunca en la base.',
      en: 'Lives in private repositories of the Cloud edition; never in the base.',
    },
  },
  // ---- deploy
  {
    id: 'compose',
    group: 'deploy',
    name: {
      es: 'Autoalojamiento con Docker Compose (vía OSS oficial)',
      en: 'Self-hosting with Docker Compose (official OSS route)',
    },
    state: { community: 'incluido', enterprise: 'incluido', cloud: 'no' },
  },
  {
    id: 'kustomize',
    group: 'deploy',
    name: { es: 'Ejemplo de Kustomize para Kubernetes', en: 'Kustomize example for Kubernetes' },
    state: { community: 'incluido', enterprise: 'incluido', cloud: 'no' },
    note: { es: 'Sin verificar contra un clúster.', en: 'Unverified against a cluster.' },
  },
  {
    id: 'helm',
    group: 'deploy',
    name: { es: 'Chart de Helm', en: 'Helm chart' },
    state: { community: 'no', enterprise: 'proximamente', cloud: 'no' },
    note: {
      es: 'Será privado y no forma parte de la edición Comunidad.',
      en: 'It will be private and is not part of the Community edition.',
    },
  },
  {
    id: 'operated',
    group: 'deploy',
    name: {
      es: 'Alojamiento, actualizaciones y copias a cargo del operador',
      en: 'Hosting, updates and backups run by the operator',
    },
    state: { community: 'no', enterprise: 'no', cloud: 'incluido' },
  },
];
