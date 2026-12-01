// SPDX-License-Identifier: AGPL-3.0-or-later
// Same-origin proxy for islands: /api/v1/* -> API_URL/v1/*, forwarding the session cookie (or the
// dev bypass token). The browser never talks to the API directly, so there is no CORS.
import type { APIRoute } from 'astro';
import { DEV_BYPASS_TOKEN } from '../../../lib/api.ts';
import { apiUrl, devBypass } from '../../../lib/config.ts';

export const prerender = false;

const FORWARD_REQUEST = ['accept', 'content-type', 'if-match', 'if-none-match'];
const FORWARD_RESPONSE = [
  'content-type',
  'content-disposition',
  'cache-control',
  // Image URLs answer AVIF, WebP or the original by `Accept`: caches must key on it.
  'vary',
  'etag',
  'last-modified',
  // A hotlinked reference answers 307 to the provider's image: the browser follows it itself.
  'location',
];

const NDJSON = 'application/x-ndjson';

const handler: APIRoute = async ({ request, url }) => {
  // Built from the raw pathname so percent-encoding (shot codes, refs) survives untouched.
  const target = `${apiUrl()}${url.pathname.replace(/^\/api/, '')}${url.search}`;

  const headers = new Headers();
  for (const name of FORWARD_REQUEST) {
    const value = request.headers.get(name);
    if (value) headers.set(name, value);
  }
  if (devBypass()) {
    headers.set('authorization', `Bearer ${DEV_BYPASS_TOKEN}`);
  } else {
    const cookie = request.headers.get('cookie');
    if (cookie) headers.set('cookie', cookie);
  }

  const hasBody = request.method !== 'GET' && request.method !== 'HEAD';
  let upstream: Response;
  try {
    upstream = await fetch(target, {
      method: request.method,
      headers,
      body: hasBody ? await request.arrayBuffer() : undefined,
      redirect: 'manual',
      // Closing the tab (or aborting a streamed reply) closes the upstream stream too.
      signal: request.signal,
    });
  } catch {
    return new Response(
      JSON.stringify({
        type: 'about:blank',
        title: 'API unavailable',
        status: 502,
        code: 'api_unavailable',
      }),
      { status: 502, headers: { 'content-type': 'application/problem+json' } },
    );
  }

  const out = new Headers();
  for (const name of FORWARD_RESPONSE) {
    const value = upstream.headers.get(name);
    if (value) out.set(name, value);
  }
  // Deleting the account expires the sign-in cookies: one header each, never joined with commas.
  for (const cookie of upstream.headers.getSetCookie()) out.append('set-cookie', cookie);
  // Streams (server-sent events for the canvas, NDJSON for the assistant) reach the browser as they
  // are produced: the body is passed through as is and intermediaries are told not to buffer it.
  const type = (upstream.headers.get('content-type') ?? '').toLowerCase();
  if (type.startsWith('text/event-stream') || type.includes(NDJSON)) {
    out.set('cache-control', 'no-cache, no-transform');
    out.set('x-accel-buffering', 'no');
  }
  return new Response(upstream.body, { status: upstream.status, headers: out });
};

export const GET = handler;
export const POST = handler;
export const PUT = handler;
export const PATCH = handler;
export const DELETE = handler;
