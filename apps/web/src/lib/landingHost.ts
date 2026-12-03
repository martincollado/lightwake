// SPDX-License-Identifier: AGPL-3.0-or-later
// Landing host (ADR-050): when `LANDING_HOST` names the host of a request, the web serves only the
// public landing there and sends everything else to the studio. Unset, nothing changes.

/** Paths the landing host serves itself. Everything else belongs to the studio. */
const LANDING_PREFIXES = [
  '/lista-de-espera',
  '/legal',
  '/ayuda',
  '/api/prefs',
  '/healthz',
  '/_astro',
  '/landing',
  // The example shot the scene shows inside its frame.
  '/ejemplo/1.1.jpg',
  '/favicon',
  '/favicon.ico',
  '/favicon.svg',
  '/apple-touch-icon.png',
  '/manifest.webmanifest',
  '/icons',
  '/robots.txt',
  // The blog (Sanity, read-only), its feed and the sitemap of the public pages.
  '/blog',
  '/sitemap.xml',
];

/** Old public links that never existed in the studio (the mobile app's privacy link). */
const LANDING_ALIASES: Record<string, string> = { '/privacidad': '/legal/privacidad' };

export type LandingDecision =
  /** Not the landing host: the studio handles the request as always. */
  | { kind: 'studio' }
  /** The landing host serves this path. */
  | { kind: 'landing' }
  /** The landing host sends this request elsewhere. */
  | { kind: 'redirect'; status: 301 | 308; location: string };

/** `Host` header to a bare lower-case hostname: no port, no trailing dot. */
export function hostname(host: string | null | undefined): string {
  const value = (host ?? '').trim().toLowerCase();
  if (value.startsWith('[')) return value.slice(0, value.indexOf(']') + 1);
  return value.replace(/:\d+$/, '').replace(/\.$/, '');
}

const servedByLanding = (path: string): boolean =>
  path === '/' || LANDING_PREFIXES.some((p) => path === p || path.startsWith(`${p}/`));

/**
 * What the landing host does with a request. `studioOrigin` is the studio's public origin
 * (`BETTER_AUTH_URL`). A studio origin on the landing host itself would loop, so that
 * misconfiguration turns the landing off.
 */
export function landingDecision(input: {
  host: string | null | undefined;
  landingHost: string | null | undefined;
  studioOrigin: string;
  method: string;
  path: string;
  search: string;
}): LandingDecision {
  const landing = hostname(input.landingHost);
  if (!landing || hostname(input.host) !== landing) return { kind: 'studio' };
  let studio: URL;
  try {
    studio = new URL(input.studioOrigin);
  } catch {
    return { kind: 'studio' };
  }
  if (hostname(studio.host) === landing) return { kind: 'studio' };

  if (servedByLanding(input.path)) return { kind: 'landing' };
  const alias = LANDING_ALIASES[input.path.replace(/\/+$/, '')];
  if (alias) return { kind: 'redirect', status: 301, location: alias };
  // A safe method may change on redirect; anything else (the MCP, OAuth, the API) keeps its
  // method and body with a 308.
  const method = input.method.toUpperCase();
  const status = method === 'GET' || method === 'HEAD' ? 301 : 308;
  return { kind: 'redirect', status, location: `${studio.origin}${input.path}${input.search}` };
}

/**
 * The domain the landing and the studio share, for a cookie both can read: the landing host without
 * its `www.` when the studio lives under it (`lightwake.app` and `studio.lightwake.app`). Null when
 * there is no landing host or the two are unrelated: the cookie then stays on its own host.
 */
export function sharedDomain(
  landingHost: string | null | undefined,
  studioOrigin: string,
): string | null {
  const landing = hostname(landingHost).replace(/^www\./, '');
  if (!landing.includes('.') || /^[\d.]+$/.test(landing) || landing.startsWith('[')) return null;
  let studio: string;
  try {
    studio = new URL(studioOrigin).hostname.toLowerCase();
  } catch {
    return null;
  }
  return studio.endsWith(`.${landing}`) ? landing : null;
}
