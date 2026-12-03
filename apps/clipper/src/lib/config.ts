// SPDX-License-Identifier: AGPL-3.0-or-later

/** The hosted instance: the studio origin, which is also the OAuth issuer. `lightwake.app` is the
 * public landing (ADR-050) and only redirects, and a redirected discovery document fails the issuer
 * check. Self-hosters type their own origin on the sign-in screen. */
export const DEFAULT_INSTANCE = 'https://studio.lightwake.app';

/** The capture-only scope of ADR-044: it implies nothing and nothing implies it. */
export const SCOPE = 'lightwake:capture';

export const CLIENT_NAME = 'Lightwake clipper';

/** Through the public origin the reverse proxy strips `/api` (deploy/Caddyfile). */
export const API_PREFIX = '/api';

/** ADR-044 section 3: limits the server enforces, checked here first. */
export const LIMITS = {
  title: 300,
  selection: 5000,
  note: 5000,
  url: 2000,
  imageBytes: 25 * 1024 * 1024,
} as const;

/** The server decides the type by the first bytes, and accepts only these (plus HEIC, which a
 * browser never produces). Anything else is turned into PNG before upload. */
export const UPLOAD_MIMES = ['image/jpeg', 'image/png', 'image/webp'] as const;

/** A sign-in that is not finished in this long is dropped. */
export const AUTH_FLOW_TTL_MS = 10 * 60 * 1000;

/** Renew the access token this long before it expires. */
export const REFRESH_MARGIN_MS = 30 * 1000;
