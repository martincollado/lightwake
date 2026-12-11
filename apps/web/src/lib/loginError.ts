// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * The E1 error state. Two producers feed `/entrar?error=...`:
 * - the middleware, when the API answers 403 (the email is not the owner, has no invitation and
 *   its domain is not allowed): `not_allowed`;
 * - Better Auth itself (`onAPIError.errorURL`), whose code is the `error` value. A refused
 *   sign-up (`signup_disabled`) or a login the admission hook refused (`unable_to_create_user`,
 *   see auth.ts) means the same thing to the person, so both map to `not_allowed`.
 * Anything else it reports is the generic `failed`.
 */
export type LoginErrorKey = 'not_allowed' | 'api_down' | 'failed';

const NOT_ALLOWED = new Set(['not_allowed', 'signup_disabled', 'unable_to_create_user']);

export function loginErrorKey(param: string | null): LoginErrorKey | null {
  if (!param) return null;
  if (NOT_ALLOWED.has(param.toLowerCase())) return 'not_allowed';
  return param === 'api_down' ? 'api_down' : 'failed';
}

/** Where the middleware sends someone the API refused: 403 is "not allowed", 401 plain sign-in. */
export function loginRedirectFor(status: number): string {
  return status === 403 ? '/entrar?error=not_allowed' : '/entrar';
}

/**
 * Where the middleware sends someone the API refused because an operator suspended their account or
 * the workspace they act in (ADR-054; 403 with the problem's `code`). Null for any other refusal.
 */
export function suspendedPage(error: { status: number; code: string | null }): string | null {
  if (error.status !== 403) return null;
  if (error.code === 'account_suspended') return '/suspendido?motivo=cuenta';
  if (error.code === 'workspace_suspended') return '/suspendido?motivo=espacio';
  return null;
}
