// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import {
  groupRows,
  kindCounts,
  NO_FILTERS,
  redoneBy,
  retryCost,
  retryPlans,
  segments,
  tabCounts,
  tabOf,
  visibleIds,
} from './spendList.ts';
import type { SpendRow } from './types.ts';

const A = 'aaaa';
const B = 'bbbb';

function row(id: string, over: Partial<SpendRow> = {}): SpendRow {
  return {
    id,
    project_id: 'p1',
    project_slug: 'faro',
    project_title: 'Faro',
    provider: 'gemini',
    model: 'flash',
    kind: 'image',
    target: {},
    status: 'budgeted',
    external: false,
    estimated_cost: 0.075,
    actual_cost: null,
    cost_unit: 'USD',
    created_at: '2031-05-03T10:00:00+00:00',
    approved_at: null,
    error: null,
    retry: { aspect_ratio: '16:9', reference_asset_ids: [] },
    ...over,
  };
}

const shot = (code: string, batch: string, index: number, size: number) => ({
  shot: code,
  batch_id: batch,
  batch_index: index,
  batch_size: size,
});

// batch A (10:00): 2.3 done, 2.5 failed, 2.6 failed. batch B (10:10) re-does 2.5 only.
const rows = [
  row('b0', {
    target: shot('2.5', B, 0, 1),
    created_at: '2031-05-03T10:10:00+00:00',
    redo_of: { id: 'a1', batch_id: A, created_at: '2031-05-03T10:00:00+00:00' },
  }),
  row('v1', {
    kind: 'voice',
    provider: 'elevenlabs',
    status: 'completed',
    created_at: '2031-05-03T10:05:00+00:00',
    retry: null,
  }),
  row('a0', { target: shot('2.3', A, 0, 3), status: 'completed', actual_cost: 0.074 }),
  row('a1', { target: shot('2.5', A, 1, 3), status: 'failed', error: 'x' }),
  row('a2', { target: shot('2.6', A, 2, 3), status: 'failed', error: 'x' }),
];

test('tabOf reads the status; a discarded row only shows under all', () => {
  assert.equal(tabOf({ status: 'budgeted' }), 'pending');
  assert.equal(tabOf({ status: 'approved' }), 'pending');
  // waiting in the worker queue (E2E-08) is under way, not pending
  const queued = {
    run_id: 'r',
    state: 'queued',
    attempts: 0,
    retry_at: null,
    error: null,
  } as const;
  assert.equal(
    tabOf({ status: 'approved', run: { ...queued, index: 0, size: 1, asset_id: null } }),
    'running',
  );
  assert.equal(
    tabOf({
      status: 'approved',
      run: { ...queued, state: 'stopped', index: 0, size: 1, asset_id: null },
    }),
    'pending',
  );
  assert.equal(tabOf({ status: 'running' }), 'running');
  assert.equal(tabOf({ status: 'completed' }), 'done');
  assert.equal(tabOf({ status: 'failed' }), 'failed');
  assert.equal(tabOf({ status: 'discarded' }), null);
});

test('tab counts follow the kind filter, kind counts are the whole month', () => {
  assert.deepEqual(tabCounts(rows, NO_FILTERS), {
    all: 5,
    pending: 1,
    running: 0,
    done: 2,
    failed: 2,
  });
  const imagesOnly = { ...NO_FILTERS, hiddenKinds: new Set(['voice'] as const) };
  assert.equal(tabCounts(rows, imagesOnly).done, 1);
  assert.deepEqual(kindCounts(rows), { image: 4, voice: 1, music: 0, sfx: 0, other: 0 });
});

test('a row kept on screen stays visible after its status leaves the tab', () => {
  const failedTab = { ...NO_FILTERS, tab: 'failed' as const };
  assert.deepEqual([...visibleIds(rows, failedTab)].sort(), ['a1', 'a2']);
  const after = rows.map((r) => (r.id === 'a2' ? { ...r, status: 'running' as const } : r));
  assert.deepEqual([...visibleIds(after, failedTab)], ['a1']);
  assert.deepEqual([...visibleIds(after, failedTab, new Set(['a1', 'a2']))].sort(), ['a1', 'a2']);
  assert.deepEqual([...visibleIds(rows, { ...NO_FILTERS, batch: B })], ['b0']);
});

test('groups: newest first, a batch in its own order, with what it re-does and what is left', () => {
  const groups = groupRows(rows);
  assert.deepEqual(
    groups.map((g) => g.key),
    [`batch:${B}`, 'loose:p1:audio', `batch:${A}`],
  );
  const a = groups[2];
  assert.ok(a);
  assert.deepEqual(
    a.rows.map((r) => r.id),
    ['a0', 'a1', 'a2'],
  );
  assert.equal(a.size, 3);
  assert.equal(a.redone, 1); // 2.5 is re-done in batch B
  assert.deepEqual(
    a.retryable.map((r) => r.id),
    ['a2'],
  );
  assert.deepEqual(segments(a), [
    { status: 'completed', n: 1 },
    { status: 'failed', n: 2 },
  ]);
  assert.ok(Math.abs(a.estimated - 0.225) < 1e-9);
  const b = groups[0];
  assert.deepEqual(b?.redoes, [{ batchId: A, createdAt: '2031-05-03T10:00:00+00:00' }]);
  assert.deepEqual(
    redoneBy(groups, A).map((g) => g.batchId),
    [B],
  );
});

test('a status change never moves a group or a row', () => {
  const before = groupRows(rows).map((g) => g.rows.map((r) => r.id));
  const after = groupRows(
    rows.map((r) => (r.id === 'b0' ? { ...r, status: 'completed' as const } : r)),
  ).map((g) => g.rows.map((r) => r.id));
  assert.deepEqual(after, before);
});

test('retry budgets each shot once, split by how it was made', () => {
  const failed = [
    row('x1', { target: { shot: '1.1' }, status: 'failed' }),
    row('x2', { target: { shot: '1.1' }, status: 'failed' }),
    row('x3', {
      target: { shot: '1.2' },
      status: 'failed',
      retry: { aspect_ratio: '9:16', reference_asset_ids: ['r2', 'r1'] },
    }),
    row('x4', { target: {}, status: 'failed', retry: null }),
  ];
  const plans = retryPlans(failed);
  assert.equal(plans.length, 2);
  assert.deepEqual(plans[0]?.shots, ['1.1']);
  assert.deepEqual(plans[1]?.reference_asset_ids, ['r1', 'r2']);
  assert.equal(plans[1]?.aspect_ratio, '9:16');
  assert.equal(retryCost(failed), 0.15);
});
