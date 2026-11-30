// SPDX-License-Identifier: AGPL-3.0-or-later
//
// OAuth 2.1 public client with PKCE S256 against the instance's authorization server (ADR-044).
// Pure functions: `fetch` is an argument, nothing here touches the extension runtime.

import { CLIENT_NAME, SCOPE } from './config';

export type FetchLike = (input: string, init?: RequestInit) => Promise<Response>;

export class OAuthError extends Error {
  constructor(
    readonly code: string,
    message?: string,
  ) {
    super(message ?? code);
    this.name = 'OAuthError';
  }
}

/** The refresh token was rejected (spent, revoked, expired): the person has to sign in again. A
 * rotating token that is reused revokes the whole grant, so this is never retried. */
export class InvalidGrantError extends OAuthError {
  constructor() {
    super('invalid_grant');
    this.name = 'InvalidGrantError';
  }
}

export interface ServerMeta {
  issuer: string;
  authorizationEndpoint: string;
  tokenEndpoint: string;
  registrationEndpoint: string;
  revocationEndpoint: string | null;
}

export interface Tokens {
  accessToken: string;
  refreshToken: string;
  /** Epoch ms. */
  expiresAt: number;
}

function sameOrigin(url: string, origin: string): boolean {
  try {
    return new URL(url).origin === origin;
  } catch {
    return false;
  }
}

/**
 * RFC 8414 discovery on the instance origin. Every endpoint must live on that origin: a metadata
 * document that sent the sign-in or the tokens elsewhere is refused.
 */
export async function discover(fetchFn: FetchLike, instance: string): Promise<ServerMeta> {
  let res: Response;
  try {
    res = await fetchFn(`${instance}/.well-known/oauth-authorization-server`, {
      headers: { Accept: 'application/json' },
      cache: 'no-store',
    });
  } catch {
    throw new OAuthError('unreachable');
  }
  if (!res.ok) throw new OAuthError('not_lightwake');
  const body: unknown = await res.json().catch(() => null);
  if (typeof body !== 'object' || body === null) throw new OAuthError('not_lightwake');
  const m = body as Record<string, unknown>;
  const str = (key: string) => (typeof m[key] === 'string' ? (m[key] as string) : null);
  const issuer = str('issuer');
  const authorization = str('authorization_endpoint');
  const token = str('token_endpoint');
  const registration = str('registration_endpoint');
  const revocation = str('revocation_endpoint');
  const methods = m.code_challenge_methods_supported;
  if (!issuer || !authorization || !token || !registration) throw new OAuthError('not_lightwake');
  if (!Array.isArray(methods) || !methods.includes('S256')) throw new OAuthError('no_pkce');
  for (const url of [authorization, token, registration, ...(revocation ? [revocation] : [])]) {
    if (!sameOrigin(url, instance)) throw new OAuthError('foreign_endpoint');
  }
  return {
    issuer,
    authorizationEndpoint: authorization,
    tokenEndpoint: token,
    registrationEndpoint: registration,
    revocationEndpoint: revocation,
  };
}

/** RFC 7591 dynamic registration: a public client with the extension's own redirect URI. */
export async function registerClient(
  fetchFn: FetchLike,
  meta: ServerMeta,
  redirectUri: string,
): Promise<string> {
  const res = await fetchFn(meta.registrationEndpoint, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
    body: JSON.stringify({
      client_name: CLIENT_NAME,
      redirect_uris: [redirectUri],
      grant_types: ['authorization_code', 'refresh_token'],
      response_types: ['code'],
      token_endpoint_auth_method: 'none',
    }),
  });
  const body = (await res.json().catch(() => null)) as { client_id?: unknown } | null;
  if (!res.ok || typeof body?.client_id !== 'string') throw new OAuthError('registration_failed');
  return body.client_id;
}

export function buildAuthorizeUrl(
  meta: ServerMeta,
  p: { clientId: string; redirectUri: string; challenge: string; state: string },
): string {
  const url = new URL(meta.authorizationEndpoint);
  url.searchParams.set('response_type', 'code');
  url.searchParams.set('client_id', p.clientId);
  url.searchParams.set('redirect_uri', p.redirectUri);
  url.searchParams.set('scope', SCOPE);
  url.searchParams.set('state', p.state);
  url.searchParams.set('code_challenge', p.challenge);
  url.searchParams.set('code_challenge_method', 'S256');
  return url.toString();
}

/** True when the tab has reached the extension's redirect address. */
export function isRedirect(url: string | undefined, redirectUri: string): boolean {
  if (!url) return false;
  try {
    const a = new URL(url);
    const b = new URL(redirectUri);
    return a.origin === b.origin && a.pathname === b.pathname;
  } catch {
    return false;
  }
}

/**
 * The authorization code from the redirect, after checking `state` (CSRF) and `iss` (RFC 9207:
 * the code came from the server that was asked). An `error` from the server, such as the person
 * refusing or a role that cannot capture (`access_denied`), is surfaced as is.
 */
export function parseRedirect(
  redirected: string,
  expect: { state: string; issuer: string },
): string {
  const params = new URL(redirected).searchParams;
  const error = params.get('error');
  if (error) throw new OAuthError(error, params.get('error_description') ?? undefined);
  if (params.get('state') !== expect.state) throw new OAuthError('state_mismatch');
  const iss = params.get('iss');
  if (iss !== null && iss !== expect.issuer) throw new OAuthError('issuer_mismatch');
  const code = params.get('code');
  if (!code) throw new OAuthError('no_code');
  return code;
}

async function tokenRequest(
  fetchFn: FetchLike,
  meta: Pick<ServerMeta, 'tokenEndpoint'>,
  form: Record<string, string>,
  now: number,
): Promise<Tokens> {
  let res: Response;
  try {
    res = await fetchFn(meta.tokenEndpoint, {
      method: 'POST',
      headers: { 'Content-Type': 'application/x-www-form-urlencoded', Accept: 'application/json' },
      body: new URLSearchParams(form).toString(),
      cache: 'no-store',
    });
  } catch {
    throw new OAuthError('unreachable');
  }
  const body = (await res.json().catch(() => null)) as Record<string, unknown> | null;
  if (!res.ok) {
    if (body?.error === 'invalid_grant') throw new InvalidGrantError();
    throw new OAuthError(typeof body?.error === 'string' ? body.error : `http_${res.status}`);
  }
  const access = body?.access_token;
  const refresh = body?.refresh_token;
  const expires = body?.expires_in;
  if (typeof access !== 'string' || typeof refresh !== 'string' || typeof expires !== 'number') {
    throw new OAuthError('bad_token_response');
  }
  return { accessToken: access, refreshToken: refresh, expiresAt: now + expires * 1000 };
}

export function exchangeCode(
  fetchFn: FetchLike,
  meta: Pick<ServerMeta, 'tokenEndpoint'>,
  p: { clientId: string; redirectUri: string; code: string; verifier: string },
  now: number,
): Promise<Tokens> {
  return tokenRequest(
    fetchFn,
    meta,
    {
      grant_type: 'authorization_code',
      client_id: p.clientId,
      redirect_uri: p.redirectUri,
      code: p.code,
      code_verifier: p.verifier,
    },
    now,
  );
}

export function refreshTokens(
  fetchFn: FetchLike,
  meta: Pick<ServerMeta, 'tokenEndpoint'>,
  p: { clientId: string; refreshToken: string },
  now: number,
): Promise<Tokens> {
  return tokenRequest(
    fetchFn,
    meta,
    { grant_type: 'refresh_token', client_id: p.clientId, refresh_token: p.refreshToken },
    now,
  );
}

/** RFC 7009. Best effort: a failure here must not keep the person signed in locally. */
export async function revoke(
  fetchFn: FetchLike,
  endpoint: string,
  p: { clientId: string; token: string },
): Promise<void> {
  try {
    await fetchFn(endpoint, {
      method: 'POST',
      headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
      body: new URLSearchParams({
        token: p.token,
        token_type_hint: 'refresh_token',
        client_id: p.clientId,
      }).toString(),
    });
  } catch {
    // offline: the local copy is dropped anyway
  }
}
