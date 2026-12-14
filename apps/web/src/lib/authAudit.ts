// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * Better Auth hooks that write the sign-in events (see auditEvents.ts): `auth.login` (success and
 * failure, `metadata.method`), `auth.logout` and `auth.admission_denied`.
 */
import { createAuthMiddleware, getIP, isAPIError } from 'better-auth/api';
import { callerOf, loginMethod, type Queryable, recordAuditEvent } from './auditEvents.ts';

type Ctx = {
  request?: Request;
  headers?: Headers;
  context?: { options?: unknown };
  path?: string;
} | null;

/** The address (past the trusted proxies, as Better Auth reads it), browser and request id. */
export function callerFrom(ctx: Ctx) {
  const headers = ctx?.request?.headers ?? ctx?.headers;
  let ip: string | null = null;
  try {
    ip = ctx?.request ? getIP(ctx.request, ctx.context?.options as never) : null;
  } catch {
    ip = null;
  }
  return callerOf(headers, ip);
}

/** Why a sign-in callback failed: a thrown error, or a redirect to `?error=<code>`; else null. */
export function failureOf(returned: unknown): string | null {
  if (!isAPIError(returned)) return null;
  const location = String((returned.headers as Headers | undefined)?.get?.('location') ?? '');
  const redirected = /[?&]error=([^&]+)/.exec(location)?.[1];
  if (redirected) return decodeURIComponent(redirected).slice(0, 80);
  return returned.status === 'FOUND' ? null : String(returned.status).toLowerCase();
}

/** Ids of logins created a moment ago in this process: their first sign-in is the sign-up. */
const justCreated = new Set<string>();
const MAX_PENDING = 1000;

/** `databaseHooks.user.create.after`: remembers the id until the sign-in that created it is logged. */
export function noteNewUser(user: { id: string }): void {
  if (justCreated.size >= MAX_PENDING) justCreated.clear();
  justCreated.add(user.id);
}

/** True once for a login created a moment ago: this sign-in is its sign-up. */
export function consumeNewUser(id: string): boolean {
  return justCreated.delete(id);
}

/** `hooks.after` of Better Auth: the sign-ins that succeeded or failed. */
export function authAuditAfter(db: Queryable) {
  return createAuthMiddleware(async (ctx) => {
    const method = loginMethod(ctx.path);
    if (!method) return;
    const who = callerFrom(ctx as unknown as Ctx);
    const session = ctx.context.newSession;
    if (session) {
      await recordAuditEvent(db, {
        action: 'auth.login',
        outcome: 'success',
        actorId: session.user.id,
        ...who,
        metadata: { method, ...(consumeNewUser(session.user.id) ? { new_user: true } : {}) },
      });
      return;
    }
    const reason = failureOf(ctx.context.returned);
    // a refused admission has its own event (`auth.admission_denied`)
    if (reason && reason !== 'unable_to_create_user') {
      await recordAuditEvent(db, {
        action: 'auth.login',
        outcome: 'failure',
        ...who,
        metadata: { method, reason },
      });
    }
  });
}

/** `databaseHooks.session.delete.before`: an explicit sign-out (not an expiry sweep). */
export function logoutHook(db: Queryable) {
  return async (session: { userId: string }, ctx: Ctx) => {
    if (ctx?.path === '/sign-out') {
      await recordAuditEvent(db, {
        action: 'auth.logout',
        outcome: 'success',
        actorId: session.userId,
        ...callerFrom(ctx),
      });
    }
  };
}

/** An email Better Auth would not give a login to (`user.create.before` said no). */
export function admissionDenied(db: Queryable) {
  return (ctx: unknown) =>
    recordAuditEvent(db, {
      action: 'auth.admission_denied',
      outcome: 'denied',
      ...callerFrom(ctx as Ctx),
      metadata: { reason: 'not_admissible' },
    });
}

/** A person Better Auth admitted but the API refused (not a member, suspended): signed out. */
export function recordRefused(
  db: Queryable,
  userId: string,
  reason: string,
  request: Request,
  ip: string | null,
) {
  return recordAuditEvent(db, {
    action: 'auth.admission_denied',
    outcome: 'denied',
    actorId: userId,
    ...callerOf(request.headers, ip),
    metadata: { reason },
  });
}
