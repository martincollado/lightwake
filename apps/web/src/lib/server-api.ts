// SPDX-License-Identifier: AGPL-3.0-or-later
// Server-side API access: forwards the session cookie, or the dev bypass token.
import { type Api, ApiError, createApi, DEV_BYPASS_TOKEN } from './api.ts';
import { apiUrl, devBypass } from './config.ts';

/**
 * `invitation` is the token of an invitation link (cookie `lw_invite` or the `/invitacion/<token>` path):
 * the API lets a new person join with it the first time they sign in (ADR-005, ADR-038).
 */
export function serverApi(request: Request, invitation: string | null = null): Api {
  const headers: Record<string, string> = { ...callerHeaders(request.headers) };
  if (invitation) headers['x-invitation'] = invitation;
  if (devBypass()) {
    headers.authorization = `Bearer ${DEV_BYPASS_TOKEN}`;
  } else {
    const cookie = request.headers.get('cookie');
    if (cookie) headers.cookie = cookie;
  }
  return createApi({ base: apiUrl(), headers });
}

const REQUEST_ID = /^[A-Za-z0-9._-]{8,64}$/;

/**
 * What the API needs to attribute a call made on the visitor's behalf (the audit trail): the
 * request id the edge gave this page (or a new one), so the web and the API lines of one visit
 * share it; the visitor's `x-forwarded-for` chain, which the API reads past its trusted proxies
 * (the web pod is one); and the browser's user agent. Never the cookie twice, never a token.
 */
export function callerHeaders(incoming: Headers): Record<string, string> {
  const out: Record<string, string> = {};
  const given = incoming.get('x-request-id');
  out['x-request-id'] = given && REQUEST_ID.test(given) ? given : crypto.randomUUID();
  const forwarded = incoming.get('x-forwarded-for');
  if (forwarded) out['x-forwarded-for'] = forwarded.slice(0, 512);
  const agent = incoming.get('user-agent');
  if (agent) out['user-agent'] = agent.slice(0, 256);
  return out;
}

export type Loaded<T> = { data: T; error: null } | { data: null; error: ApiError };

/** Runs a loader and returns data or the error, so a page can render its error state. */
export async function load<T>(run: () => Promise<T>): Promise<Loaded<T>> {
  try {
    return { data: await run(), error: null };
  } catch (error) {
    if (error instanceof ApiError) return { data: null, error };
    return { data: null, error: new ApiError({ status: 0, title: 'network' }) };
  }
}
