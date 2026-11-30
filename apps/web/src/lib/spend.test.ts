// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import {
  approveButtonLabel,
  canApprove,
  canConfirmApproval,
  canDiscard,
  canRun,
  effectiveStatus,
  formatCost,
  formatMonth,
  parseCapInput,
  projectCap,
  recentMonths,
} from './spend.ts';
import type { SpendRow } from './types.ts';

const row = (patch: Partial<SpendRow> = {}): SpendRow => ({
  id: 'g1',
  project_id: null,
  project_slug: null,
  project_title: null,
  provider: 'gemini',
  model: null,
  kind: 'image',
  target: {},
  status: 'budgeted',
  external: false,
  estimated_cost: 0.21,
  actual_cost: null,
  cost_unit: 'USD',
  created_at: null,
  approved_at: null,
  error: null,
  ...patch,
});

test('formatCost follows the locale and never turns a missing cost into zero', () => {
  assert.match(formatCost('es', 0.21, 'sin registrar'), /^0,21\s?\$$/);
  assert.equal(formatCost('en', 0.21, 'not recorded'), '$0.21');
  assert.equal(formatCost('en', 0, 'not recorded'), '$0.00'); // a real zero is a zero
  assert.equal(formatCost('es', null, 'sin registrar'), 'sin registrar');
  assert.equal(formatCost('en', undefined, 'not recorded'), 'not recorded');
  assert.equal(formatCost('en', Number.NaN, 'not recorded'), 'not recorded');
  assert.equal(formatCost('en', 0.0004, 'x'), '$0.0004'); // sub-cent costs keep their digits
  assert.equal(formatCost('en', 0.05, 'x'), '$0.05');
});

test('effectiveStatus marks completed external registrations', () => {
  assert.equal(effectiveStatus(row({ status: 'completed', external: true })), 'external');
  assert.equal(effectiveStatus(row({ status: 'completed' })), 'completed');
  assert.equal(effectiveStatus(row({ status: 'failed', external: true })), 'failed');
});

test('approve button text carries the cost', () => {
  assert.match(
    approveButtonLabel('Aprobar · {cost}', 'Aprobar', 'es', 0.21, 'sin registrar'),
    /^Aprobar · 0,21\s?\$$/,
  );
  assert.equal(
    approveButtonLabel('Approve · {cost}', 'Approve', 'en', 0.21, 'not recorded'),
    'Approve · $0.21',
  );
  assert.equal(approveButtonLabel('Approve · {cost}', 'Approve', 'en', null, 'x'), 'Approve');
});

test('projectCap mirrors the API rule (spent + estimate must not pass the cap)', () => {
  assert.deepEqual(projectCap(null, 5, 1), { state: 'none', remainingAfter: null });
  assert.deepEqual(projectCap(10, 5, 1), { state: 'within', remainingAfter: 4 });
  assert.deepEqual(projectCap(10, 9.9, 0.1), { state: 'within', remainingAfter: 0 });
  assert.equal(projectCap(10, 9.9, 0.11).state, 'exceeded');
  assert.equal(projectCap(0, 0, 0.01).state, 'exceeded');
  assert.equal(projectCap(10, 0, null).remainingAfter, null);
});

test('the approval is blocked without estimate or over the cap', () => {
  assert.equal(canConfirmApproval(0.21, null, 0), true);
  assert.equal(canConfirmApproval(null, null, 0), false);
  assert.equal(canConfirmApproval(0.21, 0.2, 0), false);
  assert.equal(canConfirmApproval(0.2, 0.2, 0), true);
});

test('who may do what with a row', () => {
  assert.equal(canApprove(row(), 'editor'), true);
  assert.equal(canApprove(row(), 'viewer'), false);
  assert.equal(canApprove(row({ estimated_cost: null }), 'owner'), false);
  assert.equal(canApprove(row({ status: 'approved' }), 'owner'), false);
  assert.equal(canDiscard(row({ status: 'approved' }), 'owner'), true);
  assert.equal(canDiscard(row({ status: 'completed' }), 'owner'), false);
  assert.equal(canDiscard(row(), 'client'), false);
});

test('run stays disabled unless the API reports the network on', () => {
  const approved = row({ status: 'approved' });
  assert.equal(canRun(approved, 'editor', false), false);
  assert.equal(canRun(approved, 'editor', true), true);
  assert.equal(canRun(row(), 'editor', true), false); // not approved yet
  assert.equal(canRun(approved, 'viewer', true), false);
});

test('parseCapInput accepts both decimal separators, empty means no cap', () => {
  assert.equal(parseCapInput(''), null);
  assert.equal(parseCapInput('  '), null);
  assert.equal(parseCapInput('20'), 20);
  assert.equal(parseCapInput('1,5'), 1.5);
  assert.equal(parseCapInput('1.5'), 1.5);
  assert.equal(parseCapInput('0'), 0);
  assert.equal(parseCapInput('-1'), 'invalid');
  assert.equal(parseCapInput('abc'), 'invalid');
  assert.equal(parseCapInput('1,2,3'), 'invalid');
  assert.equal(parseCapInput('2000000'), 'invalid');
});

test('months: newest first across a year boundary, named by locale', () => {
  const months = recentMonths(new Date(Date.UTC(2027, 1, 15)), 4);
  assert.deepEqual(months, ['2027-02', '2027-01', '2026-12', '2026-11']);
  assert.match(formatMonth('es', '2026-11'), /noviembre/i);
  assert.match(formatMonth('en', '2026-11'), /November 2026/);
});
