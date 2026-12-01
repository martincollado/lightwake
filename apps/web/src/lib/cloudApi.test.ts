// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { CloudError } from './billing.ts';
import { cloudRequest, cloudUrl } from './cloudApi.ts';

type Call = { path: string; init: RequestInit };

function fake(status: number, body: unknown) {
  const calls: Call[] = [];
  const fetchFn = (async (path: string, init: RequestInit) => {
    calls.push({ path, init });
    return new Response(JSON.stringify(body), { status });
  }) as typeof fetch;
  return { calls, fetchFn };
}

test('every call carries the session cookie and the workspace header', async () => {
  const { calls, fetchFn } = fake(200, { ok: true });
  await cloudRequest('/cloud/usage', 'ws-1', {}, fetchFn);
  const call = calls[0];
  assert.equal(call?.path, '/cloud/usage');
  assert.equal(call?.init.credentials, 'same-origin');
  assert.equal(call?.init.method, 'GET');
  assert.deepEqual(call?.init.headers, { 'x-workspace-id': 'ws-1' });
  assert.equal(call?.init.body, undefined);
});

test('a body is sent as JSON', async () => {
  const { calls, fetchFn } = fake(200, { url: 'https://pay.example/s' });
  const url = await cloudUrl(
    '/billing/checkout/credits',
    'ws-1',
    { pack: 'pack-a', quantity: 1 },
    fetchFn,
  );
  assert.equal(url, 'https://pay.example/s');
  assert.equal(calls[0]?.init.method, 'POST');
  assert.equal(calls[0]?.init.body, JSON.stringify({ pack: 'pack-a', quantity: 1 }));
  assert.deepEqual(calls[0]?.init.headers, {
    'x-workspace-id': 'ws-1',
    'content-type': 'application/json',
  });
});

test('a failed call throws its status; a bad address is refused', async () => {
  for (const status of [401, 403, 409, 503]) {
    const { fetchFn } = fake(status, { detail: 'x' });
    await assert.rejects(
      cloudRequest('/cloud/usage', 'ws-1', {}, fetchFn),
      (e: unknown) => e instanceof CloudError && e.status === status,
    );
  }
  const bad = fake(200, { url: 'javascript:alert(1)' });
  await assert.rejects(cloudUrl('/billing/portal', 'ws-1', undefined, bad.fetchFn), CloudError);
});
