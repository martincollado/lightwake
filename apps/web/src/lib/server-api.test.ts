// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { callerHeaders } from './server-api.ts';

test('the edge request id, the forwarded chain and the user agent reach the API', () => {
  const h = callerHeaders(
    new Headers({
      'x-request-id': 'edge-req-12345678',
      'x-forwarded-for': '198.51.100.7, 10.0.0.2',
      'user-agent': 'Mozilla/5.0',
      cookie: 'secret=1',
    }),
  );
  assert.deepEqual(h, {
    'x-request-id': 'edge-req-12345678',
    'x-forwarded-for': '198.51.100.7, 10.0.0.2',
    'user-agent': 'Mozilla/5.0',
  });
});

test('a missing or malformed request id is replaced by a fresh one', () => {
  const a = callerHeaders(new Headers({ 'x-request-id': 'bad id' }))['x-request-id'] ?? '';
  const b = callerHeaders(new Headers())['x-request-id'] ?? '';
  assert.match(a, /^[0-9a-f-]{36}$/);
  assert.match(b, /^[0-9a-f-]{36}$/);
  assert.notEqual(a, b);
});
