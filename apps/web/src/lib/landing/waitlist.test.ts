// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { confirmWaitlist, fetchCatalogue, forgetCatalogue, joinWaitlist } from './cloud.ts';
import {
  cleanEmail,
  cleanToken,
  cleanTurnstileToken,
  confirmOutcome,
  isJoinOutcome,
  JOIN_STATUS,
  joinOutcome,
  readCapped,
} from './waitlist.ts';

test('an address is trimmed and has to look like one', () => {
  assert.equal(cleanEmail('  ana@example.com '), 'ana@example.com');
  assert.equal(cleanEmail('ana+rodaje@sub.example.org'), 'ana+rodaje@sub.example.org');
  for (const bad of [
    '',
    'ana',
    'ana@',
    'ana@example',
    '@example.com',
    'a b@example.com',
    'a@b@example.com',
  ])
    assert.equal(cleanEmail(bad), null, bad);
  assert.equal(cleanEmail(null), null);
  assert.equal(cleanEmail(42), null);
  assert.equal(cleanEmail(`${'a'.repeat(250)}@example.com`), null, 'too long');
});

test('a token is URL-safe and bounded', () => {
  assert.equal(cleanToken('abcDEF123_-abcDEF123'), 'abcDEF123_-abcDEF123');
  assert.equal(cleanToken('short'), null);
  assert.equal(cleanToken('has spaces in the token'), null);
  assert.equal(cleanToken('a'.repeat(300)), null);
  assert.equal(cleanToken(null), null);
});

test('the answer of the service becomes what the page says', () => {
  assert.equal(joinOutcome(202), 'sent');
  assert.equal(joinOutcome(200), 'sent');
  assert.equal(joinOutcome(422), 'invalid');
  assert.equal(joinOutcome(429), 'rate_limited');
  assert.equal(joinOutcome(500), 'unavailable');
  assert.equal(joinOutcome(404), 'unavailable', 'a service without a waitlist');
  assert.equal(joinOutcome(0), 'unavailable', 'no answer');
  assert.equal(confirmOutcome(200), 'confirmed');
  assert.equal(confirmOutcome(404), 'expired');
  assert.equal(confirmOutcome(410), 'expired');
  assert.equal(confirmOutcome(503), 'unavailable');
});

test('every outcome has an HTTP status, and only outcomes are outcomes', () => {
  assert.deepEqual(JOIN_STATUS, {
    sent: 202,
    invalid: 422,
    unverified: 403,
    rate_limited: 429,
    unavailable: 503,
  });
  assert.equal(isJoinOutcome('sent'), true);
  assert.equal(isJoinOutcome('toString'), false);
  assert.equal(isJoinOutcome(undefined), false);
});

type Call = { url: string; init: RequestInit | undefined };
const recorder = (status: number, body: unknown = {}) => {
  const calls: Call[] = [];
  const fetchFn = (async (url: string | URL | Request, init?: RequestInit) => {
    calls.push({ url: String(url), init });
    return new Response(JSON.stringify(body), { status });
  }) as typeof fetch;
  return { calls, fetchFn };
};

test('joining posts the address, the language and the visitor address to the service', async () => {
  const { calls, fetchFn } = recorder(202);
  const outcome = await joinWaitlist(
    'http://cloud:8000',
    { email: 'ana@example.com', locale: 'es', forwardedFor: '203.0.113.9' },
    fetchFn,
  );
  assert.equal(outcome, 'sent');
  assert.equal(calls.length, 1);
  assert.equal(calls[0]?.url, 'http://cloud:8000/cloud/waitlist');
  assert.equal(calls[0]?.init?.method, 'POST');
  assert.deepEqual(JSON.parse(String(calls[0]?.init?.body)), {
    email: 'ana@example.com',
    locale: 'es',
    source: 'landing',
  });
  assert.equal(
    (calls[0]?.init?.headers as Record<string, string> | undefined)?.['x-forwarded-for'],
    '203.0.113.9',
  );
});

test('a Turnstile token and the visitor address go to the service, which verifies them', async () => {
  const { calls, fetchFn } = recorder(403);
  const outcome = await joinWaitlist(
    'http://cloud:8000',
    {
      email: 'ana@example.com',
      locale: 'es',
      turnstileToken: 'XXXX.DUMMY.TOKEN.XXXX',
      connectingIp: '203.0.113.9',
    },
    fetchFn,
  );
  assert.equal(outcome, 'unverified');
  assert.equal(
    (JSON.parse(String(calls[0]?.init?.body)) as { turnstile_token?: string }).turnstile_token,
    'XXXX.DUMMY.TOKEN.XXXX',
  );
  assert.equal(
    (calls[0]?.init?.headers as Record<string, string> | undefined)?.['cf-connecting-ip'],
    '203.0.113.9',
  );
  assert.equal(cleanTurnstileToken('x'.repeat(2048))?.length, 2048);
  assert.equal(cleanTurnstileToken('x'.repeat(2049)), null);
  assert.equal(cleanTurnstileToken(undefined), null);
});

test('without a service nothing is called and nobody is told they joined', async () => {
  const { calls, fetchFn } = recorder(202);
  assert.equal(
    await joinWaitlist(null, { email: 'ana@example.com', locale: 'es' }, fetchFn),
    'unavailable',
  );
  assert.equal(await confirmWaitlist(null, 'abcDEF123_-abcDEF123', fetchFn), 'unavailable');
  assert.equal(await fetchCatalogue(null, fetchFn), null);
  assert.equal(calls.length, 0);
});

test('a service that does not answer is unavailable, not an error', async () => {
  const down = (async () => {
    throw new Error('connect ECONNREFUSED');
  }) as typeof fetch;
  assert.equal(
    await joinWaitlist('http://cloud:8000', { email: 'a@example.com', locale: 'en' }, down),
    'unavailable',
  );
  assert.equal(
    await confirmWaitlist('http://cloud:8000', 'abcDEF123_-abcDEF123', down),
    'unavailable',
  );
});

test('confirming posts the token', async () => {
  const { calls, fetchFn } = recorder(200);
  assert.equal(
    await confirmWaitlist('http://cloud:8000', 'abcDEF123_-abcDEF123', fetchFn),
    'confirmed',
  );
  assert.equal(calls[0]?.url, 'http://cloud:8000/cloud/waitlist/confirm');
  assert.deepEqual(JSON.parse(String(calls[0]?.init?.body)), { token: 'abcDEF123_-abcDEF123' });
});

test('the catalogue is kept a few minutes; a failure is retried sooner', async () => {
  forgetCatalogue();
  let clock = 1_000_000;
  const now = () => clock;
  const ok = recorder(200, { currency: 'eur', plans: [] });
  assert.deepEqual(await fetchCatalogue('http://cloud:8000', ok.fetchFn, now), {
    currency: 'eur',
    plans: [],
  });
  clock += 4 * 60_000;
  await fetchCatalogue('http://cloud:8000', ok.fetchFn, now);
  assert.equal(ok.calls.length, 1, 'still fresh');
  clock += 2 * 60_000;
  await fetchCatalogue('http://cloud:8000', ok.fetchFn, now);
  assert.equal(ok.calls.length, 2, 'stale after five minutes');

  forgetCatalogue();
  const bad = recorder(503);
  assert.equal(await fetchCatalogue('http://cloud:8000', bad.fetchFn, now), null);
  clock += 10_000;
  await fetchCatalogue('http://cloud:8000', bad.fetchFn, now);
  assert.equal(bad.calls.length, 1, 'a failure is not hammered');
  clock += 31_000;
  await fetchCatalogue('http://cloud:8000', bad.fetchFn, now);
  assert.equal(bad.calls.length, 2);
  forgetCatalogue();
});

test('a body over the limit is refused without being read whole', async () => {
  const post = (body: string, headers: Record<string, string> = {}) =>
    new Request('http://landing.test/lista-de-espera', { method: 'POST', body, headers });
  assert.equal(
    await readCapped(post('{"email":"ana@example.com"}'), 64),
    '{"email":"ana@example.com"}',
  );
  assert.equal(await readCapped(post('x'.repeat(65)), 64), null);
  assert.equal(await readCapped(post('x', { 'content-length': '9999' }), 64), null);
  assert.equal(await readCapped(new Request('http://landing.test/', { method: 'POST' }), 64), '');
});

test('concurrent readers share one refresh of the catalogue', async () => {
  forgetCatalogue();
  let calls = 0;
  const slow: typeof fetch = async () => {
    calls += 1;
    await new Promise((resolve) => setTimeout(resolve, 5));
    return Response.json({ n: calls });
  };
  const [a, b] = await Promise.all([
    fetchCatalogue('http://cloud.test', slow),
    fetchCatalogue('http://cloud.test', slow),
  ]);
  assert.equal(calls, 1);
  assert.deepEqual(a, b);
  forgetCatalogue();
});
