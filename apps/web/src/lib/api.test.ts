// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { ApiError, createApi, DEV_BYPASS_TOKEN, errorKind } from './api.ts';

const problem = (status: number, body: object) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { 'content-type': 'application/problem+json' },
  });

test('errorKind maps statuses to catalogue kinds', () => {
  assert.equal(errorKind(0), 'network');
  assert.equal(errorKind(401), 'unauthorized');
  assert.equal(errorKind(403), 'forbidden');
  assert.equal(errorKind(404), 'not_found');
  assert.equal(errorKind(409), 'conflict');
  assert.equal(errorKind(422), 'validation');
  assert.equal(errorKind(503), 'server');
  assert.equal(errorKind(418), 'unknown');
});

test('problem+json becomes an ApiError with code and title', async () => {
  const api = createApi({
    base: 'http://api',
    fetch: async () =>
      problem(404, { type: 't', title: 'Not here', status: 404, code: 'shot_not_found' }),
  });
  await assert.rejects(api.project('x'), (error: unknown) => {
    assert.ok(error instanceof ApiError);
    assert.equal(error.status, 404);
    assert.equal(error.code, 'shot_not_found');
    assert.equal(error.title, 'Not here');
    assert.equal(error.kind, 'not_found');
    return true;
  });
});

test('a non-JSON error body still yields an ApiError from the status', async () => {
  const api = createApi({
    base: 'http://api',
    fetch: async () => new Response('boom', { status: 500 }),
  });
  await assert.rejects(
    api.me(),
    (error: unknown) => error instanceof ApiError && error.kind === 'server',
  );
});

test('a failed connection is a status-0 network error', async () => {
  const api = createApi({
    base: 'http://api',
    fetch: async () => {
      throw new TypeError('fetch failed');
    },
  });
  await assert.rejects(
    api.me(),
    (error: unknown) => error instanceof ApiError && error.status === 0,
  );
});

test('requests carry auth headers, encode path segments and send JSON bodies', async () => {
  const seen: { url: string; init: RequestInit }[] = [];
  const api = createApi({
    base: 'http://api',
    headers: { authorization: `Bearer ${DEV_BYPASS_TOKEN}` },
    fetch: async (url, init) => {
      seen.push({ url: String(url), init: init ?? {} });
      return new Response(JSON.stringify({}), {
        status: 200,
        headers: { 'content-type': 'application/json' },
      });
    },
  });
  await api.putReality('my project', '1.1', { status: 'safe', note: null });
  await api.orderShots('p', ['1.2', '1.1']);
  assert.equal(seen[0]?.url, 'http://api/v1/projects/my%20project/shots/1.1/reality');
  assert.equal(seen[0]?.init.method, 'PUT');
  const headers = seen[0]?.init.headers as Record<string, string>;
  assert.equal(headers.authorization, 'Bearer dev-bypass-token');
  assert.equal(headers['content-type'], 'application/json');
  assert.equal(seen[1]?.init.body, JSON.stringify({ order: ['1.2', '1.1'] }));
});

test('a 204 answer resolves to undefined', async () => {
  const api = createApi({
    base: 'http://api',
    fetch: async () => new Response(null, { status: 204 }),
  });
  assert.equal(await api.patchProject('p', { title: 'x' }), undefined);
});

test('queued spend: run, retry and batch run post to the queue routes and read the 202', async () => {
  const seen: { url: string; init: RequestInit }[] = [];
  const api = createApi({
    base: 'http://api',
    fetch: async (url, init) => {
      seen.push({ url: String(url), init: init ?? {} });
      return new Response(
        JSON.stringify({ run_id: 'r1', queued: ['g1'], already: [], items: [] }),
        {
          status: 202,
          headers: { 'content-type': 'application/json' },
        },
      );
    },
  });
  const run = await api.runSet('promo', ['g1']);
  const retry = await api.retrySet('promo', ['g2']);
  await api.runBatch('promo', 'b1');
  assert.deepEqual([run.run_id, run.queued], ['r1', ['g1']]);
  assert.deepEqual(retry.already, []);
  assert.deepEqual(
    seen.map((s) => [s.init.method, s.url, s.init.body ?? null]),
    [
      ['POST', 'http://api/v1/projects/promo/generations/run', JSON.stringify({ ids: ['g1'] })],
      ['POST', 'http://api/v1/projects/promo/generations/retry', JSON.stringify({ ids: ['g2'] })],
      ['POST', 'http://api/v1/projects/promo/generations/batch/b1/run', null],
    ],
  );
});
