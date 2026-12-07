// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import {
  anyActive,
  canRetry,
  isActive,
  type RunState,
  type RunStateName,
  retryClock,
  runProgress,
  runView,
} from './spendRun.ts';
import type { SpendRow } from './types.ts';

let n = 0;
const run = (state: RunStateName, over: Partial<RunState> = {}): RunState => ({
  run_id: 'r1',
  state,
  attempts: 0,
  retry_at: null,
  error: null,
  index: 0,
  size: 3,
  asset_id: null,
  ...over,
});
const row = (over: Partial<SpendRow> = {}): SpendRow => ({
  id: `g${++n}`,
  project_id: 'p1',
  project_slug: 'promo',
  project_title: 'Promo',
  provider: 'gemini',
  model: null,
  kind: 'image',
  target: {},
  status: 'approved',
  external: false,
  estimated_cost: 0.04,
  actual_cost: null,
  cost_unit: 'USD',
  created_at: null,
  approved_at: null,
  error: null,
  ...over,
});

test('a row is active while queued, generating or waiting after a rate limit', () => {
  assert.equal(isActive(row({ run: run('queued') })), true);
  assert.equal(isActive(row({ run: run('retrying') })), true);
  assert.equal(isActive(row({ status: 'running', run: run('generating') })), true);
  assert.equal(isActive(row({ status: 'running' })), true); // the single «Generar» call
  assert.equal(isActive(row({ run: run('stopped') })), false);
  assert.equal(isActive(row({ run: null })), false); // approved, never queued
  assert.equal(isActive(row({ status: 'completed', run: run('done') })), false);
  assert.equal(isActive(row({ status: 'discarded', run: run('queued') })), false);
  assert.equal(anyActive([row(), row({ run: run('queued') })]), true);
  assert.equal(anyActive([row(), row({ status: 'failed', run: run('failed') })]), false);
});

test('what a row shows: its run state, or nothing when its status already says it', () => {
  assert.equal(runView(row({ run: run('queued') })), 'queued');
  assert.equal(runView(row({ run: run('retrying') })), 'retrying');
  assert.equal(runView(row({ run: run('stopped') })), 'stopped');
  assert.equal(runView(row({ status: 'running' })), 'generating');
  assert.equal(runView(row({ status: 'completed', run: run('done') })), null);
  assert.equal(runView(row({ status: 'failed', run: run('failed') })), null);
  assert.equal(runView(row({ status: 'budgeted' })), null);
});

test('«7/23»: one line per run that still has work, discarded rows left out', () => {
  const rows = [
    row({ status: 'completed', run: run('done') }),
    row({ status: 'completed', run: run('done') }),
    row({ status: 'running', run: run('generating') }),
    row({ run: run('retrying') }),
    row({ status: 'failed', run: run('failed') }),
    row({ run: run('stopped') }),
    row({ status: 'discarded', run: run('queued') }),
    row({ status: 'completed', run: run('done', { run_id: 'r2' }) }), // r2 is over
    row({ status: 'budgeted' }),
  ];
  assert.deepEqual(runProgress(rows), [{ runId: 'r1', size: 6, done: 2, failed: 2, active: 2 }]);
  assert.deepEqual(runProgress(rows.filter((r) => r.run?.run_id === 'r2')), []);
});

test('«Reintentar» only for a failed row that cost nothing, by someone who may spend', () => {
  const failed = row({ status: 'failed', run: run('failed') });
  assert.equal(canRetry(failed, 'owner', true, true), true);
  assert.equal(canRetry(failed, 'editor', true, null), true); // unknown: the API decides
  assert.equal(canRetry(failed, 'editor', true, false), false); // owner-only rule
  assert.equal(canRetry(failed, 'viewer', true, true), false);
  assert.equal(canRetry(failed, 'owner', false, true), false); // network off
  assert.equal(canRetry({ ...failed, actual_cost: 0.04 }, 'owner', true, true), false); // charged
  assert.equal(canRetry({ ...failed, kind: 'gear_specs' }, 'owner', true, true), false);
  assert.equal(canRetry({ ...failed, project_slug: null }, 'owner', true, true), false);
  assert.equal(canRetry(row(), 'owner', true, true), false); // not failed
});

test('the next try reads as a clock time, and nothing when the API gave none', () => {
  const at = new Date(2026, 11, 7, 9, 5).toISOString();
  assert.equal(retryClock(at, 'es'), '09:05');
  assert.equal(retryClock(null, 'es'), null);
  assert.equal(retryClock('not a date', 'es'), null);
});
