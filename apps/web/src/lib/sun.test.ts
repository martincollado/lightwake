// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { minutesOfDay, sunSegments, windowKind } from './sun.ts';

test('minutesOfDay is local to the zone', () => {
  assert.equal(minutesOfDay('2026-11-25T07:23:00Z', 'Europe/Madrid'), 8 * 60 + 23);
  assert.equal(minutesOfDay('2026-11-25T07:23:00Z'), 7 * 60 + 23);
});

test('windowKind maps known kinds and ignores unknown ones', () => {
  assert.equal(windowKind('blue_hour'), 'blue');
  assert.equal(windowKind('golden_hour'), 'golden');
  assert.equal(windowKind('raking_light'), 'raking');
  assert.equal(windowKind('something_else'), null);
});

test('sunSegments builds night, day and windows as percentages of 24 h', () => {
  const segments = sunSegments(
    {
      sunrise: '2026-11-25T07:23:00Z',
      sunset: '2026-11-25T16:41:00Z',
      noon: '2026-11-25T12:02:00Z',
      noon_elevation: 26,
      windows: [
        { kind: 'golden_hour', start: '2026-11-25T07:23:00Z', end: '2026-11-25T08:23:00Z' },
        { kind: 'mystery', start: '2026-11-25T09:00:00Z', end: '2026-11-25T10:00:00Z' },
      ],
    },
    'UTC',
  );
  assert.deepEqual(
    segments.map((s) => s.kind),
    ['night', 'day', 'golden'],
  );
  const day = segments[1];
  assert.ok(day && Math.abs(day.left - (443 / 1440) * 100) < 0.01);
});
