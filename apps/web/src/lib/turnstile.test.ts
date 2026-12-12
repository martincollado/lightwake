// SPDX-License-Identifier: AGPL-3.0-or-later
// Cloudflare's published test keys; siteverify is always a fake here (no network in tests).
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { betterAuth } from 'better-auth';
import { magicLink } from 'better-auth/plugins';
import {
  TURNSTILE_VERIFY_URL,
  turnstileConfig,
  turnstileGate,
  verifyTurnstile,
} from './turnstile.ts';

const SITE = '1x00000000000000000000AA';
const PASSES = '1x0000000000000000000000000000000AA';
const FAILS = '2x0000000000000000000000000000000AA';
const TOKEN = 'XXXX.DUMMY.TOKEN.XXXX';

/** Behaves like siteverify with the test secrets, and records what it was sent. */
function siteverify(calls: URLSearchParams[] = []): typeof fetch {
  return (async (url: string, init: RequestInit) => {
    assert.equal(url, TURNSTILE_VERIFY_URL);
    const body = init.body as URLSearchParams;
    calls.push(body);
    return Response.json(
      body.get('secret') === PASSES
        ? { success: true }
        : { success: false, 'error-codes': ['invalid-input-response'] },
    );
  }) as typeof fetch;
}
const down = (async () => {
  throw new TypeError('fetch failed');
}) as typeof fetch;

test('off unless both keys are set', () => {
  const read = (vars: Record<string, string>) => (name: string) => vars[name];
  assert.equal(turnstileConfig(read({})), null);
  assert.equal(turnstileConfig(read({ TURNSTILE_SITE_KEY: SITE })), null);
  assert.equal(turnstileConfig(read({ TURNSTILE_SECRET_KEY: PASSES })), null);
  assert.deepEqual(
    turnstileConfig(read({ TURNSTILE_SITE_KEY: SITE, TURNSTILE_SECRET_KEY: PASSES })),
    { siteKey: SITE, secretKey: PASSES },
  );
});

test('a valid token passes and the visitor address goes with it', async () => {
  const calls: URLSearchParams[] = [];
  assert.equal(await verifyTurnstile(PASSES, TOKEN, '203.0.113.7', siteverify(calls)), 'passed');
  assert.equal(calls[0]?.get('response'), TOKEN);
  assert.equal(calls[0]?.get('remoteip'), '203.0.113.7');
  await verifyTurnstile(PASSES, TOKEN, null, siteverify(calls));
  assert.equal(calls[1]?.has('remoteip'), false);
});

test('a refused token fails', async () => {
  assert.equal(await verifyTurnstile(FAILS, TOKEN, null, siteverify()), 'failed');
});

test('a missing or oversized token fails without asking Cloudflare', async () => {
  const calls: URLSearchParams[] = [];
  for (const token of [null, undefined, '', 'x'.repeat(2049)])
    assert.equal(await verifyTurnstile(PASSES, token, null, siteverify(calls)), 'failed');
  assert.equal(calls.length, 0);
});

test('a network failure, an error status or a bad secret is unavailable', async () => {
  assert.equal(await verifyTurnstile(PASSES, TOKEN, null, down), 'unavailable');
  const status = (async () => new Response('', { status: 500 })) as typeof fetch;
  assert.equal(await verifyTurnstile(PASSES, TOKEN, null, status), 'unavailable');
  const badSecret = (async () =>
    Response.json({ success: false, 'error-codes': ['invalid-input-secret'] })) as typeof fetch;
  assert.equal(await verifyTurnstile(PASSES, TOKEN, null, badSecret), 'unavailable');
});

/** A sign-in link request against a real Better Auth, with or without the gate. */
async function askForLink(secret: string | null, token: string | null, fetchFn = siteverify()) {
  const mailed: string[] = [];
  const auth = betterAuth({
    baseURL: 'http://localhost:4321',
    secret: 'test-secret-of-at-least-32-characters!!',
    plugins: [
      ...(secret ? [turnstileGate(secret, fetchFn)] : []),
      magicLink({ sendMagicLink: async ({ email }) => void mailed.push(email) }),
    ],
    logger: { disabled: true },
  });
  const response = await auth.handler(
    new Request('http://localhost:4321/api/auth/sign-in/magic-link', {
      method: 'POST',
      headers: {
        'content-type': 'application/json',
        origin: 'http://localhost:4321',
        ...(token ? { 'x-captcha-response': token } : {}),
      },
      body: JSON.stringify({ email: 'ana@example.com' }),
    }),
  );
  const body = (await response.json().catch(() => null)) as { code?: string } | null;
  return { status: response.status, code: body?.code, mailed: mailed.length };
}

test('the sign-in link is mailed only after a passed check', async () => {
  assert.deepEqual(await askForLink(PASSES, TOKEN), { status: 200, code: undefined, mailed: 1 });
  assert.deepEqual(await askForLink(FAILS, TOKEN), {
    status: 403,
    code: 'CAPTCHA_FAILED',
    mailed: 0,
  });
  assert.deepEqual(await askForLink(PASSES, null), {
    status: 403,
    code: 'CAPTCHA_FAILED',
    mailed: 0,
  });
  assert.deepEqual(await askForLink(PASSES, TOKEN, down), {
    status: 503,
    code: 'CAPTCHA_UNAVAILABLE',
    mailed: 0,
  });
});

test('without keys the link needs no token and Cloudflare is not asked', async () => {
  assert.deepEqual(await askForLink(null, null, down), {
    status: 200,
    code: undefined,
    mailed: 1,
  });
});
