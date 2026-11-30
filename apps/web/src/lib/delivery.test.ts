// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import {
  commentTooLong,
  countFavorites,
  DELIVERY,
  dossierUrl,
  fetchPublicView,
  frameUrl,
  groupByPart,
  markShot,
  type PublicShot,
  ShareError,
  shareErrorKind,
  shareLink,
  shouldPollDossiers,
  withMark,
} from './delivery.ts';
import { keyPaths } from './i18n/index.ts';

const shot = (code: string, order: number, over: Partial<PublicShot> = {}): PublicShot => ({
  code,
  part: { order, name: `Part ${order}` },
  what: 'x',
  site: null,
  has_frame: false,
  favorite: false,
  comment: null,
  ...over,
});

test('both languages of the delivery copy have the same keys and placeholders', () => {
  assert.deepEqual(keyPaths(DELIVERY.en), keyPaths(DELIVERY.es));
  const flatten = (value: unknown, path = ''): [string, string][] =>
    typeof value === 'string'
      ? [[path, value]]
      : Object.entries(value as object).flatMap(([k, v]) => flatten(v, path ? `${path}.${k}` : k));
  const vars = (s: string) =>
    [...s.matchAll(/\{(\w+)\}/g)]
      .map((m) => m[1])
      .sort()
      .join(',');
  const es = new Map(flatten(DELIVERY.es));
  for (const [path, value] of flatten(DELIVERY.en)) {
    assert.notEqual(value.trim(), '', `empty en:${path}`);
    assert.equal(vars(value), vars(es.get(path) ?? ''), `placeholders differ at ${path}`);
  }
});

test('the link is built from the origin and never doubles slashes', () => {
  assert.equal(
    shareLink('https://app.example.org', 'shr_ab_cd'),
    'https://app.example.org/c/shr_ab_cd',
  );
  assert.equal(
    shareLink('https://app.example.org/', 'shr_ab_cd'),
    'https://app.example.org/c/shr_ab_cd',
  );
});

test('urls are encoded', () => {
  assert.equal(dossierUrl('a b', 'id/1'), '/api/v1/projects/a%20b/dossier/id%2F1/download');
  assert.equal(frameUrl('shr_a_b', '1.2'), '/api/v1/share/shr_a_b/frames/1.2');
});

test('status codes map to what the client page says', () => {
  assert.equal(shareErrorKind(404), 'not_found');
  assert.equal(shareErrorKind(410), 'gone');
  assert.equal(shareErrorKind(429), 'busy');
  assert.equal(shareErrorKind(422), 'invalid');
  assert.equal(shareErrorKind(500), 'failed');
});

test('shots group by part in order and favourites are counted', () => {
  const shots = [shot('1.1', 1), shot('1.2', 1, { favorite: true }), shot('2.1', 2)];
  const groups = groupByPart(shots);
  assert.deepEqual(
    groups.map((g) => [g.part.order, g.shots.map((s) => s.code)]),
    [
      [1, ['1.1', '1.2']],
      [2, ['2.1']],
    ],
  );
  assert.equal(countFavorites(shots), 1);
});

test('withMark changes one shot and leaves the rest alone', () => {
  const shots = [shot('1.1', 1), shot('1.2', 1)];
  const next = withMark(shots, '1.2', { favorite: true, comment: 'ok' });
  assert.equal(next[0], shots[0]);
  assert.deepEqual([next[1]?.favorite, next[1]?.comment], [true, 'ok']);
});

test('comments over 500 characters are flagged, whitespace excluded', () => {
  assert.equal(commentTooLong(`${' '.repeat(10)}${'x'.repeat(500)}`), false);
  assert.equal(commentTooLong('x'.repeat(501)), true);
});

test('dossiers are polled only while one is pending', () => {
  const row = (status: 'pending' | 'running' | 'done' | 'failed') => ({
    id: status,
    kind: 'dossier_pdf',
    status,
    asset_id: null,
    error: null,
    created_at: null,
  });
  assert.equal(shouldPollDossiers([row('done'), row('failed')]), false);
  assert.equal(shouldPollDossiers([row('done'), row('running')]), true);
});

test('public calls carry no credentials or referrer, and turn statuses into ShareError', async () => {
  const seen: RequestInit[] = [];
  const answer = (status: number, body: unknown = {}) =>
    (async (_url: string | URL | Request, init?: RequestInit) => {
      seen.push(init ?? {});
      return new Response(JSON.stringify(body), { status });
    }) as typeof fetch;

  const view = {
    project: { title: 'T', subtitle: null, language: 'es' },
    expires_at: 'x',
    shots: [],
  };
  assert.deepEqual(await fetchPublicView('shr_a_b', answer(200, view)), view);
  assert.equal(seen[0]?.credentials, 'omit');
  assert.equal(seen[0]?.referrerPolicy, 'no-referrer');

  for (const [status, kind] of [
    [404, 'not_found'],
    [410, 'gone'],
    [429, 'busy'],
  ] as const) {
    await assert.rejects(fetchPublicView('shr_a_b', answer(status)), (e: unknown) => {
      return e instanceof ShareError && e.kind === kind;
    });
  }
  const failing = (async () => {
    throw new TypeError('offline');
  }) as typeof fetch;
  await assert.rejects(markShot('shr_a_b', '1.1', { favorite: true }, failing), (e: unknown) => {
    return e instanceof ShareError && e.kind === 'failed';
  });
});
