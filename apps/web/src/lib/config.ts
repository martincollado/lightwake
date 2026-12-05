// SPDX-License-Identifier: AGPL-3.0-or-later
// Server-side configuration read at runtime (never inlined at build time).

type MaybeEnv = Record<string, string | undefined>;

export function env(name: string): string | undefined {
  const fromProcess = typeof process !== 'undefined' ? process.env[name] : undefined;
  if (fromProcess !== undefined && fromProcess !== '') return fromProcess;
  const meta = (import.meta as unknown as { env?: MaybeEnv }).env;
  const fromMeta = meta?.[name];
  return fromMeta === '' ? undefined : fromMeta;
}

export const apiUrl = (): string => (env('API_URL') ?? 'http://127.0.0.1:8100').replace(/\/+$/, '');

/** `DEV_AUTH_BYPASS=true` treats every request as signed in. Local development only. */
export const devBypass = (): boolean => env('DEV_AUTH_BYPASS') === 'true';

export const authBaseUrl = (): string =>
  env('BETTER_AUTH_URL') ?? env('PUBLIC_SITE_URL') ?? 'http://localhost:4321';

/**
 * Host that serves the public landing instead of the studio (ADR-050), e.g. `lightwake.example.com`
 * while the studio lives at `BETTER_AUTH_URL`. Empty (the default): there is no landing.
 */
export const landingHost = (): string | null => env('LANDING_HOST') ?? null;

/**
 * Where the server reaches the plans service (Cloud edition), e.g. `http://cloud:8000`. Unset: the
 * instance has none, and the landing shows no prices and no waitlist.
 */
export const cloudUrl = (): string | null => env('CLOUD_URL')?.trim().replace(/\/+$/, '') || null;

/**
 * The blog of the landing host: a PUBLIC Sanity dataset read with no credential (the operator's
 * console writes it; this web only reads). `BLOG_SANITY_PROJECT_ID` unset, or malformed: the
 * instance has no blog and `/blog` is a 404. A self-hosted instance carries none by default.
 */
export const blogSanity = (): { projectId: string; dataset: string } | null => {
  const projectId = env('BLOG_SANITY_PROJECT_ID')?.trim() ?? '';
  const dataset = env('BLOG_SANITY_DATASET')?.trim() || 'production';
  if (!/^[a-z0-9]{4,16}$/.test(projectId) || !/^[a-z0-9][a-z0-9_-]{0,63}$/.test(dataset))
    return null;
  return { projectId, dataset };
};

/**
 * Public origin of the landing, for its canonical address and share image. Behind a proxy the
 * request does not carry it, so it is the landing host with the scheme of the studio.
 */
export const landingOrigin = (): string | null => {
  const host = landingHost();
  if (!host) return null;
  try {
    return `${new URL(authBaseUrl()).protocol}//${host}`;
  } catch {
    return `https://${host}`;
  }
};

/**
 * Where the browser fetches the landing's sound from (a finished mix per language, kept outside
 * the repository), e.g. `https://media.example.com/landing`, or a path on the landing's own host.
 * Unset: the landing has no sound.
 */
export const landingAudioUrl = (): string | null => env('LANDING_AUDIO_URL') ?? null;

/** `LANDING_AUDIO_VOICE=false`: the mix served has no voice yet, so the landing draws no voice track. */
export const landingAudioVoice = (): boolean => env('LANDING_AUDIO_VOICE') !== 'false';

/** Public address of the source code, linked from the landing. */
export const SOURCE_URL = 'https://github.com/martincollado/lightwake';

/** Lightwake Clipper en la Chrome Web Store (publicada el 2026-12-04). Por id, no por el slug del título. */
export const CLIPPER_URL =
  'https://chromewebstore.google.com/detail/nimiejpdhffjkpobdhhlehlpdmpmamdc';

/** Public URL of the MCP server, shown in the "connect Claude Code" snippet. */
export const mcpUrl = (): string =>
  (env('PUBLIC_MCP_URL') ?? 'http://localhost:8101/mcp').replace(/\/+$/, '');

export const instanceName = (): string | null => env('INSTANCE_NAME') ?? null;

/** Where people write to the operator (e.g. to ask for their account to be deleted); none by default. */
export const contactEmail = (): string | null => env('CONTACT_EMAIL') ?? null;

/**
 * This instance's studio has a support desk (the Cloud edition). Only the PUBLIC help reads it, to
 * offer «Escribir a soporte» to someone who is not signed in yet; a signed-in page asks the API
 * (`GET /v1/support`), which is the source of truth. Off by default: Community has no desk.
 */
export const supportDesk = (): boolean => env('SUPPORT_DESK') === 'true';
