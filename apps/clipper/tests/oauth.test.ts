// SPDX-License-Identifier: AGPL-3.0-or-later

import { describe, expect, it } from 'vitest';
import {
  buildAuthorizeUrl,
  discover,
  exchangeCode,
  InvalidGrantError,
  isRedirect,
  OAuthError,
  parseRedirect,
  refreshTokens,
  type ServerMeta,
} from '../src/lib/oauth';
import { fakeFetch, INSTANCE, json, META, REDIRECT } from './helpers';

const WELL_KNOWN = `${INSTANCE}/.well-known/oauth-authorization-server`;

const meta: ServerMeta = {
  issuer: INSTANCE,
  authorizationEndpoint: META.authorization_endpoint,
  tokenEndpoint: META.token_endpoint,
  registrationEndpoint: META.registration_endpoint,
  revocationEndpoint: META.revocation_endpoint,
};

describe('discover', () => {
  it('reads the endpoints from the instance', async () => {
    const net = fakeFetch({ [WELL_KNOWN]: () => json(META) });
    expect(await discover(net.fetch, INSTANCE)).toEqual(meta);
  });

  it('refuses a server that cannot do PKCE S256', async () => {
    const net = fakeFetch({
      [WELL_KNOWN]: () => json({ ...META, code_challenge_methods_supported: ['plain'] }),
    });
    await expect(discover(net.fetch, INSTANCE)).rejects.toMatchObject({ code: 'no_pkce' });
  });

  it('refuses endpoints on another origin', async () => {
    const net = fakeFetch({
      [WELL_KNOWN]: () => json({ ...META, token_endpoint: 'https://evil.example/oauth/token' }),
    });
    await expect(discover(net.fetch, INSTANCE)).rejects.toMatchObject({
      code: 'foreign_endpoint',
    });
  });

  it('tells a missing document from an unreachable host', async () => {
    const missing = fakeFetch({ [WELL_KNOWN]: () => new Response('nope', { status: 404 }) });
    await expect(discover(missing.fetch, INSTANCE)).rejects.toMatchObject({
      code: 'not_lightwake',
    });
    const down = fakeFetch({
      [WELL_KNOWN]: () => {
        throw new TypeError('fetch failed');
      },
    });
    await expect(discover(down.fetch, INSTANCE)).rejects.toMatchObject({ code: 'unreachable' });
  });
});

describe('authorize URL and redirect', () => {
  it('asks for the capture scope, with PKCE S256 and state', () => {
    const url = new URL(
      buildAuthorizeUrl(meta, {
        clientId: 'c1',
        redirectUri: REDIRECT,
        challenge: 'chal',
        state: 'st',
      }),
    );
    expect(url.origin + url.pathname).toBe(META.authorization_endpoint);
    expect(Object.fromEntries(url.searchParams)).toEqual({
      response_type: 'code',
      client_id: 'c1',
      redirect_uri: REDIRECT,
      scope: 'lightwake:capture',
      state: 'st',
      code_challenge: 'chal',
      code_challenge_method: 'S256',
    });
  });

  it('recognises only the extension redirect address', () => {
    expect(isRedirect(`${REDIRECT}?code=x`, REDIRECT)).toBe(true);
    expect(isRedirect('https://abcdefghijklmnop.chromiumapp.org/other', REDIRECT)).toBe(false);
    expect(isRedirect(`${INSTANCE}/oauth/authorize?x=1`, REDIRECT)).toBe(false);
    expect(isRedirect(undefined, REDIRECT)).toBe(false);
  });

  const expect_ = { state: 's1', issuer: INSTANCE };

  it('returns the code when state and issuer match', () => {
    expect(
      parseRedirect(`${REDIRECT}?code=abc&state=s1&iss=${encodeURIComponent(INSTANCE)}`, expect_),
    ).toBe('abc');
    expect(parseRedirect(`${REDIRECT}?code=abc&state=s1`, expect_)).toBe('abc');
  });

  it('rejects a wrong state, a wrong issuer, a missing code and server errors', () => {
    expect(() => parseRedirect(`${REDIRECT}?code=abc&state=zz`, expect_)).toThrow(
      expect.objectContaining({ code: 'state_mismatch' }),
    );
    expect(() =>
      parseRedirect(`${REDIRECT}?code=abc&state=s1&iss=https%3A%2F%2Fevil.example`, expect_),
    ).toThrow(expect.objectContaining({ code: 'issuer_mismatch' }));
    expect(() => parseRedirect(`${REDIRECT}?state=s1`, expect_)).toThrow(
      expect.objectContaining({ code: 'no_code' }),
    );
    expect(() => parseRedirect(`${REDIRECT}?error=access_denied&state=s1`, expect_)).toThrow(
      expect.objectContaining({ code: 'access_denied' }),
    );
  });
});

describe('token requests', () => {
  const ok = { access_token: 'a', refresh_token: 'r', expires_in: 900 };

  it('exchanges the code with the verifier and no secret', async () => {
    const net = fakeFetch({ [META.token_endpoint]: () => json(ok) });
    const tokens = await exchangeCode(
      net.fetch,
      meta,
      { clientId: 'c1', redirectUri: REDIRECT, code: 'code', verifier: 'ver' },
      1000,
    );
    expect(tokens).toEqual({ accessToken: 'a', refreshToken: 'r', expiresAt: 1000 + 900_000 });
    expect(Object.fromEntries(net.calls[0]?.form ?? [])).toEqual({
      grant_type: 'authorization_code',
      client_id: 'c1',
      redirect_uri: REDIRECT,
      code: 'code',
      code_verifier: 'ver',
    });
  });

  it('maps invalid_grant to its own error and other failures to codes', async () => {
    const grant = fakeFetch({
      [META.token_endpoint]: () => json({ error: 'invalid_grant' }, 400),
    });
    await expect(
      refreshTokens(grant.fetch, meta, { clientId: 'c1', refreshToken: 'r' }, 0),
    ).rejects.toBeInstanceOf(InvalidGrantError);
    const down = fakeFetch({ [META.token_endpoint]: () => new Response('x', { status: 503 }) });
    await expect(
      refreshTokens(down.fetch, meta, { clientId: 'c1', refreshToken: 'r' }, 0),
    ).rejects.toMatchObject({ code: 'http_503' });
    const malformed = fakeFetch({ [META.token_endpoint]: () => json({ access_token: 'a' }) });
    await expect(
      refreshTokens(malformed.fetch, meta, { clientId: 'c1', refreshToken: 'r' }, 0),
    ).rejects.toBeInstanceOf(OAuthError);
  });
});
