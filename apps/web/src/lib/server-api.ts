// SPDX-License-Identifier: AGPL-3.0-or-later
// Server-side API access: forwards the session cookie, or the dev bypass token.
import { type Api, ApiError, createApi, DEV_BYPASS_TOKEN } from './api.ts';
import { apiUrl, devBypass } from './config.ts';

/**
 * `invitation` is the token of an invitation link (cookie `lw_invite` or the `/invitacion/<token>` path):
 * the API lets a new person join with it the first time they sign in (ADR-005, ADR-038).
 */
export function serverApi(request: Request, invitation: string | null = null): Api {
  const headers: Record<string, string> = {};
  if (invitation) headers['x-invitation'] = invitation;
  if (devBypass()) {
    headers.authorization = `Bearer ${DEV_BYPASS_TOKEN}`;
  } else {
    const cookie = request.headers.get('cookie');
    if (cookie) headers.cookie = cookie;
  }
  return createApi({ base: apiUrl(), headers });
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
