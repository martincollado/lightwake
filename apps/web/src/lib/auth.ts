// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * Better Auth over a `pg` Pool (ADR-005). The schema (user, session, account, verification,
 * camelCase columns) is owned by Alembic: Better Auth only reads and writes it.
 *
 * Registration is closed: before Better Auth writes a `user` row, the `user.create.before` hook asks
 * the API whether this email may get a login at all (owner of an empty instance, allowed domain or
 * pending invitation; admission.ts). A stranger's sign-in leaves no row and lands on
 * /entrar?error=unable_to_create_user (shown as "not allowed"); no magic link is mailed to them.
 * The API still decides membership on every request (an invitation's token, roles) and answers 403
 * `not_a_member` otherwise; the middleware then signs the person out (/entrar?error=not_allowed).
 *
 * The instance is built lazily so `astro build` and `DEV_AUTH_BYPASS` runs need no database.
 */
import { betterAuth } from 'better-auth';
import { genericOAuth, magicLink, oneTap } from 'better-auth/plugins';
import nodemailer from 'nodemailer';
import { Pool } from 'pg';
import { AUTH_RATE_LIMIT, admissionHooks, mayCreateUser, trustedProxies } from './admission.ts';
import type { Queryable } from './auditEvents.ts';
import { admissionDenied, authAuditAfter, logoutHook, noteNewUser } from './authAudit.ts';
import { authBaseUrl, env } from './config.ts';
import { MAGIC_LINK_SECONDS, magicLinkMail, mailLocale } from './magicLinkMail.ts';
import { githubCredentials, googleCredentials, oidcCredentials, smtpConfig } from './providers.ts';
import { isReservedTestEmail, reviewLogin, reviewLoginConfig } from './reviewLogin.ts';
import { turnstileConfig, turnstileGate } from './turnstile.ts';

/** The pool Better Auth uses, for the audit trail (it may only INSERT into `audit_events`). */
let auditDb: Queryable | null = null;

export function getAuditDb(): Queryable | null {
  getAuth();
  return auditDb;
}

function createAuth() {
  const connectionString = env('WEB_DATABASE_URL');
  if (!connectionString) throw new Error('WEB_DATABASE_URL is not set');
  const secret = env('BETTER_AUTH_SECRET');
  if (!secret) throw new Error('BETTER_AUTH_SECRET is not set');

  const google = googleCredentials();
  const github = githubCredentials();
  const oidc = oidcCredentials();
  const smtp = smtpConfig();
  const transport = smtp ? nodemailer.createTransport(smtp.url) : null;
  const review = reviewLoginConfig();
  const turnstile = turnstileConfig();
  const pool = new Pool({ connectionString, connectionTimeoutMillis: 5000 });
  // PostgreSQL may close idle connections (a CNPG switchover sends 57P01 to every client). Without a
  // listener `pg` re-emits that as an unhandled 'error' event and Node kills the web process (seen in
  // pro on 2026-11-23). The pool drops the broken client by itself; the next query opens a new one.
  pool.on('error', (error: Error & { code?: string }) => {
    console.warn(`auth database: idle connection closed (${error.code ?? error.message})`);
  });

  auditDb = pool;
  return betterAuth({
    baseURL: authBaseUrl(),
    secret,
    trustedOrigins: [authBaseUrl()],
    database: pool,
    // Better Auth's own failures land on the sign-in page as ?error=<code> (see loginError.ts).
    onAPIError: { errorURL: '/entrar' },
    session: { cookieCache: { enabled: true, maxAge: 60 } },
    // The audit trail (auditEvents.ts): sign-ins and sign-outs, and the admissions that were refused.
    hooks: { after: authAuditAfter(pool) },
    databaseHooks: (() => {
      const admission = admissionHooks(fetch, undefined, admissionDenied(pool));
      return {
        user: {
          create: {
            ...admission.user.create,
            after: async (user: { id: string }) => noteNewUser(user),
          },
        },
        session: { delete: { before: logoutHook(pool) } },
      };
    })(),
    rateLimit: AUTH_RATE_LIMIT,
    advanced: {
      ipAddress: {
        ipAddressHeaders: ['x-forwarded-for'],
        trustedProxies: trustedProxies(env('TRUSTED_PROXIES')),
      },
    },
    socialProviders: {
      ...(google ? { google } : {}),
      ...(github ? { github } : {}),
    },
    plugins: [
      // Store-review sign-in for one reserved-domain account (ADR-051); absent unless configured.
      ...(review ? [reviewLogin(review)] : []),
      // Google One Tap and the official Google button (same client ID). The session is created by
      // the same path as the redirect flow, so the membership check of the middleware applies equally.
      ...(google ? [oneTap({ clientId: google.clientId })] : []),
      ...(oidc
        ? [
            genericOAuth({
              config: [
                {
                  providerId: 'oidc',
                  discoveryUrl: `${oidc.issuer}/.well-known/openid-configuration`,
                  clientId: oidc.clientId,
                  clientSecret: oidc.clientSecret,
                  scopes: ['openid', 'profile', 'email'],
                },
              ],
            }),
          ]
        : []),
      // Human check before a sign-in link is mailed; absent unless both Turnstile keys are set.
      ...(turnstile ? [turnstileGate(turnstile.secretKey)] : []),
      ...(smtp && transport
        ? [
            magicLink({
              expiresIn: MAGIC_LINK_SECONDS,
              sendMagicLink: async ({ email, url }, ctx) => {
                // Mail only addresses that could get a login (or already have one): the form must
                // not become a way to send mail from this instance to anyone. Same answer either
                // way, so it tells nobody which addresses are known.
                // Reserved test domains (the store-review account, ADR-051, signs in with its code) get no mail.
                if (isReservedTestEmail(email)) return;
                if (!(await knownOrAdmissible(pool, email))) return;
                const mail = await magicLinkMail(
                  url,
                  mailLocale(ctx?.headers ?? ctx?.request?.headers),
                  email,
                );
                await transport.sendMail({ from: smtp.from, to: email, ...mail });
              },
            }),
          ]
        : []),
    ],
  });
}

/**
 * An existing login that is not suspended, or an email the API would let create one. A suspended
 * login gets no sign-in mail (ADR-054); the API refuses any session it already holds.
 */
async function knownOrAdmissible(pool: Pool, email: string): Promise<boolean> {
  const known = await pool.query<{ suspended_at: Date | null }>(
    'SELECT suspended_at FROM "user" WHERE lower(email) = lower($1) LIMIT 1',
    [email],
  );
  if ((known.rowCount ?? 0) > 0) return known.rows[0]?.suspended_at == null;
  return mayCreateUser(email);
}

type Auth = ReturnType<typeof createAuth>;

let instance: Auth | null = null;

export function getAuth(): Auth {
  instance ??= createAuth();
  return instance;
}
