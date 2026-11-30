// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { createApi } from './api.ts';
import {
  createConform,
  dropIndex,
  durationGap,
  formatClock,
  groupMontage,
  groupOrder,
  listTakes,
  missingShots,
  montageCopy,
  montageSeconds,
  moveInGroup,
  moveItem,
  nextRating,
  orderFillingGap,
  orderReplacing,
  partPlans,
  poolAction,
  putMontage,
  repeatedShots,
  sortPool,
  splitTakes,
  type Take,
} from './montage.ts';

const take = (id: string, patch: Partial<Take> = {}): Take => ({
  id,
  shot: null,
  clip_name: `${id}.mov`,
  in_s: 0,
  out_s: 2,
  duration_s: 2,
  rating: 0,
  best: false,
  note: null,
  metaphor: null,
  thumbnail_asset_id: null,
  montage_pos: null,
  ...patch,
});

test('splitTakes orders the montage by position and leaves the rest in the pool', () => {
  const { montage, pool } = splitTakes([
    take('a', { best: true, montage_pos: 1 }),
    take('b'),
    take('c', { best: true, montage_pos: 0 }),
    take('d', { best: true, montage_pos: null }),
  ]);
  assert.deepEqual(
    montage.map((t) => t.id),
    ['c', 'a'],
  );
  assert.deepEqual(
    pool.map((t) => t.id),
    ['b', 'd'],
  );
});

test('moveItem moves, clamps and does not mutate', () => {
  const input = ['a', 'b', 'c', 'd'];
  assert.deepEqual(moveItem(input, 0, 2), ['b', 'c', 'a', 'd']);
  assert.deepEqual(moveItem(input, 3, 0), ['d', 'a', 'b', 'c']);
  assert.deepEqual(moveItem(input, 1, 99), ['a', 'c', 'd', 'b']);
  assert.deepEqual(moveItem(input, 2, 2), input);
  assert.deepEqual(input, ['a', 'b', 'c', 'd']);
});

test('dropIndex accounts for the card leaving its old place', () => {
  assert.equal(dropIndex(0, 2, 'before'), 1);
  assert.equal(dropIndex(0, 2, 'after'), 2);
  assert.equal(dropIndex(3, 1, 'before'), 1);
  assert.equal(dropIndex(3, 1, 'after'), 2);
  assert.equal(dropIndex(1, 1, 'after'), 1);
});

test('nextRating toggles off on the same star and stays in range', () => {
  assert.equal(nextRating(0, 3), 3);
  assert.equal(nextRating(3, 3), 0);
  assert.equal(nextRating(3, 5), 5);
  assert.equal(nextRating(0, 9), 5);
});

test('montageSeconds adds the takes', () => {
  assert.equal(montageSeconds([take('a', { duration_s: 1.5 }), take('b', { duration_s: 2 })]), 3.5);
});

test('both languages have the same keys', () => {
  assert.deepEqual(Object.keys(montageCopy('en')).sort(), Object.keys(montageCopy('es')).sort());
});

test('API calls hit the montage routes with the right verbs', async () => {
  const seen: { url: string; method: string; body: string | null }[] = [];
  const fetchStub = (async (url: string, init?: RequestInit) => {
    seen.push({
      url,
      method: init?.method ?? 'GET',
      body: typeof init?.body === 'string' ? init.body : null,
    });
    return new Response(JSON.stringify([]), { status: 200 });
  }) as typeof fetch;
  const api = createApi({ base: '/api', fetch: fetchStub });
  await listTakes(api, 'mi proyecto');
  await putMontage(api, 'p', ['x', 'y']);
  await createConform(api, 'p');
  assert.deepEqual(
    seen.map((s) => [s.method, s.url]),
    [
      ['GET', '/api/v1/projects/mi%20proyecto/takes'],
      ['PUT', '/api/v1/projects/p/montage'],
      ['POST', '/api/v1/projects/p/montage/conform'],
    ],
  );
  assert.equal(seen[1]?.body, JSON.stringify({ take_ids: ['x', 'y'] }));
});

test('partPlans sums the timed shots of each part, in part order', () => {
  const plans = partPlans({
    parts: [
      { order: 2, name: 'Lo que queda' },
      { order: 1, name: 'La bajamar' },
      { order: 3, name: 'Sin tiempos' },
    ],
    shots: [
      { code: '1.1', start_s: 0, end_s: 20 },
      { code: '1.2', start_s: 20, end_s: 50 },
      { code: '2.1', start_s: 50, end_s: 120 },
      { code: '2.2', start_s: null, end_s: null },
      { code: '3.1', start_s: 10, end_s: 5 },
    ],
  });
  assert.deepEqual(
    plans.map(({ shots: _, ...p }) => p),
    [
      { order: 1, name: 'La bajamar', target_s: 50 },
      { order: 2, name: 'Lo que queda', target_s: 70 },
      { order: 3, name: 'Sin tiempos', target_s: null },
    ],
  );
  assert.deepEqual(
    plans[1]?.shots?.map((x) => [x.code, x.target_s]),
    [
      ['2.1', 70],
      ['2.2', null],
    ],
  );
});

test('groupMontage keeps montage order inside each part and puts loose takes last', () => {
  const parts = [
    { order: 1, name: 'A', target_s: null },
    { order: 2, name: 'B', target_s: null },
  ];
  const m = [
    take('x', { shot: '2.1', duration_s: 3 }),
    take('y', { shot: null }),
    take('z', { shot: '1.4' }),
    take('w', { shot: '2.2' }),
    take('v', { shot: '9.1' }),
  ];
  const groups = groupMontage(m, parts);
  assert.deepEqual(
    groups.map((g) => [g.key, g.takes.map((t) => t.id)]),
    [
      ['p1', ['z']],
      ['p2', ['x', 'w']],
      ['none', ['y', 'v']],
    ],
  );
  assert.equal(groups[1]?.seconds, 5);
  assert.deepEqual(groupOrder(groups), ['z', 'x', 'w', 'y', 'v']);
  assert.deepEqual(moveInGroup(groups, 'p2', 0, 1), ['z', 'w', 'x', 'y', 'v']);
  assert.deepEqual(moveInGroup(groups, 'p2', 1, 5), ['z', 'x', 'w', 'y', 'v']);
});

test('formatClock reads like a timeline and never shows 60 seconds', () => {
  assert.equal(formatClock(102), '1:42');
  assert.equal(formatClock(6.24, true), '0:06.2');
  assert.equal(formatClock(59.96, true), '1:00.0');
  assert.equal(formatClock(119.6), '2:00');
  assert.equal(formatClock(-3), '0:00');
});

test('durationGap says what is missing or over, and nothing without a target', () => {
  assert.equal(durationGap(100, null), null);
  assert.equal(durationGap(100, 0), null);
  assert.deepEqual(durationGap(102, 120), { target: 120, missing: 18, over: 0, ratio: 0.85 });
  assert.deepEqual(durationGap(130, 120), { target: 120, missing: 0, over: 10, ratio: 1 });
});

test('sortPool orders by part, shot and clip, with takes without a shot last', () => {
  const sorted = sortPool([
    take('a', { shot: '2.1', clip_name: 'B.mov' }),
    take('b', { shot: null, clip_name: 'A.mov' }),
    take('c', { shot: '1.10', clip_name: 'Z.mov' }),
    take('d', { shot: '1.2', clip_name: 'Y.mov' }),
    take('e', { shot: '2.1', clip_name: 'A.mov' }),
  ]);
  assert.deepEqual(
    sorted.map((t) => t.id),
    ['d', 'c', 'e', 'a', 'b'],
  );
});

test('a shot without a chosen take shows as a gap in its place and counts apart', () => {
  const [p1] = partPlans({
    parts: [{ order: 1, name: 'A' }],
    shots: [
      { code: '1.1', start_s: 0, end_s: 6 },
      { code: '1.2', start_s: 6, end_s: 18 },
      { code: '1.3', start_s: 18, end_s: 30 },
      { code: '1.4', start_s: null, end_s: null },
    ],
  });
  const groups = groupMontage(
    [take('a', { shot: '1.1' }), take('c', { shot: '1.3' })],
    p1 ? [p1] : [],
  );
  const g = groups[0];
  assert.ok(g);
  assert.deepEqual(
    g.slots.map((s) => (s.kind === 'take' ? s.take.id : `gap ${s.shot.code}`)),
    ['a', 'gap 1.2', 'c', 'gap 1.4'],
  );
  assert.equal(g.gapSeconds, 12);
  assert.deepEqual(missingShots(groups), ['1.2', '1.4']);
  assert.deepEqual(orderFillingGap(groups, 'b', '1.2'), ['a', 'b', 'c']);
  assert.deepEqual(orderFillingGap(groups, 'z', null), ['a', 'c', 'z']);
  assert.deepEqual(orderReplacing(groups, 'c', 'c2'), ['a', 'c2']);
});

test('a part with no chosen take still shows its gaps', () => {
  const plans = [
    { order: 1, name: 'A', target_s: 5, shots: [{ code: '1.1', order: 1, target_s: 5 }] },
  ];
  const groups = groupMontage([], plans);
  assert.equal(groups.length, 1);
  assert.deepEqual(missingShots(groups), ['1.1']);
});

test('poolAction fills a gap, replaces the one chosen take, or adds', () => {
  const chosen = take('cur', { shot: '1.1', best: true, montage_pos: 0 });
  const twice = [take('x', { shot: '2.1' }), take('y', { shot: '2.1' })];
  assert.deepEqual(poolAction(take('n', { shot: '1.2' }), [chosen]), { kind: 'use' });
  assert.deepEqual(poolAction(take('n', { shot: '1.1' }), [chosen]), {
    kind: 'replace',
    current: chosen,
  });
  assert.deepEqual(poolAction(take('n', { shot: '2.1' }), twice), { kind: 'add' });
  assert.deepEqual(poolAction(take('n'), [chosen]), { kind: 'add' });
});

test('repeatedShots lists the shots chosen more than once', () => {
  const take = (id: string, shot: string | null) => ({ id, shot }) as unknown as Take;
  const montage = [
    take('a', '1.1'),
    take('b', '2.2'),
    take('c', '2.2'),
    take('d', null),
    take('e', null),
  ];
  assert.deepEqual([...repeatedShots(montage)], [['2.2', 2]]);
  assert.equal(repeatedShots([take('a', '1.1')]).size, 0);
});
