// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import {
  approvesAndRuns,
  bulkPlan,
  chunks,
  classifyFailure,
  idsByProject,
  isBulkable,
  lacksProvider,
  providerName,
  pruneSelection,
  readyFrom,
  SET_MAX,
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

test('an approved row the worker already has is not offered again', () => {
  const run = (state: 'queued' | 'retrying' | 'stopped' | 'done') => ({
    run_id: 'r1',
    state,
    attempts: 0,
    retry_at: null,
    error: null,
    index: 0,
    size: 1,
    asset_id: null,
  });
  assert.equal(isBulkable(row({ status: 'approved', run: run('queued') })), false);
  assert.equal(isBulkable(row({ status: 'approved', run: run('retrying') })), false);
  // a run the worker stopped (a refused key) leaves the row approved: it can go again
  assert.equal(isBulkable(row({ status: 'approved', run: run('stopped') })), true);
  assert.equal(isBulkable(row({ status: 'approved', run: null })), true);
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

test('calls are split in lists of at most the size', () => {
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

test('a provider that cannot run now stays out of the plan, and the plan says so', () => {
  const ready = new Set(['gemini']);
  const frame = row();
  const voice = row({ kind: 'voice', provider: 'elevenlabs', estimated_cost: 0.0148 });
  const music = row({
    kind: 'music',
    provider: 'elevenlabs',
    status: 'approved',
    estimated_cost: 0.09,
  });
  assert.equal(lacksProvider(voice, ready), true);
  assert.equal(lacksProvider(voice, null), false); // unknown leaves nobody out
  assert.equal(lacksProvider(row({ provider: 'elevenlabs', status: 'completed' }), ready), false);
  const plan = bulkPlan([frame, voice, music], ready);
  // what is counted and shown is exactly what gets approved and run
  assert.deepEqual(
    plan.rows.map((r) => r.id),
    [frame.id],
  );
  assert.equal(plan.totalCost, 0.04);
  assert.deepEqual(plan.blocked, [{ provider: 'elevenlabs', count: 2 }]);
  assert.deepEqual(bulkPlan([frame, voice], null).blocked, []);
});

test('only dollar estimates go in a set: the confirmation adds and shows dollars', () => {
  assert.equal(isBulkable(row({ cost_unit: 'EUR' })), false);
  const plan = bulkPlan([row(), row({ cost_unit: 'credits', estimated_cost: 5 })]);
  assert.equal(plan.rows.length, 1);
  assert.deepEqual(plan.units, ['USD']);
});

test('approve and discard calls never pass the API limit', () => {
  const ids = Array.from({ length: 450 }, (_, i) => `g${i}`);
  const parts = chunks(ids, SET_MAX);
  assert.deepEqual(
    parts.map((p) => p.length),
    [200, 200, 50],
  );
});

test('a failure is read into something a person can act on', () => {
  assert.deepEqual(classifyFailure('no key stored for this provider'), { kind: 'noKey' });
  assert.deepEqual(classifyFailure('NotFoundError: no key stored for this provider'), {
    kind: 'noKey',
  });
  assert.deepEqual(
    classifyFailure('ConflictError: this integration is switched off in this workspace'),
    {
      kind: 'switchedOff',
    },
  );
  assert.deepEqual(classifyFailure('ProviderError: generation provider error (HTTP 429)'), {
    kind: 'rateLimited',
  });
  assert.deepEqual(classifyFailure('ProviderError: generation provider error (HTTP 503)'), {
    kind: 'providerDown',
    status: 503,
  });
  assert.deepEqual(classifyFailure('ProviderError: generation provider error (HTTP 401)'), {
    kind: 'refused',
    status: 401,
  });
  // an unknown reason is shown as it is, without the class name
  assert.deepEqual(classifyFailure('ProviderError: generation provider error'), {
    kind: 'other',
    text: 'generation provider error',
  });
  // the worker's own words: cut off mid-call, or stopped because a sibling was refused
  assert.deepEqual(
    classifyFailure('interrupted: the worker stopped during the call; not sent again by itself'),
    { kind: 'interrupted' },
  );
  assert.deepEqual(
    classifyFailure('stopped: ProviderError: generation provider error (HTTP 403)'),
    { kind: 'refused', status: 403 },
  );
  assert.equal(providerName('elevenlabs'), 'ElevenLabs');
  assert.equal(providerName('pexels'), 'pexels');
});

test('classifyFailure names an empty answer and an unreachable provider', () => {
  assert.deepEqual(classifyFailure('ProviderError: the provider returned no image'), {
    kind: 'noImage',
  });
  assert.deepEqual(classifyFailure('ProviderError: provider unreachable'), { kind: 'unreachable' });
  assert.deepEqual(classifyFailure('ProviderError: generation provider error'), {
    kind: 'other',
    text: 'generation provider error',
  });
});

test('a kind the instance serves runs with no workspace key; the rest of that provider does not', () => {
  const ready = readyFrom({
    generation_providers: ['gemini'],
    ai_backend: { instance_kinds: { elevenlabs: ['voice'] } },
  });
  const voice = row({ kind: 'voice', provider: 'elevenlabs', estimated_cost: 0.0148 });
  const music = row({ kind: 'music', provider: 'elevenlabs', estimated_cost: 0.09 });
  assert.equal(lacksProvider(voice, ready), false);
  assert.equal(lacksProvider(music, ready), true);
  assert.equal(readyFrom({}), null);
});

test('the row offers one «Aprobar y generar» only where the queue can run it', () => {
  const ready = new Set(['gemini']);
  assert.equal(approvesAndRuns(row(), ready, true), true);
  assert.equal(approvesAndRuns(row(), null, null), true); // settings not read yet: assume it can
  // a plain «Aprobar» stays for these
  assert.equal(approvesAndRuns(row({ provider: 'elevenlabs', kind: 'voice' }), ready, true), false);
  assert.equal(approvesAndRuns(row({ kind: 'gear_sheet' }), ready, true), false);
  assert.equal(approvesAndRuns(row({ project_slug: null }), ready, true), false);
  assert.equal(approvesAndRuns(row(), ready, false), false); // may only ask for approval
  // already approved: that row's own «Generar» queues it, nothing to approve
  assert.equal(approvesAndRuns(row({ status: 'approved' }), ready, true), false);
  assert.equal(approvesAndRuns(row({ estimated_cost: null }), ready, true), false);
});
