// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import {
  bulkPlan,
  chunks,
  idsByProject,
  isBulkable,
  pruneSelection,
  RUN_CHUNK,
  toggle,
} from './spendBulk.ts';
import type { SpendRow } from './types.ts';

let n = 0;
const row = (over: Partial<SpendRow> = {}): SpendRow => ({
  id: `g${++n}`,
  project_id: 'p1',
  project_slug: 'promo',
  project_title: 'Promo',
  provider: 'gemini',
  model: null,
  kind: 'image',
  target: {},
  status: 'budgeted',
  external: false,
  estimated_cost: 0.04,
  actual_cost: null,
  cost_unit: 'USD',
  created_at: null,
  approved_at: null,
  error: null,
  ...over,
});

test('only rows of a project, of a kind the app runs, that have not run yet go in a set', () => {
  assert.equal(isBulkable(row()), true);
  assert.equal(isBulkable(row({ status: 'approved' })), true);
  assert.equal(isBulkable(row({ estimated_cost: null })), false); // the API refuses it
  assert.equal(isBulkable(row({ project_slug: null })), false); // no project route to call
  assert.equal(isBulkable(row({ kind: 'gear_specs' })), false); // its own runner
  assert.equal(isBulkable(row({ external: true, status: 'completed' })), false);
  for (const status of ['running', 'completed', 'failed', 'discarded'] as const)
    assert.equal(isBulkable(row({ status })), false, status);
});

test('the plan approves the budgeted, runs everything open and sums by kind', () => {
  const rows = [
    row({ kind: 'voice', estimated_cost: 0.3 }),
    row(),
    row(),
    row({ status: 'approved' }),
    row({ kind: 'music', estimated_cost: 0.5 }),
    row({ status: 'completed' }), // left out
  ];
  const plan = bulkPlan(rows);
  assert.equal(plan.rows.length, 5);
  assert.equal(plan.toApprove.length, 4);
  assert.equal(plan.alreadyApproved.length, 1);
  assert.equal(plan.approveCost, 0.88);
  assert.equal(plan.totalCost, 0.92);
  // fixed kind order (image, voice, music, sfx), not the screen order
  assert.deepEqual(plan.byKind, [
    { kind: 'image', count: 3, cost: 0.12 },
    { kind: 'voice', count: 1, cost: 0.3 },
    { kind: 'music', count: 1, cost: 0.5 },
  ]);
  assert.deepEqual(plan.units, ['USD']);
});

test('a plan over nothing open is empty and costs nothing', () => {
  const plan = bulkPlan([row({ status: 'completed' }), row({ status: 'discarded' })]);
  assert.equal(plan.rows.length, 0);
  assert.equal(plan.totalCost, 0);
  assert.deepEqual(plan.byKind, []);
});

test('one call per project, in screen order', () => {
  const a = row();
  const b = row({ project_slug: 'otro' });
  const c = row();
  const map = idsByProject([a, b, c, row({ project_slug: null })]);
  assert.deepEqual(
    [...map.entries()],
    [
      ['promo', [a.id, c.id]],
      ['otro', [b.id]],
    ],
  );
});

test('runs go one at a time', () => {
  assert.deepEqual(chunks([1, 2, 3], RUN_CHUNK), [[1], [2], [3]]);
  assert.deepEqual(chunks([1, 2, 3, 4, 5, 6, 7], 3), [[1, 2, 3], [4, 5, 6], [7]]);
  assert.deepEqual(chunks([], 3), []);
});

test('selection toggles and drops what can no longer go in a set', () => {
  const open = row();
  const done = row({ status: 'completed' });
  let selected = toggle(new Set(), open.id);
  selected = toggle(selected, done.id);
  assert.deepEqual([...pruneSelection(selected, [open, done])], [open.id]);
  assert.deepEqual([...toggle(selected, open.id)], [done.id]);
});
