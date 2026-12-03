// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * Store-review sign-in (ADR-051). App stores send a person who cannot receive a magic link and
 * has no Google account the instance knows. With `REVIEW_LOGIN_EMAIL`, `REVIEW_LOGIN_CODE_SHA256`
 * and `REVIEW_LOGIN_EXPIRES` set, that ONE account may sign in by typing its email and a code on
 * the normal sign-in page. Unset (the default) the endpoints do not exist.
 *
 * - It never creates a user: the account must already exist (scripts/review_login.sh create).
 * - Only the SHA-256 of the code is configured; the code itself is minted by the operator's script
 *   into a private file and never stored by the instance.
 * - It stops working at `REVIEW_LOGIN_EXPIRES` (and when the variables are removed). Its sessions
 *   last one day and are never refreshed; `review_login.sh mint` and `revoke` end them (and the
 *   account's OAuth grants) at once.
 * - The account cannot invite anybody (lightwake_domain.services.workspaces.invite).
 * - Rate limited (5 per minute per address) and every attempt is logged (never the code).
 * - The email must be under a reserved test domain (.test, .invalid, .example), so mail to it can
 *   never reach anyone and it can never be a real person's login.
 * - Whether the account is alone in its workspace is checked when the code is minted (the web app's
 *   database role cannot see other workspaces' members); the API still decides membership and roles
 *   on every request, as for any session.
 */
import { createHash, timingSafeEqual } from 'node:crypto';
import type { BetterAuthPlugin } from 'better-auth';
import { APIError, createAuthEndpoint } from 'better-auth/api';
import { setSessionCookie } from 'better-auth/cookies';
import { env } from './config.ts';

export const REVIEW_SUFFIXES = ['.test', '.invalid', '.example'] as const;

export interface ReviewLoginConfig {
  email: string;
  codeSha256: string;
  expires: Date;
}

type Read = (name: string) => string | undefined;

/** The configuration, or null when the store-review sign-in is off or misconfigured. */
export function reviewLoginConfig(read: Read = env): ReviewLoginConfig | null {
  const email = read('REVIEW_LOGIN_EMAIL')?.trim().toLowerCase();
  const codeSha256 = read('REVIEW_LOGIN_CODE_SHA256')?.trim().toLowerCase();
  const expiresRaw = read('REVIEW_LOGIN_EXPIRES')?.trim();
  if (!email && !codeSha256 && !expiresRaw) return null;
  const expires = expiresRaw ? new Date(expiresRaw) : null;
  const problems: string[] = [];
  if (!email || !isReservedTestEmail(email))
    problems.push('REVIEW_LOGIN_EMAIL must be an address under .test, .invalid or .example');
  if (!codeSha256 || !/^[0-9a-f]{64}$/.test(codeSha256))
    problems.push('REVIEW_LOGIN_CODE_SHA256 must be 64 hex characters');
  if (!expires || Number.isNaN(expires.getTime()))
    problems.push('REVIEW_LOGIN_EXPIRES must be an ISO date');
  if (problems.length) {
    console.warn(`review-login: off (${problems.join('; ')})`);
    return null;
  }
  return { email: email as string, codeSha256: codeSha256 as string, expires: expires as Date };
}

/** Under a reserved test domain (RFC 2606/6761): no mail to it can be delivered, so none is sent. */
export function isReservedTestEmail(email: string): boolean {
  const e = email.trim().toLowerCase();
  return e.includes('@') && REVIEW_SUFFIXES.some((s) => e.endsWith(s));
}

/** Upper case, without spaces or dashes: what a person types on a phone keyboard still matches. */
export function normaliseCode(code: string): string {
  return code.replace(/[\s-]/g, '').toUpperCase();
}

export function hashCode(code: string): string {
  return createHash('sha256').update(normaliseCode(code), 'utf8').digest('hex');
}

/** Is this the review account, and is the sign-in still open? */
export function isReviewEmail(
  config: ReviewLoginConfig | null,
  email: string,
  now: Date = new Date(),
): boolean {
  return !!config && now < config.expires && email.trim().toLowerCase() === config.email;
}

export function codeMatches(config: ReviewLoginConfig, code: string): boolean {
  const given = Buffer.from(hashCode(code), 'hex');
  const want = Buffer.from(config.codeSha256, 'hex');
  return given.length === want.length && timingSafeEqual(given, want);
}

/** Only a path on this origin, like the sign-in page's `next`. */
export function safeCallback(raw: string | undefined): string {
  return raw && /^\/(?![/\\])[^\r\n]*$/.test(raw) ? raw : '/';
}

/** A string field of the JSON body, bounded; anything else is an empty string. */
export function field(body: unknown, name: string, max: number): string {
  const value = (body as Record<string, unknown> | null)?.[name];
  return typeof value === 'string' && value.length <= max ? value : '';
}

export function reviewLogin(config: ReviewLoginConfig) {
  return {
    id: 'review-login',
    endpoints: {
      /** Whether the sign-in form should ask this email for a code instead of mailing a link. */
      reviewLoginCheck: createAuthEndpoint('/review-login/check', { method: 'POST' }, async (ctx) =>
        ctx.json({ code: isReviewEmail(config, field(ctx.body, 'email', 320)) }),
      ),
      reviewLoginSignIn: createAuthEndpoint(
        '/review-login/sign-in',
        { method: 'POST' },
        async (ctx) => {
          const email = field(ctx.body, 'email', 320);
          const code = field(ctx.body, 'code', 64);
          const ok = isReviewEmail(config, email) && codeMatches(config, code);
          if (!ok) {
            console.warn('review-login: refused');
            throw new APIError('UNAUTHORIZED');
          }
          const found = await ctx.context.internalAdapter.findUserByEmail(config.email);
          if (!found?.user) {
            console.warn('review-login: refused (the account does not exist)');
            throw new APIError('UNAUTHORIZED');
          }
          // "Don't remember me": the session lasts one day and is never refreshed, so it cannot
          // outlive the code by more than a day (mint and revoke end it at once).
          const session = await ctx.context.internalAdapter.createSession(found.user.id, true);
          if (!session) throw new APIError('INTERNAL_SERVER_ERROR');
          await setSessionCookie(ctx, { session, user: found.user }, true);
          console.info('review-login: signed in');
          return ctx.json({
            ok: true,
            redirect: safeCallback(field(ctx.body, 'callbackURL', 2000)),
          });
        },
      ),
    },
    rateLimit: [
      {
        pathMatcher: (path: string) => path.startsWith('/review-login'),
        window: 60,
        max: 5,
      },
    ],
  } satisfies BetterAuthPlugin;
}
