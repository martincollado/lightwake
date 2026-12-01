// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import {
  afterFailedDeletion,
  BLOCKER_KEYS,
  blockerKey,
  confirmsAccount,
  teamTarget,
} from './accountDeletion.ts';
import { createApi } from './api.ts';
import { CATALOGUE, LOCALES } from './i18n/index.ts';

test('only the account email confirms the deletion', () => {
  assert.equal(confirmsAccount('  Ana@Example.org ', 'ana@example.org'), true);
  assert.equal(confirmsAccount('ana@example.or', 'ana@example.org'), false);
  assert.equal(confirmsAccount('', ''), false);
});

test('every blocker has words in both languages, and an unknown one has a fallback', () => {
  assert.equal(blockerKey('sole_owner'), 'sole_owner');
  assert.equal(blockerKey('something_new'), 'other');
  for (const locale of LOCALES) {
    for (const key of [...BLOCKER_KEYS, 'other' as const]) {
      assert.ok(CATALOGUE[locale].accountDeletion.blockers[key], `${locale} ${key}`);
    }
  }
});

test('only a workspace with other people offers its team screen', () => {
  const at = { workspace_id: 'w1', workspace_name: 'W' };
  assert.equal(teamTarget({ code: 'sole_owner', ...at }), 'w1');
  assert.equal(teamTarget({ code: 'subscription_active', ...at }), null);
});

test('the deletion sends the typed email and reads a 204', async () => {
  const seen: { url: string; method?: string; body?: unknown }[] = [];
  const api = createApi({
    base: 'http://api',
    fetch: async (url, init) => {
      seen.push({ url: String(url), method: init?.method, body: init?.body });
      return new Response(null, { status: 204 });
    },
  });
  await api.deleteAccount('ana@example.org');
  assert.deepEqual(seen, [
    { url: 'http://api/v1/me', method: 'DELETE', body: '{"confirm_email":"ana@example.org"}' },
  ]);
});

test('a failure only says «nothing was deleted» when that is known', async () => {
  const statusOf = (error: unknown) => (error as { status: number }).status;
  const answers = () => Promise.resolve({});
  const refuses = (status: number) => () => Promise.reject({ status });
  const never = () => Promise.reject(new Error('not asked'));
  assert.equal(await afterFailedDeletion(409, never, statusOf), 'refused');
  assert.equal(await afterFailedDeletion(422, never, statusOf), 'refused');
  assert.equal(await afterFailedDeletion(401, never, statusOf), 'deleted');
  assert.equal(await afterFailedDeletion(502, answers, statusOf), 'refused');
  assert.equal(await afterFailedDeletion(0, refuses(401), statusOf), 'deleted');
  assert.equal(await afterFailedDeletion(0, refuses(0), statusOf), 'unknown');
});
