// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { getPost, isSlug, listPosts, minuteNow, query } from './sanity.ts';

const sanity = { projectId: 'demo1234', dataset: 'production' };

function fake(response: () => Response | Promise<Response>) {
  const calls: URL[] = [];
  const fetcher = (async (input: URL) => {
    calls.push(input);
    return response();
  }) as unknown as typeof fetch;
  return { calls, fetcher };
}

test('queries the API CDN with JSON-encoded parameters and no token', async () => {
  const { calls, fetcher } = fake(() => Response.json({ result: { items: [], total: 0 } }));
  const read = await listPosts(sanity, { page: 2, category: 'casos' }, fetcher);
  assert.deepEqual(read, { ok: true, data: { items: [], total: 0 } });
  const url = calls[0];
  assert.ok(url);
  assert.equal(url.host, 'demo1234.apicdn.sanity.io');
  assert.equal(url.pathname, '/v2024-01-01/data/query/production');
  assert.equal(url.searchParams.get('$category'), '"casos"');
  assert.equal(url.searchParams.get('$from'), '10');
  // only what is published and dated now or earlier
  assert.match(url.searchParams.get('query') ?? '', /!\(_id in path\("drafts\.\*\*"\)\)/);
  assert.match(url.searchParams.get('query') ?? '', /dateTime\(publishedAt\) <= dateTime\(\$now\)/);
  assert.match(url.searchParams.get('$now') ?? '', /^"\d{4}-\d\d-\d\dT\d\d:\d\d:00Z"$/);
});

test('a failure is told apart from an empty answer', async () => {
  assert.deepEqual(
    await query(sanity, '*', {}, fake(() => new Response('no', { status: 500 })).fetcher),
    { ok: false },
  );
  assert.deepEqual(await query(sanity, '*', {}, fake(() => Response.json({})).fetcher), {
    ok: false,
  });
  const boom = fake(() => {
    throw new TypeError('network');
  });
  assert.deepEqual(await query(sanity, '*', {}, boom.fetcher), { ok: false });
  const empty = await query(sanity, '*', {}, fake(() => Response.json({ result: [] })).fetcher);
  assert.deepEqual(empty, { ok: true, data: [] });
});

test('a missing article is a null post, not a failure', async () => {
  const read = await getPost(
    sanity,
    'nada',
    fake(() => Response.json({ result: { post: null, more: [] } })).fetcher,
  );
  assert.deepEqual(read, { ok: true, data: { post: null, more: [] } });
});

test('isSlug accepts what the console writes and nothing else', () => {
  assert.ok(isSlug('marea-baja-2'));
  for (const bad of [undefined, '', 'Marea', 'a--b', '-a', 'a b', '../x', 'a'.repeat(201)])
    assert.equal(isSlug(bad), false, String(bad));
});

test('now is the end of the current minute, so the CDN cache key turns every minute', () => {
  assert.equal(minuteNow(new Date('2026-12-03T14:22:59.999Z')), '2026-12-03T14:23:00Z');
  // an article stamped at 14:22:05 is visible at 14:22:06, not only from 14:23
  assert.ok('2026-12-03T14:22:05Z' <= minuteNow(new Date('2026-12-03T14:22:06Z')));
  assert.equal(minuteNow(new Date('2026-12-31T23:59:30Z')), '2027-01-01T00:00:00Z');
});
