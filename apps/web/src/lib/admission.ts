// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * Who may get a login at all, asked BEFORE Better Auth writes a `user` row (and before a magic link
 * is mailed). The rules (owner of an empty instance, allowed domain, pending invitation) live in
 * the API (`may_create_user`), which reads them as the owner role: this app connects as
 * `lightwake_app` and RLS hides invitations and workspace settings from it.
 *
 * The API route is `/internal/auth/admission`, never forwarded by the public routes. Fails closed:
 * an unreachable or slow API means no new login (existing users sign in without asking).
 */
import { apiUrl } from './config.ts';

type Fetch = typeof fetch;

export async function mayCreateUser(
  email: string,
  fetchImpl: Fetch = fetch,
  base: string = apiUrl(),
): Promise<boolean> {
  try {
    const res = await fetchImpl(`${base}/internal/auth/admission`, {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ email }),
      signal: AbortSignal.timeout(5000),
    });
    if (!res.ok) return false;
    const body = (await res.json()) as { allowed?: unknown };
    return body.allowed === true;
  } catch {
    return false;
  }
}

/**
 * Better Auth `databaseHooks`: before a `user` row is written, ask whether the email may get a login.
 * Returning false aborts the insert, so the sign-in fails as "not allowed" and leaves no row.
 */
export function admissionHooks(
  fetchImpl: Fetch = fetch,
  base?: string,
  onDenied?: (ctx: unknown) => Promise<void> | void,
) {
  return {
    user: {
      create: {
        before: async <U extends { email: string }>(user: U, ctx?: unknown) => {
          if (await mayCreateUser(user.email, fetchImpl, base ?? apiUrl())) return { data: user };
          await onDenied?.(ctx ?? null); // the audit trail: never throws, never holds the answer
          return false as const;
        },
      },
    },
  };
}

/**
 * Comma-separated CIDRs of the proxies in front of this app (`TRUSTED_PROXIES`); empty = the private
 * ranges (load balancer, gateway pods, Caddy). Better Auth walks `X-Forwarded-For` from the right
 * past these to the client's address, so a forged header cannot choose its own rate-limit bucket.
 */
export const DEFAULT_TRUSTED_PROXIES = [
  '10.0.0.0/8',
  '172.16.0.0/12',
  '192.168.0.0/16',
  '100.64.0.0/10',
  '127.0.0.0/8',
  '169.254.0.0/16',
  '::1/128',
  'fc00::/7',
  'fe80::/10',
];

export function trustedProxies(raw: string | undefined): string[] {
  const items = (raw ?? '')
    .split(',')
    .map((s) => s.trim())
    .filter(Boolean);
  return items.length ? items : DEFAULT_TRUSTED_PROXIES;
}

/**
 * Better Auth rate limits (per process, in memory; Better Auth only turns them on by itself in
 * production, so they are on explicitly). Paths are relative to /api/auth. Sign-in starts and
 * provider callbacks are the expensive, abusable calls; the session read is polled by every page.
 */
export const AUTH_RATE_LIMIT = {
  enabled: true,
  window: 60,
  max: 100,
  customRules: {
    '/sign-in/*': { window: 60, max: 10 },
    '/callback/*': { window: 60, max: 20 },
    '/oauth2/callback/*': { window: 60, max: 20 },
    '/one-tap/*': { window: 60, max: 10 },
    '/magic-link/*': { window: 60, max: 10 },
    '/get-session': false as const,
  },
};
