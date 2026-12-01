// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import {
  canSeePlan,
  checkoutReturn,
  daysUntil,
  errorKind,
  formatCents,
  formatGb,
  hasPaidSubscription,
  meterView,
  percentOf,
  planPrice,
  safeRedirect,
  subscriptionStatus,
} from './billing.ts';
import { CATALOGUE, LOCALES } from './i18n/index.ts';

const NOW = new Date('2026-01-10T12:00:00Z');

test('only the owner of a Cloud workspace sees the plan tab', () => {
  assert.equal(canSeePlan({ edition: 'cloud', role: 'owner' }), true);
  assert.equal(canSeePlan({ edition: 'cloud', role: 'editor' }), false);
  assert.equal(canSeePlan({ edition: 'cloud', role: 'client' }), false);
  assert.equal(canSeePlan({ edition: 'community', role: 'owner' }), false);
  assert.equal(canSeePlan({ edition: 'enterprise', role: 'owner' }), false);
  assert.equal(canSeePlan({ role: 'owner' }), false);
  assert.equal(canSeePlan(null), false);
});

test('days left round up and never go negative', () => {
  assert.equal(daysUntil('2026-01-19T12:00:00Z', NOW), 9);
  assert.equal(daysUntil('2026-01-10T13:00:00Z', NOW), 1);
  assert.equal(daysUntil('2026-01-01T00:00:00Z', NOW), 0);
  assert.equal(daysUntil(null, NOW), null);
  assert.equal(daysUntil('not a date', NOW), null);
});

test('every status the service sends has a tone, a label and an explanation; the unknown is neutral', () => {
  const known = [
    'none',
    'trial',
    'trial_ended',
    'courtesy',
    'courtesy_ended',
    'active',
    'trialing',
    'past_due',
    'canceled',
  ];
  for (const locale of LOCALES) {
    const copy = CATALOGUE[locale].account.billing.status;
    for (const status of [...known, 'incomplete_expired']) {
      const view = subscriptionStatus(status, null, NOW);
      assert.notEqual(copy.label[view.id].trim(), '', `${locale}:${status} label`);
      assert.notEqual(copy.explain[view.id].trim(), '', `${locale}:${status} explanation`);
    }
  }
  assert.deepEqual(subscriptionStatus('incomplete_expired', null, NOW), {
    id: 'unknown',
    tone: 'neutral',
    daysLeft: null,
  });
  assert.equal(subscriptionStatus(undefined, null, NOW).id, 'unknown');
  // A prototype key is not a status.
  assert.equal(subscriptionStatus('constructor', null, NOW).id, 'unknown');
  assert.equal(subscriptionStatus('active', null, NOW).tone, 'ok');
  assert.equal(subscriptionStatus('past_due', null, NOW).tone, 'bad');
  assert.equal(subscriptionStatus('trial_ended', null, NOW).tone, 'bad');
});

test('only a live paid subscription locks the checkout; a trial or an ended plan can still buy', () => {
  for (const status of ['active', 'trialing', 'past_due'])
    assert.equal(hasPaidSubscription(status), true);
  for (const status of [
    'none',
    'trial',
    'trial_ended',
    'courtesy',
    'courtesy_ended',
    'canceled',
    'weird',
    null,
  ])
    assert.equal(hasPaidSubscription(status), false);
});

test('only a status with a deadline carries days left', () => {
  assert.equal(subscriptionStatus('trial', '2026-01-19T12:00:00Z', NOW).daysLeft, 9);
  assert.equal(subscriptionStatus('courtesy', '2026-01-12T12:00:00Z', NOW).daysLeft, 2);
  assert.equal(subscriptionStatus('trialing', '2026-01-11T12:00:00Z', NOW).daysLeft, 1);
  assert.equal(subscriptionStatus('active', '2026-01-19T12:00:00Z', NOW).daysLeft, null);
});

test('a meter fills in proportion, warns when full and has no limit when null', () => {
  assert.deepEqual(meterView(0, 10), { pct: 0, warn: false, unlimited: false });
  assert.deepEqual(meterView(5, 10), { pct: 50, warn: false, unlimited: false });
  assert.deepEqual(meterView(10, 10), { pct: 100, warn: true, unlimited: false });
  assert.deepEqual(meterView(15, 10), { pct: 100, warn: true, unlimited: false });
  assert.deepEqual(meterView(3, null), { pct: 0, warn: false, unlimited: true });
  assert.deepEqual(meterView(0, 0), { pct: 100, warn: true, unlimited: false });
  // Anything used shows a sliver.
  assert.equal(meterView(1, 10_000).pct, 1.5);
});

test('the percentage next to a meter rounds and stops at 100', () => {
  assert.equal(percentOf(760, 2000), 38);
  assert.equal(percentOf(2500, 2000), 100);
  assert.equal(percentOf(0, 0), 100);
});

test('money is written for the locale and the catalogue currency', () => {
  assert.equal(formatCents('en', 1234, 'USD'), '$12.34');
  assert.equal(formatCents('en', 1200, 'USD'), '$12');
  assert.match(formatCents('es', 1234, 'EUR'), /^12,34\s€$/);
  // An unknown currency code does not break the page.
  assert.match(formatCents('en', 1234, 'not-a-code'), /12\.34 not-a-code/);
});

test('storage is decimal GB with one decimal below 100', () => {
  assert.equal(formatGb('es', 12_400_000_000), '12,4 GB');
  assert.equal(formatGb('en', 12_400_000_000), '12.4 GB');
  assert.equal(formatGb('en', 87_000_000_000), '87 GB');
  assert.equal(formatGb('en', 0), '0 GB');
});

test('a plan has a price per interval, or none', () => {
  const plan = {
    id: 'plan-a',
    name: 'Plan A',
    editor_seats: 1,
    active_projects: 1,
    storage_gb: 1,
    monthly_ai_credits: 1,
    price_monthly_cents: 1234,
    price_yearly_cents: null,
  };
  assert.equal(planPrice(plan, 'month'), 1234);
  assert.equal(planPrice(plan, 'year'), null);
});

test('each failed status has its own message in every locale', () => {
  assert.equal(errorKind(401), 'signin');
  assert.equal(errorKind(403), 'owner');
  assert.equal(errorKind(409), 'conflict');
  assert.equal(errorKind(503), 'unavailable');
  assert.equal(errorKind(500), 'generic');
  assert.equal(errorKind(0), 'generic');
  for (const locale of LOCALES) {
    const messages = CATALOGUE[locale].account.billing.error;
    for (const status of [401, 403, 409, 503, 500]) {
      assert.notEqual(messages[errorKind(status)].trim(), '');
    }
  }
});

test('only http(s) addresses are followed after checkout', () => {
  assert.equal(safeRedirect('https://pay.example/session-1'), 'https://pay.example/session-1');
  assert.equal(safeRedirect('javascript:alert(1)'), null);
  assert.equal(safeRedirect('data:text/html,x'), null);
  assert.equal(safeRedirect('not a url'), null);
  assert.equal(safeRedirect(undefined), null);
});

test('the Stripe return value is success or cancelled, nothing else', () => {
  assert.equal(checkoutReturn('success'), 'success');
  assert.equal(checkoutReturn('cancelled'), 'cancelled');
  assert.equal(checkoutReturn('canceled'), null);
  assert.equal(checkoutReturn(null), null);
});
