// SPDX-License-Identifier: AGPL-3.0-or-later
// Curated descriptions (es/en) of the variables listed in env.generated.json. The names, the
// services, the defaults and the secret/required flags come from the code (scripts/gen-env.mjs);
// here there is only prose, and never a real value. `pnpm check:env` fails when a variable of the
// code has no entry here, or an entry names a variable the code no longer uses.
// Sources of the wording: docs/configuration.md and the comments of the Settings classes.

export type EnvGroup =
  | 'deploy'
  | 'database'
  | 'auth'
  | 'edition'
  | 'storage'
  | 'ai'
  | 'mcp'
  | 'integrations'
  | 'live'
  | 'worker'
  | 'web'
  | 'runner'
  | 'dev';

export interface Bilingual {
  es: string;
  en: string;
}

export interface EnvDescription {
  g: EnvGroup;
  es: string;
  en: string;
  /** Set when the variable is only required in some setups (the generated flag says compose enforces it). */
  requiredWhen?: Bilingual;
}

export const groupTitles: Record<EnvGroup, Bilingual & { intro: Bilingual }> = {
  deploy: {
    es: 'Despliegue con Docker Compose',
    en: 'Docker Compose deployment',
    intro: {
      es: 'Variables que lee Compose o Caddy en `deploy/.env`. No llegan a los servicios de la aplicación tal cual.',
      en: 'Variables read by Compose or Caddy from `deploy/.env`. They do not reach the application services as such.',
    },
  },
  database: {
    es: 'Base de datos',
    en: 'Database',
    intro: {
      es: 'Tres roles de PostgreSQL con tres contraseñas distintas. La aplicación nunca se conecta como superusuario.',
      en: 'Three PostgreSQL roles with three different passwords. The application never connects as a superuser.',
    },
  },
  auth: {
    es: 'Acceso, cuentas y proveedores de inicio de sesión',
    en: 'Access, accounts and sign-in providers',
    intro: {
      es: 'Quién puede entrar y con qué método. Un proveedor con las variables vacías queda desactivado.',
      en: 'Who may sign in and how. A provider with empty variables is disabled.',
    },
  },
  edition: {
    es: 'Ediciones y extensiones',
    en: 'Editions and extensions',
    intro: {
      es: 'Límites de la instancia y registro de extensiones. La edición Comunidad no necesita ninguna.',
      en: 'Instance limits and extension registry. The Community edition needs none of them.',
    },
  },
  storage: {
    es: 'Almacenamiento',
    en: 'Storage',
    intro: {
      es: 'Dónde se guardan viñetas, tomas de voz, música y guías exportadas.',
      en: 'Where vignettes, voice takes, music and exported guides are kept.',
    },
  },
  ai: {
    es: 'IA',
    en: 'AI',
    intro: {
      es: 'Todo está apagado por defecto. Ver la página de IA y claves propias.',
      en: 'Everything is off by default. See the AI and own keys page.',
    },
  },
  mcp: {
    es: 'MCP y OAuth',
    en: 'MCP and OAuth',
    intro: {
      es: 'Acceso de agentes y de Claude al servidor MCP, y cifrado de secretos.',
      en: 'Access of agents and Claude to the MCP server, and secret encryption.',
    },
  },
  integrations: {
    es: 'Integraciones de datos (tiempo, mareas, referencias, drones)',
    en: 'Data integrations (weather, tides, references, drones)',
    intro: {
      es: 'Cada una sale a la red solo si enciendes su interruptor. Apagadas, la aplicación responde «sin conexión» o «compruébalo».',
      en: 'Each one reaches the network only if you turn its switch on. Off, the app answers "offline" or "check it".',
    },
  },
  live: {
    es: 'Colaboración en vivo (WebSocket)',
    en: 'Live collaboration (WebSocket)',
    intro: {
      es: 'En una instalación de un solo servidor no hace falta tocar nada.',
      en: 'On a single-server install nothing here needs changing.',
    },
  },
  worker: {
    es: 'Worker y rendimiento',
    en: 'Worker and performance',
    intro: {
      es: 'Memoria y cola de trabajos del worker.',
      en: 'Memory and job queue of the worker.',
    },
  },
  web: {
    es: 'Web, landing y textos legales',
    en: 'Web, landing and legal texts',
    intro: {
      es: 'Ajustes de la aplicación web. La landing, el blog y la mesa de soporte son opcionales.',
      en: 'Settings of the web app. The landing, the blog and the support desk are optional.',
    },
  },
  runner: {
    es: 'Runner del Mac (lightwake-local)',
    en: 'Mac runner (lightwake-local)',
    intro: {
      es: 'Se leen en el Mac del usuario, no en el servidor.',
      en: 'Read on the user’s Mac, not on the server.',
    },
  },
  dev: {
    es: 'Desarrollo y pruebas',
    en: 'Development and tests',
    intro: {
      es: 'Solo para desarrollar Lightwake o ejecutar la prueba de humo. No son para una instancia real.',
      en: 'Only for developing Lightwake or running the smoke test. Not for a real instance.',
    },
  },
};

export const descriptions: Record<string, EnvDescription> = {
  // ---- deploy
  ACME_EMAIL: {
    g: 'deploy',
    es: 'Correo de contacto para Let’s Encrypt. Obligatorio: con un valor vacío Caddy no arranca.',
    en: 'Contact email for Let’s Encrypt. Required: with an empty value Caddy refuses to start.',
  },
  PUBLIC_HOST: {
    g: 'deploy',
    es: 'Nombre de host que sirve Caddy y para el que obtiene el certificado. Su registro DNS debe apuntar al servidor.',
    en: 'Hostname Caddy serves and gets a certificate for. Its DNS record must point at the server.',
  },
  PUBLIC_URL: {
    g: 'deploy',
    es: 'URL pública completa (`https://` más el host). Compose la usa para `WEB_ORIGIN`, `BETTER_AUTH_URL`, `MCP_PUBLIC_URL` y `PUBLIC_MCP_URL`.',
    en: 'Full public URL (`https://` plus the host). Compose uses it for `WEB_ORIGIN`, `BETTER_AUTH_URL`, `MCP_PUBLIC_URL` and `PUBLIC_MCP_URL`.',
  },
  LIGHTWAKE_REGISTRY: {
    g: 'deploy',
    es: 'Espacio de nombres del registro de imágenes, o prefijo de las imágenes que construyas tú. Por ahora no hay imágenes publicadas: constrúyelas (ver Inicio rápido).',
    en: 'Registry namespace of the images, or the prefix of images you built yourself. No images are published yet: build them (see Quick start).',
  },
  LIGHTWAKE_API_TAG: {
    g: 'deploy',
    es: 'Etiqueta de la imagen `lightwake-api` (por defecto `2.6.0`; cada servicio se versiona por separado). También la usa `migrate`. Puedes fijar un resumen exacto con `etiqueta@sha256:<resumen>`.',
    en: 'Tag of the `lightwake-api` image (default `2.6.0`; each service is versioned separately). `migrate` uses it too. You can pin an exact digest with `tag@sha256:<digest>`.',
  },
  LIGHTWAKE_MCP_TAG: {
    g: 'deploy',
    es: 'Etiqueta de la imagen `lightwake-mcp` (por defecto `0.30.0`; cada servicio se versiona por separado). Puedes fijar un resumen exacto con `etiqueta@sha256:<resumen>`.',
    en: 'Tag of the `lightwake-mcp` image (default `0.30.0`; each service is versioned separately). You can pin an exact digest with `tag@sha256:<digest>`.',
  },
  LIGHTWAKE_WORKER_TAG: {
    g: 'deploy',
    es: 'Etiqueta de la imagen `lightwake-worker` (por defecto `0.30.0`; cada servicio se versiona por separado). Puedes fijar un resumen exacto con `etiqueta@sha256:<resumen>`.',
    en: 'Tag of the `lightwake-worker` image (default `0.30.0`; each service is versioned separately). You can pin an exact digest with `tag@sha256:<digest>`.',
  },
  LIGHTWAKE_WEB_TAG: {
    g: 'deploy',
    es: 'Etiqueta de la imagen `lightwake-web` (por defecto `1.21.0`; cada servicio se versiona por separado). Puedes fijar un resumen exacto con `etiqueta@sha256:<resumen>`.',
    en: 'Tag of the `lightwake-web` image (default `1.21.0`; each service is versioned separately). You can pin an exact digest with `tag@sha256:<digest>`.',
  },
  LIGHTWAKE_VERSION: {
    g: 'deploy',
    es: 'No se configura: cada imagen la fija al construirse con su versión y la lee el servicio (`/api/healthz`). Ya no existe como variable de Compose; usa las `LIGHTWAKE_*_TAG`.',
    en: 'Not configured: each image sets it to its own version when built and the service reads it (`/api/healthz`). It is no longer a Compose variable; use the `LIGHTWAKE_*_TAG` ones.',
  },
  XDG_CACHE_HOME: {
    g: 'worker',
    es: 'Fijada por Compose a `/tmp/.cache`: Fontconfig (los PDF de WeasyPrint) necesita una caché escribible y el sistema de ficheros raíz es de solo lectura.',
    en: 'Fixed by Compose to `/tmp/.cache`: Fontconfig (WeasyPrint PDFs) needs a writable cache and the root filesystem is read-only.',
  },
  GOOGLE_CREDENTIALS_FILE: {
    g: 'deploy',
    es: 'Ruta en el servidor de la clave JSON de la cuenta de servicio para el modo `vertex`. La monta `compose.vertex.yml` como solo lectura. Nunca en git.',
    en: 'Path on the server of the service account JSON key for `vertex` mode. `compose.vertex.yml` mounts it read-only. Never in git.',
    requiredWhen: {
      es: 'Solo con `compose.vertex.yml`',
      en: 'Only with `compose.vertex.yml`',
    },
  },
  // ---- database
  DATABASE_URL: {
    g: 'database',
    es: 'URL del rol de aplicación `lightwake_app` (`NOBYPASSRLS`), con `postgresql+asyncpg://`. Toda petición corre con este rol, así que se aplica la seguridad por filas. Compose la construye; nunca la apuntes al rol propietario.',
    en: 'URL of the application role `lightwake_app` (`NOBYPASSRLS`), using `postgresql+asyncpg://`. Every request runs as this role, so row-level security applies. Compose builds it; never point it at the owner role.',
  },
  OWNER_DATABASE_URL: {
    g: 'database',
    es: 'URL del rol propietario `lightwake_owner` (dueño del esquema, `BYPASSRLS`, no superusuario): migraciones, resolución del inicio de sesión y reclamo de trabajos del worker. Nunca el superusuario de Postgres, y fuera de la web.',
    en: 'URL of the owner role `lightwake_owner` (owns the schema, `BYPASSRLS`, not a superuser): migrations, sign-in resolution and the worker’s job claims. Never the Postgres superuser, and kept out of the web app.',
  },
  WEB_DATABASE_URL: {
    g: 'database',
    es: 'URL `postgresql://` del rol `lightwake_app` para la web (Better Auth lee y escribe las tablas de usuario, sesión, cuenta y verificación). La web nunca lee datos del espacio.',
    en: 'Plain `postgresql://` URL of the `lightwake_app` role for the web app (Better Auth reads and writes the user, session, account and verification tables). The web app never reads workspace data.',
  },
  POSTGRES_DB: {
    g: 'database',
    es: 'Nombre de la base de datos.',
    en: 'Database name.',
  },
  POSTGRES_USER: {
    g: 'database',
    es: 'Superusuario de arranque de Postgres. Compose lo fija en `lightwake`; solo sirve para el inicio y las copias, ningún servicio lo recibe.',
    en: 'Bootstrap Postgres superuser. Compose fixes it to `lightwake`; it serves only init and backups, no service receives it.',
  },
  POSTGRES_PASSWORD: {
    g: 'database',
    es: 'Contraseña de ese superusuario dentro del contenedor de Postgres. Compose la rellena con `POSTGRES_ADMIN_PASSWORD`; no se define directamente.',
    en: 'Password of that superuser inside the Postgres container. Compose fills it from `POSTGRES_ADMIN_PASSWORD`; it is not set directly.',
  },
  POSTGRES_ADMIN_PASSWORD: {
    g: 'database',
    es: 'Contraseña del superusuario `lightwake`. La usan el script de inicio y las copias de seguridad; ningún servicio la recibe.',
    en: 'Password of the `lightwake` superuser. Used by the init script and backups; no service receives it.',
  },
  POSTGRES_OWNER_PASSWORD: {
    g: 'database',
    es: 'Contraseña que `deploy/postgres/init-roles.sh` da a `lightwake_owner` en el primer arranque de un volumen vacío.',
    en: 'Password `deploy/postgres/init-roles.sh` gives `lightwake_owner` on the first start of an empty volume.',
  },
  POSTGRES_APP_PASSWORD: {
    g: 'database',
    es: 'Contraseña que `deploy/postgres/init-roles.sh` da a `lightwake_app` en el primer arranque de un volumen vacío.',
    en: 'Password `deploy/postgres/init-roles.sh` gives `lightwake_app` on the first start of an empty volume.',
  },
  // ---- auth
  DEV_AUTH_BYPASS: {
    g: 'auth',
    es: '`true` salta el inicio de sesión por completo. Solo para desarrollo local; nunca en una instancia alcanzable desde una red que no controles. Compose lo fija en `false`.',
    en: '`true` skips sign-in entirely. Local development only; never on an instance reachable from a network you do not control. Compose hard-codes `false`.',
  },
  BETTER_AUTH_SECRET: {
    g: 'auth',
    es: 'Firma las sesiones. Aleatorio, al menos 32 bytes (`openssl rand -base64 32`). Rotarlo cierra la sesión de todos.',
    en: 'Signs sessions. Random, at least 32 bytes (`openssl rand -base64 32`). Rotating it signs everyone out.',
  },
  BETTER_AUTH_URL: {
    g: 'auth',
    es: 'URL pública de la instancia. Debe coincidir con las URI de redirección que registres en los proveedores. Compose la rellena con `PUBLIC_URL`.',
    en: 'Public base URL of the instance. Must match the redirect URIs you register with providers. Compose fills it from `PUBLIC_URL`.',
  },
  OWNER_EMAIL: {
    g: 'auth',
    es: 'Solo esta dirección puede reclamar una instancia vacía. Si está vacía, la primera persona que entre es la propietaria: ponla siempre en una instancia expuesta a internet.',
    en: 'Only this address can claim an empty instance. If empty, the first person to sign in becomes the owner: always set it on an internet-facing instance.',
  },
  ALLOWED_EMAIL_DOMAINS: {
    g: 'auth',
    es: 'Dominios separados por comas cuyos usuarios pueden entrar sin invitación (`example.com,example.org`). El registro abierto está apagado por defecto.',
    en: 'Comma-separated domains whose users may sign in without an invitation (`example.com,example.org`). Open sign-up is off by default.',
  },
  GOOGLE_CLIENT_ID: {
    g: 'auth',
    es: 'Cliente OAuth de Google. URI de redirección: `<BETTER_AUTH_URL>/api/auth/callback/google`. Sin verificar contra una cuenta real.',
    en: 'Google OAuth client. Redirect URI: `<BETTER_AUTH_URL>/api/auth/callback/google`. Unverified against a real account.',
  },
  GOOGLE_CLIENT_SECRET: {
    g: 'auth',
    es: 'Secreto del cliente OAuth de Google.',
    en: 'Secret of the Google OAuth client.',
  },
  GITHUB_CLIENT_ID: {
    g: 'auth',
    es: 'App OAuth de GitHub. URI de redirección: `<BETTER_AUTH_URL>/api/auth/callback/github`. Sin verificar contra una cuenta real.',
    en: 'GitHub OAuth app. Redirect URI: `<BETTER_AUTH_URL>/api/auth/callback/github`. Unverified against a real account.',
  },
  GITHUB_CLIENT_SECRET: {
    g: 'auth',
    es: 'Secreto de la app OAuth de GitHub.',
    en: 'Secret of the GitHub OAuth app.',
  },
  OIDC_ISSUER: {
    g: 'auth',
    es: 'URL del emisor OpenID Connect genérico (Keycloak, Authentik, Okta, Entra ID): la que sirve `/.well-known/openid-configuration`.',
    en: 'Issuer URL of a generic OpenID Connect provider (Keycloak, Authentik, Okta, Entra ID): the one serving `/.well-known/openid-configuration`.',
  },
  OIDC_CLIENT_ID: {
    g: 'auth',
    es: 'Identificador de cliente OIDC.',
    en: 'OIDC client id.',
  },
  OIDC_CLIENT_SECRET: {
    g: 'auth',
    es: 'Secreto de cliente OIDC.',
    en: 'OIDC client secret.',
  },
  OIDC_NAME: {
    g: 'auth',
    es: 'Nombre opcional que se muestra en el botón del proveedor OIDC.',
    en: 'Optional name shown on the OIDC provider’s sign-in button.',
  },
  SMTP_URL: {
    g: 'auth',
    es: 'Un único correo por instancia, leído por web, api, mcp y worker. Por ejemplo `smtps://usuario:clave@smtp.example.com:465`. Activa el enlace mágico y el correo de colaboración. Vacío = sin correo. Lleva la contraseña: guárdalo en `.env` con permisos restringidos, nunca en un ConfigMap ni en la línea de comandos.',
    en: 'One mail configuration per instance, read by web, api, mcp and worker. For example `smtps://user:pass@smtp.example.com:465`. Enables magic-link sign-in and collaboration email. Empty = no email. It carries the password: keep it in `.env` with restricted permissions, never in a ConfigMap or on a command line.',
  },
  SMTP_FROM: {
    g: 'auth',
    es: 'Dirección del remitente de ese correo.',
    en: 'Sender address of that mail.',
  },
  REVIEW_LOGIN_EMAIL: {
    g: 'auth',
    es: 'Opcional, para la revisión de las tiendas de apps: la única cuenta (bajo `.test`, `.invalid` o `.example`) que puede entrar con un código en vez de un enlace. Se definen las tres `REVIEW_LOGIN_*` juntas o ninguna.',
    en: 'Optional, for app store review: the one account (under `.test`, `.invalid` or `.example`) that may sign in with a code instead of a magic link. Set the three `REVIEW_LOGIN_*` together or none.',
  },
  REVIEW_LOGIN_CODE_SHA256: {
    g: 'auth',
    es: 'SHA-256 (hex) del código de esa cuenta. La instancia nunca guarda el código en claro.',
    en: 'SHA-256 (hex) of that account’s code. The instance never holds the code itself.',
  },
  REVIEW_LOGIN_EXPIRES: {
    g: 'auth',
    es: 'Fecha ISO a partir de la cual el código deja de valer.',
    en: 'ISO date after which the code stops working.',
  },
  TRUSTED_PROXIES: {
    g: 'auth',
    es: 'CIDR separados por comas de los proxies delante de la instancia. Vacío = los rangos privados y de loopback. La dirección del cliente para los límites de tasa es el primer salto de `X-Forwarded-For`, de derecha a izquierda, que no sea uno de ellos. Compose no la pasa: requiere un override.',
    en: 'Comma-separated CIDRs of the proxies in front of the instance. Empty = the private and loopback ranges. The client address for rate limits is the first `X-Forwarded-For` hop from the right that is not one of them. Compose does not pass it: it needs an override.',
  },
  WEB_ORIGIN: {
    g: 'auth',
    es: 'Origen público de la web (CORS, redirecciones y enlaces de los correos). Compose lo rellena con `PUBLIC_URL`.',
    en: 'Public origin of the web app (CORS, redirects and links in emails). Compose fills it from `PUBLIC_URL`.',
  },
  WORKSPACE_NAME: {
    g: 'auth',
    es: 'Nombre del espacio que se crea al reclamar una instancia vacía.',
    en: 'Name of the workspace created when an empty instance is claimed.',
  },
  // ---- edition
  LIGHTWAKE_EXTENSIONS: {
    g: 'edition',
    es: 'Módulos importables, separados por comas, que registran extensiones de edición (`ee/`, Cloud). Vacío = Comunidad: un espacio y 5 asientos de editor. Compose no la pasa.',
    en: 'Comma-separated importable modules that register edition extensions (`ee/`, Cloud). Empty = Community: one workspace and 5 editor seats. Compose does not pass it.',
  },
  MAX_WORKSPACES: {
    g: 'edition',
    es: 'Número entero de 1 o más: tope de espacios de la instancia. Solo puede bajar el límite de la edición (Comunidad ya tiene uno). Un valor mal formado hace fallar la llamada, a propósito.',
    en: 'Whole number of 1 or more: the most workspaces this instance holds. It can only lower the edition’s limit (Community already holds one). A bad value makes the call fail, loudly.',
  },
  LIGHTWAKE_LICENSE: {
    g: 'edition',
    es: 'Solo Enterprise (`ee/`): el token de licencia firmado. Sin licencia válida la instancia funciona como Comunidad.',
    en: 'Enterprise (`ee/`) only: the signed licence token. Without a valid licence the instance runs as Community.',
  },
  LIGHTWAKE_LICENSE_FILE: {
    g: 'edition',
    es: 'Solo Enterprise: ruta de un fichero que contiene el token de licencia.',
    en: 'Enterprise only: path of a file holding the licence token.',
  },
  LIGHTWAKE_AUDIT_JSONL: {
    g: 'edition',
    es: 'Solo Enterprise (función `audit_export`): fichero que recibe un objeto JSON por cada acción auditada.',
    en: 'Enterprise only (`audit_export` feature): file that gets one JSON object per audited action.',
  },
  LIGHTWAKE_AUDIT_WEBHOOK_URL: {
    g: 'edition',
    es: 'Solo Enterprise (`audit_export`): URL http o https a la que se envía cada registro de auditoría por POST, en segundo plano.',
    en: 'Enterprise only (`audit_export`): http or https URL each audit record is POSTed to, in the background.',
  },
  LIGHTWAKE_AUDIT_WEBHOOK_SECRET: {
    g: 'edition',
    es: 'Solo Enterprise: secreto con el que se firma el cuerpo (cabecera `X-Lightwake-Signature`).',
    en: 'Enterprise only: secret used to sign the body (`X-Lightwake-Signature` header).',
  },
  LIGHTWAKE_SCIM_BASE_URL: {
    g: 'edition',
    es: 'Solo Enterprise (función `scim`): sustituye la base usada en `meta.location` de las respuestas SCIM.',
    en: 'Enterprise only (`scim` feature): overrides the base used in `meta.location` of SCIM responses.',
  },
  // ---- storage
  STORAGE_BACKEND: {
    g: 'storage',
    es: '`local` (una carpeta; en Compose, el volumen `storage_data`) o `gcs` (Google Cloud Storage).',
    en: '`local` (a folder; in Compose, the `storage_data` volume) or `gcs` (Google Cloud Storage).',
  },
  STORAGE_LOCAL_PATH: {
    g: 'storage',
    es: 'Carpeta para `local`. Compose la fija al volumen `storage_data`: inclúyelo en las copias.',
    en: 'Folder for `local`. Compose fixes it to the `storage_data` volume: include it in backups.',
  },
  GCS_BUCKET: {
    g: 'storage',
    es: 'Nombre del bucket para `gcs`, uno por entorno.',
    en: 'Bucket name for `gcs`, one per environment.',
  },
  GCS_ENDPOINT: {
    g: 'storage',
    es: 'URL de un emulador. Vacío para el servicio real. Desactiva la autenticación. Solo para pruebas.',
    en: 'URL of an emulator. Empty for the real service. Disables authentication. For tests only.',
  },
  GOOGLE_APPLICATION_CREDENTIALS: {
    g: 'storage',
    es: 'Variable estándar de Google: ruta de una clave de cuenta de servicio, para GCS o Vertex fuera de Google Cloud. Con Workload Identity déjala sin definir. Nunca en git ni en un ConfigMap. Con `compose.vertex.yml` se fija sola.',
    en: 'Standard Google variable: path of a service account key, for GCS or Vertex outside Google Cloud. With Workload Identity leave it unset. Never in git or a ConfigMap. With `compose.vertex.yml` it is set for you.',
  },
  AUTO_SNAPSHOTS_KEEP: {
    g: 'storage',
    es: 'Instantáneas automáticas (se toman antes de borrar) que se conservan por proyecto; las más antiguas se podan. Las manuales nunca se podan. Compose no la pasa.',
    en: 'Automatic snapshots (taken before a delete) kept per project; the oldest are pruned. Manual ones are never pruned. Compose does not pass it.',
  },
  DOWNLOAD_ALLOWED_HOSTS: {
    g: 'storage',
    es: 'JSON por proveedor, por ejemplo `{"gemini": ["storage.example.com"]}`. El worker solo descarga el resultado de un proveedor desde esos hosts, por https y a direcciones públicas. Vacío = rechaza todas las descargas, también las de las generaciones con clave propia.',
    en: 'JSON per provider, for example `{"gemini": ["storage.example.com"]}`. The worker only downloads a provider’s result from these hosts, over https, to public addresses. Empty = every download is refused, including for generations made with your own key.',
  },
  CINE_MODEL_DIR: {
    g: 'storage',
    es: 'Carpeta del modelo local de embeddings del corpus de cine. Las imágenes ya lo traen. Sin él, la búsqueda responde solo por palabras clave y la ingesta falla.',
    en: 'Folder of the local embeddings model of the cinematography corpus. The images already ship it. Without it the search answers by keywords only and ingestion fails.',
  },
  // ---- ai
  AI_NETWORK_ENABLED: {
    g: 'ai',
    es: '`false` (por defecto): ninguna petición llega jamás a un proveedor de IA. Lo leen api, mcp y worker.',
    en: '`false` (default): no request ever reaches an AI provider. Read by api, mcp and worker.',
  },
  AI_BACKEND: {
    g: 'ai',
    es: '`keys` (por defecto): las claves de cada proveedor las pega el propietario en la aplicación. `vertex`: Gemini por Vertex AI en tu proyecto de Google Cloud, sin claves en la aplicación. `litellm`: Gemini por una pasarela LiteLLM propia (avanzado).',
    en: '`keys` (default): the owner pastes each provider’s key in the app. `vertex`: Gemini through Vertex AI in your own Google Cloud project, no keys in the app. `litellm`: Gemini through your own LiteLLM gateway (advanced).',
  },
  VERTEX_PROJECT: {
    g: 'ai',
    es: 'Proyecto de Google Cloud que sirve y factura Vertex AI.',
    en: 'Google Cloud project that serves and bills Vertex AI.',
    requiredWhen: {
      es: 'Con `AI_BACKEND=vertex` o `litellm`',
      en: 'With `AI_BACKEND=vertex` or `litellm`',
    },
  },
  VERTEX_LOCATION: {
    g: 'ai',
    es: 'Ubicación de Vertex. `global` por defecto; una región como `europe-west4` usa su host regional.',
    en: 'Vertex location. `global` by default; a region such as `europe-west4` uses its regional host.',
  },
  VERTEX_MUSIC_LOCATION: {
    g: 'ai',
    es: 'Ubicación de Lyria (música), aparte de `VERTEX_LOCATION`: `us-central1` funciona y `global` se colgaba (medido).',
    en: 'Lyria (music) location, apart from `VERTEX_LOCATION`: `us-central1` works, `global` hung (measured).',
  },
  GEMINI_MODEL_ASSISTANT: {
    g: 'ai',
    es: 'Modelo Gemini del asistente del lienzo, de los especialistas distintos del guionista y de la prueba de clave. Compose no la pasa.',
    en: 'Gemini model of the canvas assistant, of the specialists other than the writer, and of the key test. Compose does not pass it.',
  },
  GEMINI_MODEL_WRITER: {
    g: 'ai',
    es: 'Modelo Gemini del especialista guionista (también «desde una frase»). Compose no la pasa.',
    en: 'Gemini model of the writer specialist (also "from a sentence"). Compose does not pass it.',
  },
  GEMINI_MODEL_RESEARCH: {
    g: 'ai',
    es: 'Modelo Gemini de la búsqueda de fichas técnicas de equipo (con búsqueda de Google), que también calcula su estimación. Compose no la pasa.',
    en: 'Gemini model of the gear spec search (with Google Search grounding), also used to price its estimate. Compose does not pass it.',
  },
  LITELLM_BASE_URL: {
    g: 'ai',
    es: 'Solo `AI_BACKEND=litellm` (avanzado): URL base de la pasarela LiteLLM.',
    en: '`AI_BACKEND=litellm` only (advanced): base URL of the LiteLLM gateway.',
    requiredWhen: { es: 'Con `AI_BACKEND=litellm`', en: 'With `AI_BACKEND=litellm`' },
  },
  LITELLM_API_KEY: {
    g: 'ai',
    es: 'Solo `litellm`: clave virtual de la pasarela. Un secreto, nunca un ConfigMap.',
    en: '`litellm` only: virtual key of the gateway. A secret, never a ConfigMap.',
    requiredWhen: { es: 'Con `AI_BACKEND=litellm`', en: 'With `AI_BACKEND=litellm`' },
  },
  LITELLM_MODEL_PREFIX: {
    g: 'ai',
    es: 'Solo `litellm`: prefijo que se antepone a los ids de modelo (`vertex_ai/` por defecto).',
    en: '`litellm` only: prefix prepended to model ids (`vertex_ai/` by default).',
  },
  LITELLM_MANAGED_PROMPTS: {
    g: 'ai',
    es: 'Solo `litellm`: `true` hace que los prompts del sistema vivan en LiteLLM y no se envíen desde el código. Un interruptor explícito, nunca automático.',
    en: '`litellm` only: `true` makes the system prompts live in LiteLLM instead of being sent from the code. An explicit switch, never automatic.',
  },
  LITELLM_PROMPTS: {
    g: 'ai',
    es: 'Solo `litellm`: JSON de ruta a id de prompt (`id@N` fija la versión N).',
    en: '`litellm` only: JSON mapping path to prompt id (`id@N` pins version N).',
  },
  LITELLM_GUARDRAILS: {
    g: 'ai',
    es: 'Solo `litellm`: JSON de ruta a guardarraíles que se piden en cada petición de esa ruta.',
    en: '`litellm` only: JSON mapping path to the guardrails asked for on every request of that path.',
  },
  LITELLM_MCP_URL: {
    g: 'ai',
    es: 'Solo `litellm`: pasarela MCP de LiteLLM. Por defecto `<LITELLM_BASE_URL>/mcp/`.',
    en: '`litellm` only: LiteLLM’s MCP gateway. Defaults to `<LITELLM_BASE_URL>/mcp/`.',
  },
  LITELLM_MCP_TOOLS: {
    g: 'ai',
    es: 'Solo `litellm`: JSON de ruta a herramientas MCP permitidas. Por defecto vacío: no se expone nada. Solo se ofrecen las de solo lectura.',
    en: '`litellm` only: JSON mapping path to the allowed MCP tools. Empty by default: nothing is exposed. Only read-only tools are ever offered.',
  },
  LENS_FEEDBACK_URL: {
    g: 'ai',
    es: 'Solo `litellm`: servicio de administración de LiteLLM donde Lens recoge la valoración. Vacío = la valoración no se reenvía.',
    en: '`litellm` only: LiteLLM admin service where Lens takes feedback. Empty = feedback is not forwarded.',
  },
  LENS_TRACING_ENABLED: {
    g: 'ai',
    es: '`false` por defecto. `true` envía las trazas del asistente a Lens por la pasarela. Solo con `AI_BACKEND=litellm`.',
    en: '`false` by default. `true` sends the assistant’s traces to Lens through the gateway. Only with `AI_BACKEND=litellm`.',
  },
  LENS_INCLUDE_CONTENT: {
    g: 'ai',
    es: '`true` (con las trazas activas): las trazas llevan los prompts, los datos del proyecto y las respuestas. `false`: solo ids, modelos, tokens y tiempos.',
    en: '`true` (when tracing is on): traces carry prompts, project data and replies. `false`: ids, model names, token counts and timings only.',
  },
  LENS_UI_URL: {
    g: 'ai',
    es: 'URL base de la interfaz de Lens. Con ella, el propietario ve un enlace a la traza de cada respuesta.',
    en: 'Base URL of the Lens web UI. With it, the owner gets a link to each answer’s trace.',
  },
  ENVIRONMENT: {
    g: 'ai',
    es: '`pro` o `stg`: entorno que se anota en las trazas. Vacío lo omite.',
    en: '`pro` or `stg`: environment recorded in traces. Empty omits it.',
  },
  // ---- mcp
  MCP_API_KEY: {
    g: 'mcp',
    es: 'Clave de larga duración para agentes y Claude Code (`Authorization: Bearer ...`). `openssl rand -base64 32`. Los clientes interactivos usan OAuth.',
    en: 'Long-lived key for agents and Claude Code (`Authorization: Bearer ...`). `openssl rand -base64 32`. Interactive clients use OAuth.',
  },
  MCP_JWT_SECRET: {
    g: 'mcp',
    es: 'Clave HS256 (al menos 32 bytes) que firma los tokens de acceso OAuth y los tokens de captura del clipper y de la app móvil. Obligatoria en el Compose oficial (fuera de él, sin definir = OAuth apagado). Rotarla desconecta todos los conectores.',
    en: 'HS256 key (at least 32 bytes) that signs the OAuth access tokens and the capture tokens of the clipper and the mobile app. Required in the official Compose (outside it, unset = OAuth off). Rotating it signs every connector out.',
  },
  MCP_PUBLIC_URL: {
    g: 'mcp',
    es: 'Origen público de la instancia, sin ruta y con https: emisor de los tokens y base de `/oauth/*`. Compose lo rellena con `PUBLIC_URL`.',
    en: 'Public origin of the instance, no path and https: issuer of the tokens and base of `/oauth/*`. Compose fills it from `PUBLIC_URL`.',
  },
  MCP_ACCESS_TOKEN_TTL: {
    g: 'mcp',
    es: 'Duración del token de acceso en segundos. Los tokens de refresco duran 30 días y rotan en cada uso. Compose no la pasa.',
    en: 'Access token lifetime in seconds. Refresh tokens last 30 days and rotate on every use. Compose does not pass it.',
  },
  MCP_HOST: {
    g: 'mcp',
    es: 'Dirección de escucha del MCP en ejecución local. La imagen fija la suya; no se toca en Compose.',
    en: 'Listen address of the MCP when run locally. The image sets its own; not changed under Compose.',
  },
  MCP_PORT: {
    g: 'mcp',
    es: 'Puerto de escucha del MCP en ejecución local. La imagen usa 8001; no se toca en Compose.',
    en: 'Listen port of the MCP when run locally. The image uses 8001; not changed under Compose.',
  },
  OAUTH_NATIVE_SCHEMES: {
    g: 'mcp',
    es: 'Esquemas de URI de uso privado, separados por comas, que una app nativa puede usar como redirección OAuth (por ejemplo `lightwake`). Vacío = solo https y loopback.',
    en: 'Comma-separated private-use URI schemes a native app may use as its OAuth redirect (for example `lightwake`). Empty = only https and loopback.',
  },
  OAUTH_KNOWN_REDIRECT_ORIGINS: {
    g: 'mcp',
    es: 'Orígenes exactos que la pantalla de consentimiento muestra como dirección de retorno conocida (solo informativo). Los demás salen con una advertencia. Una extensión del navegador necesita su `https://<id>.chromiumapp.org`.',
    en: 'Exact origins the consent screen shows as a known return address (display only). Others get a warning. A browser extension needs its exact `https://<id>.chromiumapp.org`.',
  },
  WEB_SIGNIN_PATH: {
    g: 'mcp',
    es: 'Ruta de la web a la que la pantalla de consentimiento envía a quien no ha entrado (`/entrar` por defecto).',
    en: 'Web path the consent screen sends signed-out people to (`/entrar` by default).',
  },
  SECRETS_KEY: {
    g: 'mcp',
    es: 'Cifra las claves de proveedores guardadas por espacio. Aleatoria (`openssl rand -base64 32`). Perderla hace ilegibles esas claves: cópiala aparte, junto con las copias de la base de datos.',
    en: 'Encrypts the provider keys stored per workspace. Random (`openssl rand -base64 32`). Losing it makes those keys unreadable: back it up apart, together with the database backups.',
  },
  // ---- integrations
  WEATHER_NETWORK_ENABLED: {
    g: 'integrations',
    es: '`false` por defecto: ninguna petición llega al proveedor del tiempo y la aplicación responde `offline`.',
    en: '`false` by default: no request reaches the weather provider and the app answers `offline`.',
  },
  WEATHER_PROVIDER: {
    g: 'integrations',
    es: '`metno` (MET Norway, por defecto) u `openmeteo`. Sin definir: MET Norway, u Open-Meteo si `WEATHER_BASE_URL` o `WEATHER_API_KEY` están definidos.',
    en: '`metno` (MET Norway, default) or `openmeteo`. Unset: MET Norway, or Open-Meteo when `WEATHER_BASE_URL` or `WEATHER_API_KEY` is set.',
  },
  WEATHER_USER_AGENT: {
    g: 'integrations',
    es: 'Cómo se identifica la instancia ante el proveedor. MET Norway lo exige: nombre y un contacto que no sea una dirección privada (una web o un repositorio). Un agente genérico recibe 403.',
    en: 'How the instance names itself to the provider. MET Norway requires it: a name and a contact that is not a private address (a site or a repository). A generic agent gets 403.',
  },
  WEATHER_BASE_URL: {
    g: 'integrations',
    es: 'Opcional: host del proveedor. Un plan comercial de Open-Meteo usa su host de cliente. El gratuito es solo no comercial.',
    en: 'Optional: the provider’s host. A commercial Open-Meteo plan uses its customer host. The free one is non-commercial only.',
  },
  WEATHER_API_KEY: {
    g: 'integrations',
    es: 'Opcional: clave comercial de Open-Meteo. Nunca se envía a MET Norway.',
    en: 'Optional: Open-Meteo’s commercial key. Never sent to MET Norway.',
  },
  TIDES_NETWORK_ENABLED: {
    g: 'integrations',
    es: '`false` por defecto: sin red, las mareas dicen «compruébalo». Con ella, se consultan las predicciones oficiales del IHM para puertos españoles.',
    en: '`false` by default: with no network, tides say "check it". When on, the official IHM predictions for Spanish ports are queried.',
  },
  TIDES_BASE_URL: {
    g: 'integrations',
    es: 'Servicio de predicción de mareas. Por defecto el del IHM.',
    en: 'Tide prediction service. Defaults to the IHM one.',
  },
  TIDES_USER_AGENT: {
    g: 'integrations',
    es: 'User-Agent de esas peticiones; una instancia pública debería poner un contacto.',
    en: 'User-Agent of those requests; a public instance should put a contact in it.',
  },
  REFERENCES_NETWORK_ENABLED: {
    g: 'integrations',
    es: '`false` por defecto: la búsqueda de referencias visuales responde `offline` para Wikimedia, Pexels y Unsplash (la biblioteca del propio espacio siempre busca). Pexels y Unsplash además necesitan la clave del espacio. Compose no la pasa: requiere un override.',
    en: '`false` by default: the visual reference search answers `offline` for Wikimedia, Pexels and Unsplash (the workspace’s own library always searches). Pexels and Unsplash also need the workspace key. Compose does not pass it: it needs an override.',
  },
  REFERENCES_USER_AGENT: {
    g: 'integrations',
    es: 'User-Agent de esas peticiones. Wikimedia pide un contacto: una instancia pública debería poner el suyo. Compose no la pasa.',
    en: 'User-Agent of those requests. Wikimedia asks for a contact: a public instance should set its own. Compose does not pass it.',
  },
  GEAR_PHOTO_NETWORK_ENABLED: {
    g: 'integrations',
    es: '`false` por defecto: se rechaza un enlace pegado a la foto de un equipo. Encendida, el worker la descarga (solo http/https y direcciones públicas) y la conserva si decodifica como PNG, JPEG o WebP.',
    en: '`false` by default: a pasted link to a gear photo is refused. On, the worker downloads it (http/https, public addresses only) and keeps it only if it decodes as PNG, JPEG or WebP.',
  },
  DRONES_NETWORK_ENABLED: {
    g: 'integrations',
    es: '`false` por defecto: ninguna clave de Aerset sale de la instancia aunque la integración esté encendida en un espacio. Encendida, la ficha de dron consulta a Aerset desde el servidor con las coordenadas del sitio y una fecha, y nada más.',
    en: '`false` by default: no workspace’s Aerset key leaves the instance even with the integration switched on. On, the drone briefing queries Aerset from the server with the location’s coordinates and a date, nothing else.',
  },
  AERSET_BASE_URL: {
    g: 'integrations',
    es: 'Host de la API de Aerset. Es configuración de la instancia a propósito, nunca de un espacio: así una clave no puede viajar a un servidor elegido por quien la escribe.',
    en: 'Host of Aerset’s API. Instance config on purpose, never per workspace: a key cannot travel to a server chosen by whoever types it.',
  },
  AERSET_BRIEF_URL: {
    g: 'integrations',
    es: 'Sin definir (por defecto): la instancia no recibe briefs de Aerset y `/nuevo/brief` da 404. Definida, la web canjea desde el servidor el código opaco que envía Aerset y crea el proyecto solo tras confirmarlo.',
    en: 'Unset (default): the instance takes no brief from Aerset and `/nuevo/brief` is a 404. Set, the web app redeems from the server the opaque code Aerset sends and creates the project only after confirmation.',
  },
  // ---- live
  LIVE_ENABLED: {
    g: 'live',
    es: '`true` por defecto. `false` apaga el WebSocket y las páginas solo se refrescan al recargar.',
    en: '`true` by default. `false` turns the socket off and pages only refresh on reload.',
  },
  LIVE_ORIGINS: {
    g: 'live',
    es: 'Orígenes extra, separados por comas, que pueden abrir el socket. `WEB_ORIGIN` siempre puede.',
    en: 'Extra origins, comma separated, allowed to open the socket. `WEB_ORIGIN` always is.',
  },
  LIVE_HEARTBEAT_S: {
    g: 'live',
    es: 'Cada cuántos segundos el servidor envía un ping JSON (25 por defecto), por debajo del tiempo de inactividad habitual de los balanceadores.',
    en: 'Seconds between server JSON pings (25 by default), below the idle timeout common in load balancers.',
  },
  LIVE_IDLE_TIMEOUT_S: {
    g: 'live',
    es: 'Un socket que no envía nada durante este tiempo se cierra por muerto (70 por defecto).',
    en: 'A socket that sent nothing for this long is closed as dead (70 by default).',
  },
  LIVE_MAX_MESSAGE_BYTES: {
    g: 'live',
    es: 'Un mensaje de cliente mayor cierra el socket (8192 por defecto).',
    en: 'A bigger client message closes the socket (8192 by default).',
  },
  LIVE_SESSION_RECHECK_S: {
    g: 'live',
    es: 'Cada cuánto un socket abierto vuelve a leer su sesión (60 por defecto): cerrar sesión o perder acceso lo cierra.',
    en: 'How often an open socket re-reads its session (60 by default): signing out or losing access closes it.',
  },
  LIVE_MAX_SOCKETS_PER_USER: {
    g: 'live',
    es: 'Sockets que una persona puede tener abiertos en un proceso de la API (16 por defecto).',
    en: 'Sockets one person may hold open in one API process (16 by default).',
  },
  LIVE_MAX_MESSAGES_PER_S: {
    g: 'live',
    es: 'Mensajes entrantes por segundo que un par puede mantener (50 por defecto); más allá, se cierra el socket.',
    en: 'Inbound messages per second a peer may sustain (50 by default); beyond it the socket is closed.',
  },
  LIVE_MESSAGE_BURST: {
    g: 'live',
    es: 'Mensajes que un par puede enviar de golpe antes de que rija el límite anterior (100 por defecto).',
    en: 'How many messages a peer may send at once before the rate above applies (100 by default).',
  },
  LIVE_PRESENCE_FANOUT: {
    g: 'live',
    es: '`true` por defecto: comparte los cursores entre réplicas de la API mediante `NOTIFY`. Con `false`, solo se ven los de la misma réplica.',
    en: '`true` by default: shares cursors between API replicas through `NOTIFY`. With `false`, only those on the same replica see each other.',
  },
  LIVE_AGENT_TTL_S: {
    g: 'live',
    es: 'Segundos que un agente sigue en la sala tras su última señal (120 por defecto).',
    en: 'Seconds an agent stays in the room after its last beacon (120 by default).',
  },
  // ---- worker
  ISOLATE_RENDERS: {
    g: 'worker',
    es: '`true` por defecto: las renditions de imagen y el PDF del dossier corren en un proceso hijo efímero, para que la memoria vuelva al sistema. `false` los ejecuta en el propio worker (portátiles, depuración).',
    en: '`true` by default: image renditions and the dossier PDF run in a short-lived child process so memory returns to the system. `false` runs them in the worker itself (laptops, debugging).',
  },
  ISOLATED_JOB_TIMEOUT_S: {
    g: 'worker',
    es: '600 por defecto. Un hijo que tarda más se mata y el trabajo se reintenta. Debe ser menor que `STALE_AFTER_S`.',
    en: '600 by default. A child that runs longer is killed and the job retried. Must be below `STALE_AFTER_S`.',
  },
  VIPS_CONCURRENCY: {
    g: 'worker',
    es: 'Hilos de libvips por operación (de 1 a 16, 2 por defecto). Más hilos son más rápidos y usan más memoria.',
    en: 'libvips threads per operation (1 to 16, 2 by default). More threads are faster and use more memory.',
  },
  POLL_INTERVAL_S: {
    g: 'worker',
    es: 'Cada cuántos segundos el worker mira la cola cuando no le avisa `LISTEN/NOTIFY` (5 por defecto).',
    en: 'Seconds between queue polls when `LISTEN/NOTIFY` does not wake the worker (5 by default).',
  },
  STALE_AFTER_S: {
    g: 'worker',
    es: 'Un trabajo en marcha más viejo que esto se reclama de nuevo (900 por defecto).',
    en: 'A running job older than this is claimed again (900 by default).',
  },
  LOG_JSON: {
    g: 'worker',
    es: '`true` por defecto: registros del worker en JSON.',
    en: '`true` by default: worker logs as JSON.',
  },
  FFMPEG: {
    g: 'worker',
    es: 'Ruta del binario `ffmpeg`. La imagen del worker ya lo incluye.',
    en: 'Path of the `ffmpeg` binary. The worker image already ships it.',
  },
  FFPROBE: {
    g: 'worker',
    es: 'Ruta del binario `ffprobe`. Por defecto, junto a `ffmpeg`.',
    en: 'Path of the `ffprobe` binary. Defaults to the one next to `ffmpeg`.',
  },
  SSIMULACRA2: {
    g: 'worker',
    es: 'Ruta de la herramienta `ssimulacra2` que mide la calidad de las renditions. La imagen ya la incluye.',
    en: 'Path of the `ssimulacra2` tool that measures rendition quality. The image already ships it.',
  },
  // ---- web
  API_URL: {
    g: 'web',
    es: 'Dirección interna de la API que usa el servidor web. Compose la fija en `http://api:8000`.',
    en: 'Internal API address the web server uses. Compose fixes it to `http://api:8000`.',
  },
  PUBLIC_MCP_URL: {
    g: 'web',
    es: 'URL pública del MCP que la web muestra a quien conecta Claude. Compose la rellena con `<PUBLIC_URL>/mcp`.',
    en: 'Public MCP URL the web app shows to people connecting Claude. Compose fills it as `<PUBLIC_URL>/mcp`.',
  },
  PUBLIC_SITE_URL: {
    g: 'web',
    es: 'Origen del sitio en desarrollo y en la construcción de la web. En producción manda `BETTER_AUTH_URL`.',
    en: 'Site origin in development and at web build time. In production `BETTER_AUTH_URL` wins.',
  },
  INSTANCE_NAME: {
    g: 'web',
    es: 'Nombre opcional de la instancia, que se muestra en la pantalla de entrar.',
    en: 'Optional instance name, shown on the sign-in screen.',
  },
  LEGAL_DIR: {
    g: 'web',
    es: 'Ruta absoluta, vista desde el contenedor `web`, de una carpeta con tus textos legales (`<doc>.<es|en>.md`). Se sirven en `/legal/<doc>`. Vacío = ninguno; la base no trae ningún texto. Se monta con un override de Compose.',
    en: 'Absolute path, as seen by the `web` container, of a folder with your legal texts (`<doc>.<es|en>.md`). Served at `/legal/<doc>`. Empty = none; the base ships no text. Mounted with a Compose override.',
  },
  CONTACT_EMAIL: {
    g: 'web',
    es: 'Dirección a la que escribe la gente sobre su cuenta (borrado, ayuda pública y soporte). Sin definir = no se muestra ninguna. Compose no la pasa.',
    en: 'Address people write to about their account (deletion, public help and support). Unset = none is shown. Compose does not pass it.',
  },
  SUPPORT_DESK: {
    g: 'web',
    es: '`true` en una edición con mesa de soporte (Cloud). Sin definir, la ayuda muestra `CONTACT_EMAIL`.',
    en: '`true` on an edition with a support desk (Cloud). Unset, the help shows `CONTACT_EMAIL`.',
  },
  LANDING_HOST: {
    g: 'web',
    es: 'Host opcional (sin esquema) que sirve la landing pública en lugar del estudio. Debe ser distinto del host de `BETTER_AUTH_URL`. Vacío = sin landing. Compose no la pasa.',
    en: 'Optional hostname (no scheme) that serves the public landing instead of the studio. Must differ from the host of `BETTER_AUTH_URL`. Empty = no landing. Compose does not pass it.',
  },
  CLOUD_URL: {
    g: 'web',
    es: 'Solo con `LANDING_HOST`: URL de un servicio de planes (edición Cloud). Vacío = la landing no muestra precios ni lista de espera.',
    en: 'Only with `LANDING_HOST`: URL of a plans service (Cloud edition). Empty = the landing shows no prices and no waitlist.',
  },
  BLOG_SANITY_PROJECT_ID: {
    g: 'web',
    es: 'Solo con `LANDING_HOST`: id de un proyecto Sanity con dataset público que contiene el blog. Vacío o mal formado = sin blog.',
    en: 'Only with `LANDING_HOST`: id of a Sanity project with a public dataset that holds the blog. Empty or malformed = no blog.',
  },
  BLOG_SANITY_DATASET: {
    g: 'web',
    es: 'Dataset de ese proyecto (`production` por defecto).',
    en: 'Dataset of that project (`production` by default).',
  },
  LANDING_AUDIO_URL: {
    g: 'web',
    es: 'Base desde la que el navegador pide el sonido de la landing. Vacío = sin control de sonido. No se pide nada hasta que el visitante lo enciende.',
    en: 'Base the browser fetches the landing’s sound from. Empty = no sound control. Nothing is requested until a visitor turns the sound on.',
  },
  LANDING_AUDIO_VOICE: {
    g: 'web',
    es: '`false` mientras la mezcla servida no tenga voz: la landing no dibuja pista de voz. `true` por defecto.',
    en: '`false` while the served mix has no voice yet: the landing then draws no voice track. `true` by default.',
  },
  // ---- runner
  LIGHTWAKE_API_URL: {
    g: 'runner',
    es: 'URL de tu instancia para el runner (también `--api-url`).',
    en: 'URL of your instance for the runner (also `--api-url`).',
  },
  LIGHTWAKE_TOKEN: {
    g: 'runner',
    es: 'Token del MCP de la persona (Cuenta, tokens del MCP) con el que el runner se identifica.',
    en: 'The person’s MCP token (Account, MCP tokens) the runner identifies itself with.',
  },
  LOCAL_RUNNER_TOKEN: {
    g: 'runner',
    es: 'Alternativa específica a `LIGHTWAKE_TOKEN` para el runner.',
    en: 'Runner-specific alternative to `LIGHTWAKE_TOKEN`.',
  },
  LIGHTWAKE_RESOLVE_TEMPLATE: {
    g: 'runner',
    es: 'Plantilla de proyecto de DaVinci Resolve para el animatic (también `--template`).',
    en: 'DaVinci Resolve project template for the animatic (also `--template`).',
  },
  RESOLVE_SCRIPT_API: {
    g: 'runner',
    es: 'Carpeta de scripting de DaVinci Resolve en tu Mac (contiene `Modules`). Por defecto se prueban las rutas de instalación habituales.',
    en: 'Path of DaVinci Resolve’s scripting API on your Mac.',
  },
  RESOLVE_LUT_DIR: {
    g: 'runner',
    es: 'Carpeta de LUT de DaVinci Resolve para el conformado.',
    en: 'DaVinci Resolve LUT folder for the conform.',
  },
  XDG_CONFIG_HOME: {
    g: 'runner',
    es: 'Variable estándar de XDG: fuera de macOS, dónde guarda el runner su configuración (en macOS usa `Application Support`).',
    en: 'Standard XDG variable: outside macOS, where the runner keeps its configuration (macOS uses `Application Support`).',
  },
  // ---- dev
  CI: {
    g: 'dev',
    es: 'La pone GitHub Actions. Con ella, una base de pruebas inalcanzable es un fallo, no una omisión.',
    en: 'Set by GitHub Actions. With it, an unreachable test database is a failure, not a skip.',
  },
  TEST_DB_HOST: {
    g: 'dev',
    es: 'Host y puerto de PostgreSQL para los tests (`localhost:5440` por defecto).',
    en: 'PostgreSQL host and port for the tests (`localhost:5440` by default).',
  },
  TEST_DB_SUFFIX: {
    g: 'dev',
    es: 'Sufijo de las bases de test de este checkout; sin él se deriva de la ruta del repositorio.',
    en: 'Suffix of this checkout’s test databases; without it, derived from the repository path.',
  },
  TEST_DATABASE_URL: {
    g: 'dev',
    es: 'Sustituye la URL de la base de test del rol de aplicación.',
    en: 'Overrides the app-role test database URL.',
  },
  TEST_OWNER_DATABASE_URL: {
    g: 'dev',
    es: 'Sustituye la URL de la base de test del rol propietario.',
    en: 'Overrides the owner-role test database URL.',
  },
  SMOKE_HTTP_PORT: {
    g: 'dev',
    es: 'Puerto de Caddy en la prueba de humo `scripts/smoke_deploy.sh` (18080 por defecto).',
    en: 'Caddy port for the `scripts/smoke_deploy.sh` smoke test (18080 by default).',
  },
  SMOKE_MAIL_PORT: {
    g: 'dev',
    es: 'Puerto de Mailpit en la prueba de humo (18025 por defecto).',
    en: 'Mailpit port for the smoke test (18025 by default).',
  },
};
