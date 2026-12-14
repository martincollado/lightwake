// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * The web's part of the platform audit trail (`audit_events`, written by the API, the MCP and the
 * worker too): sign-ins, sign-outs and refused admissions, from Better Auth's hooks.
 *
 * This app connects as `lightwake_app`, which may only INSERT into the table: the statement below
 * sets every column itself (the id is made here, no RETURNING) and never reads anything back.
 * Everything is validated before it goes out, and writing NEVER throws: if the insert fails there
 * is one `audit_write_failed` line and the sign-in goes on as if nothing had happened.
 *
 * Stored: user ids, never addresses; the address and browser are the ones Better Auth sees (past the
 * trusted proxies). Free text is cut and email-shaped strings are masked.
 */
import { randomUUID } from 'node:crypto';
import { isIP } from 'node:net';
import { env } from './config.ts';

export type AuditOutcome = 'success' | 'failure' | 'denied';

export interface AuditInput {
  action: 'auth.login' | 'auth.logout' | 'auth.admission_denied';
  outcome: AuditOutcome;
  actorId?: string | null;
  ip?: string | null;
  userAgent?: string | null;
  requestId?: string | null;
  metadata?: Record<string, unknown>;
}

export interface Queryable {
  query: (sql: string, params: unknown[]) => Promise<unknown>;
}

export const INSERT_SQL =
  'INSERT INTO audit_events (id, at, product, env, category, action, outcome, actor_type, ' +
  'actor_id, workspace_id, target_type, target_id, request_id, trace_id, ip, user_agent, metadata) ' +
  'VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, NULL, NULL, NULL, $10, NULL, $11, $12, $13::jsonb)';

const EMAIL = /[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}/g;
const MAX_METADATA_BYTES = 4096;

const clip = (value: unknown, max: number): string | null => {
  if (value === null || value === undefined) return null;
  const text = String(value).replace(/\0/g, '').replace(EMAIL, '[email]').trim().slice(0, max);
  return text || null;
};

/** A valid address (IPv4 or IPv6, brackets and zone ids removed) or null. */
export function cleanIp(value: string | null | undefined): string | null {
  const raw =
    (value ?? '')
      .trim()
      .replace(/^\[|\]$/g, '')
      .split('%')[0] ?? '';
  return isIP(raw) ? raw : null;
}

export function auditEnv(read: (name: string) => string | undefined = env): string {
  const value = (read('AUDIT_ENV') ?? 'dev').trim().toLowerCase();
  return /^[a-z0-9_-]{1,20}$/.test(value) ? value : 'dev';
}

function cleanMetadata(raw: Record<string, unknown> | undefined): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  for (const [key, value] of Object.entries(raw ?? {}).slice(0, 20)) {
    // credentials by name are never kept, whatever the caller passes
    if (/token|secret|password|cookie|authorization|api[_-]?key/i.test(key)) continue;
    const kept = typeof value === 'number' || typeof value === 'boolean' ? value : clip(value, 200);
    out[clip(key, 60) ?? '_'] = kept;
  }
  return Buffer.byteLength(JSON.stringify(out)) <= MAX_METADATA_BYTES ? out : { truncated: true };
}

/** The INSERT parameters, validated. Pure: the tests read it. */
export function buildAuditRow(input: AuditInput, now: Date = new Date(), envLabel = auditEnv()) {
  const actorId = clip(input.actorId, 200);
  const id = randomUUID();
  const params = [
    id,
    now,
    'lightwake',
    envLabel,
    'security',
    input.action,
    input.outcome,
    actorId ? 'user' : 'anonymous',
    actorId,
    clip(input.requestId, 64),
    cleanIp(input.ip),
    clip(input.userAgent, 256),
    JSON.stringify(cleanMetadata(input.metadata)),
  ];
  return { id, params };
}

/** Writes one event with the pool's own connection. Never throws, never holds a sign-in for long. */
export async function recordAuditEvent(db: Queryable, input: AuditInput): Promise<void> {
  try {
    const { params } = buildAuditRow(input);
    await Promise.race([
      db.query(INSERT_SQL, params),
      new Promise((_, reject) => setTimeout(() => reject(new Error('timeout')), 3000).unref()),
    ]);
  } catch (error) {
    console.warn(`audit_write_failed action=${input.action} error=${(error as Error).name}`);
  }
}

/** Sign-in method of an endpoint path, or null when the path is not a sign-in. */
export function loginMethod(path: string): string | null {
  if (path === '/magic-link/verify') return 'magic_link';
  if (path === '/one-tap/callback') return 'one_tap';
  if (path === '/review-login/sign-in') return 'store_review';
  const provider = /^\/(?:oauth2\/)?callback\/([a-z0-9_-]+)$/.exec(path)?.[1];
  if (!provider) return null;
  return ['google', 'github', 'apple'].includes(provider) ? provider : 'oidc';
}

const REQUEST_ID = /^[A-Za-z0-9._-]{8,64}$/;

/** What identifies the caller, as Better Auth sees it (`ip` is already past the trusted proxies). */
export function callerOf(headers: Headers | undefined, ip: string | null | undefined) {
  const given = headers?.get('x-request-id') ?? null;
  return {
    ip: ip ?? null,
    userAgent: headers?.get('user-agent') ?? null,
    requestId: given && REQUEST_ID.test(given) ? given : null,
  };
}
