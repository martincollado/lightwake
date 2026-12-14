// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import {
  AUTH_RATE_LIMIT,
  admissionHooks,
  DEFAULT_TRUSTED_PROXIES,
  mayCreateUser,
  trustedProxies,
} from './admission.ts';

function fakeFetch(respond: (url: string, body: unknown) => Response | Promise<Response>) {
  const calls: { url: string; body: unknown }[] = [];
  const impl = (async (input: string | URL | Request, init?: RequestInit) => {
    const url = String(input);
    const body = JSON.parse(String(init?.body ?? 'null'));
    calls.push({ url, body });
    return respond(url, body);
  }) as typeof fetch;
  return { impl, calls };
}

test('asks the internal admission route of the API with the email', async () => {
  const { impl, calls } = fakeFetch(() => Response.json({ allowed: true }));
  assert.equal(await mayCreateUser('Ana@Example.com', impl, 'http://api:8000'), true);
  assert.deepEqual(calls, [
    { url: 'http://api:8000/internal/auth/admission', body: { email: 'Ana@Example.com' } },
  ]);
});

test('a stranger gets no login', async () => {
  const { impl } = fakeFetch(() => Response.json({ allowed: false }));
  assert.equal(await mayCreateUser('x@evil.test', impl, 'http://api'), false);
});

test('fails closed: an error answer, a strange body or an unreachable API mean no login', async () => {
  for (const respond of [
    () => new Response('nope', { status: 500 }),
    () => new Response('slow down', { status: 429 }),
    () => Response.json({ allowed: 'yes' }),
    () => new Response('<html>', { status: 200 }),
    () => {
      throw new TypeError('fetch failed');
    },
  ]) {
    const { impl } = fakeFetch(respond);
    assert.equal(await mayCreateUser('a@b.test', impl, 'http://api'), false);
  }
});

test('trusted proxies default to the private ranges and can be replaced', () => {
  assert.deepEqual(trustedProxies(undefined), DEFAULT_TRUSTED_PROXIES);
  assert.deepEqual(trustedProxies(' '), DEFAULT_TRUSTED_PROXIES);
  assert.deepEqual(trustedProxies('10.1.0.0/16, 203.0.113.7/32'), [
    '10.1.0.0/16',
    '203.0.113.7/32',
  ]);
});

test('rate limits are on explicitly and stricter where sign-ins start', () => {
  assert.equal(AUTH_RATE_LIMIT.enabled, true);
  assert.ok(AUTH_RATE_LIMIT.customRules['/sign-in/*'].max < AUTH_RATE_LIMIT.max);
  assert.ok(AUTH_RATE_LIMIT.customRules['/callback/*'].max < AUTH_RATE_LIMIT.max);
  assert.equal(AUTH_RATE_LIMIT.customRules['/get-session'], false);
});

test('inside Better Auth itself: a refused email leaves no user row, an admitted one gets it', async () => {
  const { betterAuth } = await import('better-auth');
  const { memoryAdapter } = await import('better-auth/adapters/memory');
  const db: Record<string, Record<string, unknown>[]> = {
    user: [],
    session: [],
    account: [],
    verification: [],
  };
  const { impl } = fakeFetch((_url, body) =>
    Response.json({ allowed: (body as { email: string }).email === 'invited@example.org' }),
  );
  const auth = betterAuth({
    baseURL: 'http://localhost:4321',
    secret: 'test-secret-test-secret-test-secret-0123',
    database: memoryAdapter(db),
    databaseHooks: admissionHooks(impl, 'http://api'),
    logger: { disabled: true },
  });
  const ctx = await auth.$context;
  const refused = await ctx.internalAdapter.createUser(
    {
      email: 'stranger@example.net',
      name: 'Stranger',
      emailVerified: true,
    },
    { method: 'magic-link' },
  );
  assert.equal(refused, null);
  assert.equal(db.user?.length, 0);
  const admitted = await ctx.internalAdapter.createUser(
    {
      email: 'invited@example.org',
      name: 'Invited',
      emailVerified: true,
    },
    { method: 'magic-link' },
  );
  assert.equal(admitted?.email, 'invited@example.org');
  assert.equal(db.user?.length, 1);
});

test('a refused admission tells the audit trail, an allowed one does not', async () => {
  const seen: unknown[] = [];
  const denied = fakeFetch(() => Response.json({ allowed: false }));
  const hooks = admissionHooks(denied.impl, 'http://api', (ctx: unknown) => {
    seen.push(ctx);
  });
  assert.equal(
    await hooks.user.create.before({ email: 'x@evil.test' }, { path: '/callback/google' }),
    false,
  );
  assert.deepEqual(seen, [{ path: '/callback/google' }]);
  const unexpected: unknown[] = [];
  const allowed = fakeFetch(() => Response.json({ allowed: true }));
  const open = admissionHooks(allowed.impl, 'http://api', (ctx: unknown) => {
    unexpected.push(ctx);
  });
  assert.deepEqual(await open.user.create.before({ email: 'a@b.test' }), {
    data: { email: 'a@b.test' },
  });
  assert.equal(unexpected.length, 0);
});
