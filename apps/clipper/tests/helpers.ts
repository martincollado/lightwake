// SPDX-License-Identifier: AGPL-3.0-or-later

import { Auth } from '../src/lib/auth';
import type { FetchLike } from '../src/lib/oauth';
import { memoryStore } from '../src/lib/store';

export const INSTANCE = 'https://lw.example';
export const REDIRECT = 'https://abcdefghijklmnop.chromiumapp.org/cb';

export const META = {
  issuer: INSTANCE,
  authorization_endpoint: `${INSTANCE}/oauth/authorize`,
  token_endpoint: `${INSTANCE}/oauth/token`,
  registration_endpoint: `${INSTANCE}/oauth/register`,
  revocation_endpoint: `${INSTANCE}/oauth/revoke`,
  code_challenge_methods_supported: ['S256'],
};

export const json = (body: unknown, status = 200, headers: Record<string, string> = {}) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json', ...headers },
  });

export interface Call {
  url: string;
  init?: RequestInit;
  form: URLSearchParams | null;
}

type Handler = (call: Call) => Response | Promise<Response>;

/** A fetch that answers by URL and records every call. Unknown URLs fail loudly. */
export function fakeFetch(routes: Record<string, Handler>) {
  const calls: Call[] = [];
  const fn: FetchLike = async (url, init) => {
    const body = init?.body;
    const call: Call = {
      url,
      init,
      form: typeof body === 'string' ? new URLSearchParams(body) : null,
    };
    calls.push(call);
    const handler = routes[url.split('?')[0] ?? url];
    if (!handler) throw new Error(`unexpected request to ${url}`);
    return handler(call);
  };
  return { fetch: fn, calls, to: (suffix: string) => calls.filter((c) => c.url.endsWith(suffix)) };
}

export function makeAuth(routes: Record<string, Handler>, clock = { now: 1_000_000 }) {
  const local = memoryStore();
  const session = memoryStore();
  const net = fakeFetch({
    [`${INSTANCE}/.well-known/oauth-authorization-server`]: () => json(META),
    [META.registration_endpoint]: () => json({ client_id: 'client-1' }, 201),
    [META.revocation_endpoint]: () => new Response(null, { status: 200 }),
    ...routes,
  });
  const opened: string[] = [];
  const closed: number[] = [];
  const auth = new Auth({
    local,
    session,
    fetch: net.fetch,
    now: () => clock.now,
    redirectUri: () => REDIRECT,
    openTab: async (url) => {
      opened.push(url);
      return 7;
    },
    closeTab: async (id) => {
      closed.push(id);
    },
  });
  return { auth, local, session, net, opened, closed, clock };
}

/** Runs the whole sign-in and returns the authorize URL's parameters. */
export async function signIn(
  ctx: ReturnType<typeof makeAuth>,
  tokens = { access_token: 'access-1', refresh_token: 'refresh-1', expires_in: 900 },
) {
  await ctx.auth.begin(INSTANCE);
  const url = new URL(ctx.opened.at(-1) as string);
  const state = url.searchParams.get('state') as string;
  const redirected = `${REDIRECT}?code=the-code&state=${state}&iss=${encodeURIComponent(INSTANCE)}`;
  ctx.net.calls.length = 0;
  return { url, state, redirected, tokens };
}
