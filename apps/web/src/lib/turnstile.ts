// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * Cloudflare Turnstile, server side. OPTIONAL: it is on only when the operator sets both
 * TURNSTILE_SITE_KEY and TURNSTILE_SECRET_KEY; without them nothing here runs, no widget is drawn
 * and the instance never talks to Cloudflare.
 *
 * It guards the sign-in link form (the only public form of this repo that the server acts on: it
 * sends mail). The waitlist of the landing is forwarded with its token to the plans service, which
 * holds the list and verifies it there (a token can be verified only once).
 */
import type { BetterAuthPlugin } from 'better-auth';
import { APIError, createAuthMiddleware } from 'better-auth/api';
import { env } from './config.ts';

export const TURNSTILE_VERIFY_URL = 'https://challenges.cloudflare.com/turnstile/v0/siteverify';
/** The longest token Cloudflare mints. */
export const MAX_TOKEN = 2048;
const TIMEOUT_MS = 3000;

/** `failed`: missing or refused token. `unavailable`: Cloudflare could not answer (or our secret is
 * wrong), so nobody can be told apart; the caller refuses too (fail closed). */
export type TurnstileVerdict = 'passed' | 'failed' | 'unavailable';

export interface TurnstileConfig {
  siteKey: string;
  secretKey: string;
}

let warnedHalf = false;

/** Both keys, or null (off). One key alone is a mistake, said once in the log. */
export function turnstileConfig(
  read: (name: string) => string | undefined = env,
): TurnstileConfig | null {
  const siteKey = read('TURNSTILE_SITE_KEY')?.trim();
  const secretKey = read('TURNSTILE_SECRET_KEY')?.trim();
  if (siteKey && secretKey) return { siteKey, secretKey };
  if ((siteKey || secretKey) && !warnedHalf) {
    warnedHalf = true;
    console.warn('turnstile: off, TURNSTILE_SITE_KEY and TURNSTILE_SECRET_KEY must both be set');
  }
  return null;
}

/** Asks Cloudflare about one token. `ip` is the visitor's (`CF-Connecting-IP`), when known. */
export async function verifyTurnstile(
  secretKey: string,
  token: string | null | undefined,
  ip: string | null | undefined,
  fetchFn: typeof fetch = fetch,
): Promise<TurnstileVerdict> {
  if (!token || token.length > MAX_TOKEN) return 'failed';
  const body = new URLSearchParams({ secret: secretKey, response: token });
  if (ip) body.set('remoteip', ip);
  try {
    const response = await fetchFn(TURNSTILE_VERIFY_URL, {
      method: 'POST',
      body,
      signal: AbortSignal.timeout(TIMEOUT_MS),
    });
    if (!response.ok) {
      console.warn(`turnstile: siteverify answered ${response.status}`);
      return 'unavailable';
    }
    const result = (await response.json()) as { success?: unknown; 'error-codes'?: unknown };
    if (result.success === true) return 'passed';
    const codes = Array.isArray(result['error-codes']) ? result['error-codes'].map(String) : [];
    // Our fault or theirs, not the visitor's.
    if (codes.some((c) => c === 'internal-error' || c.endsWith('-input-secret'))) {
      console.warn(`turnstile: siteverify refused: ${codes.join(',')}`);
      return 'unavailable';
    }
    return 'failed';
  } catch (error) {
    console.warn(`turnstile: ${error instanceof Error ? error.name : 'unreachable'}`);
    return 'unavailable';
  }
}

/** Better Auth plugin: a sign-in link is only mailed for a request that passed the challenge. The
 * token travels in `x-captcha-response`. */
export function turnstileGate(secretKey: string, fetchFn: typeof fetch = fetch) {
  return {
    id: 'turnstile-gate',
    hooks: {
      before: [
        {
          matcher: (ctx: { path?: string }) => ctx.path === '/sign-in/magic-link',
          handler: createAuthMiddleware(async (ctx) => {
            const verdict = await verifyTurnstile(
              secretKey,
              ctx.headers?.get('x-captcha-response'),
              ctx.headers?.get('cf-connecting-ip'),
              fetchFn,
            );
            if (verdict === 'passed') return;
            if (verdict === 'failed')
              throw new APIError('FORBIDDEN', {
                code: 'CAPTCHA_FAILED',
                message: 'The human check failed',
              });
            throw new APIError('SERVICE_UNAVAILABLE', {
              code: 'CAPTCHA_UNAVAILABLE',
              message: 'The human check is not available',
            });
          }),
        },
      ],
    },
  } satisfies BetterAuthPlugin;
}
