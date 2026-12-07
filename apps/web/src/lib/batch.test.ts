// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import {
  type BatchOut,
  batchStep,
  groupByBatch,
  MAX_STYLE_REFERENCES,
  openImageIds,
  toggleReference,
} from './batch.ts';
import type { BudgetedGeneration } from './frames.ts';
import type { SpendRow } from './types.ts';

const item = (index: number, status: BudgetedGeneration['status']): BudgetedGeneration => ({
  id: `g${index}`,
  project_id: 'p',
  provider: 'gemini',
  model: null,
  kind: 'image',
  target: { shot: `1.${index + 1}`, batch_id: 'b1', batch_index: index, batch_size: 3 },
  status,
  estimated_cost: 0.04,
  actual_cost: null,
  cost_unit: 'USD',
  approved_at: null,
  error: null,
});

const batch = (...statuses: BudgetedGeneration['status'][]): BatchOut => ({
  batch_id: 'b1',
  count: statuses.length,
  provider: 'gemini',
  model: null,
  unit: 'USD',
  per_image: 0.04,
  estimated_total: 0.04 * statuses.length,
  references: [],
  counts: {},
  items: statuses.map((s, i) => item(i, s)),
});

test('a fresh batch offers the test and approves all of it', () => {
  const step = batchStep(batch('budgeted', 'budgeted', 'budgeted'));
  assert.equal(step.trialAvailable, true);
  assert.equal(step.trialCost, 0.04);
  assert.equal(step.generateCount, 3);
  assert.equal(step.remainingLabel, false);
  assert.ok(Math.abs(step.approveCost - 0.12) < 1e-9);
});

test('after the test only the rest is left, and the test cannot be repeated', () => {
  const step = batchStep(batch('completed', 'budgeted', 'budgeted'));
  assert.equal(step.trialAvailable, false);
  assert.equal(step.generateCount, 2);
  assert.equal(step.remainingLabel, true);
  assert.ok(Math.abs(step.approveCost - 0.08) < 1e-9);
});

test('approved but not generated images only need the run, not another approval', () => {
  const step = batchStep(batch('approved', 'approved', 'approved'));
  assert.equal(step.trialAvailable, false);
  assert.equal(step.approveCost, 0);
  assert.equal(step.generateCount, 3);
  assert.equal(step.remainingLabel, true);
});

test('a one-image batch has nothing to test first', () => {
  assert.equal(batchStep(batch('budgeted')).trialAvailable, false);
});

test('open images are what a cancel discards, never one the queue stopped', () => {
  assert.deepEqual(openImageIds(batch('completed', 'budgeted')), [item(1, 'budgeted').id]);
  assert.deepEqual(openImageIds(batch('completed', 'failed', 'discarded')), []);
  const stopped = batch('approved', 'approved');
  const run = (state: 'stopped') => ({
    run_id: 'r1',
    state,
    attempts: 1,
    retry_at: null,
    error: 'stopped: HTTP 403',
    index: 0,
    size: 2,
    asset_id: null,
  });
  stopped.items[0] = { ...(stopped.items[0] as BudgetedGeneration), run: run('stopped') };
  // approved with the network off (never queued) goes; the stopped one stays for Gasto
  assert.deepEqual(openImageIds(stopped), [item(1, 'approved').id]);
});

test('references toggle and never pass the limit', () => {
  assert.deepEqual(toggleReference([], 'a'), ['a']);
  assert.deepEqual(toggleReference(['a', 'b'], 'a'), ['b']);
  const full = Array.from({ length: MAX_STYLE_REFERENCES }, (_, i) => `r${i}`);
  assert.deepEqual(toggleReference(full, 'extra'), full);
});

const row = (id: string, patch: Partial<SpendRow> = {}): SpendRow => ({
  id,
  project_id: 'p',
  project_slug: 'demo',
  project_title: 'Demo',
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
  ...patch,
});

test('rows of one batch collapse into a group, in shot order, where the first one was', () => {
  const inBatch = (index: number, patch: Partial<SpendRow> = {}) =>
    row(`b${index}`, {
      target: { shot: `1.${index + 1}`, batch_id: 'B', batch_index: index, batch_size: 3 },
      ...patch,
    });
  const entries = groupByBatch([
    row('single-1'),
    inBatch(2, { status: 'completed', actual_cost: 0.04 }),
    row('single-2'),
    inBatch(0, { status: 'completed', actual_cost: 0.04 }),
    inBatch(1, { status: 'discarded' }),
  ]);
  assert.deepEqual(
    entries.map((e) => e.kind),
    ['row', 'batch', 'row'],
  );
  const group = entries[1];
  assert.ok(group && group.kind === 'batch');
  assert.deepEqual(
    group.rows.map((r) => r.id),
    ['b0', 'b1', 'b2'],
  );
  assert.equal(group.size, 3);
  assert.deepEqual(group.counts, { completed: 2, discarded: 1 });
  // the discarded image costs nothing in the totals
  assert.ok(Math.abs(group.estimated - 0.08) < 1e-9);
  assert.ok(Math.abs(group.actual - 0.08) < 1e-9);
});

test('rows without a batch stay single', () => {
  assert.deepEqual(
    groupByBatch([row('a'), row('b')]).map((e) => e.kind),
    ['row', 'row'],
  );
});
