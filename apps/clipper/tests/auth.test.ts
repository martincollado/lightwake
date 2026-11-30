// SPDX-License-Identifier: AGPL-3.0-or-later

import { describe, expect, it } from 'vitest';
import { NotConnectedError } from '../src/lib/auth';
import { challengeFor } from '../src/lib/pkce';
import { type Grant, KEYS } from '../src/lib/store';
import { type Call, INSTANCE, json, META, makeAuth, REDIRECT, signIn } from './helpers';

const TOKENS = { access_token: 'access-1', refresh_token: 'refresh-1', expires_in: 900 };
const tokenRoute = (handler: (call: Call) => Response) => ({ [META.token_endpoint]: handler });

describe('sign-in', () => {
  it('opens a normal tab with PKCE, stores the flow first and registers the client once', async () => {
    const ctx = makeAuth(tokenRoute(() => json(TOKENS)));
    await ctx.auth.begin(INSTANCE);
    const url = new URL(ctx.opened[0] as string);
    expect(url.searchParams.get('client_id')).toBe('client-1');
    expect(url.searchParams.get('scope')).toBe('lightwake:capture');
    const flow = await ctx.session.get<{ verifier: string; state: string; tabId: number }>(
      KEYS.flow,
    );
    expect(flow?.tabId).toBe(7);
    expect(url.searchParams.get('code_challenge')).toBe(await challengeFor(flow?.verifier ?? ''));
    expect(url.searchParams.get('state')).toBe(flow?.state);
    // the verifier never goes to the server until the code is exchanged
    expect(ctx.opened[0]).not.toContain(flow?.verifier);

    await ctx.auth.begin(INSTANCE);
    expect(ctx.net.to('/oauth/register')).toHaveLength(1);
  });

  it('exchanges the code, keeps tokens in local storage and closes the tab', async () => {
    const ctx = makeAuth(tokenRoute(() => json(TOKENS)));
    const { redirected } = await signIn(ctx);
    expect(await ctx.auth.watches(7, redirected)).toBe(true);
    expect(await ctx.auth.watches(8, redirected)).toBe(false);
    const result = await ctx.auth.complete(7, redirected);
    expect(result.ok).toBe(true);
    expect(ctx.closed).toEqual([7]);
    expect(await ctx.auth.isConnected()).toBe(true);
    const grant = await ctx.local.get<Grant>(KEYS.grant);
    expect(grant?.refreshToken).toBe('refresh-1');
    expect(await ctx.session.get(KEYS.flow)).toBeUndefined();
    const sent = ctx.net.to('/oauth/token')[0]?.form;
    expect(sent?.get('code')).toBe('the-code');
    expect(sent?.get('redirect_uri')).toBe(REDIRECT);
  });

  it('does not exchange a code whose state does not match', async () => {
    const ctx = makeAuth(tokenRoute(() => json(TOKENS)));
    await signIn(ctx);
    const result = await ctx.auth.complete(7, `${REDIRECT}?code=stolen&state=other`);
    expect(result).toMatchObject({ ok: false, error: 'state_mismatch' });
    expect(ctx.net.to('/oauth/token')).toHaveLength(0);
    expect(await ctx.auth.isConnected()).toBe(false);
  });

  it('reports the server refusing (a role that cannot capture)', async () => {
    const ctx = makeAuth(tokenRoute(() => json(TOKENS)));
    const { state } = await signIn(ctx);
    const result = await ctx.auth.complete(7, `${REDIRECT}?error=access_denied&state=${state}`);
    expect(result).toMatchObject({ ok: false, error: 'access_denied' });
    expect(await ctx.auth.authResult()).toMatchObject({ ok: false, error: 'access_denied' });
  });

  it('completes only once: a repeated redirect finds no flow', async () => {
    const ctx = makeAuth(tokenRoute(() => json(TOKENS)));
    const { redirected } = await signIn(ctx);
    await ctx.auth.complete(7, redirected);
    expect(await ctx.auth.watches(7, redirected)).toBe(false);
    expect(await ctx.auth.complete(7, redirected)).toMatchObject({ ok: false, error: 'no_flow' });
    expect(ctx.net.to('/oauth/token')).toHaveLength(1);
  });

  it('drops a sign-in that took too long, and one whose tab was closed', async () => {
    const slow = makeAuth(tokenRoute(() => json(TOKENS)));
    const { redirected } = await signIn(slow);
    slow.clock.now += 11 * 60 * 1000;
    expect(await slow.auth.complete(7, redirected)).toMatchObject({ error: 'expired' });

    const closed = makeAuth(tokenRoute(() => json(TOKENS)));
    const flow = await signIn(closed);
    await closed.auth.tabClosed(7);
    expect(await closed.auth.watches(7, flow.redirected)).toBe(false);
  });
});

describe('token renewal', () => {
  async function connected(handler: (call: Call) => Response) {
    const ctx = makeAuth(tokenRoute(handler));
    const { redirected } = await signIn(ctx);
    // first exchange: the route is hit by the exchange, so answer it with the first pair
    await ctx.auth.complete(7, redirected);
    ctx.net.calls.length = 0;
    return ctx;
  }

  it('hands out the stored access token while it is fresh', async () => {
    const ctx = await connected(() => json(TOKENS));
    expect((await ctx.auth.accessToken()).token).toBe('access-1');
    expect(ctx.net.calls).toHaveLength(0);
  });

  it('renews once for concurrent callers (single flight) and stores the rotated token first', async () => {
    let n = 1;
    const ctx = await connected((call) => {
      if (call.form?.get('grant_type') === 'authorization_code') return json(TOKENS);
      n += 1;
      return json({ access_token: `access-${n}`, refresh_token: `refresh-${n}`, expires_in: 900 });
    });
    ctx.clock.now += 16 * 60 * 1000; // past expiry
    const [a, b, c] = await Promise.all([
      ctx.auth.accessToken(),
      ctx.auth.accessToken(),
      ctx.auth.accessToken(),
    ]);
    expect(ctx.net.to('/oauth/token')).toHaveLength(1);
    expect(new Set([a.token, b.token, c.token])).toEqual(new Set(['access-2']));
    const request = ctx.net.to('/oauth/token')[0]?.form;
    expect(request?.get('grant_type')).toBe('refresh_token');
    expect(request?.get('refresh_token')).toBe('refresh-1');
    expect((await ctx.local.get<Grant>(KEYS.grant))?.refreshToken).toBe('refresh-2');
  });

  it('renews shortly before expiry, not after', async () => {
    let calls = 0;
    const ctx = await connected((call) => {
      if (call.form?.get('grant_type') === 'authorization_code') return json(TOKENS);
      calls += 1;
      return json({ access_token: 'access-2', refresh_token: 'refresh-2', expires_in: 900 });
    });
    ctx.clock.now += 14 * 60 * 1000; // 1 minute left
    await ctx.auth.accessToken();
    expect(calls).toBe(0);
    ctx.clock.now += 40 * 1000; // inside the 30 s margin
    await ctx.auth.accessToken();
    expect(calls).toBe(1);
  });

  it('on invalid_grant signs out, keeps the client, and never retries', async () => {
    let n = 0;
    const ctx = makeAuth(
      tokenRoute(() => {
        n += 1;
        return n === 1 ? json(TOKENS) : json({ error: 'invalid_grant' }, 400);
      }),
    );
    const { redirected } = await signIn(ctx);
    await ctx.auth.complete(7, redirected);
    ctx.clock.now += 16 * 60 * 1000;
    await expect(ctx.auth.accessToken()).rejects.toBeInstanceOf(NotConnectedError);
    expect(n).toBe(2);
    expect(await ctx.auth.isConnected()).toBe(false);
    expect((await ctx.local.get<Grant>(KEYS.grant))?.clientId).toBe('client-1');
    await expect(ctx.auth.accessToken()).rejects.toBeInstanceOf(NotConnectedError);
    expect(n).toBe(2); // not retried
  });

  it('keeps the grant when the network fails during a renewal', async () => {
    let fail = false;
    const ctx = await connected(() => {
      if (fail) throw new TypeError('offline');
      return json(TOKENS);
    });
    fail = true;
    ctx.clock.now += 16 * 60 * 1000;
    await expect(ctx.auth.accessToken()).rejects.toMatchObject({ code: 'unreachable' });
    expect(await ctx.auth.isConnected()).toBe(true);
  });
});

describe('disconnect', () => {
  it('revokes the refresh token at the server and forgets the tokens', async () => {
    const ctx = makeAuth(tokenRoute(() => json(TOKENS)));
    const { redirected } = await signIn(ctx);
    await ctx.auth.complete(7, redirected);
    await ctx.auth.disconnect();
    const revoked = ctx.net.to('/oauth/revoke')[0]?.form;
    expect(revoked?.get('token')).toBe('refresh-1');
    expect(revoked?.get('client_id')).toBe('client-1');
    expect(await ctx.auth.isConnected()).toBe(false);
    const grant = await ctx.local.get<Grant>(KEYS.grant);
    expect(grant?.accessToken).toBe('');
  });
});
