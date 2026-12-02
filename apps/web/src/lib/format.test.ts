// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import {
  daysUntil,
  formatClock,
  formatCoords,
  formatDate,
  formatDay,
  formatDuration,
  formatMoney,
  formatRange,
  shotLength,
  todayIn,
} from './format.ts';

test('formatDuration', () => {
  assert.equal(formatDuration(0), '0:00');
  assert.equal(formatDuration(14), '0:14');
  assert.equal(formatDuration(360), '6:00');
  assert.equal(formatDuration(3725), '1:02:05');
  assert.equal(formatDuration(null), '—');
  assert.equal(formatDuration(-1), '—');
});

test('formatRange and shotLength', () => {
  assert.equal(formatRange(0, 14), '0:00–0:14');
  assert.equal(formatRange(null, 14), '—');
  assert.equal(shotLength(0, 14), 14);
  assert.equal(shotLength(10, 5), null);
});

test('formatMoney follows the locale', () => {
  assert.match(formatMoney('es', 0.21), /^0,21\s?\$$/);
  assert.equal(formatMoney('en', 0.21), '$0.21');
});

test('formatDate reads an instant in the place zone, so it agrees with formatClock', () => {
  // 23:31 UTC on 2 Dec is 00:31 on Thu 3 Dec in Madrid: the day must follow the hour.
  const at = '2026-12-02T23:31:00Z';
  assert.match(formatDate('es', at, 'Europe/Madrid'), /3/);
  assert.match(formatDate('es', at, 'Europe/Madrid'), /jue/i);
  assert.match(formatDate('es', at, 'UTC'), /2/);
  assert.match(formatDate('es', '2026-11-25', 'Pacific/Kiritimati'), /25/); // a bare day ignores the zone
});

test('formatDate reads a bare day as a calendar day, per locale', () => {
  assert.match(formatDate('es', '2026-11-25'), /25/);
  assert.match(formatDate('es', '2026-11-25'), /nov/i);
  assert.match(formatDate('en', '2026-11-25'), /Nov/);
  assert.equal(formatDate('es', null), '—');
});

test('formatClock uses the place zone and the locale hour cycle', () => {
  const instant = '2026-11-25T07:23:00Z';
  assert.match(formatClock('es', instant, 'Europe/Madrid'), /^08:23$/);
  assert.match(formatClock('en', instant, 'Europe/Madrid'), /8:23\s?AM/i);
  assert.equal(formatClock('es', undefined), '—');
});

test('formatCoords', () => {
  assert.equal(formatCoords(43.76, -3.81), '43.7600° N, 3.8100° W');
  assert.equal(formatCoords(null, 1), '—');
});

test('daysUntil never goes negative', () => {
  const now = new Date('2026-11-22T00:00:00Z');
  assert.equal(daysUntil('2026-11-28T00:00:00Z', now), 6);
  assert.equal(daysUntil('2026-11-01T00:00:00Z', now), 0);
  assert.equal(daysUntil(null, now), null);
});

test('todayIn gives the calendar day of the zone', () => {
  const now = new Date('2026-11-22T23:30:00Z');
  assert.equal(todayIn('Europe/Madrid', now), '2026-11-23');
  assert.equal(todayIn('America/New_York', now), '2026-11-22');
});

test('formatDay carries the year and reads a bare day as a calendar day', () => {
  assert.match(formatDay('es', '2026-12-05'), /5 dic 2026/);
  assert.match(formatDay('en', '2026-12-05'), /Dec 5, 2026/);
  assert.equal(formatDay('es', null), '—');
  assert.equal(formatDay('es', '2026-12-05T10:00:00Z'), '—');
});
